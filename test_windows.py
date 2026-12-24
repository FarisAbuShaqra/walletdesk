"""Interactive Windows desktop required. Exercise only this process's Tk windows."""
from ctypes import wintypes as w
import os
from pathlib import Path
import sys
import tempfile
import tkinter as tk
from unittest.mock import patch

sys.path.append(str(Path(__file__).resolve().parent))
import grid as g
from dashboard import preview_grid
from ui import Tool

def forbidden(*args, **kwargs):
    raise AssertionError('Unexpected access outside demo')

def click(root, label):
    header = root.header.buttons
    keys = {'Previous':'prev','Next':'next','View dashboard':'dashboard',
            '18 per page':'capacity','24 per page':'capacity','+1':'plus','-1':'minus'}
    if label in keys:
        target = header[keys[label]]
    elif label=='Focus':
        target, = [t for t in root.deck.cards[1].tools if t.label==label]
    else:
        header['actions'].invoke()
        root.update()
        target, = [t for sheet in root.winfo_children() if isinstance(sheet,tk.Toplevel)
                   for t in sheet.winfo_children() if isinstance(t,Tool) and t.label==label]
    target.invoke()
    root.update()

def exercise(count):
    root = g.launcher(count)
    failures = []
    root.report_callback_exception = lambda kind, exc, tb: failures.append(exc)
    def check():
        root.update()
        if failures:
            raise failures[0]
    try:
        check()
        u = g.u
        u.GetForegroundWindow.restype = w.HWND
        u.GetActiveWindow.restype = w.HWND
        u.GetDpiForWindow.argtypes = [w.HWND]
        def check_focus(handle, message):
            assert u.GetActiveWindow() == handle
            if u.GetForegroundWindow() != handle:
                assert message == g.FOCUS_HELP, message
                return 'active, foreground denied'
            return 'foreground'
        assert g.base is g.chrome is None
        if count > 18:
            click(root, 'Next')
            assert g.slots == tuple(range(19, count+1))
            click(root, 'Open samples')
            click(root, 'View dashboard')
            check()
            assert tuple(root.board.refs) == g.slots
            root.board.close()
            check()
            click(root, 'Previous')
            assert g.slots == tuple(range(1, 19))
            click(root, '18 per page')
            click(root, '24 per page')
        assert g.slots == tuple(range(1, count+1))
        click(root, 'Open samples')
        check()
        sources = g.demo.windows()
        assert len(sources) == count
        click(root, 'Open samples')
        assert g.demo.windows() == sources
        click(root, 'Focus')
        check()
        h = sources[1][0]
        launcher_focus = check_focus(h, g.status.get())
        assert u.IsZoomed(h)
        click(root, 'Tile windows')
        root.deiconify()
        check()
        assert not u.IsZoomed(h), g.status.get()
        click(root, 'View dashboard')
        check()
        board = root.board
        assert board.sources == sources
        assert 1 in board.refs and len(board.boxes)==count
        dpi = u.GetDpiForWindow(board.target)
        assert dpi > 0
        board.top.state('normal')
        for width,height in [(880,520),(1110,660)]:
            board.top.geometry(f'{width}x{height}+0+0')
            check()
            assert all(t.winfo_x()+t.winfo_width() <= board.bar.winfo_width()
                       for t in board.bar.buttons.values())
            for crop in (0,100,1000):
                board.crop.set(crop)
                board.draw()
                check()
                assert 1 in board.refs
                boxes,_,_=preview_grid(count,board.cv.winfo_width(),board.cv.winfo_height(),
                                       board.ui.scale,aspect=board.aspect())
                assert board.boxes[count]==boxes[-1]
        left,top,_,_=board.boxes[1]
        point=dict(x=left+4,y=top+4)
        board.top.focus_force()
        check()
        board.top.event_generate('<F8>')
        check()
        assert board.hidden and not board.refs
        previous = u.GetActiveWindow()
        board.cv.event_generate('<Button-1>', **point)
        check()
        assert u.GetActiveWindow() == previous
        board.top.event_generate('<F8>')
        check()
        assert not board.hidden and 1 in board.refs
        board.cv.event_generate('<Button-1>', **point)
        check()
        preview_focus = check_focus(h, board.hint['text'])
        extra = g.demo.open(1)
        board.refresh()
        check()
        assert 1 not in board.refs and len(board.sources[1]) == 2
        board.top.focus_force()
        check()
        previous = u.GetActiveWindow()
        board.cv.event_generate('<Button-1>', **point)
        check()
        assert board.top.winfo_exists() and u.GetActiveWindow() == previous
        assert 'refresh' in board.hint['text']
        extra.destroy()
        board.refresh()
        check()
        assert 1 in board.refs
        next(t for i,t in g.demo.items if i == 1).destroy()
        check()
        board.draw()
        assert not board.valid(h) and 1 not in board.refs
        board.refresh()
        assert 1 not in board.sources
        timer = board.timer
        board.close()
        check()
        assert timer not in root.tk.call('after', 'info') and not board.refs
        click(root, '+1')
        click(root, '-1')
        check()
        assert g.slots[-1] == count
        print(f'{count} slots, {dpi} DPI, DWM OK. Launcher {launcher_focus}. Preview {preview_focus}.', flush=True)
    finally:
        root.destroy()

if __name__ == '__main__':
    if sys.argv[1:] != ['--interactive']:
        raise SystemExit('Graphical checks require explicit approval and --interactive.')
    with patch.multiple(g, processes=forbidden, windows=forbidden, command=forbidden,
                        load_count=forbidden, save_count=forbidden, profile=forbidden), \
         patch.object(g.subprocess, 'Popen', forbidden), \
         patch.object(g.messagebox, 'showerror') as error:
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {
                'LOCALAPPDATA':tmp, 'PROGRAMFILES':tmp, 'PROGRAMFILES(X86)':tmp}):
            assert g.launcher() is None
            error.assert_called_once()
            assert not (Path(tmp)/'WalletGrid').exists()
            print('Missing Chrome handled (isolated paths, mocked dialog).')
        with patch.object(g, 'find_chrome', forbidden):
            for count in (1,10,18,19,36):
                exercise(count)
            assert error.call_count == 1
        print('Windows synthetic dashboard checks passed.')
