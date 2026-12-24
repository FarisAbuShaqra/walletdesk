"""Windows desktop window manager for independent Chrome profiles."""
import os, subprocess, ctypes as c
from ctypes import wintypes as w
from pathlib import Path
import tkinter as tk
import sys
sys.path.append(str(Path(__file__).resolve().parent))
from concurrent.futures import ThreadPoolExecutor
from time import monotonic
from model import (page, bounds, load_count, save_count, checklist, LIMIT,
                   directory, load_names, rename)
from dashboard import Board, WindowMap, window_pid, FOCUS_HELP
from ui import BG, PANEL as SURFACE, TEXT, MUTED, Deck, Display, Header, Tool, choices
from tkinter import filedialog
from tkinter import messagebox

ID = 'bfnaelmomeimhlpmgjnjophhpkkoljpa'
STORE = 'https://chromewebstore.google.com/detail/phantom/' + ID
PANEL = 'chrome-extension://' + ID + '/popup.html'
def cell(i,width,height):
    l,t,r,b=bounds(slots.index(i),len(slots),width,height)
    return l,t,r-l,b-t

def profile(i):
    if i not in slots or base is None:raise ValueError('Profile outside current page')
    path=base / ('Slot%02d'%i)
    directory(base)
    directory(path)
    return path

def command(i,mode):
    if mode not in ('setup','sidebar','direct'):raise ValueError('Invalid mode')
    x,y,dx,dy=cell(i,*size())
    args=[str(chrome),'--disable-sync','--user-data-dir='+str(profile(i)), '--no-first-run',
          '--no-default-browser-check']
    if mode=='direct':
        return args+['--window-position=%d,%d'%(x,y),'--window-size=%d,%d'%(dx,dy),'--app='+PANEL]
    return args+['--new-window', STORE if mode=='setup' else 'about:blank']

def size():
    r=w.RECT()
    if not u.SystemParametersInfoW(48,0,c.byref(r),0):raise OSError('Cannot read screen size')
    return r.right-r.left,r.bottom-r.top

def parse_processes(data):
    records={}
    for line in data.splitlines():
        pid,slot,approved=map(int,line.split(b','))
        if pid<=0 or not 1<=slot<=LIMIT or approved not in (0,1) or pid in records:
            raise ValueError('Invalid detection result')
        records[pid]=(slot,bool(approved))
    return records

def processes():
    # Filter on the host. Python receives only PID, slot and image match.
    script=r"""
    $ErrorActionPreference='Stop'
    $prefix = [regex]::Escape((Join-Path $env:LOCALAPPDATA 'WalletGrid\Slot'))
    Get-CimInstance Win32_Process -Filter "Name='chrome.exe'" | ForEach-Object {
      $line=$_.CommandLine
      if ($line -notmatch '(?:^|\s)"?--type=' -and $line -match ('(?:^|\s)"?--user-data-dir="?' + $prefix + '(0[1-9]|[1-9][0-9]{1,2})"?(?:\s|$)')) {
        $slot=$Matches[1]
        $ok=($_.ExecutablePath -eq $env:WALLETDESK_CHROME -and [regex]::Matches($line,'(?i)--user-data-dir=').Count -eq 1)
        Write-Output ("{0},{1},{2}" -f $_.ProcessId,$slot,[int]$ok)
      }
    }
    """
    exe=Path(os.environ['SystemRoot'])/'System32/WindowsPowerShell/v1.0/powershell.exe'
    out=subprocess.check_output([str(exe),'-NoProfile','-NonInteractive','-Command',script],
        env=dict(os.environ,WALLETDESK_CHROME=str(chrome),PSModulePath=str(exe.parent/'Modules')),
        cwd=str(exe.parent),
        stdin=subprocess.DEVNULL,stderr=subprocess.DEVNULL,
        creationflags=subprocess.CREATE_NO_WINDOW,timeout=12)
    return parse_processes(out)

def snapshot(records,active,starting,now):
    found=WindowMap()
    for slot,approved in records.values():
        if slot in found.running or not approved:found.blocked.add(slot)
        found.running.add(slot)
    for i,(child,deadline) in list(starting.items()):
        if now>=deadline and child.poll() is not None:
            del starting[i]
        elif now<deadline or i not in found.running:found.pending.add(i)
    for i in active:
        try:
            if directory(profile(i)):found.configured.add(i)
        except OSError:
            found.blocked.add(i)
    return found

