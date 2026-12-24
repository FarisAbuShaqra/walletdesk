"""Shared Windows sizing, colors, and vector controls. No browser integration."""
import json
import tkinter as tk
from tkinter import font
from math import ceil
from model import read_setting, write_setting

BG = '#0e0e13'
PANEL = '#1a1a23'
EDGE = '#30303d'
BUTTON = '#272734'
TEXT = '#f5f4fb'
MUTED = '#abaabc'
ACCENT = '#c1adff'
COLORS = {'Open':'#70dfb1', 'Configured':ACCENT, 'Starting':'#82c6ff',
          'Unavailable':'#ffb483', 'Unused':'#aaaabd'}
DEFAULTS = dict(zoom=110, columns=0, launcher=[1220,820,True], dashboard=[1280,800,True])


def preferences(base):
    result = DEFAULTS.copy()
    if base is None:
        return result
    try:
        saved = json.loads(read_setting(base/'display.json',2048))
        if not isinstance(saved,dict):
            return result
        for key,limit in [('zoom',range(100,201,10)), ('columns',range(13))]:
            value = saved.get(key)
            if type(value) is int and value in limit:
                result[key] = value
        for key in ('launcher','dashboard'):
            value = saved.get(key)
            if (isinstance(value,list) and len(value)==3 and type(value[2]) is bool
                    and all(type(v) is int and 200<=v<=32768 for v in value[:2])):
                result[key] = value
    except (OSError,ValueError,RecursionError):
        pass
    return result


def screen_size(saved,dpi,work):
    scale = dpi/96
    return tuple(max(1,min(round(value*scale),extent-round(margin*scale)))
                 for value,extent,margin in zip(saved[:2],work,(24,60)))


class Display:
    def __init__(self,root,base,dpi,work,status):
        self.root = root
        self.base = base
        self.dpi = dpi
        self.work = work
        self.status = status
        self.values = preferences(base)
        self.fonts = {}
        self.timer = None

    @property
    def scale(self):
        return self.dpi/96*self.values['zoom']/100

    def px(self,n):
        return round(n*self.scale)

    def face(self,size,bold=False):
        key = (self.px(size),bold)
        if key not in self.fonts:
            self.fonts[key] = font.Font(root=self.root,family='Segoe UI',
                                        size=-key[0],weight='bold' if bold else 'normal')
        return self.fonts[key]

    def change(self,key,value):
        if self.values[key]==value:
            return
        self.values[key] = value
        if self.base is not None:
            if self.timer is not None:
                self.root.after_cancel(self.timer)
            self.timer = self.root.after(400,self.save)

    def save(self):
        if self.timer is None:
            return
        self.root.after_cancel(self.timer)
        self.timer = None
        try:
            write_setting(self.base/'display.json',json.dumps(self.values))
        except OSError:
            self.status.set('Display settings could not be saved.')

    def restore(self,window,key):
        saved = self.values[key]
        width,height = screen_size(saved,self.dpi,self.work)
        minimum = screen_size([740,520],self.dpi,self.work)
        window.minsize(*minimum)
        window.geometry(f'{width}x{height}')
        if saved[2]:
            window.state('zoomed')

        def remember(event):
            if event.widget is not window or getattr(window,'immersive',False):
                return
            state = window.state()
            if state=='zoomed':
                self.change(key,[*self.values[key][:2],True])
            elif state=='normal' and event.width>=minimum[0] and event.height>=minimum[1]:
                self.change(key,[round(event.width*96/self.dpi),round(event.height*96/self.dpi),False])
        window.bind('<Configure>',remember,add='+')


def rounded(cv,l,t,r,b,radius,fill,outline='',width=1):
    d = max(0,min(radius,(r-l)/2,(b-t)/2))
    return cv.create_polygon(l+d,t,r-d,t,r,t,r,t+d,r,b-d,r,b,r-d,b,
                             l+d,b,l,b,l,b-d,l,t+d,l,t,
                             smooth=True,splinesteps=18,fill=fill,outline=outline,width=width)


def shorten(face,text,width):
    if face.measure(text)<=width:
        return text
    while text and face.measure(text+'…')>width:
        text = text[:-1]
    return text+'…' if text else ''


