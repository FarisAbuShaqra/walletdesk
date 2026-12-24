"""Synthetic two-profile rehearsals. Run through offline_tests.py with transport guards."""
import asyncio
from contextlib import nullcontext
from pathlib import Path
import secrets
import time
import unittest
from unittest.mock import Mock, patch

import httpx

import chain
import grid
import test_transfers as fixtures
import test_web
import transfers as tx
from local_store import Profiles, Registry, Rejected
from web_server import Access, create_app

A,B,C,D = fixtures.A,fixtures.B,fixtures.C,fixtures.D


class Clock:
    now = 1000
    def __call__(self):
        return self.now


class Rehearsal(unittest.IsolatedAsyncioTestCase):
    post = test_web.LocalTests.post
    ok = fixtures.Sessions.ok
    claim = fixtures.Sessions.claim

    def setUp(self):
        test_web.LocalTests.setUp(self)
        self.public = {k:v for k,v in self.headers.items() if k!='Authorization'}
        self.clock = Clock()
        self.rpc = fixtures.Fake()
        self.install()
        self.opened = []
        def open_fake(slot,purpose='open'):
            self.opened.append((slot,purpose))
            (self.root/f'Slot{slot:02d}').mkdir(exist_ok=True)
            return 'Synthetic profile'
        self.profiles.open.side_effect = open_fake
        self.profiles.status.side_effect = lambda slots:{s:'Configured' for s in slots}

    def install(self):
        self.pay = self.app.state.payments
        self.pay.clock = self.clock
        self.pay.factory = lambda _:nullcontext(self.rpc)
        # State polling normally queues a worker after a new mapping. Run it
        # synchronously here, always against a synthetic empty-account adapter.
        rpc=Mock()
        rpc.balances.side_effect=lambda addresses:[(addr,'0','0') for addr in addresses]
        rpc.prices.return_value=[]
        self.db.factory=lambda *_:rpc
        self.db.refresh=lambda: self.db._worker([r['address'] for r in self.db.rows()],
                                                self.db.settings(),self.db.generation)

    async def register(self,slot,address):
        ticket = await self.ok('connect',dict(slot=slot,name=f'Test {slot}'))
        scoped = await self.claim(ticket)
        await self.ok('connected',dict(address=address),scoped)
        return scoped

    def mappings(self):
        return [(row['slot'],row['address'],row['name']) for row in self.db.rows()]

    async def test_connect_persist_restart_and_request_only_a(self):
        await self.register(1,A)
        await self.register(2,B)
        self.assertEqual(self.opened,[(1,'connect'),(2,'connect')])
        self.assertEqual([r['check'] for r in (await self.ok('state'))['wallets']],['saved','saved'])
        self.db.db.close()
        self.db = Registry(self.root)
        self.addCleanup(self.db.db.close)
        self.access = Access(lambda _:None)
        self.app = create_app(self.db,self.profiles,self.access)
        self.install()
        self.assertEqual((await self.post('state')).status_code,401)
        self.headers['Authorization']='Bearer '+self.access.pair(self.access.code)
        self.assertEqual(self.mappings(),[(1,A,'Test 1'),(2,B,'Test 2')])
        self.assertNotIn('check',(await self.ok('state'))['wallets'][0])
        active = await self.ok('connect',dict(slot=2,previous=B))
        self.opened.clear()
        await self.ok('open',dict(ident=1,previous=A,slot=1,confirm='open-profile'))
        self.assertEqual(self.opened,[(1,'open')])
        await self.ok('connected',dict(address=B),await self.claim(active))
        self.assertEqual((await self.ok('state'))['wallets'][1]['check'],'match')
        self.clock.now+=301
        self.assertNotIn('check',(await self.ok('state'))['wallets'][1])

    async def test_reverse_redemption_and_slot_purpose_scope(self):
        a = await self.ok('connect',dict(slot=1,name='North'))
        b = await self.ok('connect',dict(slot=2,name='South'))
        for bad in [dict(a,slot=2),dict(b,purpose='sign')]:
            self.assertEqual((await self.post('claim',bad,self.public)).status_code,400)
        for ticket,address in [(b,B),(a,A)]:
            scoped = await self.claim(ticket)
            self.assertEqual((await self.post('prepare',dict(address=address,position=0),scoped)).status_code,400)
            await self.ok('connected',dict(address=address),scoped)
            self.assertEqual((await self.post('connected',dict(address=address),scoped)).status_code,401)
        self.assertEqual(self.mappings(),[(1,A,'North'),(2,B,'South')])

    async def test_wrong_account_is_terminal_and_other_slot_survives(self):
        await self.register(1,A)
        a = await self.ok('connect',dict(slot=1,previous=A))
        b = await self.ok('connect',dict(slot=2))
        denied = await self.post('connected',dict(address=A),await self.claim(b))
        self.assertIn('Duplicate',denied.json()['error'])
        await self.register(2,B)
        for wrong in (A,C):
            s = await self.claim(await self.ok('connect',dict(slot=2,previous=B)))
            denied = await self.post('connected',dict(address=wrong),s)
            self.assertIn('mismatch',denied.json()['error'])
            self.assertEqual((await self.post('connected',dict(address=B),s)).status_code,401)
        self.assertEqual((await self.ok('state'))['wallets'][1]['check'],'mismatch')
        await self.ok('connected',dict(address=A),await self.claim(a))
        self.assertEqual(self.mappings(),[(1,A,'Test 1'),(2,B,'Test 2')])
        self.assertFalse(self.rpc.calls)

    async def test_simultaneous_launch_claim_cancel_and_expiry(self):
        calls = await asyncio.gather(*(self.post('connect',dict(slot=1)) for _ in range(2)))
        self.assertEqual(sorted(r.status_code for r in calls),[200,400])
        self.assertEqual(len(self.opened),1)
        ticket = next(r.json() for r in calls if r.status_code==200)
        results = await asyncio.gather(*(self.post('claim',ticket,self.public) for _ in range(2)))
        self.assertEqual(sorted(r.status_code for r in results),[200,400])
        auth = {**self.public,'Authorization':'Bearer '+next(r.json()['token'] for r in results if r.status_code==200)}
        active=(await self.ok('state'))['handoffs']['1']
        self.assertNotIn('code',active)
        await self.ok('end',dict(id=active['id']))
        self.assertEqual((await self.post('connected',dict(address=A),auth)).status_code,401)
        ticket = await self.ok('connect',dict(slot=1))
        self.clock.now+=180
        self.assertEqual((await self.post('claim',ticket,self.public)).status_code,400)
        auth = await self.claim(await self.ok('connect',dict(slot=2)))
        self.clock.now+=600
        self.assertEqual((await self.post('connected',dict(address=B),auth)).status_code,401)
        self.assertFalse(self.mappings())

    async def test_claim_throttle_and_cross_origin(self):
        ticket=await self.ok('connect',dict(slot=1))
        for changes in ({'Origin':'https://outside.invalid'},{'Host':'outside.invalid:3004'},
                        {'Origin':'http://localhost:3004'},{'Sec-Fetch-Site':'cross-site'}):
            h={**self.public,**changes}
            for route in ('recover','claim'):
                self.assertEqual((await self.post(route,ticket if route=='claim' else {},h)).status_code,403)
        for _ in range(10):
            self.assertEqual((await self.post('claim',dict(ticket,slot=2),self.public)).status_code,400)
        self.assertIn('Too many',(await self.post('claim',ticket,self.public)).json()['error'])
        self.clock.now+=61
        await self.ok('claim',ticket,self.public)
        self.assertFalse(self.mappings())

    async def test_profile_failure_and_conflicts(self):
        self.db.add([A])
        for action in ('setup','connect'):
            for body in [dict(slot=1),dict(slot=2,executable='bad'),dict(slot=2,url='bad'),dict(slot=True)]:
                self.assertEqual((await self.post(action,body)).status_code,400)
        self.profiles.open.assert_not_called()
        self.profiles.open.side_effect=OSError('hidden')
        response=await self.post('connect',dict(slot=2))
        self.assertEqual(response.status_code,503)
        self.assertNotIn('hidden',response.text)
        self.assertFalse(self.pay.active())
        self.assertEqual(len(self.mappings()),1)

    async def test_repeated_headers_and_session_recovery(self):
        for name,value in [('authorization',self.headers['Authorization']),('origin',self.headers['Origin']),
                           ('x-walletdesk','1'),('content-type','application/json')]:
            headers=[*self.headers.items(),(name,value)]
            if name=='content-type':
                headers.append((name,value))
            self.assertEqual((await self.post('connect',dict(slot=2),headers)).status_code,403)
        self.assertFalse(self.opened)
        self.access.display=Mock()
        for _ in range(2):
            self.assertEqual(await self.ok('recover',headers=self.public),{'ok':True})
        self.access.display.assert_called_once_with(self.access.code)
        self.assertEqual((await self.post('state',headers=self.public)).status_code,401)

    async def test_both_closed_empty_and_rejected_before_signing(self):
        await self.register(1,A)
        await self.register(2,B)
        self.opened.clear()
        self.assertEqual(await self.ok('profiles'),{'1':'Configured','2':'Configured'})
        self.db.configure('solana',60,False)
        rpc=Mock()
        rpc.balances.return_value=[(A,'0','0'),(B,'0','0')]
        self.db.factory=lambda *_:rpc
        self.assertEqual((await self.ok('state'))['counts']['empty'],2)
        rpc.balances.assert_called_once_with([A,B])
        self.rpc.info=lambda key:None
        review=dict(ident=1,slot=1,previous=A,asset='SOL',total='0.001',targets=[dict(address=B)])
        response=await self.post('preview',review)
        self.assertIn('Insufficient SOL',response.json()['error'])
        self.assertEqual(self.rpc.calls,['getMultipleAccounts'])
        self.assertFalse(self.opened or self.rpc.attempts or self.pay.active() or await self.ok('history'))

    async def test_profile_02_retries_after_other_launcher_exits(self):
        # Exercise the real Windows handle lifetime with an isolated test name.
        name='Local\\WalletDesk.Test.'+secrets.token_hex(16)
        reserve=lambda: grid._reserve_launcher(name)
        first,second=Profiles(),Profiles()
        first._open_locked=Mock(return_value='Synthetic first launcher')
        second.discover=Mock(return_value=grid.WindowMap())
        self.pay.profiles=second
        self.addCleanup(first.close)
        self.addCleanup(second.close)
        with patch.object(grid,'claim_launcher',side_effect=reserve), \
                patch.multiple(grid,starting={},slots=(2,),base=self.root,
                               chrome=self.root/'chrome.exe',create=True), \
                patch.object(grid,'size',return_value=(800,600)),patch('subprocess.Popen') as spawn:
            first.open(1,'connect')
            for _ in range(3):
                second.next_open=0
                response=await self.post('setup',dict(slot=2))
                self.assertEqual(response.status_code,400)
                self.assertIn('web server or desktop',response.json()['error'])
            second.discover.assert_not_called()
            spawn.assert_not_called()
            first.close()
            first.close()
            second.next_open=0
            await self.ok('setup',dict(slot=2))
            spawn.assert_called_once()
            self.assertEqual(spawn.call_args.args[0][2],'--user-data-dir='+str(self.root/'Slot02'))
            self.assertEqual(spawn.call_args.args[0][-1],grid.STORE)
            with self.assertRaises(grid.LauncherBusy):
                reserve()
            second.close()
            grid.close_launcher(reserve())

    async def test_windows_permission_error_does_not_implicate_desktop(self):
        adapter=Profiles()
        adapter.discover=Mock()
        self.pay.profiles=adapter
        with patch.object(grid,'claim_launcher',side_effect=PermissionError('hidden path')):
            denied=await self.post('setup',dict(slot=2))
        self.assertEqual(denied.status_code,400)
        self.assertIn('permissions',denied.json()['error'])
        self.assertNotIn('desktop',denied.text)
        self.assertNotIn('hidden path',denied.text)
        adapter.discover.assert_not_called()

    def test_only_failed_initial_launch_releases_reservation(self):
        name='Local\\WalletDesk.Test.'+secrets.token_hex(16)
        reserve=lambda: grid._reserve_launcher(name)
        p=Profiles()
        self.addCleanup(p.close)
        p._open_locked=Mock(side_effect=[OSError,'Synthetic launch',Rejected('Busy')])
        with patch.object(grid,'claim_launcher',side_effect=reserve) as claim:
            with self.assertRaises(OSError):
                p.open(2,'setup')
            grid.close_launcher(reserve())
            p.next_open=0
            self.assertEqual(p.open(2,'setup'),'Synthetic launch')
            p.next_open=0
            with self.assertRaises(Rejected):
                p.open(3,'setup')
            with self.assertRaises(grid.LauncherBusy):
                reserve()
            self.assertEqual(claim.call_count,2)
            p.close()
            grid.close_launcher(reserve())

    @patch.object(grid,'close_launcher')
    @patch.object(grid,'claim_launcher',return_value=object())
    def test_occupied_or_ambiguous_setup_never_launches(self,claim,close):
        p=Profiles()
        found=grid.WindowMap()
        found.configured.add(2)
        p.discover=Mock(return_value=found)
        with patch('subprocess.Popen') as spawn, patch.object(grid,'u',Mock(),create=True):
            with self.assertRaises(Rejected):p.open(2,'setup')
            found.add(2,44,4)
            found.add(2,45,4)
            p.next_open=0
            with self.assertRaises(Rejected):p.open(2,'connect')
            spawn.assert_not_called()
            grid.u.SetForegroundWindow.assert_not_called()
            self.assertEqual(claim.call_count,2)
            self.assertEqual(close.call_count,2)


