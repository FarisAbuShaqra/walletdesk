"""Offline only. No private keys, real signatures, RPC, subprocesses or windows."""
import base64
import json
from contextlib import nullcontext
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, patch

import httpx

sys.path.append(str(Path(__file__).resolve().parent))
import grid
import test_web
import transfers as t
from local_store import Profiles, Rejected
from web_server import bind_local, create_app


def synthetic():
    for i in range(20,200):
        key = t.Pubkey.from_bytes(i.to_bytes(32,'little'))
        if key.is_on_curve():
            yield str(key)


A,B,C,D,E = list(synthetic())[:5]
SIG = base64.b64encode(bytes(64)).decode()


class Fake:
    def __init__(self):
        self.calls = []
        self.valid = True
        self.err = None
        self.status = None
        self.mint = t.MINT
        self.fee = 5000
        self.attempts = []
        self.dest = False
        self.decimals = 6
        self.program = t.TOKEN

    def asset(self, owner, amount):
        info = dict(mint=self.mint,owner=owner,state='initialized',
                    tokenAmount=dict(amount=str(amount),decimals=self.decimals))
        return dict(owner=str(self.program),data=dict(parsed=dict(type='account',info=info)))

    def info(self, key):
        if key==t.MINT:
            return dict(owner=str(self.program),data=dict(parsed=dict(type='mint',
                        info=dict(isInitialized=True,decimals=6))))
        if key in (A,B,C):
            return dict(owner=str(t.SYSTEM),executable=False,space=0,lamports=2000000000)
        if self.dest:
            return self.asset(B,0)

    def rpc(self, method, args):
        self.calls.append(method)
        if method=='getMultipleAccounts':
            return dict(value=[self.info(k) for k in args[0]])
        if method=='getMinimumBalanceForRentExemption':
            return 2039280 if args[0] else 890880
        if method=='getLatestBlockhash':
            return dict(value=dict(blockhash=str(t.Hash.default())))
        if method=='getFeeForMessage':
            return dict(value=self.fee)
        if method=='getTokenAccountsByOwner':
            assert args[1]=={'mint':t.MINT}
            return dict(value=[dict(pubkey=D,account=self.asset(A,400000)),
                               dict(pubkey=E,account=self.asset(A,600001))])
        if method=='simulateTransaction':
            assert args[1]['sigVerify'] is False
            self.simulated = args[0]
            return dict(value={'err':self.err})
        if method=='isBlockhashValid':
            return dict(value=self.valid)
        if method=='getSignatureStatuses':
            return dict(value=[self.status]*len(args[0]))
        raise AssertionError(method)

    def broadcast_once(self, tx):
        self.attempts.append(tx)
        raise TimeoutError