def windows(records):
    found=snapshot(records,slots,starting,monotonic())
    pids={pid:i for pid,(i,ok) in records.items() if ok and i not in found.blocked}
    @c.WINFUNCTYPE(w.BOOL,w.HWND,w.LPARAM)
    def visit(h,_):
        pid=window_pid(u,h)
        if pids.get(pid) in slots and u.IsWindowVisible(h) and not u.GetWindow(h,4):
            name=c.create_unicode_buffer(128)
            u.GetClassNameW(h,name,128)
            if name.value=='Chrome_WidgetWin_1':
                found.add(pids[pid],h,pid)
        return True
    if not u.EnumWindows(visit,0):raise OSError('Unable to enumerate windows')
    return found

class Scanner:
    """Poll one worker from Tk. A page change replaces the old callback."""
    def __init__(self,root):
        self.root=root
        self.pool=ThreadPoolExecutor(max_workers=1)
        self.job=None
        self.timer=None

    def close(self):
        if self.timer is not None:self.root.after_cancel(self.timer)
        self.pool.shutdown(wait=False,cancel_futures=True)

    def request(self,callback,*,fresh=False):
        if demo:
            callback(demo.windows())
            return
        if fresh and self.job is not None:
            # A click must use discovery started after the click, even if
            # an older periodic check is about to finish.
            self.callback=lambda _:self.request(callback)
            return
        self.callback=callback
        if self.job is None:
            self.job=self.pool.submit(processes)
            self.timer=self.root.after(60,self.poll)

    def poll(self):
        if not self.job.done():
            self.timer=self.root.after(60,self.poll)
            return
        self.timer=None
        job,self.job=self.job,None
        try:
            found=windows(job.result())
        except (OSError,ValueError,subprocess.SubprocessError):
            found=WindowMap()
            found.failed=True
        self.callback(found)

def current(found,h):
    return bool(found.owners.get(h) and found.owners[h]==window_pid(u,h) and u.IsWindowVisible(h))

def activate(found,h,mode):
    if not current(found,h):
        status.set('Window closed. Try again.')
        return
    u.ShowWindow(h,mode)
    if not current(found,h) or not u.SetForegroundWindow(h):
        status.set(FOCUS_HELP)
    elif mode==3:
        status.set('Selected window maximized.')
    else:
        status.set('Already open. Close this window before changing modes.')

def arrange(found):
    width,height=size()
    r=w.RECT()
    u.SystemParametersInfoW(48,0,c.byref(r),0)
    problems=[]
    for i,handles in found.items():
        if len(handles)!=1 or not current(found,handles[0]):
            problems.append(str(i))
            continue
        h=handles[0]
        x,y,dx,dy=cell(i,width,height)
        if u.IsIconic(h) or u.IsZoomed(h):u.ShowWindow(h,9)
        actual=w.RECT()
        if (not current(found,h) or not u.SetWindowPos(h,0,r.left+x,r.top+y,dx,dy,20)
            or not u.GetWindowRect(h,c.byref(actual)) or
            actual.right-actual.left>dx+2 or actual.bottom-actual.top>dy+2):
            problems.append(str(i))
    return ('Check slots '+', '.join(problems)+' for closed or extra windows or size limits.' if problems
            else f'{len(found)} of {len(slots)} page profiles open')

class Demo:
    """Only the top-level test windows created by this launcher."""
    def __init__(self,root):
        self.root=root
        self.items=[]

    def open(self,i):
        top=tk.Toplevel(self.root,bg='#24213b')
        top.title(f'DEMO   /   Slot {i:02d}')
        top.geometry('460x290')
        tk.Label(top,text=f'RIGHT\n{i:02d}',bg='#78e2c1',fg='#101227',
                 width=8,font=('Segoe UI',16,'bold')).pack(side='right',fill='y')
        tk.Label(top,text=f'Synthetic window\n{i:02d}',bg='#24213b',fg='white',
                 font=('Segoe UI',20,'bold')).pack(expand=True)
        top.update_idletasks()
        self.items.append((i,top))
        return top

    def windows(self):
        self.items=[(i,t) for i,t in self.items if t.winfo_exists()]
        found=WindowMap()
        for i,top in self.items:
            if i in slots:
                h=u.GetAncestor(top.winfo_id(),2)
                if h:found.add(i,h,os.getpid())
        return found

