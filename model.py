"""Pure layout and local preferences. No wallet credentials."""
from math import ceil,sqrt
import csv,json,os,stat,tempfile

LIMIT=999
def page(n,capacity,number):
    if not (1<=n<=LIMIT and capacity in (6,12,18,24,36) and 0<=number<ceil(n/capacity)):
        raise ValueError('Invalid page')
    return tuple(range(1+capacity*number,min(n,capacity*(number+1))+1))

def shape(n):
    cols=min(n,ceil(sqrt(n*2)))
    return cols,ceil(n/cols)

def responsive_shape(n,width,height):
    # Prefer filled rows with near-square cells, accounting for the tile header.
    def score(cols):
        rows=ceil(n/cols)
        w=width/cols-16
        h=max(1,height/rows-43)
        return min(w,h)*max(w,h)**0.35
    cols=max(range(1,n+1),key=score)
    return cols,ceil(n/cols)

def bounds(j,n,width,height,*,responsive=False):
    cols,rows=responsive_shape(n,width,height) if responsive else shape(n)
    x,y=j%cols,j//cols
    return (x*width//cols,y*height//rows,(x+1)*width//cols,(y+1)*height//rows)

def directory(path):
    """Check only the directory entry. Never follow a linked profile."""
    try:
        info=path.lstat()
    except FileNotFoundError:
        return False
    if not stat.S_ISDIR(info.st_mode) or getattr(info,'st_file_attributes',0)&stat.FILE_ATTRIBUTE_REPARSE_POINT:
        raise OSError('Unsafe profile directory')
    return True

def read_setting(path,limit):
    info=path.lstat()
    if (not stat.S_ISREG(info.st_mode) or info.st_size>limit or
        getattr(info,'st_file_attributes',0)&stat.FILE_ATTRIBUTE_REPARSE_POINT):
        raise ValueError('Invalid settings file')
    return path.read_text(encoding='utf8')

def write_setting(path,data):
    directory(path.parent)
    path.parent.mkdir(parents=True,exist_ok=True)
    tmp=tempfile.NamedTemporaryFile(dir=path.parent,delete=False)
    try:
        with tmp:
            tmp.write(data.encode('utf8'))
        os.replace(tmp.name,path)
    finally:
        if os.path.exists(tmp.name):os.unlink(tmp.name)

def clean_name(value):
    if not isinstance(value,str) or len(value)>24 or not value.isprintable():
        raise ValueError('Use up to 24 printable characters')
    return value.strip()

def load_names(base):
    try:
        data=json.loads(read_setting(base/'names.json',128*1024))
    except FileNotFoundError:
        return {}
    if not isinstance(data,dict):raise ValueError('Invalid names')
    result={}
    for key,value in data.items():
        if not key.isascii() or not key.isdecimal() or len(key)>3 or key.startswith('0'):
            raise ValueError('Invalid slot')
        result[int(key)]=clean_name(value)
    return result

def rename(base,names,slot,value):
    if not 1<=slot<=LIMIT:raise ValueError('Invalid slot')
    updated=names.copy()
    name=clean_name(value)
    if name:updated[slot]=name
    else:updated.pop(slot,None)
    if base is not None:
        write_setting(base/'names.json',json.dumps(updated,ensure_ascii=False))
    return updated

def load_count(base):
    try:
        n=int(read_setting(base/'count.txt',3))
        if 1<=n<=LIMIT:return n
    except (OSError,ValueError):pass
    return 18

def save_count(base,n):
    if not 1<=n<=LIMIT:raise ValueError('Invalid count')
    write_setting(base/'count.txt',str(n))

def checklist(path,n):
    q,r=divmod(322000,n)
    with open(path,'x',newline='',encoding='utf8') as f:
        w=csv.writer(f)
        w.writerow(['Profile','Public Solana receiving address','Target tokens','Test sent','Remaining','Status','Signatures'])
        for i in range(1,n+1):
            w.writerow([f'Slot{i:02d}','',q+(i<=r),0,f'=C{i+1}-D{i+1}','Pending',''])
