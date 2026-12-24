"""Run the named offline suites only. Never discover graphical entry points."""
from contextlib import ExitStack
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent
SUITES = ('test_grid','test_web','test_transfers','test_scenarios')


def main():
    sys.path.insert(0,str(ROOT))
    violations = []

    def blocked(*args, **kwargs):
        violations.append(True)
        raise AssertionError('Unexpected external action during offline tests')

    with tempfile.TemporaryDirectory() as tmp, ExitStack() as stack:
        stack.enter_context(patch.dict(os.environ,dict.fromkeys(
            ('TEMP','TMP','LOCALAPPDATA','APPDATA','USERPROFILE','PROGRAMFILES','PROGRAMFILES(X86)'),tmp)))
        tempfile.tempdir = tmp
        for target in ('subprocess.Popen','os.system','os.startfile','webbrowser.open',
                       'tkinter.Tk','tkinter.Toplevel','_tkinter.create',
                       'socket.getaddrinfo','socket.socket.connect_ex',
                       'httpx.HTTPTransport.handle_request','httpx.AsyncHTTPTransport.handle_async_request'):
            stack.enter_context(patch(target,side_effect=blocked))

        # Windows asyncio uses an internal socket pair for waking the loop.
        # Reject all other connects, including accidental localhost RPCs.
        def audit(event,args):
            if event=='socket.connect':
                f = sys._getframe(1)
                if f.f_globals.get('__name__')=='socket' and 'socketpair' in f.f_code.co_name:
                    return
                blocked()
            if event=='sqlite3.connect' and not Path(args[0]).resolve().is_relative_to(Path(tmp).resolve()):
                blocked()
            if event in ('subprocess.Popen','os.startfile','os.system'):
                blocked()
        sys.addaudithook(audit)
        import grid
        for name in ('configure_windows','windows','claim_launcher'):
            stack.enter_context(patch.object(grid,name,side_effect=blocked))
        good = True
        for module in SUITES:
            print(module,flush=True)
            suite = unittest.defaultTestLoader.loadTestsFromName(module)
            result = unittest.TextTestRunner(verbosity=1).run(suite)
            good &= result.wasSuccessful() and not result.skipped
        if violations:
            raise AssertionError('A test attempted an external action')
        return 0 if good else 1


if __name__=='__main__':
    raise SystemExit(main())
