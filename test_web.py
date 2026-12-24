"""No sockets, UI, installed Chrome profiles, or real wallet fixtures."""
from pathlib import Path
import json
import sys
import tempfile
import time
import unittest
from unittest.mock import Mock, patch
import httpx

sys.path.append(str(Path(__file__).resolve().parent))
import chain
import grid
from local_store import Registry, Profiles, Rejected
from web_server import create_app, Access

NAVIGATION = {
    'User-Agent':'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 '
                 '(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36',
    'Accept':'text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8',
    'Upgrade-Insecure-Requests':'1', 'Sec-Fetch-Mode':'navigate',
    'Sec-Fetch-Dest':'document', 'Sec-Fetch-User':'?1',
}


def address(i):
    return '1'*30 + 'B' + chain.ALPHABET[i//58] + chain.ALPHABET[i%58]


def token(owner, n, key=1):
    return {'pubkey':address(key+200), 'account':{'data':{'parsed':{
        'type':'account','info':{'mint':chain.MINT,'owner':owner,'tokenAmount':{
            'amount':str(n),'decimals':6,'uiAmount':None}}}}}}


def mock_rpc(request):
    body = json.loads(request.content)
    method, params = body['method'],body['params']
    if method=='getGenesisHash':
        result = chain.GENESIS
    elif method=='getMultipleAccounts':
        assert len(params[0])<=100 and params[1]['dataSlice']['length']==0
        result = {'context':{'slot':11},'value':[{'lamports':1} for _ in params[0]]}
    elif method=='getTokenAccountsByOwner':
        assert params[1]=={'mint':chain.MINT}
        result = {'context':{'slot':12},'value':[token(params[0],9007199254740993),token(params[0],5,2)]}
    else:
        raise AssertionError
    return httpx.Response(200,json={'jsonrpc':'2.0','id':body['id'],'result':result})


class LocalTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.db = Registry(self.root)
        self.addCleanup(self.db.db.close)
        self.profiles = Mock(spec=Profiles)
        self.profiles.open.return_value = 'Synthetic profile'
        self.profiles.status.return_value = {}
        self.access = Access(lambda _:None)
        self.app = create_app(self.db,self.profiles,self.access)
        self.headers = {'Origin':'http://127.0.0.1:3004','X-WalletDesk':'1',
                        'Authorization':'Bearer '+self.access.pair(self.access.code)}
        for target in ('socket.socket.connect','subprocess.Popen','tkinter.Tk','tkinter.Toplevel',
                       'grid.processes','grid.find_chrome','grid.configure_windows'):
            guard=patch(target,side_effect=AssertionError('Outside test boundary'))
            guard.start()
            self.addCleanup(guard.stop)

    async def post(self,action,body=None,headers=None,peer='127.0.0.1'):
        transport=httpx.ASGITransport(app=self.app,client=(peer,30001))
        async with httpx.AsyncClient(transport=transport,base_url=self.headers['Origin']) as c:
            return await c.post('/api/'+action,json=body or {},headers=self.headers if headers is None else headers)

    async def test_auth_and_cross_site(self):
        base=self.headers
        for changes in ({'Origin':'https://outside.invalid'},{'Origin':'null'},{'Host':'outside.invalid:3004'},
                        {'Host':'localhost:3004'},{'X-WalletDesk':'0'},{'Content-Type':'text/plain'},
                        {'Authorization':'Bearer invalid'},{'Sec-Fetch-Site':'cross-site'}):
            for action in ('add','open','settings','state'):
                response=await self.post(action,{'addresses':[address(0)]},{**base,**changes})
                self.assertIn(response.status_code,(401,403))
        for field in ('Origin','Authorization','X-WalletDesk'):
            denied=await self.post('state',headers={k:v for k,v in base.items() if k!=field})
            self.assertIn(denied.status_code,(401,403))
        self.assertEqual((await self.post('state',peer='192.0.2.1')).status_code,403)
        self.assertFalse(self.db.rows())
        self.profiles.open.assert_not_called()

    async def test_pairing_rotation(self):
        code=self.access.code
        headers={k:v for k,v in self.headers.items() if k!='Authorization'}
        result=await self.post('pair',{'code':code},headers)
        self.assertTrue(self.access.valid('Bearer '+result.json()['token']))
        self.assertEqual((await self.post('pair',{'code':code},headers)).status_code,400)
        self.assertNotEqual(self.access.code,code)
        self.assertIn("frame-ancestors 'none'",result.headers['content-security-policy'])
        self.assertEqual(result.headers['cache-control'],'no-store')
        self.assertEqual((await self.post('disconnect')).status_code,200)
        self.assertEqual((await self.post('state')).status_code,401)

    async def test_host_consistency_and_one_time_code_limit(self):
        h={**self.headers,'Host':'localhost:3004','Origin':'http://localhost:3004'}
        self.assertEqual((await self.post('state',headers=h)).status_code,200)
        for _ in range(5):
            self.assertEqual((await self.post('pair',{'code':'0'*12 if self.access.code!='0'*12 else '1'*12})).status_code,400)
        self.assertEqual((await self.post('pair',{'code':self.access.code})).status_code,400)

    async def test_legacy_port_denied_in_process(self):
        # Only header values change. ASGITransport never connects to a listener.
        for host in ('127.0.0.1:3002','localhost:3002'):
            for changes in ({'Host':host},{'Origin':'http://'+host},
                            {'Host':host,'Origin':'http://'+host}):
                for action in ('recover','claim','state','connect','submit'):
                    r=await self.post(action,headers={**self.headers,**changes})
                    self.assertEqual(r.status_code,403)
                    self.assertNotIn('access-control-allow-origin',r.headers)
        self.profiles.open.assert_not_called()

    async def test_startup_defers_registry_until_authenticated(self):
        self.app=create_app(None,self.profiles,self.access)
        public={k:v for k,v in self.headers.items() if k!='Authorization'}
        with patch('web_server.data_folder',return_value=self.root) as folder:
            self.assertEqual((await self.post('state',headers=public)).status_code,401)
            self.assertEqual((await self.post('recover',headers=public)).status_code,200)
            self.assertEqual((await self.post('claim',dict(code='0'*12,slot=1,purpose='connect'),public)).status_code,400)
            folder.assert_not_called()
            self.assertEqual((await self.post('history')).status_code,200)
            self.addCleanup(self.app.state.payments.store.db.close)
            self.assertEqual((await self.post('history')).status_code,200)
            folder.assert_called_once_with()
        self.profiles.open.assert_not_called()

    async def test_browser_navigation_without_origin(self):
        app=create_app(None,self.profiles,self.access)
        transport=httpx.ASGITransport(app=app,client=('127.0.0.1',50001))
        async with httpx.AsyncClient(transport=transport) as client:
            for host in ('127.0.0.1:3004','localhost:3004'):
                for site in ('none','same-origin','same-site','cross-site'):
                    headers={**NAVIGATION,'Sec-Fetch-Site':site}
                    response=await client.get('http://'+host+'/',headers=headers)
                    self.assertNotIn('origin',response.request.headers)
                    self.assertEqual(response.status_code,200,(host,site))
                    self.assertIn('text/html',response.headers['content-type'])
                    self.assertIn('/assets/',response.text)
                    self.assertNotIn(self.access.code,response.text)
                    self.assertIn("frame-ancestors 'none'",response.headers['content-security-policy'])
                    self.assertEqual(response.headers['x-frame-options'],'DENY')
                    self.assertNotIn('access-control-allow-origin',response.headers)
        self.assertIsNone(app.state.payments)
        self.profiles.open.assert_not_called()

    async def test_navigation_exception_is_document_only(self):
        nav={**NAVIGATION,'Sec-Fetch-Site':'cross-site'}
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=self.app),
                                     base_url=self.headers['Origin']) as client:
            for change in ({'Sec-Fetch-Dest':'iframe'}, {'Sec-Fetch-Mode':'cors'},
                           {'Sec-Fetch-Site':'unknown'}, {'Origin':'null'},
                           {'Origin':'https://outside.invalid'}, {'Host':'outside.invalid:3004'},
                           {'Host':'localhost:3004','Origin':self.headers['Origin']}):
                self.assertEqual((await client.get('/',headers={**nav,**change})).status_code,403)
            for path in ('/?extra=1','/assets/example.js','/api/state','/api/pair'):
                self.assertEqual((await client.get(path,headers=nav)).status_code,403)
            self.assertEqual((await client.post('/',headers=nav)).status_code,403)
            self.assertEqual((await client.get('/',headers=[*nav.items(),('Sec-Fetch-Site','none')])).status_code,403)
        for peer in ('192.0.2.1','::1','::ffff:127.0.0.1'):
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=self.app,client=(peer,50001)),
                                         base_url=self.headers['Origin']) as client:
                self.assertEqual((await client.get('/',headers=nav)).status_code,403)

    async def test_navigation_headers_never_relax_api_checks(self):
        for site in ('same-site','cross-site'):
            headers={**self.headers,**NAVIGATION,'Sec-Fetch-Site':site}
            for action in ('recover','pair','claim','state','connect','open','submit'):
                self.assertEqual((await self.post(action,headers=headers)).status_code,403)
        missing_origin={**NAVIGATION,'Sec-Fetch-Site':'none','X-WalletDesk':'1'}
        self.assertEqual((await self.post('recover',headers=missing_origin)).status_code,403)
        self.profiles.open.assert_not_called()

    async def test_static_site(self):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=self.app),
                                     base_url=self.headers['Origin']) as client:
            response=await client.get('/')
            self.assertEqual(response.status_code,200)
            self.assertIn('/assets/',response.text)
            self.assertIn("connect-src 'self';",response.headers['content-security-policy'])
            self.assertNotIn(self.access.code,response.text)
            for path in ['/docs','/openapi.json','/web_server.py','/assets/../package.json','/api/open']:
                self.assertGreaterEqual((await client.get(path)).status_code,400)
            self.assertEqual((await client.options('/api/add')).status_code,403)

    async def test_inputs_are_not_echoed_or_stored(self):
        for bad in ('x'*88,'word '*12,'[1,2,3]','0'*44,'x'*44,'short'):
            response=await self.post('add',{'addresses':[address(5),bad]})
            self.assertEqual(response.status_code,400)
            self.assertNotIn(bad,response.text)
        for name in ('word '*12,'x'*64,'seed phrase','a\nb'):
            self.assertEqual((await self.post('add',{'addresses':[address(1)],'name':name})).status_code,400)
        self.assertFalse(self.db.rows())
        self.assertEqual((await self.post('add',{'addresses':['x'*61000]})).status_code,413)

    async def test_import_edit_and_remove(self):
        a,b,c=address(1),address(2),address(3)
        self.assertEqual((await self.post('add',{'addresses':[a,b]})).status_code,200)
        for items in ([c,a],[c,c]):
            self.assertEqual((await self.post('add',{'addresses':items})).status_code,400)
        self.assertEqual([r['name'] for r in self.db.rows()],['Wallet 01','Wallet 02'])
        body=dict(ident=1,previous=a,slot=1,address=a,name='Test A',verified=True)
        self.assertEqual((await self.post('edit',body)).status_code,200)
        self.assertEqual(self.db.rows()[0]['verified'],1)
        self.assertEqual((await self.post('edit',dict(body,slot=2))).status_code,400)
        self.assertEqual((await self.post('edit',dict(body,address=c))).status_code,200)
        self.assertEqual(self.db.rows()[0]['verified'],0)
        other=Registry(self.root)
        self.assertEqual(other.rows(),self.db.rows())
        other.db.close()
        self.assertEqual((await self.post('remove',dict(ident=1,previous=c))).status_code,200)
        self.assertEqual(len(self.db.rows()),1)
        self.profiles.open.assert_not_called()

    async def test_only_explicit_existing_mapping_opens(self):
        a=address(1)
        self.db.add([a],slot=7)
        body=dict(ident=1,previous=a,slot=7,confirm='open-profile')
        for changes in ({'slot':1},{'ident':2},{'slot':True},{'previous':address(5)},
                        {'confirm':'no'},{'executable':'bad'},{'url':'bad'}):
            self.assertEqual((await self.post('open',dict(body,**changes))).status_code,400)
        self.profiles.open.assert_not_called()
        self.assertEqual((await self.post('open',body)).status_code,200)
        self.profiles.open.assert_called_once_with(7)

    async def test_settings_allowlist(self):
        body={'provider':'publicnode','interval':90,'quotes':False}
        for changes in ({'provider':'http://127.0.0.1'},{'interval':1},{'interval':True},{'quotes':'yes'}):
            self.assertEqual((await self.post('settings',dict(body,**changes))).status_code,400)
        self.assertEqual((await self.post('settings',body)).status_code,200)
        result=(await self.post('state')).json()
        self.assertEqual(result['interval'],90)
        self.assertFalse(result['quotes'])

    @patch.object(grid,'claim_launcher',return_value=object())
    def test_launch_adapter_guards(self,claim):
        p=Profiles()
        g=grid.WindowMap()
        p.discover=Mock(return_value=g)
        with patch.multiple(grid,starting={},slots=(7,),base=self.root,chrome=self.root/'chrome.exe',
                            u=Mock(),create=True),patch.object(grid,'size',return_value=(800,600)), \
                patch('subprocess.Popen') as spawn:
            p.open(7)
            args=spawn.call_args.args[0]
            self.assertEqual(args[2],'--user-data-dir='+str(self.root/'Slot07'))
            self.assertEqual(args[-1],grid.PANEL)
            self.assertNotIn('shell',spawn.call_args.kwargs)
            p.next_open=0
            with self.assertRaises(Rejected):p.open(7)
            g.add(7,30,123)
            p.next_open=0
            with patch.object(grid,'current',return_value=True):
                self.assertIn('focused',p.open(7))
                grid.u.SetForegroundWindow.assert_called_once_with(30)
            g.add(7,31,123)
            p.next_open=0
            with self.assertRaises(Rejected):p.open(7)
            spawn.assert_called_once()
            claim.assert_called_once_with()

    def test_counts_and_integer_accuracy(self):
        for count in (1,2,10,18,36,100,101):
            with self.subTest(count=count):
                self.db.db.execute('DELETE FROM wallets')
                addresses=[address(i) for i in range(count)]
                self.db.add(addresses)
                calls=Mock(side_effect=mock_rpc)
                with httpx.Client(transport=httpx.MockTransport(calls)) as client:
                    rows=list(chain.Mainnet('solana',client,lambda _:None).balances(addresses))
                self.assertEqual(len(rows),count)
                self.assertEqual(rows[-1][1:],('0.000000001','9007199254.740998'))
                self.assertEqual(calls.call_count,1+count+(count+99)//100)
                self.assertEqual(len(self.db.rows()),count)
                self.assertEqual(self.db.state()['counts']['unknown'],count)

    def test_zero_versus_price_missing(self):
        a,b=address(2),address(3)
        self.db.add([a,b])
        self.assertIsNone(self.db.state()['usd'])
        self.db.db.execute("UPDATE wallets SET sol='0',chen='0',sol_at=unixepoch(),chen_at=unixepoch()")
        self.assertEqual(self.db.state()['usd'],'0')
        self.assertEqual(self.db.state()['counts']['empty'],2)
        self.db.db.execute("UPDATE wallets SET sol='0.01',chen='0.000001' WHERE slot=1")
        self.assertIsNone(self.db.state()['usd'])
        self.db.prices={'sol':('200',int(time.time())),'chen':('0.02',int(time.time()))}
        state=self.db.state()
        self.assertEqual(state['usd'],'2.00000002')
        self.assertEqual(state['wallets'][0]['share'],'100.000000')
        self.assertEqual(state['counts']['funded'],1)
        self.db.prices['chen']=('1',0)
        self.assertIsNone(self.db.state()['usd'])

    def test_rpc_failures_and_genesis(self):
        waits=[]
        calls=Mock(side_effect=lambda _:httpx.Response(429))
        with httpx.Client(transport=httpx.MockTransport(calls)) as client:
            rpc=chain.Mainnet('solana',client,waits.append)
            with self.assertRaises(chain.Unavailable):list(rpc.balances([address(1)]))
            self.assertEqual(calls.call_count,3)
            self.assertIn(1,waits)
            self.assertIn(2,waits)
        rpc.rpc=Mock(return_value='wrong network')
        with self.assertRaises(chain.Unavailable):list(rpc.balances([address(1)]))
        rpc.rpc.assert_called_once_with('getGenesisHash',[])
        for entry in ([token(address(2),3)], [token(address(1),1)]*2):
            with self.assertRaises(ValueError):chain.token_total(entry,address(1))

    def test_independent_sol_during_spl_failure(self):
        def partial(req):
            if json.loads(req.content)['method']=='getTokenAccountsByOwner':
                return httpx.Response(403)
            return mock_rpc(req)
        with httpx.Client(transport=httpx.MockTransport(partial)) as client:
            rpc=chain.Mainnet('solana',client,lambda _:None)
            wallets=[address(i) for i in range(18)]
            self.assertEqual(list(rpc.balances(wallets)),[(a,'0.000000001',None) for a in wallets])

    def test_tail_throttling_recovers_without_repeating_healthy_reads(self):
        wallets=[address(i) for i in range(12)]
        for ordered in (wallets,wallets[::-1]):
            for mode in ('HTTP','RPC'):
                now=[1000.]
                reads=[]
                def sleep(delay):
                    now[0]+=delay
                def limited(req):
                    body=json.loads(req.content)
                    if body['method']=='getTokenAccountsByOwner':
                        reads.append((body['params'][0],now[0]))
                        if len(reads)>10 and now[0]-reads[0][1]<10:
                            if mode=='HTTP':
                                return httpx.Response(429,headers={'Retry-After':'13'})
                            return httpx.Response(200,json={'id':body['id'],'jsonrpc':'2.0',
                                'error':{'code':429,'message':'untrusted'}})
                    return mock_rpc(req)
                with patch('time.monotonic',lambda:now[0]),httpx.Client(transport=httpx.MockTransport(limited)) as client:
                    rpc=chain.Mainnet('solana',client,sleep)
                    results=[(a,chen,rpc.token_note) for a,_,chen in rpc.balances(ordered)]
                    self.assertTrue(all(chen=='9007199254.740998' for _,chen,_ in results))
                    self.assertEqual([a for a,_ in reads],ordered[:11]+ordered[10:])
                    self.assertGreaterEqual(reads[11][1]-reads[10][1],13 if mode=='HTTP' else 10)
                    self.assertGreaterEqual(reads[12][1]-reads[11][1],1)
                    self.assertEqual(results[10][2],'Recovered after '+mode+' 429 rate limit')
                    self.assertIsNone(results[11][2])

    def test_zero_requires_valid_empty_list_and_current_slot(self):
        wallets=[address(i) for i in range(6)]
        def handler(req):
            body=json.loads(req.content)
            if body['method']!='getTokenAccountsByOwner':
                return mock_rpc(req)
            pos=wallets.index(body['params'][0])
            result={'context':{'slot':10 if pos==3 else 11},
                    'value':[[],None,{},[],[token(address(30),0)],[]][pos]}
            return httpx.Response(200,json={'jsonrpc':'2.0','id':body['id'],'result':result})
        with httpx.Client(transport=httpx.MockTransport(handler)) as client:
            rpc=chain.Mainnet('solana',client,lambda _:None)
            self.assertEqual([v for _,_,v in rpc.balances(wallets)],['0',None,None,None,None,'0'])

    def test_address_failure_isolated_and_cache_prioritized(self):
        wallets=[address(i) for i in range(12)]
        slots=[3,4,*range(6,16)]
        for i,(a,s) in enumerate(zip(wallets,slots),1):
            self.db.add([a],f'Test {i}',s)
        self.db.configure('solana',60,False)
        now=[1000.]
        def sleep(delay):
            now[0]+=delay
        def handler(req):
            body=json.loads(req.content)
            if body['method']=='getTokenAccountsByOwner' and body['params'][0]==wallets[10]:
                return httpx.Response(200,json={'jsonrpc':'2.0','id':body['id'],
                    'error':{'code':-32602,'message':'untrusted provider detail'}})
            return mock_rpc(req)
        with patch('time.monotonic',lambda:now[0]),patch('time.time',lambda:now[0]), \
                httpx.Client(transport=httpx.MockTransport(handler)) as client:
            self.db.factory=lambda *_:chain.Mainnet('solana',client,sleep)
            with self.db.db:
                self.db.db.execute("UPDATE wallets SET chen='7',chen_at=990")
            for order in (wallets,wallets[::-1]):
                self.db._worker(order,self.db.settings(),self.db.generation)
                state=self.db.state()
                self.assertEqual([w['slot'] for w in state['wallets'] if w['stale']],[14])
                row=state['wallets'][10]
                self.assertEqual((row['chen'],row['chen_at'],row['chen_note']),
                                 ('7',990,'RPC invalid parameters (-32602)'))
                self.assertNotIn('untrusted',json.dumps(state))
                self.assertEqual(state['sol'],'0.000000012')
                self.assertIsNone(state['chen'])
                self.assertIsNone(state['last'])
                self.assertTrue(all(w['share'] is None for w in state['wallets']))
                self.assertEqual(len({w['sol_at'] for w in state['wallets']}),1)
            with patch('threading.Thread') as worker:
                self.assertTrue(self.db.refresh(manual=True))
                self.assertEqual(worker.call_args.kwargs['args'][0][0],wallets[10])
            self.assertEqual([(w['slot'],w['address']) for w in self.db.rows()],list(zip(slots,wallets)))

    def test_long_throttle_defers_without_zeroing_or_leaking_to_other_provider(self):
        wallets=[address(i) for i in range(2)]
        calls=[]
        def handler(req):
            body=json.loads(req.content)
            if body['method']=='getTokenAccountsByOwner':
                calls.append(str(req.url))
                if len(calls)==1:
                    return httpx.Response(429,headers={'Retry-After':'90'})
            return mock_rpc(req)
        self.db.add(wallets)
        with httpx.Client(transport=httpx.MockTransport(handler)) as client:
            self.db.factory=lambda p,_:chain.Mainnet(p,client,lambda k:self.assertLess(k,1))
            for provider in ('solana','solana','publicnode'):
                self.db.configure(provider,60,False)
                self.db._worker(wallets,self.db.settings(),self.db.generation)
                state=self.db.state()
                if provider=='solana':
                    self.assertEqual(len(calls),1)
                    self.assertIsNone(state['chen'])
                    self.assertTrue(all(w['chen'] is None and w['chen_at'] is None
                                        and w['chen_note']=='Rate limit cooldown' for w in state['wallets']))
                else:
                    self.assertEqual(len(calls),3)
                    self.assertFalse(state['stale'])
                    self.assertTrue(all(w['chen_note'] is None for w in state['wallets']))

    def test_transient_owner_failure_retries_only_that_owner(self):
        for cause in ('timeout',-32016,-32005):
            calls=[]
            def handler(req):
                body=json.loads(req.content)
                if body['method']=='getTokenAccountsByOwner':
                    calls.append(body['params'][0])
                    if len(calls)==2:
                        if cause=='timeout':
                            raise httpx.ReadTimeout('untrusted provider detail')
                        return httpx.Response(200,json={'jsonrpc':'2.0','id':body['id'],
                            'error':{'code':cause,'message':'untrusted provider detail'}})
                return mock_rpc(req)
            with httpx.Client(transport=httpx.MockTransport(handler)) as client:
                rpc=chain.Mainnet('solana',client,lambda _:None)
                wallets=[address(1),address(2)]
                self.assertTrue(all(chen for _,_,chen in rpc.balances(wallets)))
                self.assertEqual(calls,wallets+[wallets[1]])
                self.assertTrue(rpc.token_note.startswith('Recovered after '))
                self.assertNotIn('untrusted',rpc.token_note)

    def test_three_owner_errors_do_not_skip_a_healthy_fourth(self):
        wallets=[address(i) for i in range(4)]
        def handler(req):
            body=json.loads(req.content)
            if body['method']=='getTokenAccountsByOwner' and body['params'][0]!=wallets[-1]:
                return httpx.Response(200,json={'jsonrpc':'2.0','id':body['id'],
                    'error':{'code':-32602,'message':'untrusted provider detail'}})
            return mock_rpc(req)
        with httpx.Client(transport=httpx.MockTransport(handler)) as client:
            rpc=chain.Mainnet('solana',client,lambda _:None)
            self.assertEqual([v for _,_,v in rpc.balances(wallets)],[None,None,None,'9007199254.740998'])

    def test_owner_retry_limit_and_skipped_reads_stay_unknown(self):
        wallets=[address(i) for i in range(4)]
        calls=[]
        def handler(req):
            body=json.loads(req.content)
            if body['method']=='getTokenAccountsByOwner':
                calls.append(body['params'][0])
                raise httpx.ReadTimeout('untrusted')
            return mock_rpc(req)
        with httpx.Client(transport=httpx.MockTransport(handler)) as client:
            rpc=chain.Mainnet('solana',client,lambda _:None)
            rows=[(sol,v,rpc.token_note) for _,sol,v in rpc.balances(wallets)]
            self.assertEqual(calls,[a for a in wallets[:3] for _ in range(3)])
            self.assertEqual(rows[:3],[('0.000000001',None,'RPC timeout')]*3)
            self.assertEqual(rows[-1],('0.000000001',None,'Skipped after repeated RPC failures'))

    def test_changed_wallet_ignores_inflight_results(self):
        self.db.add([address(1)])
        before=self.db.generation
        self.db.edit(1,address(1),address(2),'Second',1,False)
        mock=Mock()
        mock.balances.return_value=[(address(1),'9','99')]
        self.db.factory=lambda *_:mock
        self.db._worker([address(1)],self.db.settings(),before)
        self.assertIsNone(self.db.state()['sol'])
        self.assertIsNone(self.db.state()['last'])

    def test_complete_refresh_with_windows_closed(self):
        addresses=[address(i) for i in range(100)]
        self.db.add(addresses)
        def factory(provider,client):
            transport=httpx.MockTransport(mock_rpc)
            fake=httpx.Client(transport=transport)
            self.addCleanup(fake.close)
            return chain.Mainnet(provider,fake,lambda _:None)
        self.db.factory=factory
        self.db.configure('solana',60,False)
        self.db._worker(addresses,self.db.settings(),self.db.generation)
        snapshot=self.db.state()
        self.assertEqual(snapshot['sol'],'0.0000001')
        self.assertEqual(snapshot['chen'],'900719925474.0998')
        self.assertEqual(snapshot['counts']['funded'],100)
        self.assertEqual(snapshot['wallets'][0]['share'],'1.000000')
        self.assertFalse(snapshot['stale'])
        self.assertIsNotNone(snapshot['last'])
        self.profiles.open.assert_not_called()

    def test_cache_stale_and_cooldown(self):
        a=address(1)
        self.db.add([a])
        mock=Mock()
        mock.balances.return_value=[(a,'1','2')]
        mock.prices.return_value=[]
        self.db.factory=lambda *_:mock
        self.db._worker([a],self.db.settings(),self.db.generation)
        self.assertFalse(self.db.state()['stale'])
        self.db.db.execute('UPDATE wallets SET sol_at=1,chen_at=1')
        mock.balances.side_effect=chain.Unavailable
        self.db._worker([a],self.db.settings(),self.db.generation)
        state=self.db.state()
        self.assertTrue(state['stale'] and state['error'])
        self.assertIsNone(state['chen'])
        self.assertIsNone(state['wallets'][0]['share'])
        self.assertEqual(state['wallets'][0]['chen'],'2')
        with patch('threading.Thread') as thread:
            self.assertFalse(self.db.refresh())
            self.assertTrue(self.db.refresh(manual=True))
            self.assertFalse(self.db.refresh(manual=True))
            thread.assert_called_once()

    def test_price_privacy_and_expiry(self):
        urls=[]
        def quote(req):
            urls.append(str(req.url))
            return httpx.Response(200,json={'solana':{'usd':1.125,'last_updated_at':int(time.time())},
                chain.MINT:{'usd':7,'last_updated_at':1}})
        with httpx.Client(transport=httpx.MockTransport(quote)) as client:
            result=list(chain.Mainnet('solana',client,lambda _:None).prices())
        self.assertEqual(len(result),1)
        self.assertEqual(result[0][:2],('sol','1.125'))
        self.assertTrue(all(address(1) not in url for url in urls))


if __name__=='__main__':
    unittest.main(verbosity=2)
