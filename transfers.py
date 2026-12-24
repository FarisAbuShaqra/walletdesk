"""Server-authored SOL and CHEN instructions. No private keys or local signer."""
import base64
import re
from contextlib import contextmanager
from struct import pack

import httpx
from solders.hash import Hash
from solders.instruction import AccountMeta, Instruction
from solders.message import Message
from solders.pubkey import Pubkey
from solders.signature import Signature
from solders.system_program import transfer, TransferParams
from solders.token import ID as TOKEN
from solders.token.associated import get_associated_token_address
from solders.transaction import Transaction

from chain import Mainnet, MINT, GENESIS, Unavailable, public_address, uint
from local_store import Rejected

SYSTEM = Pubkey.default()
CHEN = Pubkey.from_string(MINT)
TOKEN22 = Pubkey.from_string('TokenzQdBNbLqP5VEhdkAS6EPFLC1PHnBqCXEpPxuEb')
ATA = Pubkey.from_string('ATokenGPvbdGVxr1b2hvZbsiqW5xWH25efTNsLJA8knL')
FINAL = {'commitment':'finalized'}
WIRE = {'encoding':'base64','commitment':'confirmed'}


def require(condition, message):
    if not condition:
        raise Rejected(message)


def wallet(value):
    require(public_address(value),'Invalid public address.')
    key = Pubkey.from_string(value)
    require(key != SYSTEM and key.is_on_curve() and key not in (CHEN, TOKEN, TOKEN22, ATA),
            'Use a regular Solana wallet address, not a program, mint or PDA.')
    return key


def units(value, decimals):
    require(isinstance(value,str) and re.fullmatch(r'(0|[1-9][0-9]{0,19})(\.[0-9]+)?',value),
            'Enter a positive plain decimal amount.')
    whole,_,fraction = value.partition('.')
    require(len(fraction)<=decimals,f'Amount exceeds the {decimals} decimal places allowed.')
    n = int(whole+fraction.ljust(decimals,'0'))
    require(0<n<2**64,'Amount must be positive and within the asset range.')
    return n


def display(n, decimals=9):
    if not decimals:
        return str(n)
    a,b = divmod(n,10**decimals)
    return f'{a}.{b:0{decimals}d}'.rstrip('0').rstrip('.')


def encoded(obj):
    return base64.b64encode(bytes(obj)).decode('ascii')


def allocate(amounts, total, available, decimals):
    require(available>0,'Insufficient spendable balance after network costs.')
    if total is None:
        amounts = [units(v,decimals) for v in amounts]
    else:
        require(all(v is None for v in amounts),'Choose either equal or custom amounts.')
        n = available if total=='max' else units(total,decimals)
        q,r = divmod(n,len(amounts))
        require(q>0,'Not enough base units for every recipient.')
        amounts = [q+(i<r) for i in range(len(amounts))]
    require(sum(amounts)<=available,'Insufficient spendable balance including costs.')
    return amounts


def accounts(rpc, keys):
    result = {}
    for i in range(0,len(keys),100):
        group = keys[i:i+100]
        data = rpc.rpc('getMultipleAccounts',[[str(k) for k in group],dict(FINAL,encoding='jsonParsed')])
        result.update(zip(group,data['value'],strict=True))
    return result


def native(info):
    if info is None:
        return 0
    require(info['owner']==str(SYSTEM) and not info['executable'] and info['space']==0,
            'Expected a plain SOL wallet. Check the destination address.')
    return uint(info['lamports'])


def mint(info):
    require(info is not None,'CHEN mint unavailable.')
    program = Pubkey.from_string(info['owner'])
    parsed = info['data']['parsed']
    state = parsed['info']
    require(program in (TOKEN,TOKEN22) and parsed['type']=='mint' and state['isInitialized'] is True,
            'CHEN mint or token program is unavailable.')
    require(all(e['extension'] in ('metadataPointer','tokenMetadata','mintCloseAuthority')
                for e in state.get('extensions',[])), 'Unsupported CHEN mint extension. Transfer blocked.')
    decimals = uint(state['decimals'])
    require(decimals<=18,'Unsupported CHEN precision.')
    return program,decimals