def run(found,mode,only=None):
    if found.failed:
        status.set('Detection failed. No action taken. Refresh to retry.')
        return
    if only is not None and only not in slots:return
    if mode=='tile':
        status.set(arrange(found))
        if found and not status.get().startswith('Check'):root.iconify()
        return
    targets=[only] if only else list(slots)
    started=0
    failed=0
    for i in targets:
        state=found.state(i)
        if only and state=='Open':
            activate(found,found[i][0],3 if mode=='focus' else 9)
            return
        if mode=='focus' or not found.launchable(i) or i in starting:
            if only:
                status.set('Check for extra or background windows, then refresh.' if state=='Unavailable'
                           else 'Wait for the window to open.' if state=='Starting' else 'Open this slot first.')
                return
            continue
        try:
            if demo:demo.open(i)
            else:
                child=subprocess.Popen(command(i,mode),cwd=str(chrome.parent),
                                       stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
                starting[i]=(child,monotonic()+15)
                found.pending.add(i)
            started+=1
        except OSError:
            failed+=1
            found.blocked.add(i)
    if demo:root.lift()
    if failed:status.set(f'Started {started}. Could not open {failed}. Check Chrome and profile folders.')
    elif mode=='setup' and started:status.set('Verify the official Phantom listing before installation.')
    else:status.set(f'Started {started} of {len(targets)}. Open, starting and unavailable slots are skipped.')

def find_chrome():
    for key in ('PROGRAMFILES','PROGRAMFILES(X86)','LOCALAPPDATA'):
        folder=Path(os.environ.get(key,''))
        if not folder.is_absolute() or folder.drive.startswith('\\'):continue
        path=folder/'Google/Chrome/Application/chrome.exe'
        if path.is_file():return path
    return None

def configure_windows():
    """Configure native calls without constructing Tk or starting Chrome."""
    global u
    u=c.windll.user32
    H,I=w.HWND,c.c_int
    for name,args in {
        'GetWindowThreadProcessId':[H,c.POINTER(w.DWORD)],'GetWindow':[H,w.UINT],
        'IsWindowVisible':[H],'GetClassNameW':[H,w.LPWSTR,I],'IsIconic':[H],
        'IsZoomed':[H],'ShowWindow':[H,I],'SetWindowPos':[H,H,I,I,I,I,w.UINT],
        'GetWindowRect':[H,c.POINTER(w.RECT)],'SetForegroundWindow':[H],
        'GetAncestor':[H,w.UINT]
    }.items():
        getattr(u,name).argtypes=args
    u.GetWindow.restype=w.HWND
    u.GetAncestor.restype=w.HWND
    u.SetProcessDPIAware()

def launcher(demo_count=None):
    global root,base,chrome,u,status,demo,slots,starting
    starting={}
    if os.name!='nt':raise SystemExit('Windows 10 or 11 required')
    configure_windows()
    root=tk.Tk()
    demo=Demo(root) if demo_count is not None else None
    root.title('WalletDesk   /   Demo' if demo else 'WalletDesk   /   Local profiles')
    root.configure(bg=BG)
    root.report_callback_exception=lambda *_:status.set('Action failed. Refresh and retry.')
    status=tk.StringVar(value='Only enter secrets inside Phantom with all previews closed.')
    base=chrome=None
    names={}
    can_rename=True
    if demo:
        total=demo_count
        status.set('Synthetic windows only. Settings are temporary.')
    else:
        chrome=find_chrome()
        if not chrome:
            messagebox.showerror('WalletDesk','Install Google Chrome first.',parent=root)
            root.destroy()
            return
        base=Path(os.environ.get('LOCALAPPDATA',''))/'WalletGrid'
        try:
            if not base.is_absolute() or base.drive.startswith('\\'):raise OSError
            directory(base)
        except OSError:
            messagebox.showerror('WalletDesk','WalletGrid must be a local directory without links.',parent=root)
            root.destroy()
            return
        total=load_count(base)
        try:names=load_names(base)
        except (OSError,ValueError,RecursionError):
            can_rename=False
            status.set('Cannot read names.json. Renaming disabled to preserve the file.')
    try:
        work=size()
    except OSError:
        work=(root.winfo_screenwidth(),root.winfo_screenheight())
    dpi=round(root.winfo_fpixels('1i'))
    if hasattr(u,'GetDpiForWindow'):
        u.GetDpiForWindow.argtypes=[H]
        dpi=u.GetDpiForWindow(root.winfo_id()) or dpi
    ui=Display(root,base,dpi,work,status)
    ui.restore(root,'launcher')
    scanner=Scanner(root)
    capacity=18
    number=0
    chosen=tk.IntVar(value=1)
    latest=None
    busy=False
    in_board=False

    def paint():
        deck.update_cards(names,chosen.get(),latest)

    def scan(callback=None,*,fresh=False):
        def done(found):
            nonlocal latest
            latest=found
            paint()
            if callback:callback(found)
        scanner.request(done,fresh=fresh)

    def render():
        global slots
        nonlocal latest
        slots=page(total,capacity,number)
        if chosen.get() not in slots:chosen.set(slots[0])
        header.total,header.capacity,header.slots=total,capacity,slots
        header.paint()
        latest=None
        deck.populate(slots)
        paint()
        if not in_board:scan()

    def resize(delta):
        nonlocal total,number
        if busy:return
        n=min(LIMIT,max(1,total+delta))
        if n==total:return
        try:
            if not demo:save_count(base,n)
        except OSError:
            status.set('Unable to save the profile count.')
            return
        total=n
        number=(n-1)//capacity
        chosen.set(n)
        render()
        status.set('Slot count changed. Existing folders, names and windows are preserved.')

    def turn(delta):
        nonlocal number
        new=max(0,min((total-1)//capacity,number+delta))
        if not busy and number!=new:
            number=new
            render()
        return slots

    def cycle():
        nonlocal capacity,number
        if busy:return
        options=[6,12,18,24,36]
        capacity=options[(options.index(capacity)+1)%len(options)]
        number=(chosen.get()-1)//capacity
        render()

    def edit():
        nonlocal names
        if busy:return
        i=chosen.get()
        dialog=tk.Toplevel(root,bg=BG,padx=ui.px(16),pady=ui.px(16))
        dialog.title(f'Name profile {i:02d}')
        dialog.transient(root)
        dialog.grab_set()
        tk.Label(dialog,text='Local label only · no secrets\nLeave blank to reset',
                 bg=BG,fg=TEXT,font=ui.face(15)).pack(pady=ui.px(6))
        field=tk.Entry(dialog,bg=SURFACE,fg=TEXT,insertbackground=TEXT,exportselection=False,
                       font=ui.face(17),relief='flat',width=22)
        for event in ('<<Paste>>','<<PasteSelection>>','<<Copy>>','<<Cut>>'):
            field.bind(event,lambda _:'break')
        field.insert(0,names.get(i,''))
        field.pack(fill='x',ipady=6,pady=6)
        field.focus_set()
        def save():
            nonlocal names
            try:names=rename(base,names,i,field.get())
            except ValueError:
                messagebox.showerror('Name','Use up to 24 printable characters.',parent=dialog)
                return
            except OSError:
                messagebox.showerror('Name','Could not save the label.',parent=dialog)
                return
            dialog.destroy()
            paint()
        submit=Tool(dialog,ui,'Save name',save,'check','primary')
        submit.configure(height=ui.px(38))
        submit.pack(fill='x',pady=ui.px(6))
        dialog.bind('<Return>',lambda _:save())
        dialog.bind('<Escape>',lambda _:dialog.destroy())

    def perform(mode,only=None):
        nonlocal busy
        if busy or in_board:return
        busy=True
        status.set('Checking open windows…')
        def ready(found):
            nonlocal busy
            try:
                if only and chosen.get()!=only:
                    status.set('Selection changed. Action cancelled.')
                    return
                run(found,mode,only)
                paint()
            except OSError:
                status.set('Windows could not complete this action. Refresh and retry.')
            finally:
                busy=False
        scan(ready,fresh=True)

    def dashboard():
        nonlocal in_board
        if busy or in_board:return
        in_board=True
        def back():
            nonlocal in_board
            in_board=False
            metrics()
            scan()
        try:
            root.board=Board(root,scan,ui,slots,names,turn,back,demo=bool(demo))
        except (OSError,tk.TclError,AttributeError):
            in_board=False
            root.deiconify()
            status.set('Dashboard unavailable. Check Windows desktop composition.')

    def periodic():
        nonlocal timer
        if not busy and not in_board and scanner.job is None:scan()
        timer=root.after(6500,periodic)

    def cleanup(event):
        if event.widget is root:
            root.after_cancel(timer)
            scanner.close()

    def export():
        path=filedialog.asksaveasfilename(defaultextension='.csv',initialfile=f'Allocation-{total}.csv',
            filetypes=[('CSV','*.csv')])
        if not path:return
        if not path.lower().endswith('.csv'):status.set('Choose a new .csv filename.');return
        try:checklist(path,total)
        except OSError:status.set('Choose a new file. Existing checklists are never replaced.');return
        status.set(f'Exported a blank 322,000-token plan for {total} slots. No funds sent.')
    def card_action(i,key):
        if busy or in_board or i not in slots:return
        chosen.set(i)
        paint()
        if key=='rename':edit()
        elif key!='select':perform(key,i)

    def metrics():
        gap=ui.px(12) if root.winfo_screenwidth()/ui.scale<800 else ui.px(20)
        header.pack_configure(padx=gap)
        header.paint()
        footer.configure(font=ui.face(13),pady=ui.px(8))
        footer.pack_configure(padx=gap)
        deck.pack_configure(padx=gap)
        deck.reflow()

    def zoom(delta):
        ui.change('zoom',max(100,min(200,ui.values['zoom']+delta)))
        metrics()
        status.set(f"Interface zoom {ui.values['zoom']}%   ·   Ctrl + / − to adjust")

    def more():
        items=[('Open samples' if demo else 'Open Chrome',lambda:perform('sidebar')),
               ('Tile windows',lambda:perform('tile'))]
        if not demo:
            items.extend([(f'App view {chosen.get():02d}',lambda:perform('direct',chosen.get())),
                          ('App views',lambda:perform('direct')),('Export checklist',export)])
        items.extend([(f'{capacity} per page',cycle),('−10 profiles',lambda:resize(-10)),
                      ('+10 profiles',lambda:resize(10)),('Zoom out',lambda:zoom(-10)),
                      ('Zoom in',lambda:zoom(10))])
        choices(root,ui,'Profile actions',items)

    header=Header(root,ui,bool(demo),resize,turn,cycle,more,
                  lambda:None if busy else scan(),dashboard,zoom)
    header.pack(fill='x')
    footer=tk.Label(root,textvariable=status,bg=BG,fg=MUTED,anchor='w',justify='left',width=1)
    footer.pack(side='bottom',fill='x')
    def tool_hint(text):
        if text:footer.configure(textvariable='',text=text,fg=TEXT)
        else:footer.configure(textvariable=status,fg=MUTED)
    root.tool_hint=tool_hint
    deck=Deck(root,ui,card_action,bool(demo),can_rename)
    deck.pack(fill='both',expand=True)
    root.header,root.deck=header,deck
    metrics()
    render()
    root.bind('<Prior>',lambda _:turn(-1))
    root.bind('<Next>',lambda _:turn(1))
    root.bind('<Control-minus>',lambda _:zoom(-10))
    root.bind('<Control-equal>',lambda _:zoom(10))
    root.bind('<Control-plus>',lambda _:zoom(10))
    root.bind('<Control-0>',lambda _:zoom(110))
    root.bind('<Control-MouseWheel>',lambda e:zoom(10 if e.delta>0 else -10))
    def quit_launcher():
        ui.save()
        root.destroy()
    root.protocol('WM_DELETE_WINDOW',quit_launcher)
    timer=root.after(6500,periodic)
    root.bind('<Destroy>',cleanup)
    return root

class LauncherBusy(Exception):
    """Another launcher already holds the shared, session-local reservation."""

def close_launcher(handle):
    # The reservation uses object lifetime, not thread ownership. No ReleaseMutex.
    close=c.WinDLL('kernel32',use_last_error=True).CloseHandle
    close.argtypes=[w.HANDLE]
    close.restype=w.BOOL
    if not close(handle):
        raise c.WinError(c.get_last_error())

def _reserve_launcher(name):
    kernel=c.WinDLL('kernel32',use_last_error=True)
    create=kernel.CreateMutexW
    create.argtypes=[c.c_void_p,w.BOOL,w.LPCWSTR]
    create.restype=w.HANDLE
    c.set_last_error(0)
    handle=create(None,False,name)
    error=c.get_last_error()
    if not handle:
        raise c.WinError(error)
    if error==183:  # ERROR_ALREADY_EXISTS still returns a new handle.
        close_launcher(handle)
        raise LauncherBusy
    return handle

def claim_launcher():
    return _reserve_launcher(r'Local\WalletDesk.Launcher')

def parse_options(args):
    import argparse
    parser=argparse.ArgumentParser(allow_abbrev=False)
    parser.add_argument('--demo',nargs='?',type=int,const=18,help='synthetic windows only (default 18 slots)')
    count=parser.parse_args(args).demo
    if count is not None and not 1<=count<=LIMIT:parser.error('Expected 1 to 999 demo slots')
    return count

def main():
    count=parse_options(sys.argv[1:])
    handle=None
    if count is None and os.name=='nt':
        try:
            handle=claim_launcher()
        except LauncherBusy:
            raise SystemExit('Another WalletDesk web or desktop launcher is using this session.') from None
        except OSError:
            raise SystemExit('Windows could not reserve the WalletDesk launcher. Check session permissions.') from None
    try:
        app=launcher(count)
        if app is None:raise SystemExit(1)
        app.mainloop()
    finally:
        if handle is not None:
            close_launcher(handle)

if __name__=='__main__':main()
