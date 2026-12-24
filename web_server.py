"""Single-origin local dashboard. Importing this module never starts a server."""
from pathlib import Path
import json
import logging
import os
import secrets
import socket
import sys
import threading
import time
from typing import Literal

os.environ['OTEL_SDK_DISABLED']='true'
from fastapi import FastAPI, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field, ValidationError

ROOT = Path(__file__).resolve().parent
sys.path.append(str(ROOT))
from local_store import Registry, Profiles, Rejected, data_folder
from handoff import Payments
from web_endpoint import ALLOWED_HOSTS, HOST, ORIGIN, PORT

HEADERS = {
    'Content-Security-Policy': "default-src 'none'; script-src 'self'; style-src 'self'; "
        "img-src 'self'; connect-src 'self'; base-uri 'none'; frame-ancestors 'none'; "
        "form-action 'none'; object-src 'none'; worker-src 'none'",
    'Referrer-Policy':'same-origin', 'X-Content-Type-Options':'nosniff',
    'X-Frame-Options':'DENY', 'Cross-Origin-Resource-Policy':'same-origin',
    'Cross-Origin-Opener-Policy':'same-origin', 'Cache-Control':'no-store',
    'Permissions-Policy':'camera=(), microphone=(), geolocation=(), clipboard-read=()',
}


class Body(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)


class Add(Body):
    addresses: list[str] = Field(min_length=1,max_length=999)
    name: str | None = None
    slot: int | None = Field(default=None,ge=1,le=999)


class Existing(Body):
    ident: int = Field(ge=1,le=2**53-1)
    previous: str = Field(min_length=32,max_length=44)


class Edit(Existing):
    name: str
    slot: int = Field(ge=1,le=999)
    address: str
    verified: bool


class Open(Existing):
    slot: int = Field(ge=1,le=999)
    confirm: Literal['open-profile']


class Settings(Body):
    provider: Literal['solana','publicnode']
    interval: int = Field(ge=30,le=3600)
    quotes: bool


class Pair(Body):
    code: str = Field(pattern='^[a-f0-9]{12}$')


class Claim(Pair):
    slot: int = Field(ge=1,le=999)
    purpose: Literal['connect','sign']


class Invalidate(Body):
    reason: Literal['mismatch','disconnect','cancel']


class Profile(Body):
    slot: int = Field(ge=1,le=999)
    previous: str | None = Field(default=None,min_length=32,max_length=44)
    name: str | None = Field(default=None,max_length=24)


class Target(Body):
    address: str = Field(min_length=32,max_length=44)
    amount: str | None = Field(default=None,max_length=39)


class Preview(Existing):
    slot: int = Field(ge=1,le=999)
    asset: Literal['SOL','CHEN']
    targets: list[Target] = Field(min_length=1,max_length=998)
    total: str | None = Field(default=None,max_length=39)
    keep: bool = False


class Plan(Body):
    id: str = Field(pattern='^[a-zA-Z0-9_-]{43}$')


class Connected(Body):
    address: str = Field(min_length=32,max_length=44)


class Prepare(Connected):
    position: int = Field(ge=0,le=997)


class Check(Prepare):
    nonce: str = Field(pattern='^[a-zA-Z0-9_-]{43}$')


class Submit(Check):
    signature: str = Field(pattern='^[a-zA-Z0-9+/]{86}==$')


class Access:
    def __init__(self, display):
        self.display = display
        self.lock = threading.Lock()
        self.sessions = {}
        self.attempts = []
        self.next_display = 0
        self.rotate()

    def recover(self):
        with self.lock:
            if time.monotonic()>=self.next_display:
                self.display(self.code)
                self.next_display = time.monotonic()+5
        return {'ok':True}

    def rotate(self):
        self.code = secrets.token_hex(6)
        self.display(self.code)

    def pair(self, code):
        with self.lock:
            now = time.monotonic()
            self.attempts = [t for t in self.attempts if now-t<60]
            if len(self.attempts)>=6:
                raise Rejected('Too many attempts. Wait a minute.')
            self.attempts.append(now)
            if not secrets.compare_digest(code,self.code):
                raise Rejected('Use the most recent code in the launcher window.')
            token = secrets.token_urlsafe(32)
            self.sessions = {k:v for k,v in self.sessions.items() if v>now}
            self.sessions[token] = now+43200
            self.rotate()
            return token

    def valid(self, header):
        with self.lock:
            return header.startswith('Bearer ') and self.sessions.get(header[7:],0)>time.monotonic()

    def disconnect(self, header):
        with self.lock:
            self.sessions.pop(header[7:],None)