def token_amount(account, owner, program, decimals):
    parsed = account['data']['parsed']
    state = parsed['info']
    balance = state['tokenAmount']
    require(account['owner']==str(program) and parsed['type']=='account' and
            state['owner']==str(owner) and state['mint']==MINT and state['state']=='initialized'
            and type(balance['decimals']) is int and balance['decimals']==decimals
            and re.fullmatch('[0-9]{1,20}',balance['amount']),
            'CHEN account ownership, status, mint or decimals do not match.')
    return uint(int(balance['amount']))


def token_instructions(sender, recipient, amount, sources, program, decimals, create):
    dest = get_associated_token_address(recipient,CHEN,program)
    items = []
    if create:
        # SPL Associated Token Program CreateIdempotent.
        items.append(Instruction(ATA,bytes([1]),[
            AccountMeta(sender,True,True),AccountMeta(dest,False,True),
            AccountMeta(recipient,False,False),AccountMeta(CHEN,False,False),
            AccountMeta(SYSTEM,False,False),AccountMeta(program,False,False)]))
    for source,available in sources:
        part = min(amount,available)
        if part:
            # SPL Token TransferChecked, exact u64 base units and on-chain mint decimals.
            items.append(Instruction(program,pack('<BQB',12,part,decimals),[
                AccountMeta(source,False,True),AccountMeta(CHEN,False,False),
                AccountMeta(dest,False,True),AccountMeta(sender,True,False)]))
            amount -= part
        if not amount:
            break
    require(not amount,'Insufficient CHEN across spendable accounts.')
    return items


def fee_for(rpc, message):
    fee = rpc.rpc('getFeeForMessage',[encoded(message),{'commitment':'confirmed'}])['value']
    require(fee is not None,'Fee quote expired. Review again.')
    return uint(fee)


def build(rpc, source, asset, targets, total, simulate=False, keep=False):
    """Preview a split or rebuild one exact transfer immediately before approval."""
    sender = wallet(source)
    recipients = [wallet(t['address']) for t in targets]
    require(recipients and sender not in recipients and len(set(recipients))==len(recipients),
            'Remove self-transfers and duplicate recipients.')
    require(asset in ('SOL','CHEN'),'Unsupported asset.')
    require(not keep or (asset=='CHEN' and total is not None and not simulate),
            'Keeping a source share requires an equal CHEN split.')
    info = accounts(rpc,[sender,*recipients]+([CHEN] if asset=='CHEN' else []))
    lamports = native(info[sender])
    require(lamports>0,'Insufficient SOL. The sender has no SOL for the transfer or network fee.')
    for key in recipients:
        native(info[key])
    minimum = uint(rpc.rpc('getMinimumBalanceForRentExemption',[0,FINAL]))
    require(minimum>0,'Missing SOL minimum balance estimate.')
    rents = [0]*len(recipients)
    decimals = 9
    funds = lamports
    if asset=='CHEN':
        program,decimals = mint(info[CHEN])
        raw = rpc.rpc('getTokenAccountsByOwner',[source,{'mint':MINT},dict(FINAL,encoding='jsonParsed')])
        sources = [(Pubkey.from_string(x['pubkey']),token_amount(x['account'],sender,program,decimals))
                   for x in raw['value']]
        require(len(set(k for k,_ in sources))==len(sources),'Duplicate source token account.')
        sources.sort(key=lambda pair:pair[1],reverse=True)
        funds = uint(sum(v for _,v in sources))
        atas = [get_associated_token_address(key,CHEN,program) for key in recipients]
        require(not set(atas).intersection(k for k,_ in sources),'Conflicting token accounts.')
        existing = accounts(rpc,atas)
        size = 165 if program==TOKEN else 170
        rent = uint(rpc.rpc('getMinimumBalanceForRentExemption',[size,FINAL]))
        require(rent>0,'Missing account rent estimate.')
        for i,key in enumerate(atas):
            if existing[key] is None:
                rents[i] = rent
            else:
                token_amount(existing[key],recipients[i],program,decimals)

    latest = rpc.rpc('getLatestBlockhash',[{'commitment':'confirmed'}])['value']
    block = Hash.from_string(latest['blockhash'])
    def message(i,n):
        if asset=='SOL':
            ops = [transfer(TransferParams(from_pubkey=sender,to_pubkey=recipients[i],lamports=n))]
        else:
            ops = token_instructions(sender,recipients[i],n,sources,program,decimals,rents[i]>0)
        require(len(ops)<=20,'Too many CHEN source accounts for a single transaction.')
        msg = Message.new_with_blockhash(ops,sender,block)
        require(msg.header.num_required_signatures==1 and msg.account_keys[0]==sender,
                'Unexpected signer or fee payer.')
        return msg

    require(funds>0,'No spendable balance.')
    # Each transfer has one signature, no priority-fee instructions. Requote
    # the actual serialized message immediately before each simulation.
    fee = fee_for(rpc,message(0,1))
    require(fee>0,'Network fee estimate unavailable.')
    fees = fee*len(recipients)
    costs = fees+sum(rents)
    available = lamports-costs if asset=='SOL' else funds
    amounts = allocate([t.get('amount') for t in targets]+([None] if keep else []),
                       total,available,decimals)
    allocated = display(sum(amounts),decimals)
    retained = display(amounts.pop(),decimals) if keep else None
    left = lamports-costs-(sum(amounts) if asset=='SOL' else 0)
    require(left==0 or left>=minimum,'Insufficient SOL after fees, account creation and minimum balance.')
    if asset=='SOL':
        for dest,n in zip(recipients,amounts):
            require(native(info[dest])+n>=minimum,'A new SOL recipient must meet the minimum balance of '+display(minimum)+' SOL.')
    tx = None
    if simulate:
        require(len(targets)==1,'Simulate one payment at a time.')
        msg = message(0,amounts[0])
        require(fee_for(rpc,msg)==fee,'Fee changed. Recalculate the transfer.')
        tx = Transaction.new_unsigned(msg)
        require(len(bytes(tx))<=1232,'Transaction exceeds the Solana packet limit.')
        sim = rpc.rpc('simulateTransaction',[encoded(tx),dict(WIRE,sigVerify=False,
                      replaceRecentBlockhash=False)])['value']
        require(sim['err'] is None,'Simulation failed. Check balances and token restrictions.')
    return dict(asset=asset, sender=source, decimals=decimals, total=display(sum(amounts),decimals),
                allocated=allocated,retained=retained,equal=total is not None,
                fees=display(fees),rent=display(sum(rents)),balance=display(funds,decimals),
                items=[dict(address=str(key),amount=display(n,decimals),fee=display(fee),rent=display(r))
                       for key,n,r in zip(recipients,amounts,rents)]), tx


