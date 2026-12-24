"""Local DWM previews. No screen recording or input forwarding."""
import ctypes as c
from ctypes import wintypes as w
import tkinter as tk
from math import ceil

from model import responsive_shape
from ui import BG, PANEL, ACCENT, TEXT, MUTED, EDGE, COLORS, Tool, rounded, shorten, symbol

FOCUS_HELP='Windows did not switch windows. Use Alt+Tab.'
HINT='Click to focus   ·   F8 hides previews only   ·   F11 fullscreen   ·   Esc returns to launcher'

class WindowMap(dict):
    """Keep the PID associated with each handle at discovery time."""
    def __init__(self):
        super().__init__()
        self.owners={}
        self.configured=set()
        self.running=set()
        self.pending=set()
        self.blocked=set()
        self.failed=False

    def state(self,i):
        if self.failed or i in self.blocked or len(self.get(i,()))>1:return 'Unavailable'
        if self.get(i):return 'Open'
        if i in self.pending:return 'Starting'
        if i in self.running:return 'Unavailable'
        return 'Configured' if i in self.configured else 'Unused'

    def launchable(self,i):
        return self.state(i) in ('Configured','Unused')

    def add(self,slot,handle,pid):
        self.setdefault(slot,[]).append(handle)
        self.owners[handle]=pid

def window_pid(user32,h):
    pid=w.DWORD()
    user32.GetWindowThreadProcessId(h,c.byref(pid))
    return pid.value

class Props(c.Structure):
    _pack_=1
    _fields_=[('flags',w.DWORD),('dest',w.RECT),('source',w.RECT),('alpha',c.c_ubyte),
              ('visible',w.BOOL),('client',w.BOOL)]

