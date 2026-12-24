"""Ephemeral, single-profile capabilities and a durable mainnet submission journal."""
import base64
import json
import secrets
import time

from solders.signature import Signature
from local_store import Rejected, label
from transfers import (PreflightRejected, authenticated_transaction, build, encoded, fee_for,
                       network, require, units, wallet)


def key():
    return secrets.token_urlsafe(32)


class Payments:
    def __init__(self, store, profiles, access, factory=network):
        self.store, self.profiles, self.access = store, profiles, access
        self.factory = factory
        self.codes, self.sessions, self.previews = {}, {}, {}
        self.claims = []
        self.checks = {}
        self.clock = time.monotonic
        self.next_check = 0
        with store.lock:
            store.db.executescript("""
                CREATE TABLE IF NOT EXISTS plans(
                    id TEXT PRIMARY KEY, sender TEXT NOT NULL, active INTEGER NOT NULL,
                    body TEXT NOT NULL);
                CREATE UNIQUE INDEX IF NOT EXISTS active_sender ON plans(sender) WHERE active=1;
                CREATE TABLE IF NOT EXISTS attempts(
                    signature TEXT PRIMARY KEY, plan TEXT NOT NULL, position INTEGER NOT NULL,
                    status TEXT NOT NULL, created INTEGER NOT NULL);
            """)

    def purge(self):
        for entries in (self.codes,self.sessions,self.previews):
            for k,v in list(entries.items()):
                if v['until']<=self.clock() or not self.access.valid(v['owner']):
                    del entries[k]

    def active(self):
        self.purge()
        return [*self.codes.values(),*self.sessions.values()]

    def describe(self, state):
        state['handoffs'] = {v['slot']:dict(id=v['id'],purpose=v['purpose']) for v in self.active()}
        for row in state['wallets']:
            address,result,until = self.checks.get(row['slot'],(None,None,0))
            if address==row['address'] and until>self.clock():
                row['check'] = result
        return state

    def forget(self, slot):
        self.checks.pop(slot,None)
        for entries in (self.codes,self.sessions):
            for k,v in list(entries.items()):
                if v['slot']==slot:
                    del entries[k]

    def invalidate(self, header, reason):
        entry = self.session(header)
        self.forget(entry['slot'])
        if reason=='mismatch' and entry['sender']:
            self.checks[entry['slot']] = (entry['sender'],'mismatch',self.clock()+300)
        return dict(ok=True)

    def available(self, slot):
        require(all(v['slot']!=slot for v in self.active()),
                'Profile already has a handoff. Finish it or end it on the dashboard first.')

    def authorize(self, header):
        with self.store.lock:
            self.purge()
            return header in self.sessions

    def session(self, header):
        require(self.authorize(header),'Handoff expired. Reconnect from the dashboard or resume from History.')
        return self.sessions[header]

    def mapping(self, slot, sender):
        row = self.store.db.execute('SELECT address FROM wallets WHERE slot=?',(slot,)).fetchone()
        require((row[0] if row else None)==sender,'Profile mapping changed. Check the dashboard.')

    def issue(self, owner, slot, sender, name=None, plan=None):
        self.available(slot)
        purpose = 'sign' if plan else 'connect'
        self.profiles.open(slot,purpose)
        code = secrets.token_hex(6)
        while code in self.codes:
            code = secrets.token_hex(6)
        self.codes[code] = dict(owner=owner,slot=slot,sender=sender,name=name,plan=plan,
                                purpose=purpose,id=key(),connected=False,until=self.clock()+180)
        return dict(code=code,slot=slot,purpose=purpose)

    def claim(self, data):
        self.purge()
        now = self.clock()
        self.claims = [t for t in self.claims if now-t<60]
        require(len(self.claims)<10,'Too many attempts. Wait one minute.')
        entry = self.codes.get(data.code)
        if not entry or entry['slot']!=data.slot or entry['purpose']!=data.purpose:
            self.claims.append(now)
            raise Rejected('Wrong profile, purpose, used or expired code. Check the original handoff.')
        del self.codes[data.code]
        token = key()
        entry['until'] = now+600
        self.sessions['Bearer '+token] = entry
        return dict(token=token,slot=entry['slot'],sender=entry['sender'],plan=entry['plan'])

    def connected(self, header, address):
        entry = self.session(header)
        expected,slot = entry['sender'],entry['slot']
        try:
            require(not entry['connected'],'Already connected. Start a fresh handoff.')
            wallet(address)
            require(not expected or address==expected,'Account mismatch. Check Phantom and restart the handoff.')
            self.mapping(slot,expected)
            if not expected:
                self.store.add([address],entry['name'],slot)
        except Rejected:
            self.invalidate(header,'mismatch')
            raise
        self.checks[slot] = (address,'match' if expected else 'saved',self.clock()+300)
        if not entry['plan']:
            del self.sessions[header]
            return dict(address=address)
        entry['connected'] = True
        return self.read(entry['plan'])

    def current(self, plan):
        self.mapping(plan['slot'],plan['sender'])
        self.store.lookup(plan['ident'],plan['sender'])
        require(self.store.settings()['provider']==plan['provider'],
                'RPC provider changed. Restore the original provider or cancel remaining transfers.')
        if len(plan['items'])>1:
            registered = {r['address'] for r in self.store.rows()}
            require(all(i['address'] in registered for i in plan['items']),
                    'Distribution recipients must remain registered. Review again.')

    def read(self, ident):
        db = self.store.db
        row = db.execute('SELECT * FROM plans WHERE id=?',(ident,)).fetchone()
        require(row,'Unknown transfer plan.')
        plan = dict(json.loads(row['body']),active=bool(row['active']))
        for item in plan['items']:
            item.update(status='ready' if plan['active'] else 'cancelled',attempts=[])
        for a in db.execute('SELECT * FROM attempts WHERE plan=? ORDER BY rowid',(ident,)):
            item = plan['items'][a['position']]
            item['attempts'].append(dict(a))
            item['status'] = a['status']
        return plan

    def preview(self, owner, data):
        deadline = self.clock()+180
        with self.store.lock:
            row = self.store.lookup(data.ident,data.previous)
            require(row['slot']==data.slot,'Check the selected profile again.')
            self.idle(data.previous)
            provider = self.store.settings()['provider']
            if len(data.targets)>1:
                registered = {w['address'] for w in self.store.rows()}
                require(all(t.address in registered for t in data.targets),'Choose registered recipients.')
        with self.factory(provider) as rpc:
            plan,_ = build(rpc,data.previous,data.asset,[t.model_dump() for t in data.targets],data.total,
                           keep=data.keep)
        plan.update(id=key(),ident=data.ident,slot=data.slot,provider=provider)
        with self.store.lock:
            self.current(plan)
            self.idle(data.previous)
            self.purge()
            require(self.clock()<deadline,'Quote expired during refresh. Review again.')
            self.previews[plan['id']] = dict(owner=owner,until=deadline,plan=plan)
        return plan

    def idle(self, sender):
        require(not self.store.db.execute('SELECT 1 FROM plans WHERE sender=? AND active=1',(sender,)).fetchone(),
                'This sender has an active plan. Resume or cancel it in History.')

    def start(self, owner, ident):
        entry = self.previews.get(ident)
        require(entry and entry['owner']==owner and entry['until']>self.clock(),
                'Preview expired or already used. Check History before trying again.')
        plan = self.previews.pop(ident)['plan']
        self.current(plan)
        db = self.store.db
        self.idle(plan['sender'])
        self.available(plan['slot'])
        for k,v in list(self.previews.items()):
            if v['plan']['sender']==plan['sender']:
                del self.previews[k]
        plan['created'] = int(time.time())
        with db:
            db.execute('INSERT INTO plans VALUES(?,?,1,?)',(ident,plan['sender'],json.dumps(plan)))
        try:
            return self.issue(owner,plan['slot'],plan['sender'],plan=ident)
        except Exception:
            raise Rejected('Plan saved. Check Chrome, then resume from History.') from None

    def ready(self, header, address, position):
        entry = self.session(header)
        if entry['sender'] and address!=entry['sender']:
            self.invalidate(header,'mismatch')
            raise Rejected('Account mismatch. Resume in the correct profile.')
        require(entry['plan'] and entry['connected'],'Connect the matching Phantom account first.')
        plan = self.read(entry['plan'])
        self.current(plan)
        require(plan['active'] and position<len(plan['items']) and
                plan['items'][position]['status'] in ('ready','failed') and
                all(i['status']!='pending' for i in plan['items']),
                'Transfer closed or awaiting confirmation. Check History.')
        return entry,plan,plan['items'][position]

    def prepare(self, header, data):
        with self.store.lock:
            entry,plan,item = self.ready(header,data.address,data.position)
            entry.pop('prepared',None)
            entry.pop('checked',None)
            revision = entry['revision'] = key()
            deadline = self.clock()+75
        with self.factory(plan['provider']) as rpc:
            quote,tx = build(rpc,plan['sender'],plan['asset'],[item],None,simulate=True)
        if plan.get('retained'):
            digits = plan['decimals']
            remaining = sum(units(i['amount'],digits) for i in plan['items']
                            if i['status'] in ('ready','failed'))
            require(units(quote['balance'],digits)>=remaining+units(plan['retained'],digits),
                    'Source share would be reduced. Review the distribution again.')
        require(quote['decimals']==plan['decimals'] and quote['items'][0]==
                {k:item[k] for k in ('amount','address','fee','rent')},
                'Amount or costs changed. Cancel remaining transfers and review a new plan.')
        with self.store.lock:
            entry,_,_ = self.ready(header,data.address,data.position)
            require(entry.get('revision')==revision,'Newer review started. Simulate again.')
            nonce = key()
            require(self.clock()<deadline,'Simulation expired. Simulate again.')
            entry['prepared'] = (nonce,data.position,tx,deadline)
        return dict(nonce=nonce,transaction=encoded(tx),quote=quote)

    def check(self, header, data):
        with self.store.lock:
            entry,plan,item = self.ready(header,data.address,data.position)
            p = entry.get('prepared')
            require(p and p[:2]==(data.nonce,data.position) and p[3]>self.clock() and
                    not entry.get('checked'),'Review expired or used. Simulate again.')
        with self.factory(plan['provider']) as rpc:
            result = rpc.rpc('isBlockhashValid',[str(p[2].message.recent_blockhash),{'commitment':'confirmed'}])
            require(result['value'] is True,'Blockhash expired. Simulate again.')
            require(fee_for(rpc,p[2].message)==units(item['fee'],9),
                    'Network fee changed. Cancel remaining transfers and review a new plan.')
        with self.store.lock:
            entry,_,_ = self.ready(header,data.address,data.position)
            require(entry.get('prepared') is p and not entry.get('checked') and self.clock()<p[3],
                    'Review changed or expired. Simulate again.')
            entry['checked'] = data.nonce
            return dict(ok=True)

    def submit(self, header, data):
        with self.store.lock:
            entry,plan,_ = self.ready(header,data.address,data.position)
            require(entry.pop('checked',None)==data.nonce,'Review required. Simulate again.')
            revision = entry['revision']
            prepared = entry.pop('prepared',None)
            require(prepared and prepared[:2]==(data.nonce,data.position) and prepared[3]>self.clock(),
                    'Simulation expired or already used. Check History before signing again.')
            try:
                signature = str(Signature.from_bytes(base64.b64decode(data.signature,validate=True)))
            except ValueError:
                raise Rejected('Invalid signature encoding.') from None
            tx = prepared[2]
            signed = authenticated_transaction(tx,signature)
        with self.factory(plan['provider']) as rpc:
            result = rpc.rpc('isBlockhashValid',[str(tx.message.recent_blockhash),{'commitment':'confirmed'}])
            require(result['value'] is True,'Blockhash expired. Simulate again.')
            with self.store.lock, self.store.db:
                entry,_,_ = self.ready(header,data.address,data.position)
                require(self.clock()<prepared[3] and entry.get('revision')==revision,
                        'Simulation changed or expired. Simulate again.')
                db = self.store.db
                require(not db.execute('SELECT 1 FROM attempts WHERE signature=?',(signature,)).fetchone(),
                        'Signature already used. Check History.')
                db.execute('INSERT INTO attempts VALUES(?,?,?,?,?)',
                           (signature,plan['id'],data.position,'pending',int(time.time())))
                self.next_check = 0
            # Commit before the only send. Even a crash or timeout must not enable a retry.
            try:
                rpc.broadcast_once(signed)
            except PreflightRejected:
                with self.store.lock, self.store.db:
                    self.store.db.execute("UPDATE attempts SET status='failed' WHERE signature=? AND status='pending'",
                                          (signature,))
            except Exception:
                pass
        with self.store.lock:
            return self.read(plan['id'])

    def reconcile(self):
        db = self.store.db
        with self.store.lock:
            now = self.clock()
            if self.next_check>now:
                return
            self.next_check = now+8
            rows = db.execute("""SELECT a.signature,a.plan,p.body FROM attempts a JOIN plans p
                                 ON p.id=a.plan WHERE a.status='pending'""").fetchall()
        groups = {}
        for r in rows:
            groups.setdefault(json.loads(r['body'])['provider'],[]).append(r)
        for provider,group in groups.items():
            with self.factory(provider) as rpc:
                for offset in range(0,len(group),256):
                    batch = group[offset:offset+256]
                    result = rpc.rpc('getSignatureStatuses',[[r['signature'] for r in batch],
                                                             {'searchTransactionHistory':True}])
                    values = result['value']
                    # Never correlate a partial or oversized list with stored signatures.
                    if not isinstance(values,list) or len(values)!=len(batch):
                        continue
                    for r,v in zip(batch,values,strict=True):
                        if (not isinstance(v,dict) or v.get('confirmationStatus')!='finalized'
                                or 'err' not in v or (v['err'] is not None and
                                (not isinstance(v['err'],(str,dict)) or not v['err']))):
                            continue
                        expected = {'Ok':None} if v['err'] is None else {'Err':v['err']}
                        if 'status' in v and v['status']!=expected:
                            continue
                        status = 'confirmed' if v['err'] is None else 'failed'
                        with self.store.lock, db:
                            db.execute("UPDATE attempts SET status=? WHERE signature=? AND status='pending'",
                                       (status,r['signature']))
                            if all(i['status']=='confirmed' for i in self.read(r['plan'])['items']):
                                db.execute('UPDATE plans SET active=0 WHERE id=?',(r['plan'],))
                            self.store.after_transfer()

    def dispatch(self, action, data, header):
        if action in ('preview','prepare','check','submit'):
            return getattr(self,action)(header,data)
        if action in ('reconcile','progress'):
            if action=='progress':
                with self.store.lock:
                    require(self.session(header)['connected'],'Connect Phantom first.')
            self.reconcile()
            if action=='reconcile':
                return dict(ok=True)
        with self.store.lock:
            if action=='discard':
                entry = self.session(header)
                if entry.get('prepared',(None,))[0]==data.nonce:
                    entry.pop('prepared')
                    entry.pop('checked',None)
                return dict(ok=True)
            if action=='invalidate':
                return self.invalidate(header,data.reason)
            if action=='end':
                for entry in self.active():
                    if entry['id']==data.id:
                        self.forget(entry['slot'])
                        break
                return dict(ok=True)
            if action=='claim':
                return self.claim(data)
            if action=='connected':
                return self.connected(header,data.address)
            if action=='progress':
                entry = self.session(header)
                require(entry['connected'] and entry['plan'],'Connect Phantom first.')
                return self.read(entry['plan'])
            if action=='history':
                return [self.read(r[0]) for r in self.store.db.execute('SELECT id FROM plans ORDER BY rowid DESC')]
            if action in ('setup','connect'):
                self.mapping(data.slot,data.previous)
                name = label(data.name) if data.name is not None else None
                if action=='setup':
                    self.available(data.slot)
                    return dict(message=self.profiles.open(data.slot,'setup'))
                return self.issue(header,data.slot,data.previous,name)
            if action=='start':
                return self.start(header,data.id)
            plan = self.read(data.id)
            require(plan['active'],'Plan already closed.')
            if action=='resume':
                self.current(plan)
                return self.issue(header,plan['slot'],plan['sender'],plan=data.id)
            require(action=='cancel' and all(i['status']!='pending' for i in plan['items']),
                    'Wait for pending transfers to settle.')
            with self.store.db:
                self.store.db.execute('UPDATE plans SET active=0 WHERE id=?',(plan['id'],))
            for entry in self.active():
                if entry['plan']==plan['id']:
                    self.forget(entry['slot'])
            return dict(ok=True)