def unique(pairs):
    data = dict(pairs)
    if len(data)!=len(pairs):
        raise ValueError
    return data


def create_app(store,profiles,access,dist=ROOT/'web'/f'dist-{PORT}'):
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, redirect_slashes=False)
    models = {'pair':Pair, 'state':Body, 'profiles':Body, 'refresh':Body, 'disconnect':Body,
              'add':Add, 'edit':Edit, 'remove':Existing, 'open':Open, 'settings':Settings}

    # Static startup and anonymous requests must not open the user's registry.
    init_lock = threading.Lock()
    payments = Payments(store,profiles,access) if store is not None else None
    app.state.payments = payments

    def initialize():
        """Initialize once on the first authenticated request in a worker thread."""
        nonlocal store, payments
        with init_lock:
            if payments is None:
                registry = Registry(data_folder())
                try:
                    service = Payments(registry,profiles,access)
                except Exception:
                    registry.db.close()
                    raise
                store, payments = registry, service
                app.state.payments = service

    scoped = {'connected':Connected,'prepare':Prepare,'check':Check,'submit':Submit,'progress':Body,
              'invalidate':Invalidate,'discard':Check}
    models.update(scoped,claim=Claim,recover=Body,connect=Profile,setup=Profile,preview=Preview,end=Plan,
                  start=Plan,resume=Plan,cancel=Plan,history=Body,reconcile=Body)

    @app.middleware('http')
    async def protect(request: Request, call_next):
        h = request.headers
        host = h.get('host','')
        origin = 'http://'+host
        path = request.scope['path']
        api = path.startswith('/api/')
        def deny(status=403):
            return JSONResponse({'error':'Local request denied.'},status_code=status,headers=HEADERS)
        if (not request.client or request.client.host!=HOST or host not in ALLOWED_HOSTS
                or len(h.getlist('host')) != 1 or len(h.getlist('origin'))>1
                or h.get('origin',origin)!=origin or request.scope['query_string']
                or any(len(h.getlist(k))>1 for k in ('sec-fetch-site','sec-fetch-mode','sec-fetch-dest'))):
            return deny()
        # A link can navigate to the public pairing page from another site.
        # Never extend this exception to subresources, frames or API requests.
        site = h.get('sec-fetch-site','none')
        navigation = (request.method=='GET' and path=='/' and
                      h.get('sec-fetch-mode')=='navigate' and h.get('sec-fetch-dest')=='document')
        if site not in ('none','same-origin') and not (navigation and site in ('same-site','cross-site')):
            return deny()
        if api:
            if (any(len(h.getlist(k))!=1 for k in ('content-type','x-walletdesk','content-length'))
                    or request.method!='POST' or h.get('origin')!=origin
                    or h.get('content-type')!='application/json'
                    or h.get('x-walletdesk')!='1' or 'transfer-encoding' in h):
                return deny()
            if len(h.getlist('authorization'))>1:
                return deny()
            auth = h.get('authorization','')
            if path[5:] in scoped:
                if payments is None or not await run_in_threadpool(payments.authorize,auth):
                    return deny(401)
            elif path not in ('/api/pair','/api/recover','/api/claim') and not access.valid(auth):
                return deny(401)
            length = h.get('content-length','')
            if not length.isdecimal() or len(length)>5 or not 2<=int(length)<=60000:
                return deny(413)
        elif request.method!='GET':
            return deny()
        try:
            response = await call_next(request)
        except Exception:
            return JSONResponse({'error':'Local operation failed.'},status_code=503,headers=HEADERS)
        response.headers.update(HEADERS)
        return response

    def dispatch(action,data,header):
        if action=='recover':
            return access.recover()
        if action=='pair':
            return {'token':access.pair(data.code)}
        if payments is None:
            if action=='claim':
                raise Rejected('No active handoff. Start one from the dashboard.')
            initialize()
        if action=='state':
            store.refresh()
            with store.lock:
                return payments.describe(store.state())
        if action=='refresh':
            return {'started':store.refresh(manual=True)}
        if action=='profiles':
            with store.lock:
                slots = [r['slot'] for r in store.rows()]
            return profiles.status(slots)
        if action=='open':
            with store.lock:
                row = store.lookup(data.ident,data.previous)
                if row['slot']!=data.slot:
                    raise Rejected('Mapping changed. Refresh first.')
                return {'message':profiles.open(row['slot'])}
        operations = {'add':store.add, 'edit':store.edit,
                      'remove':store.remove, 'settings':store.configure}
        if action not in operations:
            return payments.dispatch(action,data,header)
        with store.lock:
            if action in ('edit','remove'):
                slot = store.lookup(data.ident,data.previous)['slot']
                changed = action=='remove' or data.address!=data.previous or data.slot!=slot
            operations[action](**data.model_dump())
            if action in ('edit','remove') and changed:
                payments.forget(slot)
                if action=='edit':
                    payments.forget(data.slot)
        return {'ok':True}

    @app.post('/api/{action}')
    async def command(action:str, request:Request):
        if action not in models:
            return JSONResponse({'error':'Unknown action.'},404)
        try:
            body = await request.body()
            if len(body)>60000:
                raise ValueError
            data = models[action].model_validate(json.loads(body,object_pairs_hook=unique))
        except (ValueError,TypeError,RecursionError,ValidationError):
            return JSONResponse({'error':'Invalid input. Use public addresses and short labels only.'},400)
        if action=='disconnect':
            access.disconnect(request.headers['authorization'])
            return {'ok':True}
        try:
            return await run_in_threadpool(dispatch,action,data,request.headers.get('authorization',''))
        except Rejected as error:
            return JSONResponse({'error':str(error)},400)
        except Exception:
            return JSONResponse({'error':'Operation unavailable. Check RPC, Chrome and transaction history.'},503)

    @app.get('/')
    def index():
        return FileResponse(dist/'index.html')
    app.mount('/assets',StaticFiles(directory=dist/'assets',check_dir=False))
    return app