class Reviews(unittest.IsolatedAsyncioTestCase):
    setUp=fixtures.Sessions.setUp
    post=fixtures.Sessions.post
    ok=fixtures.Sessions.ok
    claim=fixtures.Sessions.claim
    begin=fixtures.Sessions.begin
    prepared=fixtures.Sessions.prepared

    async def test_disconnect_or_wrong_sender_during_review(self):
        await self.begin()
        for reason in ('disconnect','mismatch'):
            body=await self.prepared()
            if reason=='disconnect':
                await self.ok('invalidate',dict(reason=reason),self.scoped)
            else:
                self.assertEqual((await self.post('submit',dict(body,address=B),self.scoped)).status_code,400)
            self.assertEqual((await self.post('submit',body,self.scoped)).status_code,401)
            self.scoped=await self.claim(await self.ok('resume',self.plan))
            await self.ok('connected',dict(address=A),self.scoped)
        self.assertFalse(self.rpc.attempts)

    async def test_cancelled_review_and_expired_blockhash(self):
        await self.begin()
        body=await self.prepared()
        check={k:v for k,v in body.items() if k!='signature'}
        await self.ok('discard',check,self.scoped)
        self.assertEqual((await self.post('submit',body,self.scoped)).status_code,400)
        new=await self.ok('prepare',self.target,self.scoped)
        self.rpc.valid=False
        self.assertEqual((await self.post('check',dict(self.target,nonce=new['nonce']),self.scoped)).status_code,400)
        self.assertFalse(self.rpc.attempts)

    async def test_concurrent_submit_and_read_only_recheck(self):
        await self.begin()
        body=await self.prepared()
        with patch('handoff.authenticated_transaction',return_value=object()):
            responses=await asyncio.gather(*(self.post('submit',body,self.scoped) for _ in range(2)))
        self.assertEqual(sorted(r.status_code for r in responses),[200,400])
        for _ in range(2):
            self.pay.next_check=0
            await self.ok('reconcile')
        self.assertEqual(self.rpc.calls.count('getSignatureStatuses'),2)
        self.assertEqual(len(self.rpc.attempts),1)
        self.assertEqual([i['status'] for i in (await self.ok('history'))[0]['items']],['pending','ready'])

    async def test_preview_expiry_and_changed_mapping(self):
        self.pay.clock=Clock()
        preview=await self.ok('preview',self.order)
        self.pay.clock.now+=181
        self.assertEqual((await self.post('start',dict(id=preview['id']))).status_code,400)
        await self.begin()
        body=await self.prepared()
        await self.ok('edit',dict(ident=1,previous=A,address=D,name='Replacement',slot=1,verified=False))
        self.assertEqual((await self.post('submit',body,self.scoped)).status_code,401)

        self.assertFalse(self.rpc.attempts)

    async def test_fee_changes_before_phantom_and_replayed_check(self):
        await self.begin()
        prepared=await self.ok('prepare',self.target,self.scoped)
        check=dict(self.target,nonce=prepared['nonce'])
        self.rpc.fee+=1
        self.assertEqual((await self.post('check',check,self.scoped)).status_code,400)
        self.assertEqual((await self.post('submit',dict(check,signature=fixtures.SIG),self.scoped)).status_code,400)
        self.rpc.fee-=1
        body=await self.prepared()
        self.assertEqual((await self.post('check',dict(self.target,nonce=body['nonce']),self.scoped)).status_code,400)
        self.assertFalse(self.rpc.attempts)

    async def test_incomplete_or_conflicting_confirmation_stays_locked(self):
        await self.begin()
        with patch('handoff.authenticated_transaction',return_value=object()):
            await self.ok('submit',await self.prepared(),self.scoped)
        success=dict(confirmationStatus='finalized',err=None)
        for values in ([],[success,None],[dict(success,status={'Err':'unexpected'})]):
            self.pay.next_check=0
            with patch.object(self.rpc,'rpc',return_value=dict(value=values)):
                await self.ok('reconcile')
            self.assertEqual((await self.ok('history'))[0]['items'][0]['status'],'pending')
        self.assertEqual(len(self.rpc.attempts),1)

    async def test_source_share_is_protected_during_resimulation(self):
        self.order.update(asset='CHEN',keep=True,total='0.9')
        await self.begin()
        original=self.rpc.asset
        self.rpc.asset=lambda owner,n:original(owner,n//2)
        response=await self.post('prepare',self.target,self.scoped)
        self.assertIn('Source share',response.json()['error'])
        self.assertFalse(self.rpc.attempts)

    async def test_reopen_journal_after_lost_response_with_new_dashboard(self):
        await self.begin()
        body=await self.prepared()
        with patch('handoff.authenticated_transaction',return_value=object()):
            await self.ok('submit',body,self.scoped)
        self.db.db.close()
        self.db=Registry(self.root)
        self.addCleanup(self.db.db.close)
        self.access=Access(lambda _:None)
        self.app=create_app(self.db,self.profiles,self.access)
        self.app.state.payments.factory=lambda _:nullcontext(self.rpc)
        self.headers['Authorization']='Bearer '+self.access.pair(self.access.code)
        self.assertEqual((await self.post('submit',body,self.scoped)).status_code,401)
        self.assertEqual((await self.post('preview',self.order)).status_code,400)
        self.rpc.status=dict(confirmationStatus='finalized',err=None,status={'Ok':None})
        await self.ok('reconcile')
        plan=(await self.ok('history'))[0]
        self.assertEqual([i['status'] for i in plan['items']],['confirmed','ready'])
        fresh=await self.claim(await self.ok('resume',self.plan))
        await self.ok('connected',dict(address=A),fresh)
        self.assertEqual((await self.post('prepare',self.target,fresh)).status_code,400)
        await self.ok('prepare',dict(address=A,position=1),fresh)
        self.assertEqual(len(self.rpc.attempts),1)

class Values(unittest.TestCase):
    def test_chen_distribution_conserves_every_unit(self):
        recipients=list(fixtures.synthetic())[5:23]
        self.assertEqual(len(set(recipients)),18)
        self.assertNotIn(A,recipients)
        targets=[dict(address=v) for v in recipients]
        rpc=fixtures.Fake()
        original=rpc.asset
        rpc.asset=lambda owner,n:original(owner,200000000000)
        plan,_=tx.build(rpc,A,'CHEN',targets,'322000')
        self.assertEqual(plan['total'],'322000')
        self.assertEqual([i['amount'] for i in plan['items']],['17888.888889']*16+['17888.888888']*2)
        split,_=tx.build(rpc,A,'CHEN',targets[:-1],'322000',keep=True)
        self.assertEqual(split['retained'],'17888.888888')
        self.assertEqual(split['total'],'304111.111112')
        self.assertEqual(split['allocated'],'322000')
        self.assertEqual(len(split['items']),17)
        for n in (2,3,7,18):
            for total in ('0.000019','13.000002','321999.999999'):
                amounts=tx.allocate([None]*n,total,400000000000,6)
                self.assertEqual(sum(amounts),tx.units(total,6))
                self.assertLessEqual(max(amounts)-min(amounts),1)
                self.assertEqual(amounts,sorted(amounts,reverse=True))
        with self.assertRaises(Rejected):tx.allocate([None]*18,'0.000017',100,6)
        with self.assertRaises(Rejected):tx.build(rpc,A,'CHEN',targets+[dict(address=A)],'322000')
        with self.assertRaises(Rejected):tx.build(rpc,A,'CHEN',targets*2,'322000')

    def test_mint_binding_ownership_precision_and_reserves(self):
        expected='88b1ZAR9286M7EdZsM5excgt42jbw8EArVLnupDyeyww'
        self.assertEqual(chain.MINT,expected)
        self.assertIn("const mint='"+expected+"'",(Path(__file__).parent/'web'/'payments.tsx').read_text(encoding='utf8'))
        rpc=fixtures.Fake()
        original=rpc.asset
        rpc.asset=lambda owner,n:original(B,n)
        with self.assertRaises(Rejected):tx.build(rpc,A,'CHEN',[dict(address=B)],'0.1')
        rpc.asset=original
        with self.assertRaises(Rejected):tx.build(rpc,A,'CHEN',[dict(address=B)],'0.0000001')
        info=rpc.info
        rpc.info=lambda k:dict(info(k),lamports=2000000) if k==A else info(k)
        with self.assertRaises(Rejected):tx.build(rpc,A,'CHEN',[dict(address=B)],'0.1')

    def test_missing_stale_or_nonmatching_quotes(self):
        now=int(time.time())
        for payload in ({},{A:dict(usd=2,last_updated_at=now)},
                        {chain.MINT:dict(usd=1,last_updated_at=now-181)},
                        {chain.MINT:dict(usd=0,last_updated_at=now)},None):
            def handler(req):
                if 'token_price' in str(req.url):
                    self.assertEqual(req.url.params['contract_addresses'],chain.MINT)
                    return httpx.Response(403) if payload is None else httpx.Response(200,json=payload)
                return httpx.Response(200,json={'solana':dict(usd=10,last_updated_at=now)})
            with httpx.Client(transport=httpx.MockTransport(handler)) as client:
                prices=list(chain.Mainnet('solana',client,lambda _:None).prices())
            self.assertEqual(prices,[('sol','10',now)])
        rows=[dict(sol='2',chen='4',sol_at=now,chen_at=now)]
        state=chain.portfolio(rows,{'sol':('10',now)},now,60,now,0)
        self.assertIsNone(state['usd'])
        self.assertEqual(state['partial'],'20')

    def test_one_stale_or_unknown_balance_hides_shares(self):
        for stamp in (None,1):
            rows=[dict(sol='1',chen='2',sol_at=500,chen_at=500),
                  dict(sol='0',chen='0',sol_at=500,chen_at=stamp)]
            state=chain.portfolio(rows,{'chen':('1',500),'sol':('2',500)},500,60,500,0)
            self.assertIsNone(state['usd'])
            self.assertIsNone(state['chen'])
            self.assertEqual(state['sol'],'1')
            self.assertEqual(state['counts'],dict(funded=1,empty=0,unknown=1))
            self.assertTrue(all(r['share'] is None for r in rows))