class Builder(unittest.TestCase):
    def test_port_conflict_fails_closed(self):
        sock = Mock()
        sock.bind.side_effect = OSError(10048,'busy')
        with self.assertRaisesRegex(SystemExit,'Port 3004 is occupied'):
            bind_local(sock)
        sock.bind.assert_called_once_with(('127.0.0.1',3004))

    def test_sol_exact_split_and_max(self):
        plan,_ = t.build(Fake(),A,'SOL',[dict(address=B),dict(address=C)],'1.000000001')
        self.assertEqual([i['amount'] for i in plan['items']],['0.500000001','0.5'])
        self.assertEqual(plan['fees'],'0.00001')
        rpc = Fake()
        plan,tx = t.build(rpc,A,'SOL',[dict(address=B)],'max',True)
        self.assertEqual(plan['total'],'1.999995')
        self.assertEqual(rpc.simulated,t.encoded(tx))
        self.assertEqual(tx.message.account_keys[0],t.wallet(A))
        self.assertEqual(int.from_bytes(tx.message.instructions[0].data[4:],'little'),1999995000)
        with self.assertRaises(Rejected):
            t.authenticated_transaction(tx,str(t.Signature.default()))

    def test_chen_mint_precision_rent_and_sources(self):
        rpc = Fake()
        for program in (t.TOKEN,t.TOKEN22):
            rpc.program = program
            rpc.dest = False
            plan,tx = t.build(rpc,A,'CHEN',[dict(address=B)],'max',True)
            self.assertEqual(plan['rent'],'0.00203928')
            self.assertEqual(plan['total'],'1.000001')
            ops = tx.message.instructions
            self.assertEqual(len(ops),3)
            self.assertEqual(tx.message.account_keys[ops[0].program_id_index],t.ATA)
            self.assertEqual(bytes(ops[0].data),bytes([1]))
            for op,n in zip(ops[1:],[600001,400000]):
                self.assertEqual(tx.message.account_keys[op.program_id_index],program)
                self.assertEqual(tx.message.account_keys[op.accounts[1]],t.CHEN)
                self.assertEqual(bytes(op.data),t.pack('<BQB',12,n,6))
            rpc.dest = True
            plan,tx = t.build(rpc,A,'CHEN',[dict(address=B)],'0.1',True)
            self.assertEqual(plan['rent'],'0')
            self.assertEqual(len(tx.message.instructions),1)

    def test_validation(self):
        for amount in ('0','-1','+1','01.2','2e-5','2.0000000001','nan','2','1.99999'):
            with self.assertRaises(Rejected):
                t.build(Fake(),A,'SOL',[dict(address=B)],amount)
        for dests in ([A],[B,B],[D],['a '*12],[t.MINT],[str(t.SYSTEM)]):
            with self.assertRaises(Rejected):
                t.build(Fake(),A,'SOL',[dict(address=d) for d in dests],'0.000001')
        for prop,value in [('mint',D),('program',t.SYSTEM),('decimals',8),('err',{'detail':'private'})]:
            rpc = Fake()
            setattr(rpc,prop,value)
            with self.assertRaises(Rejected) as e:
                t.build(rpc,A,'CHEN',[dict(address=B)],'0.1',True)
            self.assertNotIn('private',str(e.exception))

    def test_no_write_retries(self):
        record = Mock(return_value=httpx.Response(503))
        with httpx.Client(transport=httpx.MockTransport(record)) as client:
            rpc = t.PaymentRPC('solana',client)
            with self.assertRaises(httpx.HTTPError):
                rpc.broadcast_once(bytes(20))
        record.assert_called_once()
        data=json.loads(record.call_args.args[0].content)
        self.assertEqual(data['method'],'sendTransaction')
        self.assertEqual(data['params'][1]['maxRetries'],0)
        self.assertFalse(data['params'][1]['skipPreflight'])

    def test_preflight_ambiguity(self):
        for err,expected in [('AlreadyProcessed',t.Unavailable),('BlockhashNotFound',t.PreflightRejected)]:
            reply = dict(id=1,jsonrpc='2.0',error=dict(code=-32002,data=dict(err=err)))
            with httpx.Client(transport=httpx.MockTransport(lambda _:httpx.Response(200,json=reply))) as client:
                with self.assertRaises(expected):
                    t.PaymentRPC('solana',client).broadcast_once(bytes(20))


