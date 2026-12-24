"""Private, per-user public address registry and last successful RPC observations."""
import os
from pathlib import Path
import re
import sqlite3
import stat
import subprocess
import threading
import time

import httpx

from chain import Mainnet, TokenPace, portfolio, public_address
from model import LIMIT, directory
from web_endpoint import ORIGIN


class Rejected(Exception):
    """Only constant, user-safe messages are allowed here."""


def label(value):
    if (not isinstance(value,str) or not value or len(value)>24 or not value.isprintable()
            or len(value.split())>3 or re.search(r'(?i)secret|private.?key|mnemonic|recovery|seed.?phrase',value)
            or not all(c.isalnum() or c in ' ._()-' for c in value) or not value.strip()):
        raise Rejected('Use a short public label of up to three words. Never enter secrets.')
    return value.strip()


def data_folder():
    base = Path(os.environ.get('LOCALAPPDATA',''))/'WalletDesk'
    if not base.is_absolute() or base.drive.startswith('\\'):
        raise OSError
    if not directory(base):
        base.mkdir(mode=0o700)
    for suffix in ('','-journal','-wal','-shm'):
        path = base/('portfolio.sqlite3'+suffix)
        try:
            info = path.lstat()
        except FileNotFoundError:
            continue
        if (not stat.S_ISREG(info.st_mode) or info.st_nlink!=1 or
                getattr(info,'st_file_attributes',0)&stat.FILE_ATTRIBUTE_REPARSE_POINT):
            raise OSError
    return base