def bind_local(sock):
    sock.setsockopt(socket.SOL_SOCKET,socket.SO_EXCLUSIVEADDRUSE,1)
    try:
        sock.bind((HOST,PORT))
    except OSError as exc:
        if exc.errno in (10048,10013,98,13):
            raise SystemExit(f'Port {PORT} is occupied or reserved. If WalletDesk is already running, '
                             'use its original console and pairing code or stop it with Ctrl+C. '
                             'Otherwise check the port owner before retrying. Do not pair with an unknown service.') from None
        raise


def main():
    import uvicorn
    checking = sys.argv[1:]==['--check-port']
    if os.name!='nt' or (not checking and not sys.stdout.isatty()):
        raise SystemExit('Use Start-Web.cmd in an interactive Windows console.')
    logging.disable(logging.CRITICAL)
    with socket.socket(socket.AF_INET,socket.SOCK_STREAM) as sock:
        bind_local(sock)
        if checking:
            return

        def show(code):
            # Only the interactive console receives the one-time pairing code.
            with open('CONOUT$','w') as console:
                print('WalletDesk  ',ORIGIN,'  |   New pairing code:',code,file=console)
        profiles = Profiles()
        app = create_app(None,profiles,Access(show))
        server = uvicorn.Server(uvicorn.Config(app,host=HOST,port=PORT,
            proxy_headers=False,access_log=False,log_config=None,server_header=False,
            ws='none',http='h11',limit_concurrency=32,timeout_keep_alive=3))
        try:
            server.run(sockets=[sock])
        finally:
            profiles.close()


if __name__=='__main__':
    try:
        main()
    except KeyboardInterrupt:
        pass
    except Exception:
        raise SystemExit(f'Cannot start WalletDesk. Check port {PORT} and the local configuration folder.')