class Sessions(unittest.IsolatedAsyncioTestCase):
    post = test_web.LocalTests.post

    def setUp(self):
        test_web.LocalTests.setUp(self)
        self.db.add([A,B,C])
        self.rpc = Fake()
        self.pay = self.app.state.payments
        self.pay.factory = lambda provider:nullcontext(self.rpc)
        self.public = {k:v for k,v in self.headers.items() if k!='Authorization'}
        self.order = dict(ident=1,slot=1,previous=A,asset='SOL',total='1',
                          targets=[dict(address=B),dict(address=C)])

    async def ok(self, action, body=None, headers=None):
        response = await self.post(action,body,headers)
        self.assertEqual(response.status_code,200,response.text)
        return response.json()

    async def claim(self, ticket):
        code = ticket
        result = await self.ok('claim',code,self.public)
        self.assertEqual((await self.post('claim',code,self.public)).status_code,400)
        return {**self.public,'Authorization':'Bearer '+result['token']}

    async def begin(self):
        order = await self.ok('preview',self.order)
        self.plan = dict(id=order['id'])
        self.profiles.open.assert_not_called()
        ticket = await self.ok('start',self.plan)
        self.profiles.open.assert_called_once_with(1,'sign')
        self.assertEqual((await self.post('start',self.plan)).status_code,400)
        self.scoped = await self.claim(ticket)
        self.target = dict(address=A,position=0)
        self.assertEqual((await self.post('prepare',self.target,self.scoped)).status_code,400)
        await self.ok('connected',dict(address=A),self.scoped)

    async def prepared(self, signature=SIG):
        p = await self.ok('prepare',self.target,self.scoped)
        self.assertEqual(p['transaction'],self.rpc.simulated)
        check = dict(self.target,nonce=p['nonce'])
        await self.ok('check',check,self.scoped)
        return dict(check,signature=signature)

    async def test_recover_and_profile_registration(self):
        self.access.display=Mock()
        self.assertEqual(await self.ok('recover',headers=self.public),dict(ok=True))
        self.access.display.assert_called_once_with(self.access.code)
        profile=dict(slot=4,name='Test 4')
        await self.ok('setup',profile)
        self.profiles.open.assert_called_once_with(4,'setup')
        scoped = await self.claim(await self.ok('connect',profile))
        await self.ok('connected',dict(address=D),scoped)
        self.assertEqual(self.db.rows()[-1]['address'],D)
        self.assertEqual(self.db.rows()[-1]['name'],'Test 4')
        self.assertEqual((await self.post('connected',dict(address=E),scoped)).status_code,401)
        self.assertEqual((await self.post('connect',profile)).status_code,400)

    async def test_separation_expiry_and_revocation(self):
        for action in ('preview','connect','start','setup','history','resume','cancel','check','submit','prepare'):
            self.assertEqual((await self.post(action,{},self.public)).status_code,401)
        for kwargs in (dict(slot=2),dict(targets=[dict(address=B),dict(address=D)]),dict(asset='OTHER')):
            self.assertEqual((await self.post('preview',{**self.order,**kwargs})).status_code,400)
        ticket = await self.ok('connect',dict(slot=1,previous=A))
        self.pay.codes[ticket['code']]['until']=0
        self.assertEqual((await self.post('claim',ticket,self.public)).status_code,400)
        self.profiles.open.reset_mock()
        await self.begin()
        for action in ('state','setup','open','history','remove','connect','settings','resume','reconcile'):
            self.assertEqual((await self.post(action,{},self.scoped)).status_code,401)
        self.assertEqual((await self.post('prepare',self.target)).status_code,401)
        self.assertEqual((await self.post('resume',self.plan)).status_code,400)
        await self.ok('invalidate',dict(reason='cancel'),self.scoped)
        new = await self.claim(await self.ok('resume',self.plan))
        self.assertEqual((await self.post('progress',{},self.scoped)).status_code,401)
        await self.ok('disconnect')
        self.assertEqual((await self.post('connected',dict(address=A),new)).status_code,401)

    async def test_simulation_and_submit_checks(self):
        await self.begin()
        for prop,value in [('fee',6000),('err','failure')]:
            old = getattr(self.rpc,prop)
            setattr(self.rpc,prop,value)
            self.assertEqual((await self.post('prepare',self.target,self.scoped)).status_code,400)
            setattr(self.rpc,prop,old)
        body = await self.prepared()
        self.assertEqual((await self.post('submit',body,self.scoped)).status_code,400)
        with patch('handoff.authenticated_transaction'):
            body = await self.prepared()
            self.rpc.valid=False
            self.assertEqual((await self.post('submit',body,self.scoped)).status_code,400)
            self.rpc.valid=True
            body = await self.prepared()
            entry = self.pay.sessions[self.scoped['Authorization']]
            entry['prepared'] = (*entry['prepared'][:3],0)
            self.assertEqual((await self.post('submit',body,self.scoped)).status_code,400)
            body = await self.prepared()
            self.db.edit(1,A,A,'Moved',9,False)
            self.assertEqual((await self.post('submit',body,self.scoped)).status_code,400)
        self.assertFalse(self.rpc.attempts)

    async def test_lost_response_restart_and_retry(self):
        await self.begin()
        body = await self.prepared()
        with patch('handoff.authenticated_transaction',return_value=object()):
            result = await self.ok('submit',body,self.scoped)
            self.assertEqual(result['items'][0]['status'],'pending')
            self.assertEqual((await self.post('submit',body,self.scoped)).status_code,400)
            self.assertEqual((await self.post('cancel',self.plan)).status_code,400)
            self.assertEqual(len(self.rpc.attempts),1)
            # Recreate service over the same registry. Only durable attempts survive.
            self.app=create_app(self.db,self.profiles,self.access)
            self.pay=self.app.state.payments
            self.pay.factory=lambda _:nullcontext(self.rpc)
            self.assertEqual(len(self.db.rows()),3)
            await self.ok('reconcile')
            self.scoped=await self.claim(await self.ok('resume',self.plan))
            await self.ok('connected',dict(address=A),self.scoped)
            for status in (dict(confirmationStatus='confirmed',err=None),
                           dict(confirmationStatus='finalized',err=False)):
                self.rpc.status=status
                self.pay.next_check=0
                progress=await self.ok('progress',headers=self.scoped)
                self.assertEqual(progress['items'][0]['status'],'pending')
            self.assertEqual((await self.post('prepare',self.target,self.scoped)).status_code,400)
            self.rpc.status=dict(confirmationStatus='finalized',err={'InstructionError':1})
            self.pay.next_check=0
            await self.ok('reconcile')
            self.assertEqual((await self.ok('history'))[0]['items'][0]['status'],'failed')
            self.assertEqual((await self.post('submit',await self.prepared(),self.scoped)).status_code,400)
            for n in (0,1):
                self.target['position']=n
                body=await self.prepared(base64.b64encode(bytes([n+1])*64).decode())
                await self.ok('submit',body,self.scoped)
                self.rpc.status=dict(confirmationStatus='finalized',err=None)
                self.db.next_auto=99999
                await self.ok('reconcile')
                self.assertEqual(self.db.next_auto,0)
                self.assertEqual((await self.post('prepare',self.target,self.scoped)).status_code,400)
            self.assertEqual(len(self.rpc.attempts),3)
            result=(await self.ok('history'))[0]
            self.assertFalse(result['active'])
            self.assertEqual(len(result['items'][0]['attempts']),2)
            self.assertEqual([i['status'] for i in result['items']],['confirmed','confirmed'])

    async def test_cancel_and_fresh_review(self):
        await self.begin()
        self.assertEqual((await self.post('preview',self.order)).status_code,400)
        body = await self.prepared()
        await self.ok('cancel',self.plan)
        self.assertEqual((await self.post('submit',body,self.scoped)).status_code,401)
        self.assertFalse(self.rpc.attempts)

    @patch.object(grid,'claim_launcher',return_value=object())
    def test_fixed_profile_destinations(self,claim):
        p=Profiles()
        found=grid.WindowMap()
        p.discover=Mock(return_value=found)
        with patch.multiple(grid,starting={},slots=(7,),base=self.root,chrome=self.root/'chrome.exe',
                            u=Mock(),create=True),patch.object(grid,'size',return_value=(800,600)), \
                patch('subprocess.Popen') as spawn,patch.object(grid,'current',return_value=True):
            p.open(7,'setup')
            self.assertEqual(spawn.call_args.args[0][-1],grid.STORE)
            found.add(7,30,123)
            for purpose in ('connect','sign'):
                p.next_open=0
                p.open(7,purpose)
                args=spawn.call_args.args[0]
                self.assertNotIn('--new-window',args)
                self.assertEqual(args[-1],f'http://127.0.0.1:3004/#handoff/7/{purpose}')
                self.assertEqual(args[2],'--user-data-dir='+str(self.root/'Slot07'))
                self.assertNotIn('shell',spawn.call_args.kwargs)
            claim.assert_called_once_with()


if __name__=='__main__':
    unittest.main(verbosity=2)
