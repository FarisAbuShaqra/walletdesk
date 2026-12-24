"""Offline only. No display, Chrome, PowerShell or real profile directories."""
from pathlib import Path
import sys,tempfile,csv,re,unittest,os
from unittest.mock import Mock, patch
sys.path.append(str(Path(__file__).resolve().parent))
import grid as g
import model
import ui
from dashboard import layout,fit,preview_grid,clip_y,PreviewBar
from model import page,shape,load_count,save_count,checklist
g.chrome=Path('Google Chrome/chrome.exe')
g.size=lambda:(1920,1080)
with tempfile.TemporaryDirectory() as tmp:
    g.base=Path(tmp)
    assert load_count(g.base)==18
    sentinel=g.base/'Slot36'/'sample.txt'
    sentinel.parent.mkdir()
    sentinel.write_text('synthetic')
    save_count(g.base,36)
    save_count(g.base,1)
    assert sentinel.read_text()=='synthetic'
    for n in [1,2,6,10,17,18,19,24,36,37,99,100,999]:
        save_count(g.base,n)
        assert load_count(g.base)==n
        path=g.base/f'{n}.csv'
        checklist(path,n)
        with open(path) as f:data=list(csv.DictReader(f))
        assert len(data)==n and sum(int(row['Target tokens']) for row in data)==322000
        try:checklist(path,n)
        except FileExistsError:pass
        else:raise AssertionError
        for cap in (6,12,18,24,36):
            ids=[]
            for num in range((n-1)//cap+1):
                g.slots=page(n,cap,num)
                for i in g.slots:
                    assert g.profile(i).name==data[i-1]['Profile']
                    assert g.command(i,'setup')[-1]==g.STORE
                    assert g.command(i,'sidebar')[-1]=='about:blank'
                    assert g.command(i,'direct')[-1]=='--app='+g.PANEL
                    ids.append(g.command(i,'sidebar')[2])
            assert len(set(ids))==len(ids)==n
    (g.base/'count.txt').write_text('invalid')
    assert load_count(g.base)==18
    assert shape(18)==(6,3)
    for n in range(1,37):
        for W,H in [(880,400),(1920,950),(3840,2071)]:
            seen=[]
            for j in range(n):
                box=layout(j,n,W,H)
                l,t,r,b=box
                assert 0<=l<r<=W and 0<=t<b<=H
                for a,c,d,e in seen:assert r<=a or b<=c or l>=d or t>=e
                seen.append(box)
                for crop in (0,400,980):
                    (x,y,X,Y),src=fit(box,746,1536,crop)
                    assert l<x<X<r and t+28<y<Y<b
                    assert src==(346 if crop==400 else 0,0,746,1536)
pattern=Path(g.__file__).read_text(encoding='utf8').split('$prefix + ')[1].split("'")[1]
assert [i for i in range(1001) if re.fullmatch(pattern,f'{i:02d}')]==list(range(1,1000))
print('Layout, slot IDs, pagination, local settings, launch arguments and checklist tests passed.')

from dashboard import Board,WindowMap,FOCUS_HELP
from types import SimpleNamespace
board=object.__new__(Board)
board.u=Mock()
board.u.IsWindow.return_value=True
board.u.IsIconic.return_value=False
board.sources=WindowMap()
board.sources.add(1,42,17)
board.owners=board.sources.owners
board.hint=Mock()
board.boxes={1:(0,0,100,100)}
click=SimpleNamespace(x=1,y=2)
board.pid=lambda h:17
assert board.valid(42) and not board.valid(55)
board.pid=lambda h:18
assert not board.valid(42)
board.hidden=True
board.select(click)
board.hidden=False
board.select(click)
board.pid=lambda h:17
board.sources.add(1,43,17)
board.select(click)
board.u.SetForegroundWindow.assert_not_called()
board.sources[1].pop()
board.u.SetForegroundWindow.return_value=False
board.select(click)
board.u.SetForegroundWindow.assert_called_once_with(42)
board.hint.configure.assert_called_with(text=FOCUS_HELP)

with patch.object(g,'u',Mock(),create=True), patch.object(g,'status',Mock(),create=True), \
     patch.object(g,'window_pid',return_value=18):
    g.activate(board.sources,42,3)
    g.u.ShowWindow.assert_not_called()
    g.u.SetForegroundWindow.assert_not_called()
    assert g.arrange(board.sources).startswith('Check slots 1')
    g.u.SetWindowPos.assert_not_called()
print('Mocked stale handles, duplicate windows, hidden clicks and denied focus passed.')

for args,n in [([],None),(['--demo'],18),(['--demo','36'],36)]:
    assert g.parse_options(args)==n
print('Demo argument checks passed.')

class HeadlessTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base=Path(tmp.name)
        # Intercept the boundary even when a regression accidentally calls it.
        self.spawn=Mock()
        self.status=Mock()
        guards=[
            patch.multiple(g,base=self.base,slots=(1,2,3,4),starting={},demo=None,
                           status=self.status,create=True),
            patch.object(g.subprocess,'Popen',self.spawn),
            patch.object(g.subprocess,'check_output',side_effect=AssertionError),
            patch.object(g.tk,'Tk',side_effect=AssertionError),
            patch.object(g.tk,'Toplevel',side_effect=AssertionError),
        ]
        for guard in guards:
            guard.start()
            self.addCleanup(guard.stop)

    def test_names_survive_count_and_reset(self):
        names=model.rename(self.base,{},999,'  Test 999  ')
        names=model.rename(self.base,names,1,'اختبار')
        save_count(self.base,1)
        self.assertEqual(model.load_names(self.base),{1:'اختبار',999:'Test 999'})
        model.rename(self.base,names,1,' ')
        self.assertEqual(model.load_names(self.base),{999:'Test 999'})
        self.assertEqual(model.rename(None,{},1,'Temporary'),{1:'Temporary'})
        self.assertNotIn('Temporary',str(model.load_names(self.base)))

    def test_bad_settings(self):
        path=self.base/'names.json'
        for data in ('{','[]','{"01":"x"}','{"1":4}','{"1000":"x"}','x'*131073):
            path.write_text(data)
            with self.assertRaises(ValueError):model.load_names(self.base)
        for bad in ('x'*25,'line\nbreak','hidden\u202e'):
            with self.assertRaises(ValueError):model.rename(self.base,{},1,bad)

    def test_atomic_save_failure(self):
        save_count(self.base,2)
        with patch.object(os,'replace',side_effect=PermissionError):
            with self.assertRaises(PermissionError):save_count(self.base,9)
        self.assertEqual(load_count(self.base),2)
        self.assertEqual(list(self.base.iterdir()),[self.base/'count.txt'])

    def test_directory_guards(self):
        (self.base/'Slot01').touch()
        result=g.snapshot({},g.slots,{},0)
        self.assertEqual(result.state(1),'Unavailable')
        with self.assertRaises(ValueError):g.profile(5)
        with patch.object(Path,'lstat',return_value=SimpleNamespace(
                st_mode=model.stat.S_IFDIR,st_file_attributes=model.stat.FILE_ATTRIBUTE_REPARSE_POINT)):
            with self.assertRaises(OSError):g.profile(2)

    def test_launch_arguments(self):
        args=g.command(1,'sidebar')
        self.assertEqual(args[2],'--user-data-dir='+str(self.base/'Slot01'))
        self.assertIn('--disable-sync',args)
        self.assertNotIn('remote-debugging',' '.join(args))
        with self.assertRaises(ValueError):g.command(1,'invalid')
        with patch.dict(os.environ,{'PROGRAMFILES':str(self.base),'PROGRAMFILES(X86)':str(self.base),
                                    'LOCALAPPDATA':str(self.base)}):
            self.assertIsNone(g.find_chrome())

    def test_process_records(self):
        self.assertEqual(g.parse_processes(b'18,01,1\r\n42,999,0\n'),{18:(1,True),42:(999,False)})
        for data in (b'0,1,1',b'4,1000,1',b'42,2,0\n42,3,1',b'4,1,2',b'bad'):
            with self.assertRaises(ValueError):g.parse_processes(data)

    def test_discovery_command_with_mock_output(self):
        with patch.object(g.subprocess,'check_output',return_value=b'17,01,1\n') as check, \
             patch.dict(os.environ,{'SystemRoot':str(self.base),'LOCALAPPDATA':str(self.base)}), \
             patch.object(g.subprocess,'CREATE_NO_WINDOW',0,create=True):
            self.assertEqual(g.processes(),{17:(1,True)})
            args=check.call_args.args[0]
            self.assertTrue(Path(args[0]).is_absolute())
            self.assertEqual(args[1:4],['-NoProfile','-NonInteractive','-Command'])
            self.assertEqual(check.call_args.kwargs['timeout'],12)
            self.assertNotIn(str(self.base),args[-1])
            self.assertNotIn('shell',check.call_args.kwargs)
            # Exercise the same argument pattern on synthetic command lines.
            left,right=args[-1].split("-match ('")[1].split("' + $prefix + '")
            prefix=r'C:\Test User\WalletGrid\Slot'
            pattern=left+re.escape(prefix)+right.split("'")[0]
            for arg in (f'"--user-data-dir={prefix}01"',f'--user-data-dir="{prefix}01"'):
                self.assertEqual(re.search(pattern,'chrome.exe '+arg+' --new-window')[1],'01')
            for arg in (f'--user-data-dir={prefix}01x',f'--other=--user-data-dir={prefix}01'):
                self.assertIsNone(re.search(pattern,'chrome.exe '+arg))

    def test_state_and_duplicate_guard(self):
        (self.base/'Slot01').mkdir()
        result=g.snapshot({123:(2,True),124:(3,False)},g.slots,{},0)
        self.assertEqual([result.state(i) for i in g.slots],
                         ['Configured','Unavailable','Unavailable','Unused'])
        result.add(2,42,123)
        self.assertEqual(result.state(2),'Open')
        result.add(2,43,123)
        self.assertEqual(result.state(2),'Unavailable')
        g.run(result,'sidebar')
        g.run(result,'sidebar')
        self.assertEqual(self.spawn.call_count,2)
        self.assertEqual(set(g.starting),{1,4})
        self.assertEqual(result.state(1),'Starting')
        self.assertEqual(self.spawn.call_args.kwargs.get('shell',False),False)

    def test_background_or_ambiguous_process(self):
        result=g.snapshot({1:(1,True),2:(1,True),3:(2,True)},g.slots,{},0)
        self.assertIn(1,result.blocked)
        for slot in (1,2):
            for mode in ('direct','sidebar','setup','focus'):g.run(result,mode,slot)
        self.spawn.assert_not_called()

    def test_startup_cooldown_and_retry(self):
        child=self.spawn.return_value
        child.poll.return_value=0
        g.starting[1]=(child,15)
        self.assertFalse(g.snapshot({},g.slots,g.starting,14).launchable(1))
        child.poll.return_value=None
        self.assertFalse(g.snapshot({},g.slots,g.starting,20).launchable(1))
        child.poll.return_value=1
        self.assertTrue(g.snapshot({},g.slots,g.starting,21).launchable(1))
        self.spawn.side_effect=FileNotFoundError('synthetic path')
        g.run(WindowMap(),'sidebar',1)
        self.assertNotIn(1,g.starting)
        self.assertNotIn('synthetic path',str(self.status.set.call_args))

    def test_scan_coalescing_and_failure(self):
        with patch.object(g,'ThreadPoolExecutor') as pool:
            scanner=g.Scanner(Mock())
            job=pool.return_value.submit.return_value
            job.done.return_value=True
            job.result.side_effect=g.subprocess.TimeoutExpired('synthetic',12)
            old,new=Mock(),Mock()
            scanner.request(old)
            scanner.request(new)
            scanner.poll()
            pool.return_value.submit.assert_called_once()
            old.assert_not_called()
            result=new.call_args.args[0]
            self.assertTrue(result.failed)
            g.run(result,'sidebar')
            self.spawn.assert_not_called()

    def test_action_waits_for_new_scan(self):
        with patch.object(g,'ThreadPoolExecutor') as pool, patch.object(g,'windows',return_value=WindowMap()):
            scanner=g.Scanner(Mock())
            old,new=Mock(),Mock()
            scanner.request(old)
            scanner.request(new,fresh=True)
            scanner.poll()
            new.assert_not_called()
            self.assertEqual(pool.return_value.submit.call_count,2)
            scanner.poll()
            new.assert_called_once()
            old.assert_not_called()

    def test_cancel_pending_scan(self):
        with patch.object(g,'ThreadPoolExecutor') as pool:
            scheduler=Mock()
            scanner=g.Scanner(scheduler)
            callback=Mock()
            scanner.request(callback)
            scanner.close()
            scheduler.after_cancel.assert_called_once_with(scheduler.after.return_value)
            pool.return_value.shutdown.assert_called_once_with(wait=False,cancel_futures=True)
            callback.assert_not_called()

    def test_source_syntax_only(self):
        for filename in ('grid.py','model.py','dashboard.py','ui.py','test_windows.py'):
            path=Path(__file__).with_name(filename)
            compile(path.read_bytes(),filename,'exec')

    def test_unavailable_preview(self):
        b=object.__new__(Board)
        b.waiting=False
        b.sources=WindowMap()
        b.sources.configured.add(1)
        b.d=Mock()
        b.u=Mock()
        box=(10,10,200,200)
        self.assertEqual(b.preview(1,box),'Configured · closed')
        b.sources.add(1,42,7)
        b.valid=lambda _:True
        b.u.IsIconic.return_value=True
        self.assertEqual(b.preview(1,box),'Click to restore')
        b.d.DwmRegisterThumbnail.assert_not_called()
        b.u.IsIconic.return_value=False
        b.target=45
        b.refs={}
        b.d.DwmRegisterThumbnail.return_value=1
        self.assertEqual(b.preview(1,box),'Preview unavailable')
        self.assertFalse(b.refs)

    def test_refresh_hide_and_close(self):
        b=object.__new__(Board)
        b.sources=WindowMap()
        b.owners={}
        b.closed=False
        b.refs={1:42}
        b.d=Mock()
        b.hint={'text':''}
        b.draw=Mock()
        b.bar=Mock()
        b.hidden=False
        b.toggle()
        b.d.DwmUnregisterThumbnail.assert_called_once_with(42)
        result=WindowMap()
        result.add(1,13,15)
        b.apply_scan(result)
        self.assertTrue(b.hidden)
        self.assertEqual(b.refs,{})
        b.closed=True
        b.apply_scan(WindowMap())
        self.assertIs(b.sources,result)

    def test_responsive_layout(self):
        self.assertLess(model.responsive_shape(18,700,1400)[0],
                        model.responsive_shape(18,1800,700)[0])
        for n in (1,10,18,19,36):
            for width,height in ((880,390),(1080,1650),(1920,960),(3840,2000)):
                for j in range(n):
                    l,t,r,b=layout(j,n,width,height)
                    self.assertGreater(r-l,60)
                    self.assertGreater(b-t,45)

    def test_display_persistence_and_corruption(self):
        root=Mock()
        display=ui.Display(root,self.base,192,(3840,2160),self.status)
        self.assertEqual(display.px(20),44)
        display.change('zoom',150)
        display.change('dashboard',[1110,650,False])
        display.change('columns',3)
        display.save()
        self.assertEqual(ui.preferences(self.base),display.values)
        self.assertEqual(ui.preferences(None),ui.DEFAULTS)
        self.assertEqual(display.px(20),60)
        for bad in ('{', '[]', '{"zoom":999,"columns":true,"launcher":[1,2,3]}'):
            (self.base/'display.json').write_text(bad)
            self.assertEqual(ui.preferences(self.base),ui.DEFAULTS)

    def test_window_state_and_smaller_display(self):
        display=ui.Display(Mock(),None,144,(1920,1080),self.status)
        win=Mock(immersive=False)
        display.restore(win,'launcher')
        remember=win.bind.call_args.args[1]
        win.state.return_value='normal'
        remember(SimpleNamespace(widget=win,width=1620,height=900))
        self.assertEqual(display.values['launcher'],[1080,600,False])
        win.state.return_value='zoomed'
        remember(SimpleNamespace(widget=win,width=1920,height=1080))
        win.state.return_value='withdrawn'
        remember(SimpleNamespace(widget=win,width=1,height=1))
        self.assertEqual(display.values['launcher'],[1080,600,True])
        self.assertEqual(ui.screen_size([2800,1900],96,(1366,768)),(1342,708))

    def test_two_cards_use_both_axes(self):
        for w,h in ((1080,520),(1690,780),(2800,1230)):
            boxes,content=ui.card_grid(2,w,h)
            a,b=boxes
            self.assertEqual(a[2:],b[2:])
            self.assertEqual(a[1],b[1])
            self.assertEqual(b[0]+b[2],w)
            self.assertEqual(content,h)
            self.assertEqual(a[3],h)

    def test_card_and_action_bounds(self):
        for n in (1,2,3,6,10,12,18,19,24,36):
            for w,h in ((328,105),(680,320),(1024,550),(1270,650),(1760,880),(3020,1510)):
                cards,content=ui.card_grid(n,w,h)
                self.assertEqual(len(cards),n)
                self.assertGreaterEqual(content,h-0.001)
                for j,(x,y,cw,ch) in enumerate(cards):
                    self.assertGreaterEqual(cw,195.99)
                    self.assertLessEqual(x+cw,w+0.001)
                    self.assertLessEqual(y+ch,content+0.001)
                    for a,b,c,d in cards[:j]:
                        self.assertTrue(x>=a+c or y>=b+d)
                    actions=ui.card_actions(cw,ch)
                    self.assertEqual(len(actions),4)
                    for k,(l,t,aw,ah,_) in enumerate(actions):
                        self.assertGreaterEqual(aw,34)
                        self.assertGreaterEqual(t,60)
                        self.assertLess(l+aw,cw)
                        self.assertLess(t+ah,ch)
                        for a,b,c,d,_ in actions[:k]:
                            self.assertTrue(l>=a+c or t>=b+d)
        cards,height=ui.card_grid(18,1700,800)
        self.assertEqual(height,800)
        self.assertIn(sum(c[1]==0 for c in cards),(5,6))

    def test_preview_clipping_and_manual_columns(self):
        self.assertIsNone(clip_y((1,-100,50,0),(0,0,100,100),50))
        self.assertEqual(clip_y((1,-15,50,85),(30,0,130,200),60),
                         ((1,0,50,60),(30,30,130,150)))
        for dpi in (96,120,144,192,240):
            for zoom in range(100,201,10):
                scale=dpi/96*zoom/100
                for cols in (0,1,2,3,6,12):
                    boxes,overflow,header=preview_grid(18,1920,930,scale,cols)
                    self.assertEqual(len(boxes),18)
                    if cols:
                        self.assertEqual(sum(box[1]==boxes[0][1] for box in boxes),
                                         min(cols,int(1920/(90*scale))))
                    for box in boxes:
                        l,t,r,b=box
                        self.assertTrue(0<=l<r<=1920 and 0<=t<t+header<b<=930+overflow)
                        dest,src=fit(box,1280,920,360,header)
                        self.assertGreater(dest[1],t+header)
                        self.assertLess(dest[3],b)
                        self.assertEqual(src,(920,0,1280,920))

    def test_crop_changes_automatic_grid(self):
        def columns(aspect):
            boxes,_,_=preview_grid(18,1900,900,1,aspect=aspect)
            return sum(box[1]==boxes[0][1] for box in boxes)
        self.assertGreater(columns(0.25),columns(1.8))

    def test_toolbar_geometry_without_tk(self):
        class Buttons(dict):
            def __missing__(self,key):
                self[key]=Mock()
                return self[key]
        for scale in (1,1.1,1.75,2,3,4):
            for width in (328,340,440,589,590,610,650,720,980,1480,1920):
                for cls in (ui.Header,PreviewBar):
                    bar=Mock(buttons=Buttons(),demo=False,slots=(1,18),total=18,capacity=18)
                    bar.ui=ui.Display(Mock(),None,96*scale,(1920,1080),self.status)
                    bar.ui.values['zoom']=100
                    bar.winfo_width.return_value=round(width*scale)
                    bar.board.slots=(1,18)
                    bar.board.crop.get.return_value=0
                    cls.paint(bar)
                    seen=[]
                    for widget in bar.buttons.values():
                        if not widget.position.called:continue
                        x,y,w,h=widget.position.call_args.args[:4]
                        self.assertLessEqual(x+w,width+1)
                        for a,b,c,d in seen:
                            self.assertTrue(x>=a+c or y>=b+d or a>=x+w or b>=y+h)
                        seen.append((x,y,w,h))
                    self.assertGreaterEqual(len(seen),6)

    def test_resize_coalescing_and_fullscreen(self):
        board=object.__new__(Board)
        board.top=Mock(immersive=False)
        board.top.state.return_value='zoomed'
        board.top.after_idle.side_effect=lambda fn:fn()
        board.bar,board.hint,board.cv=Mock(),Mock(),Mock()
        board.closed=False
        board.pending=None
        board.refs={}
        board.fullscreen()
        self.assertTrue(board.top.immersive)
        board.fullscreen()
        self.assertFalse(board.top.immersive)
        board.top.state.assert_called_with('zoomed')
        for _ in range(50):board.schedule()
        board.top.after.assert_called_once()

if __name__=='__main__':unittest.main(verbosity=2)