# 24-unit line icons. Draw at device resolution without a symbol font.
PATHS = {
    'plus':[(5,12,19,12),(12,5,12,19)],
    'minus':[(5,12,19,12)],
    'prev':[(15,5,8,12,15,19)],
    'next':[(9,5,16,12,9,19)],
    'down':[(5,9,12,16,19,9)],
    'back':[(11,5,4,12,11,19),(4,12,20,12)],
    'open':[(8,16,20,4),(11,4,20,4,20,13),(6,5,4,5,4,20,19,20,19,18)],
    'rename':[(4,16,16,4,20,8,8,20,4,20,4,16),(13,7,17,11)],
    'focus':[(3,9,3,3,9,3),(15,3,21,3,21,9),(21,15,21,21,15,21),(9,21,3,21,3,15)],
    'full':[(3,9,3,3,9,3),(15,3,21,3,21,9),(21,15,21,21,15,21),(9,21,3,21,3,15)],
    'exit':[(3,9,9,9,9,3),(15,3,15,9,21,9),(21,15,15,15,15,21),(9,21,9,15,3,15)],
    'check':[(4,12,10,18,20,6)],
    'hide':[(3,3,21,21),(3,12,7,7),(9,6,15,6,21,12,18,16),(15,18,9,18,3,12)],
    'show':[(2,12,8,6,16,6,22,12,16,18,8,18,2,12)],
    'setup':[(3,6,21,6),(3,17,21,17)],
    'refresh':[(20,4,20,10,14,10)],
}


def symbol(cv,name,x,y,size,color):
    s = size/24
    l,t = x-size/2,y-size/2
    stroke = max(1,round(1.9*s))
    def dot(a,b,r,fill):
        cv.create_oval(l+(a-r)*s,t+(b-r)*s,l+(a+r)*s,t+(b+r)*s,fill=fill,outline='')
    if name=='grid':
        for i in (3,13):
            for j in (3,13):
                rounded(cv,l+i*s,t+j*s,l+(i+8)*s,t+(j+8)*s,2*s,color)
    elif name=='wallet':
        cv.create_line(l+3*s,t+8*s,l+16*s,t+3*s,l+18*s,t+8*s,
                       fill=color,width=stroke,joinstyle='round')
        rounded(cv,l+3*s,t+7*s,l+21*s,t+21*s,3*s,'',color,stroke)
        rounded(cv,l+14*s,t+12*s,l+21*s,t+16*s,2*s,'',color,stroke)
    elif name=='refresh':
        cv.create_arc(l+4*s,t+4*s,l+20*s,t+20*s,start=24,extent=310,
                      outline=color,style='arc',width=stroke)
    elif name=='more':
        for i in (5,12,19):
            dot(i,12,1.9,color)
    elif name in ('focus','show'):
        dot(12,12,3,color)
    elif name=='setup':
        dot(9,6,3,color)
        dot(15,17,3,color)
    for path in PATHS.get(name,()):
        coords = [v*s+(l if i%2==0 else t) for i,v in enumerate(path)]
        cv.create_line(*coords,fill=color,width=stroke,capstyle='round',joinstyle='round')


class Tool(tk.Canvas):
    """A scalable button with a visible keyboard focus ring."""
    def __init__(self,parent,display,label,command,icon='',kind='normal'):
        super().__init__(parent,bg=parent['bg'],highlightthickness=0,bd=0,
                         cursor='hand2',takefocus=1,width=1,height=1)
        self.ui,self.label,self.command = display,label,command
        self.icon,self.kind = icon,kind
        self.compact = self.hover = self.pressed = False
        self.bind('<Configure>',self.paint)
        self.bind('<FocusIn>',self.paint)
        self.bind('<FocusOut>',self.paint)
        self.bind('<Enter>',lambda _:self.roll(True))
        self.bind('<Leave>',lambda _:self.roll(False))
        self.bind('<ButtonPress-1>',self.press)
        self.bind('<ButtonRelease-1>',self.release)
        for key in ('<space>','<Return>'):
            self.bind(key,lambda _:self.invoke())

    def roll(self,inside):
        self.hover = inside
        hint = getattr(self.winfo_toplevel(),'tool_hint',None)
        if hint is not None and self.compact and self.label:
            hint(self.label if inside else '')
        self.paint()

    def press(self,event):
        self.focus_set()
        self.pressed = True
        self.paint()

    def release(self,event):
        pressed,self.pressed = self.pressed,False
        self.paint()
        if pressed and 0<=event.x<self.winfo_width() and 0<=event.y<self.winfo_height():
            self.invoke()

    def invoke(self):
        self.command()

    def position(self,x,y,w,h,compact=False):
        self.compact = compact
        p = self.ui.px
        width,height = p(x+w)-p(x),p(y+h)-p(y)
        self.place(x=p(x),y=p(y),width=width,height=height)
        # Size changes already schedule a Configure paint with the new bounds.
        if (width,height)==(self.winfo_width(),self.winfo_height()):
            self.paint()

    def paint(self,event=None):
        w,h = self.winfo_width(),self.winfo_height()
        if min(w,h)<3:return
        self.delete('all')
        p = self.ui.px
        primary = self.kind=='primary'
        fill = ACCENT if primary else BUTTON if self.kind=='normal' else self['bg']
        if self.hover:fill = '#d4c5ff' if primary else '#373549'
        if self.pressed:fill = '#af93fa' if primary else '#434057'
        ink = '#20172e' if primary else TEXT
        ring = TEXT if self.focus_get() is self else ''
        rounded(self,1,1,w-1,h-1,p(9),fill,ring,p(1.5))
        face = self.ui.face(14,True)
        text = '' if self.compact and self.icon else self.label
        icon = self.icon
        if text and face.measure(text)+p(35)>w:
            icon = ''
        text = shorten(face,text,w-p(12)-(p(24) if icon else 0))
        if icon:
            symbol(self,icon,(w-face.measure(text)-(p(6) if text else 0))/2,h/2,p(18),ink)
        if text:
            self.create_text(w/2+(p(12) if icon else 0),h/2,text=text,font=face,fill=ink)