class Registry:
    def __init__(self, folder, factory=Mainnet):
        self.lock = threading.RLock()
        self.db = sqlite3.connect(folder/'portfolio.sqlite3',check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.executescript("""
            PRAGMA trusted_schema=OFF;
            PRAGMA secure_delete=ON;
            PRAGMA temp_store=MEMORY;
            CREATE TABLE IF NOT EXISTS wallets(
                id INTEGER PRIMARY KEY AUTOINCREMENT, slot INTEGER UNIQUE NOT NULL,
                address TEXT UNIQUE NOT NULL, name TEXT NOT NULL, verified INTEGER DEFAULT 0,
                sol TEXT, chen TEXT, sol_at INTEGER, chen_at INTEGER);
            CREATE TABLE IF NOT EXISTS settings(
                id INTEGER PRIMARY KEY, provider TEXT, interval INTEGER, quotes INTEGER,
                last INTEGER, failed INTEGER);
            INSERT OR IGNORE INTO settings VALUES(1,'solana',60,1,NULL,0);
        """)
        self.factory = factory
        self.busy = self.refresh_due = False
        self.next_auto = self.next_manual = 0
        self.generation = 0
        self.prices = {}
        self.token_pacing = {}
        self.token_notes = {}
        self.error = False

    def settings(self):
        return dict(self.db.execute('SELECT * FROM settings WHERE id=1').fetchone())

    def rows(self):
        return [dict(r) for r in self.db.execute('SELECT * FROM wallets ORDER BY slot')]

    def invalidate(self):
        self.generation += 1
        self.token_notes.clear()
        self.next_auto = 0
        self.db.execute('UPDATE settings SET last=NULL')

    def add(self, addresses, name=None, slot=None):
        if not 1<=len(addresses)<=LIMIT or not all(public_address(a) for a in addresses):
            raise Rejected('Only public Solana addresses are allowed. Check every line.')
        if len(addresses)>1 and (name is not None or slot is not None):
            raise Rejected('Bulk imports use sequential slots and names.')
        with self.lock, self.db:
            existing = self.rows()
            used = {r['slot'] for r in existing}
            if len(set(addresses))!=len(addresses) or set(addresses)&{r['address'] for r in existing}:
                raise Rejected('Duplicate address. Nothing was imported.')
            if len(addresses)+len(existing)>LIMIT:
                raise Rejected('The profile limit is 999.')
            free = (i for i in range(1,LIMIT+1) if i not in used)
            for address in addresses:
                chosen = next(free) if slot is None else slot
                if type(chosen) is not int or not 1<=chosen<=LIMIT or chosen in used:
                    raise Rejected('Choose an unused profile number from 1 to 999.')
                title = label(name) if name is not None else f'Wallet {chosen:02d}'
                self.db.execute('INSERT INTO wallets(slot,address,name) VALUES(?,?,?)',
                                (chosen,address,title))
            self.invalidate()

    def lookup(self, ident, previous):
        row = self.db.execute('SELECT * FROM wallets WHERE id=? AND address=?',(ident,previous)).fetchone()
        if not row:
            raise Rejected('The mapping has changed. Refresh the dashboard.')
        return row

    def edit(self, ident, previous, address, name, slot, verified):
        if not public_address(address) or type(slot) is not int or not 1<=slot<=LIMIT:
            raise Rejected('Check the public address and profile number.')
        with self.lock, self.db:
            old = self.lookup(ident,previous)
            changed = address!=previous
            verified = bool(verified and not changed and slot==old['slot'])
            try:
                self.db.execute('UPDATE wallets SET slot=?,address=?,name=?,verified=? WHERE id=?',
                                (slot,address,label(name),verified,ident))
            except sqlite3.IntegrityError:
                raise Rejected('Address or profile number already registered.') from None
            if changed:
                self.db.execute('UPDATE wallets SET sol=NULL,chen=NULL,sol_at=NULL,chen_at=NULL WHERE id=?',(ident,))
                self.invalidate()

    def remove(self, ident, previous):
        with self.lock, self.db:
            self.lookup(ident,previous)
            self.db.execute('DELETE FROM wallets WHERE id=?',(ident,))
            self.invalidate()

    def configure(self, provider, interval, quotes):
        with self.lock, self.db:
            if self.settings()['provider'] != provider:
                self.db.execute('UPDATE wallets SET sol=NULL,chen=NULL,sol_at=NULL,chen_at=NULL')
            self.db.execute('UPDATE settings SET provider=?,interval=?,quotes=?',(provider,interval,quotes))
            self.prices.clear()
            self.invalidate()

    def state(self):
        with self.lock:
            cfg = self.settings()
            data = portfolio(self.rows(),self.prices,time.time(),cfg['interval'],cfg['last'],cfg['failed'])
            for row in data['wallets']:
                row['chen_note'] = self.token_notes.get(row['address'])
            return dict(data, provider=cfg['provider'], interval=cfg['interval'], quotes=bool(cfg['quotes']),
                        busy=self.busy, error=self.error)

    def after_transfer(self):
        with self.lock:
            self.refresh_due = self.busy
            self.next_auto = self.next_manual = 0

    def refresh(self, manual=False):
        with self.lock:
            now = time.monotonic()
            if self.busy or now < self.next_manual or (not manual and now<self.next_auto):
                return False
            # Give missing and longest-waiting token observations first use
            # of the next window. Never change display order or profile slots.
            queue = sorted(self.rows(),key=lambda row: row['chen_at'] or 0)
            addresses = [r['address'] for r in queue]
            if not addresses:
                return False
            self.token_notes.clear()
            self.next_manual = now+10
            self.busy = True
            threading.Thread(target=self._worker,args=(addresses,self.settings(),self.generation),
                             daemon=True).start()
            return True

    def _worker(self, addresses, cfg, generation):
        complete = False
        # Preserve subsecond ordering. A partial pass can have successful
        # readings in its first second, newer than the failure cutoff.
        started = time.time()
        try:
            with httpx.Client(timeout=7,follow_redirects=False,trust_env=False) as client:
                chain = self.factory(cfg['provider'],client)
                if isinstance(chain,Mainnet):
                    chain.token_pace = self.token_pacing.setdefault(cfg['provider'],TokenPace())
                received = 0
                for address,sol,chen in chain.balances(addresses):
                    with self.lock, self.db:
                        if self.generation!=generation:
                            return
                        stamp = time.time()
                        sol_at = chain.sol_observed if isinstance(chain,Mainnet) else stamp
                        if isinstance(chain,Mainnet) and chain.token_note:
                            self.token_notes[address] = chain.token_note
                        self.db.execute('UPDATE wallets SET sol=?,sol_at=? WHERE address=?',(sol,sol_at,address))
                        if chen is not None:
                            self.db.execute('UPDATE wallets SET chen=?,chen_at=? WHERE address=?',(chen,stamp,address))
                            received += 1
                complete = received==len(addresses)
                if cfg['quotes']:
                    quotes = {asset:(price,stamp) for asset,price,stamp in chain.prices()}
                    with self.lock:
                        if self.generation==generation:
                            self.prices = quotes
        except Exception:
            # Network errors and provider payloads must never appear in logs.
            pass
        finally:
            with self.lock, self.db:
                self.busy = False
                if generation==self.generation:
                    self.error = not complete
                    self.next_auto = time.monotonic()+cfg['interval']
                    if complete:
                        self.db.execute('UPDATE settings SET last=?,failed=0',(int(time.time()),))
                    else:
                        self.db.execute('UPDATE settings SET failed=?',(started,))
                if self.refresh_due:
                    self.next_auto = self.next_manual = 0
                    self.refresh_due = False


class Profiles:
    """Serializes all access to the desktop launcher's native, process-local state."""
    def __init__(self):
        self.lock = threading.Lock()
        self._launcher_handle = None
        self.initialized = False
        self.cached = {}
        self.deadline = self.next_open = 0

    def discover(self, slots):
        import grid as g
        if not self.initialized:
            g.configure_windows()
            g.starting = {}
            self.initialized = True
        g.chrome = g.find_chrome()
        g.base = Path(os.environ['LOCALAPPDATA'])/'WalletGrid'
        if not g.chrome or not g.base.is_absolute() or g.base.drive.startswith('\\'):
            raise OSError
        g.slots = tuple(slots)
        return g.windows(g.processes())

    def status(self, slots):
        if not slots:
            return {}
        with self.lock:
            if set(slots)!=set(self.cached) or time.monotonic()>=self.deadline:
                try:
                    found = self.discover(slots)
                    self.cached = {s:found.state(s) for s in slots}
                except Exception:
                    self.cached = {s:'Unavailable' for s in slots}
                self.deadline = time.monotonic()+20
            return self.cached

    def close(self):
        with self.lock:
            if self._launcher_handle is not None:
                import grid as g
                g.close_launcher(self._launcher_handle)
                self._launcher_handle = None

    def open(self, slot, purpose='open'):
        import grid as g
        with self.lock:
            if type(slot) is not int or not 1<=slot<=LIMIT or time.monotonic()<self.next_open:
                raise Rejected('Wait before opening another profile.')
            target = f'{ORIGIN}/#handoff/{slot}/'
            destination = {'open':g.PANEL, 'setup':g.STORE,
                           'connect':target+'connect','sign':target+'sign'}[purpose]
            self.next_open = time.monotonic()+2
            self.deadline = 0
            if self._launcher_handle is not None:
                return self._open_locked(slot,purpose,destination)
            try:
                handle = g.claim_launcher()
            except g.LauncherBusy:
                raise Rejected('Another WalletDesk web server or desktop launcher holds the profile lock. '
                               'Close that instance and retry here.') from None
            except OSError:
                raise Rejected('Windows could not reserve the profile launcher. Check session permissions.') from None
            try:
                result = self._open_locked(slot,purpose,destination)
            except BaseException:
                # A failed first action must not reserve profiles for an idle server.
                g.close_launcher(handle)
                raise
            self._launcher_handle = handle
            return result

    def _open_locked(self, slot, purpose, destination):
        import grid as g
        found = self.discover([slot])
        state = found.state(slot)
        if purpose=='setup' and state!='Unused':
            raise Rejected('This profile may already exist. Check the number before using Connect.')
        running = state=='Open'
        if running:
            handle = found[slot][0]
            if not g.current(found,handle):
                raise Rejected('The window closed. Try again.')
            g.u.ShowWindow(handle,9)
            if not g.current(found,handle):
                raise Rejected('The window closed. Try again.')
            focused = g.u.SetForegroundWindow(handle)
            if purpose=='open':
                if focused:
                    return 'Profile focused. Open the pinned Phantom extension manually.'
                return 'Profile already open. Use Alt+Tab to switch to it.'
        elif not found.launchable(slot) or slot in g.starting:
            raise Rejected('Profile busy or ambiguous. Check Chrome and retry.')
        # Only fixed destinations. Codes, addresses and tokens never enter process arguments.
        args = g.command(slot,'sidebar')
        args[-1] = destination
        if running:
            args.remove('--new-window')
        child = subprocess.Popen(args,cwd=str(g.chrome.parent),stdin=subprocess.DEVNULL,
                                 stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        if not running:
            g.starting[slot] = child,time.monotonic()+15
        return 'Profile requested. Check the selected Chrome window.'