def preview_grid(n,width,height,scale=1,columns=0,aspect=None):
    """Keep automatic layouts dense. Scroll tall manual layouts in the canvas."""
    gap=max(4,round(6*scale))
    header=round(28*scale)
    if columns:
        cols=min(n,columns,max(1,int(width/(90*scale))))
    elif aspect and n>2:
        # Choose the largest fitted thumbnail for the typical current source.
        def area(c):
            rows=ceil(n/c)
            w=(width-gap)/c-gap-8
            h=(height-gap)/rows-gap-header-6
            return min(w,h*aspect) if h>0 else 0
        limit=min(n,max(1,int(width/(90*scale))))
        cols=max(range(1,limit+1),key=area)
        if area(cols)<=0:cols=limit
    else:
        cols,_=responsive_shape(n,width/scale,height/scale)
        cols=min(cols,max(1,int(width/(82*scale))))
    rows=ceil(n/cols)
    canvas_height=max(height,rows*(header+round((75 if columns else 36)*scale)+gap)+gap)
    def box(i):
        x,y=i%cols,i//cols
        return (gap+x*(width-gap)//cols,gap+y*(canvas_height-gap)//rows,
                (x+1)*(width-gap)//cols,(y+1)*(canvas_height-gap)//rows)
    return [box(i) for i in range(n)],canvas_height-height,header

def layout(j,n,width,height):
    return preview_grid(n,width,height)[0][j]

def fit(box,width,height,crop,header=28):
    l,t,r,b=box
    l+=4;t+=header+2;r-=4;b-=4
    sw=min(width,crop or width)
    scale=min((r-l)/sw,(b-t)/height)
    dx,dy=max(1,int(sw*scale)),max(1,int(height*scale))
    x,y=(l+r-dx)//2,(t+b-dy)//2
    return (x,y,x+dx,y+dy),(width-sw,0,width,height)

def clip_y(dest,source,height):
    """Crop source and destination together when only part of a row is visible."""
    l,t,r,b=dest
    x,y,X,Y=source
    start,end=max(t,0),min(b,height)
    if start>=end:return None
    first=y+(start-t)*(Y-y)//(b-t)
    last=y+ceil((end-t)*(Y-y)/(b-t))
    return (l,start,r,end),(x,first,X,last)

class PreviewBar(tk.Canvas):
    def __init__(self,board):
        self.board=board
        self.ui=board.ui
        super().__init__(board.top,bg=BG,highlightthickness=0,height=self.ui.px(48),width=1)
        self.buttons={}
        def add(key,label,fn,icon='',kind='normal'):
            self.buttons[key]=Tool(self,self.ui,label,fn,icon,kind)
        add('back','Launcher',board.close,'back')
        add('prev','',lambda:board.navigate(-1),'prev')
        add('next','',lambda:board.navigate(1),'next')
        add('less','',lambda:board.columns(-1),'minus')
        add('cols','Auto',lambda:board.columns(0))
        add('more','',lambda:board.columns(1),'plus')
        add('refresh','Refresh',board.refresh,'refresh')
        add('hide','Hide',board.toggle,'hide','primary')
        add('full','Fullscreen',board.fullscreen,'full')
        self.track=None
        self.dragging=False
        self.bind('<Configure>',self.paint)
        self.bind('<Button-1>',self.start_drag)
        self.bind('<B1-Motion>',self.drag)
        self.bind('<ButtonRelease-1>',lambda _:setattr(self,'dragging',False))

    def start_drag(self,event):
        if self.track:
            l,r,y=self.track
            self.dragging=l-6<=event.x<=r+6 and abs(event.y-y)<=self.ui.px(14)
            self.drag(event)

    def drag(self,event):
        if not self.dragging or not self.track:return
        l,r,_=self.track
        self.board.crop.set(max(0,min(1000,round(100*(event.x-l)/(r-l))*10)))
        self.paint()
        self.board.schedule()

    def paint(self,event=None):
        u,b=self.ui,self.board
        p=u.px
        width=self.winfo_width()/u.scale
        if width<310:return
        self.delete('all')
        wide=width>=980
        two=width<650
        h=92 if two else 50
        if self.winfo_reqheight()!=p(h):self.configure(height=p(h))
        x,y=6,7
        def place(key,w,compact=False):
            nonlocal x
            self.buttons[key].position(x,y,w,35,compact)
            x+=w+4
        place('back',112 if wide else 35,not wide)
        place('prev',32)
        self.create_text(p(x+34),p(y+17),text=f'{b.slots[0]}–{b.slots[-1]}',
                         fill=TEXT,font=u.face(13,True))
        x+=72
        place('next',32)
        if two:x,y=6,49
        place('less',32)
        cols=u.values['columns']
        self.buttons['cols'].label=('1 col' if cols==1 else f'{cols} cols') if cols else 'Auto'
        place('cols',74)
        place('more',32)
        x+=10
        length=175 if wide else 114
        self.create_text(p(x),p(y+5),anchor='w',text=f'Right {b.crop.get()} px' if b.crop.get() else 'Full width',
                         font=u.face(12),fill=MUTED)
        self.track=(p(x),p(x+length),p(y+25))
        l,r,cy=self.track
        thumb=l+(r-l)*b.crop.get()/1000
        self.create_line(l,cy,r,cy,fill=EDGE,width=p(4),capstyle='round')
        self.create_line(l,cy,thumb,cy,fill=ACCENT,width=p(4),capstyle='round')
        self.create_oval(thumb-p(6),cy-p(6),thumb+p(6),cy+p(6),fill=ACCENT,outline='')
        x+=length+18
        if two:x,y=190,7
        place('refresh',105 if wide else 35,not wide)
        self.buttons['hide'].label='Show' if b.hidden else 'Hide'
        self.buttons['hide'].icon='show' if b.hidden else 'hide'
        place('hide',90 if wide else 35,not wide)
        self.buttons['full'].label='Exit' if b.top.immersive else 'Fullscreen'
        self.buttons['full'].icon='exit' if b.top.immersive else 'full'
        place('full',122 if wide else 35,not wide)


class Board:
    def __init__(self,root,scan,ui,slots,names,turn,back,*,demo=False):
        self.ui=ui
        self.pending=None
        self.offset=0
        self.overflow=0
        self.header=ui.px(28)
        self.sizes={}
        self.slots=slots
        self.names=names
        self.turn=turn
        self.back=back
        self.scan=scan
        self.closed=False
        self.scans=0
        self.hidden=False
        self.root=root
        self.u=c.windll.user32
        self.d=c.windll.dwmapi
        H=w.HANDLE
        self.u.GetAncestor.argtypes=[w.HWND,w.UINT]
        self.u.GetAncestor.restype=w.HWND
        self.u.IsWindow.argtypes=[w.HWND]
        self.u.ScreenToClient.argtypes=[w.HWND,c.POINTER(w.POINT)]
        self.d.DwmRegisterThumbnail.argtypes=[H,H,c.POINTER(H)]
        self.d.DwmUnregisterThumbnail.argtypes=[H]
        self.d.DwmQueryThumbnailSourceSize.argtypes=[H,c.POINTER(w.SIZE)]
        self.d.DwmUpdateThumbnailProperties.argtypes=[H,c.POINTER(Props)]
        self.refs={}
        self.boxes={}
        self.sources=WindowMap()
        self.owners={}
        self.waiting=True
        self.top=tk.Toplevel(root,bg=BG)
        self.top.title('WalletDesk   /   Demo' if demo else 'WalletDesk   /   Dashboard')
        self.top.immersive=False
        ui.restore(self.top,'dashboard')
        self.crop=tk.IntVar(value=0)
        self.bar=PreviewBar(self)
        self.bar.pack(fill='x')
        self.hint=tk.Label(self.top,text=HINT,bg=BG,fg=MUTED,pady=ui.px(4),
                           font=ui.face(13),width=1)
        self.hint.pack(side='bottom',fill='x')
        self.cv=tk.Canvas(self.top,bg=BG,highlightthickness=0,cursor='hand2',width=1,height=1)
        self.cv.pack(fill='both',expand=True)
        self.top.protocol('WM_DELETE_WINDOW',self.close)
        self.top.bind('<Escape>',lambda _:self.fullscreen() if self.top.immersive else self.close())
        self.top.bind('<F11>',lambda _:self.fullscreen())
        self.top.bind('<F8>',lambda _:self.toggle())
        self.top.bind('<Prior>',lambda _:self.navigate(-1))
        self.top.bind('<Next>',lambda _:self.navigate(1))
        self.top.bind('<MouseWheel>',lambda e:self.scroll(-1 if e.delta>0 else 1))
        self.top.bind('<Control-minus>',lambda _:self.zoom(-10))
        self.top.bind('<Control-equal>',lambda _:self.zoom(10))
        self.top.bind('<Control-plus>',lambda _:self.zoom(10))
        self.top.bind('<Control-0>',lambda _:self.zoom(110))
        self.top.bind('<Up>',lambda _:self.scroll(-1))
        self.top.bind('<Down>',lambda _:self.scroll(1))
        self.top.bind('<r>',lambda _:self.refresh())
        self.cv.bind('<Button-1>',self.select)
        self.top.update_idletasks()
        self.target=self.u.GetAncestor(self.cv.winfo_id(),2)
        self.cv.bind('<Configure>',self.schedule)
        self.launcher_state=root.state()
        root.withdraw()
        self.refresh()
        self.timer=self.top.after(1600,self.tick)

    def schedule(self,event=None):
        if not self.closed and self.pending is None:
            self.pending=self.top.after(16,self.redraw)

    def redraw(self):
        self.pending=None
        self.draw()

    def scroll(self,direction):
        if self.overflow:
            self.offset=max(0,min(self.overflow,self.offset+direction*self.ui.px(88)))
            self.schedule()

    def zoom(self,delta):
        self.ui.change('zoom',max(100,min(200,self.ui.values['zoom']+delta)))
        self.hint.configure(font=self.ui.face(13),pady=self.ui.px(4))
        self.bar.paint()
        self.schedule()

    def columns(self,step):
        limit=min(12,len(self.slots),max(1,int(self.cv.winfo_width()/self.ui.px(90))))
        current=self.ui.values['columns']
        if not current:
            current=sum(box[1]==self.boxes[self.slots[0]][1] for box in self.boxes.values()) if self.boxes else 1
        self.ui.change('columns',max(1,min(limit,current+step)) if step else 0)
        self.offset=0
        self.bar.paint()
        self.draw()

    def fullscreen(self):
        self.clear()
        if not self.top.immersive:
            self.previous=self.top.state()
            self.top.immersive=True
            self.top.attributes('-fullscreen',True)
            self.hint.pack_forget()
        else:
            self.top.attributes('-fullscreen',False)
            self.top.state(self.previous)
            self.hint.pack(side='bottom',fill='x',before=self.cv)
            def restored():
                self.top.immersive=False
                self.bar.paint()
            self.top.after_idle(restored)
        self.bar.paint()
        self.schedule()

    def toggle(self):
        self.hidden=not self.hidden
        self.clear()
        self.bar.paint()
        self.draw()

    def clear(self):
        for ref in self.refs.values():self.d.DwmUnregisterThumbnail(ref)
        self.refs.clear()

    def navigate(self,delta):
        new_slots=self.turn(delta)
        if new_slots!=self.slots:
            self.slots=new_slots
            self.offset=0
            self.refresh()

    def refresh(self,manual=True):
        if manual:
            self.clear()
            self.sizes.clear()
            self.waiting=True
            self.sources=WindowMap()
            self.owners={}
            self.bar.paint()
            self.hint.configure(text=HINT)
            self.draw()
        self.scan(self.apply_scan)

    def apply_scan(self,found):
        if self.closed:return
        self.waiting=False
        if found!=self.sources or found.owners!=self.owners:self.clear()
        self.sources=found
        self.owners=found.owners
        if found.failed:self.hint.configure(text='Window detection failed. Press R to retry.')
        elif self.hint['text'].startswith('Window detection'):self.hint.configure(text=HINT)
        self.draw()

    def pid(self,h):
        return window_pid(self.u,h)

    def valid(self,h):
        return bool(self.u.IsWindow(h) and self.u.IsWindowVisible(h)
                    and self.owners.get(h) and self.owners[h]==self.pid(h))

    def tick(self):
        if self.top.winfo_exists():
            self.draw()
            self.scans+=1
            if self.scans%4==0 and not self.waiting:self.refresh(False)
            self.timer=self.top.after(1600,self.tick)

    def select(self,event):
        if self.hidden:return
        for i,(l,t,r,b) in self.boxes.items():
            if l<=event.x<r and t<=event.y<b:
                handles=self.sources.get(i,[])
                if self.sources.state(i)=='Open' and self.valid(handles[0]):
                    h=handles[0]
                    if self.u.IsIconic(h):self.u.ShowWindow(h,9)
                    focused=self.valid(h) and self.u.SetForegroundWindow(h)
                    self.hint.configure(text=HINT if focused else FOCUS_HELP)
                else:
                    self.hint.configure(text='Check the slot in the launcher, then refresh.')
                return

    def preview(self,i,box):
        if self.waiting:return 'Checking…'
        handles=self.sources.get(i,[])
        state=self.sources.state(i)
        if len(handles)>1:return 'Unavailable · extra windows'
        if state=='Configured':return 'Configured · closed'
        if state=='Unused':return 'Unused'
        if state!='Open':return state
        h=handles[0]
        if not self.valid(h):return 'Closed · refresh'
        if self.u.IsIconic(h):return 'Click to restore'
        if i not in self.refs:
            ref=w.HANDLE()
            if self.d.DwmRegisterThumbnail(self.target,h,c.byref(ref))!=0:return 'Preview unavailable'
            self.refs[i]=ref
        ref=self.refs[i]
        s=w.SIZE()
        if self.d.DwmQueryThumbnailSourceSize(ref,c.byref(s)) or min(s.cx,s.cy)<=0:return 'Waiting for Chrome'
        self.sizes[i]=(s.cx,s.cy)
        fitted=fit(box,s.cx,s.cy,self.crop.get(),self.header)
        clipped=clip_y(*fitted,self.cv.winfo_height())
        if clipped is None:return ' '
        rect,src=clipped
        pt=w.POINT(self.cv.winfo_rootx(),self.cv.winfo_rooty())
        if not self.u.ScreenToClient(self.target,c.byref(pt)):return 'Preview unavailable'
        dest=w.RECT(*(v+(pt.x if j%2==0 else pt.y) for j,v in enumerate(rect)))
        p=Props(1|2|4|8,dest,w.RECT(*src),255,1,0)
        if self.d.DwmUpdateThumbnailProperties(ref,c.byref(p)):return 'Preview unavailable'
        return ''

    def aspect(self):
        crop=self.crop.get()
        ratios=sorted(min(w,crop or w)/h for i,(w,h) in self.sizes.items()
                      if self.sources.state(i)=='Open')
        return ratios[len(ratios)//2] if ratios else None

    def draw(self):
        if self.closed:return
        cv,u=self.cv,self.ui
        width,height=cv.winfo_width(),cv.winfo_height()
        cv.delete('all')
        self.boxes.clear()
        if width<100 or height<40:
            self.clear()
            return
        aspect=self.aspect()
        boxes,self.overflow,self.header=preview_grid(len(self.slots),width,height,u.scale,
                                                    u.values['columns'],aspect)
        self.offset=min(self.offset,self.overflow)
        for i,(l,t,r,b) in zip(self.slots,boxes):
            t-=self.offset
            b-=self.offset
            box=self.boxes[i]=(l,t,r,b)
            visible=b>0 and t<height
            msg='Hidden' if self.hidden or not visible else self.preview(i,box)
            if msg and i in self.refs:self.d.DwmUnregisterThumbnail(self.refs.pop(i))
            if not visible:continue
            rounded(cv,l,t,r,b,u.px(9),'#08080d',EDGE)
            rounded(cv,l+1,t+1,r-1,t+self.header,u.px(7),PANEL)
            cy=t+self.header/2
            color=MUTED if msg else COLORS['Open']
            cx=l+u.px(12)
            cv.create_oval(cx-u.px(3),cy-u.px(3),cx+u.px(3),cy+u.px(3),fill=color,outline='')
            title=f'{i:02d}'
            if not self.hidden and self.names.get(i):title+='   '+self.names[i]
            face=u.face(14,True)
            cv.create_text(l+u.px(22),cy,text=shorten(face,title,r-l-u.px(47)),
                           anchor='w',fill=TEXT,font=face)
            if not msg:symbol(cv,'open',r-u.px(13),cy,u.px(14),MUTED)
            elif msg.strip():
                face=u.face(13)
                if face.measure(msg)>r-l-u.px(10) and b-t-self.header<u.px(57):
                    msg=msg.split(' · ')[0]
                cv.create_text((l+r)/2,(t+b+self.header)/2,text=msg,fill=MUTED,
                               width=r-l-u.px(8),justify='center',font=face)
        if not u.values['columns'] and aspect!=self.aspect():self.schedule()
        if self.overflow:
            ratio=height/(height+self.overflow)
            cv.create_line(width-2,self.offset*ratio,width-2,(self.offset+height)*ratio,
                           width=3,fill=ACCENT)

    def close(self):
        self.closed=True
        self.top.after_cancel(self.timer)
        if self.pending is not None:self.top.after_cancel(self.pending)
        self.clear()
        self.top.destroy()
        self.root.deiconify()
        if self.launcher_state=='zoomed':self.root.state('zoomed')
        self.back()