def card_grid(n,width,height):
    """Return equal card bounds in logical units and a scrollable content height."""
    gap = 16 if n<=4 else 10
    if n<=2:
        cols = n if width>=520 else 1
    else:
        limit = max(1,min(n,int((width+gap)//(196+gap))))
        def score(c):
            rows = ceil(n/c)
            w = (width+gap)/c-gap
            h = (height+gap)/rows-gap
            # Favor legible, wide cards and avoid nearly empty final rows.
            return min(w/1.65,h) * (n/(rows*c))**0.7
        cols = max(range(1,limit+1),key=score)
    rows = ceil(n/cols)
    w = (width+gap)/cols-gap
    h = max(196 if n<=2 else 116,(height+gap)/rows-gap)
    return [(j%cols*(w+gap),j//cols*(h+gap),w,h) for j in range(n)],rows*(h+gap)-gap


def card_actions(w,h):
    # Wide cards have two paired rows. At higher density use one action strip.
    if h>=266 and w>=250:
        pad = min(32,w*0.065)
        bh = min(52,max(36,h*0.1))
        bw = (w-2*pad-10)/2
        return [(pad+(j%2)*(bw+10),h-pad-bh-(1-j//2)*(bh+8),bw,bh,False)
                for j in range(4)]
    pad = 10
    bw = (w-2*pad-12)/4
    return [(pad+j*(bw+4),h-45,bw,35,bw<74) for j in range(4)]


class Card(tk.Canvas):
    def __init__(self,parent,ui,slot,action,demo,rename):
        super().__init__(parent,bg=BG,highlightthickness=0,width=1,height=1,
                         takefocus=1,cursor='hand2')
        self.ui,self.slot,self.action = ui,slot,action
        self.name,self.state,self.selected = '', 'Checking…',False
        self.tools = []
        for key,label,icon in [('sidebar','Open','open'),('focus','Focus','focus'),
                               ('setup','Setup','setup'),('rename','Rename','rename')]:
            if (demo and key=='setup') or (not rename and key=='rename'):continue
            tool = Tool(self,ui,label,lambda k=key:action(slot,k),icon)
            self.tools.append(tool)
        self.bind('<Configure>',self.paint)
        self.bind('<Button-1>',self.pick)
        self.bind('<Return>',self.pick)
        self.bind('<space>',self.pick)
        self.bind('<FocusIn>',self.paint)
        self.bind('<FocusOut>',self.paint)

    def pick(self,event):
        self.focus_set()
        self.action(self.slot,'select')

    def paint(self,event=None):
        u = self.ui
        p = u.px
        w,h = self.winfo_width()/u.scale,self.winfo_height()/u.scale
        if w<100 or h<85:return
        self.delete('all')
        fill = '#211e31' if self.selected else PANEL
        stroke = ACCENT if self.selected else EDGE
        if self.focus_get() is self:stroke = TEXT
        big = h>=266 and w>=250
        pad = min(32,w*0.065) if big else 13
        rounded(self,2,2,p(w)-2,p(h)-2,p(20 if big else 14),fill,stroke,
                p(2) if self.selected else p(1))
        actions = card_actions(w,h)
        for j,tool in enumerate(self.tools):
            tool.configure(bg=fill)
            tool.kind = 'primary' if j==0 and self.selected else 'normal'
            tool.position(*actions[j])
        status = COLORS.get(self.state,MUTED)
        cy = pad+9 if big else 20
        label = f'PROFILE {self.slot:02d}' if w>=245 else f'#{self.slot:02d}'
        left = pad
        if self.selected:
            symbol(self,'check',p(pad+7),p(cy),p(15),ACCENT)
            left+=18
        self.create_text(p(left),p(cy),text=label,anchor='w',fill=ACCENT if self.selected else MUTED,
                         font=u.face(12,True))
        face = u.face(13,True)
        sx = p(w-pad)-face.measure(self.state)
        self.create_oval(sx-p(14),p(cy-4),sx-p(6),p(cy+4),fill=status,outline='')
        self.create_text(p(w-pad),p(cy),text=self.state,anchor='e',fill=status,font=face)
        top,bottom = cy+12,actions[0][1]
        center = (top+bottom)/2
        size = min(36,max(18,round(min(w/11,(bottom-top)/4))))
        if big and bottom-top>=104:
            side = min(108,(bottom-top)*0.45,w*0.23)
            x,y = w/2,center-size*0.8-6
            rounded(self,p(x-side/2),p(y-side/2),p(x+side/2),p(y+side/2),
                    p(side*0.30),'#393053' if self.selected else '#2b283e')
            symbol(self,'wallet',p(x),p(y),p(side*0.57),ACCENT)
            center = y+side/2+size*0.85
        face = u.face(size,True)
        title = shorten(face,self.name or f'Wallet {self.slot:02d}',p(w-2*pad))
        self.create_text(p(w/2 if big else pad),p(center),text=title,
                         anchor='center' if big else 'w',fill=TEXT,font=face)


class Deck(tk.Canvas):
    def __init__(self,root,ui,action,demo,rename):
        super().__init__(root,bg=BG,highlightthickness=0,width=1,height=1)
        self.ui,self.action,self.demo,self.rename = ui,action,demo,rename
        self.inner = tk.Frame(self,bg=BG)
        self.window = self.create_window(0,0,window=self.inner,anchor='nw')
        self.thumb = tk.Frame(self,bg=ACCENT,cursor='hand2')
        self.configure(yscrollcommand=self.indicate)
        self.thumb.bind('<Button-1>',self.start_drag)
        self.thumb.bind('<B1-Motion>',self.drag)
        self.cards = {}
        self.pending = None
        self.bind('<Configure>',self.reflow)
        root.bind('<MouseWheel>',self.wheel)
        root.bind('<FocusIn>',self.reveal,add='+')

    def indicate(self,first,last):
        start,end = float(first),float(last)
        if end-start>=0.999:
            self.thumb.place_forget()
        else:
            self.thumb.place(relx=1,rely=start,anchor='ne',width=self.ui.px(4),relheight=end-start)
            self.thumb.lift()

    def start_drag(self,event):
        self.origin = self.yview()[0],event.y_root

    def drag(self,event):
        first,y = self.origin
        self.yview_moveto(first+(event.y_root-y)/max(1,self.winfo_height()))

    def wheel(self,event):
        if event.state & 4:return
        if self.yview()!=(0.0,1.0):
            self.yview_scroll(-2 if event.delta>0 else 2,'units')

    def reveal(self,event):
        card = event.widget
        if isinstance(card,Tool):card = card.master
        if not isinstance(card,Card):return
        # Keep keyboard navigation visible even if the card itself exceeds the viewport.
        widget = event.widget if card.winfo_height()>self.winfo_height() else card
        y = widget.winfo_rooty()-self.winfo_rooty()
        shift = min(y,0) or max(0,y+widget.winfo_height()-self.winfo_height())
        if shift:self.yview_moveto((self.canvasy(0)+shift)/max(1,self.inner.winfo_height()))

    def populate(self,slots):
        self.winfo_toplevel().tool_hint('')
        for card in self.cards.values():card.destroy()
        self.cards = {i:Card(self.inner,self.ui,i,self.action,self.demo,self.rename) for i in slots}
        self.yview_moveto(0)
        self.reflow()

    def reflow(self,event=None):
        if self.pending is None:self.pending = self.after(16,self.layout)

    def layout(self):
        self.pending = None
        u = self.ui
        w,h = self.winfo_width(),self.winfo_height()
        if w<50 or h<20 or not self.cards:return
        boxes,total = card_grid(len(self.cards),w/u.scale,h/u.scale)
        self.itemconfigure(self.window,width=w,height=u.px(total))
        self.configure(scrollregion=(0,0,w,u.px(total)))
        for card,(x,y,width,height) in zip(self.cards.values(),boxes):
            cw,ch = u.px(x+width)-u.px(x),u.px(y+height)-u.px(y)
            card.place(x=u.px(x),y=u.px(y),width=cw,height=ch)
            if (cw,ch)==(card.winfo_width(),card.winfo_height()):
                card.paint()

    def update_cards(self,names,selected,found):
        for i,card in self.cards.items():
            values = (names.get(i,''),found.state(i) if found is not None else 'Checking…',i==selected)
            if values!=(card.name,card.state,card.selected):
                card.name,card.state,card.selected = values
                card.paint()


def choices(parent,ui,title,items):
    """Small keyboard-accessible action sheet with no native menu styling."""
    window = tk.Toplevel(parent,bg=PANEL)
    window.title(title)
    window.transient(parent)
    window.resizable(False,False)
    window.bind('<Escape>',lambda _:window.destroy())
    def choose(fn):
        window.destroy()
        fn()
    columns = 2 if len(items)>5 else 1
    for i,(label,fn) in enumerate(items):
        item = Tool(window,ui,label,lambda f=fn:choose(f))
        item.configure(width=ui.px(154),height=ui.px(39))
        item.grid(row=i//columns,column=i%columns,padx=ui.px(4),pady=ui.px(3))
        if i==0:item.focus_set()
    window.grab_set()


class Header(tk.Canvas):
    def __init__(self,root,ui,demo,resize,turn,cycle,more,refresh,board,zoom):
        super().__init__(root,bg=BG,highlightthickness=0,height=ui.px(132),width=1)
        self.ui,self.demo = ui,demo
        self.total,self.capacity,self.slots = 18,18,(1,)
        self.buttons = {}
        def add(key,label,fn,icon='',kind='normal'):
            self.buttons[key] = Tool(self,ui,label,fn,icon,kind)
        add('dashboard','Dashboard',board,'grid','primary')
        add('refresh','Refresh',refresh,'refresh')
        add('smaller','',lambda:zoom(-10),'minus')
        add('larger','',lambda:zoom(10),'plus')
        add('minus','',lambda:resize(-1),'minus')
        add('plus','',lambda:resize(1),'plus')
        add('prev','',lambda:turn(-1),'prev')
        add('next','',lambda:turn(1),'next')
        add('capacity','18 per page',cycle,'down')
        add('actions','Actions',more,'more')
        self.bind('<Configure>',self.paint)

    def paint(self,event=None):
        u = self.ui
        p = u.px
        width = self.winfo_width()/u.scale
        if width<300:return
        self.delete('all')
        def label(x,y,text,size=14,color=TEXT,bold=True,anchor='w'):
            self.create_text(p(x),p(y),text=text,fill=color,anchor=anchor,font=u.face(size,bold))
        def put(key,x,y,w,compact=False):
            self.buttons[key].position(x,y,w,36,compact)
        narrow = width<590
        h = 106 if narrow else 132
        if self.winfo_reqheight()!=p(h):self.configure(height=p(h))
        y = 25 if narrow else 34
        if not narrow:
            rounded(self,0,p(y-21),p(42),p(y+21),p(13),ACCENT)
            symbol(self,'wallet',p(21),p(y),p(27),BG)
        label(0 if narrow else 56,y,'Demo' if self.demo else 'WalletDesk',20 if narrow else 29)
        x = 122 if narrow else 250
        put('dashboard',x,y-18,38 if narrow else 148,narrow)
        x+=44 if narrow else 156
        put('refresh',x,y-18,38,True)
        x+=44 if narrow else 54
        step = 54 if narrow else 64
        put('smaller',x,y-18,32)
        label(x+step,y,f"{u.values['zoom']}%",13 if narrow else 14,MUTED,True,'center')
        put('larger',x+2*step-32,y-18,32)
        self.create_line(0,p(51 if narrow else 69),p(width),p(51 if narrow else 69),fill=EDGE)
        y = h-46
        x = 0
        if not narrow:
            label(0,y+18,'Profiles',18)
            x = 84
        put('minus',x,y,33)
        label(x+57,y+18,str(self.total),16,TEXT,True,'center')
        put('plus',x+81,y,33)
        x+=126 if narrow else 140
        put('prev',x,y,33)
        caption = f'{self.slots[0]}–{self.slots[-1]}'
        label(x+72,y+18,caption,13,MUTED,True,'center')
        put('next',x+111,y,33)
        x+=152
        if width>=x+250:
            self.buttons['capacity'].label = f'{self.capacity} per page'
            put('capacity',x,y,134)
            x+=142
        else:self.buttons['capacity'].place_forget()
        compact = width<x+110
        put('actions',x,y,38 if compact else 108,compact)