def authenticated_transaction(unsigned, signature):
    try:
        sig = Signature.from_string(signature)
    except ValueError:
        raise Rejected('Invalid transaction signature.') from None
    require(unsigned.message.header.num_required_signatures==1 and
            sig.verify(unsigned.message.account_keys[0],unsigned.message_data()),
            'Phantom signature does not match the exact simulated transaction.')
    return Transaction.populate(unsigned.message,[sig])


class PreflightRejected(Exception):
    """The RPC explicitly declined this transaction before forwarding it."""


class PaymentRPC(Mainnet):
    def broadcast_once(self, signed):
        # No transport retries on writes. A lost response stays pending in SQLite.
        response = self.client.post(self.url,json={'jsonrpc':'2.0','id':1,'method':'sendTransaction',
            'params':[encoded(signed),{'encoding':'base64','skipPreflight':False,
                                       'preflightCommitment':'confirmed','maxRetries':0}]})
        response.raise_for_status()
        body = response.json()
        if body.get('jsonrpc')!='2.0' or body.get('id')!=1:
            raise Unavailable
        error = body.get('error',{})
        if 'result' not in body and error.get('code')==-32002:
            failure = error['data']['err']
            if (failure in ('BlockhashNotFound','InsufficientFundsForFee') or
                    isinstance(failure,dict) and 'InstructionError' in failure):
                raise PreflightRejected
        if 'error' in body or not body.get('result') or body['result']!=str(signed.signatures[0]):
            raise Unavailable


@contextmanager
def network(provider):
    with httpx.Client(timeout=8,follow_redirects=False,trust_env=False) as client:
        rpc = PaymentRPC(provider,client)
        require(rpc.rpc('getGenesisHash',[])==GENESIS,'Unexpected network. Solana mainnet is required.')
        yield rpc
