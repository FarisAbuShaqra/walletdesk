"""Bounded, read-only Solana requests. Never send a wallet address to a quote service."""
import json
import re
import time
from decimal import Decimal, localcontext
from email.utils import parsedate_to_datetime
import httpx

MINT = '88b1ZAR9286M7EdZsM5excgt42jbw8EArVLnupDyeyww'
GENESIS = '5eykt4UsFv8P8NJdTREpY1vzqKqZKvdpKuc147dw2N9d'
PROVIDERS = {
    'solana': 'https://api.mainnet-beta.solana.com',
    'publicnode': 'https://solana-rpc.publicnode.com',
}
ALPHABET = '123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz'


def public_address(value):
    if type(value) is not str or not 32 <= len(value) <= 44:
        return False
    n = 0
    for char in value:
        digit = ALPHABET.find(char)
        if digit < 0:
            return False
        n = 58*n + digit
    return len(value) - len(value.lstrip('1')) + (n.bit_length()+7)//8 == 32


class Unavailable(Exception):
    pass


class ReadFailure(Unavailable):
    """Only fixed local descriptions may be shown in the dashboard."""


class OwnerFailure(ReadFailure):
    """An individual lookup failed without evidence of a provider outage."""


class TokenPace:
    """Shared only by serial dashboard reads on one provider."""
    def __init__(self):
        self.next_read = self.limited_until = 0

    def throttle(self, header, attempt):
        now = time.monotonic()
        delay = 10 * 2**attempt
        if header and len(header) < 64:
            try:
                if re.fullmatch('[0-9]+', header):
                    delay = int(header)
                else:
                    stamp = parsedate_to_datetime(header)
                    if stamp.tzinfo:
                        delay = stamp.timestamp() - time.time()
            except (ValueError, TypeError, OSError, OverflowError):
                pass
        # Bound the influence of an untrusted header. Long delays defer
        # reads to another refresh instead of blocking the worker.
        self.next_read = now + min(3600, max(10, delay))
        self.limited_until = self.next_read + 300

    def wait(self, sleep):
        now = time.monotonic()
        delay = self.next_read - now
        if delay > 20:
            raise ReadFailure('Rate limit cooldown')
        if delay > 0:
            sleep(delay)
        if time.monotonic() < self.limited_until:
            self.next_read = time.monotonic() + 1.1


def uint(n):
    if type(n) is not int or not 0 <= n < 2**64:
        raise ValueError
    return n


def token_total(accounts, owner):
    """Sum all token accounts, including non-associated and frozen accounts."""
    if type(accounts) is not list:
        raise ValueError
    seen = set()
    total = 0
    decimals = None
    for entry in accounts:
        key = entry['pubkey']
        parsed = entry['account']['data']['parsed']
        info = parsed['info']
        amount = info['tokenAmount']
        digits = amount['decimals']
        if (not public_address(key) or key in seen or parsed['type'] != 'account'
                or info['mint'] != MINT or info['owner'] != owner
                or type(digits) is not int or not 0 <= digits <= 255
                or decimals not in (None, digits)
                or not re.fullmatch('[0-9]{1,20}', amount['amount'])):
            raise ValueError
        seen.add(key)
        decimals = digits
        total += uint(int(amount['amount']))
    return format(Decimal(uint(total)).scaleb(-(decimals or 0)), 'f')


class Mainnet:
    def __init__(self, provider, client, sleep=time.sleep):
        self.url = PROVIDERS[provider]
        self.client = client
        self.sleep = sleep
        self.next_call = 0
        self.serial = 0
        self.token_pace = TokenPace()
        self.token_note = None

    def request(self, url, body=None, *, monitor=False):
        for attempt in range(3):
            self.sleep(max(0, self.next_call-time.monotonic()))
            if monitor:
                self.token_pace.wait(self.sleep)
            self.next_call = time.monotonic()+0.36
            try:
                with self.client.stream('POST' if body else 'GET', url, json=body,
                                        headers={'Accept-Encoding':'identity'}) as response:
                    if monitor and response.status_code == 429:
                        self.token_note = 'HTTP 429 rate limit'
                        self.token_pace.throttle(response.headers.get('Retry-After'),attempt)
                        continue
                    if response.status_code not in (200, 429, 500, 502, 503, 504):
                        if response.status_code==403:
                            raise ReadFailure('HTTP 403 forbidden')
                        raise ReadFailure('HTTP request rejected')
                    response.raise_for_status()
                    data = bytearray()
                    for chunk in response.iter_bytes():
                        if len(data)+len(chunk) > 2_000_000:
                            raise OwnerFailure('Response too large')
                        data.extend(chunk)
                    payload = json.loads(data, parse_float=Decimal)
                    if not monitor or not isinstance(payload,dict) or 'error' not in payload:
                        return payload
                    error = payload['error']
                    if (payload.get('jsonrpc')!='2.0' or payload.get('id')!=body['id']
                            or type(payload.get('id')) is not int or not isinstance(error,dict)
                            or type(error.get('code')) is not int or 'result' in payload):
                        raise ReadFailure('Invalid RPC response')
                    code = error.get('code')
                    if code == 429:
                        self.token_note = 'RPC 429 rate limit'
                        self.token_pace.throttle(response.headers.get('Retry-After'),attempt)
                        continue
                    if code == -32602:
                        raise OwnerFailure('RPC invalid parameters (-32602)')
                    if code not in (-32016,-32005):
                        raise ReadFailure('RPC request rejected')
                    reason = 'RPC slot behind (-32016)' if code==-32016 else 'RPC node unhealthy (-32005)'
            except httpx.HTTPStatusError:
                reason = 'HTTP service unavailable'
            except httpx.TimeoutException:
                reason = 'RPC timeout'
            except httpx.HTTPError:
                reason = 'Network error'
            except (ValueError, RecursionError):
                reason = 'Invalid RPC response'
            if monitor:
                self.token_note = reason
            if attempt < 2:
                self.sleep(2**attempt)
        raise ReadFailure(self.token_note if monitor else 'Request failed')

    def rpc(self, method, params, *, monitor=False):
        if method not in ('getGenesisHash','getMultipleAccounts','getTokenAccountsByOwner',
                          'getLatestBlockhash','getMinimumBalanceForRentExemption','getFeeForMessage',
                          'simulateTransaction','getSignatureStatuses','isBlockhashValid'):
            raise ValueError
        self.serial += 1
        data = self.request(self.url, {'jsonrpc':'2.0','id':self.serial,'method':method,'params':params},
                            monitor=monitor)
        if (type(data) is not dict or data.get('jsonrpc') != '2.0'
                or type(data.get('id')) is not int or data['id'] != self.serial
                or 'error' in data or 'result' not in data):
            raise ReadFailure('Invalid RPC response')
        return data['result']

    def balances(self, addresses):
        if not all(public_address(a) for a in addresses):
            raise ValueError
        if self.rpc('getGenesisHash',[]) != GENESIS:
            raise Unavailable
        failures = 0
        for start in range(0,len(addresses),100):
            group = addresses[start:start+100]
            data = self.rpc('getMultipleAccounts', [group, {'commitment':'finalized',
                'encoding':'base64','dataSlice':{'offset':0,'length':0}}])
            values = data['value']
            if type(values) is not list or len(values) != len(group):
                raise Unavailable
            minimum = uint(data['context']['slot'])
            self.sol_observed = time.time()
            for owner,account in zip(group,values):
                lamports = 0 if account is None else uint(account['lamports'])
                sol = format(Decimal(lamports).scaleb(-9),'f')
                # Keep the independent native balance even if this RPC has
                # stopped serving token lookups for the rest of this pass.
                self.token_note = None
                if failures>=3:
                    self.token_note = 'Skipped after repeated RPC failures'
                    yield owner,sol,None
                    continue
                try:
                    result = self.rpc('getTokenAccountsByOwner', [owner,{'mint':MINT},
                        {'commitment':'finalized','encoding':'jsonParsed','minContextSlot':minimum}],monitor=True)
                    if uint(result['context']['slot']) < minimum:
                        raise ReadFailure('RPC slot behind')
                    chen = token_total(result['value'], owner)
                    if self.token_note:
                        self.token_note = 'Recovered after ' + self.token_note
                    failures = 0
                except Unavailable as exc:
                    self.token_note = str(exc) if isinstance(exc,ReadFailure) else 'RPC unavailable'
                    chen = None
                    failures = 0 if isinstance(exc,OwnerFailure) else failures+1
                except (KeyError,TypeError,ValueError):
                    self.token_note = 'Invalid token account response'
                    chen = None
                    failures = 0
                yield owner, sol, chen

    def prices(self):
        base = 'https://api.coingecko.com/api/v3/simple/'
        for asset, key, path in [('sol','solana','price?ids=solana'),
                                 ('chen',MINT,'token_price/solana?contract_addresses='+MINT)]:
            try:
                entry = self.request(base+path+'&vs_currencies=usd&include_last_updated_at=true')[key]
                raw = entry['usd']
                if type(raw) not in (Decimal,int):
                    continue
                price = Decimal(raw)
                stamp = uint(entry['last_updated_at'])
                if (price.is_finite() and Decimal('1e-30') <= price <= Decimal('1e12')
                        and len(price.as_tuple().digits) <= 32 and 0 <= time.time()-stamp <= 180):
                    yield asset,format(price,'f'),stamp
            except (Unavailable,KeyError,ValueError,TypeError):
                continue


def number(value):
    if value is None:
        return None
    return format(value,'f').rstrip('0').rstrip('.') if value and value.as_tuple().exponent < 0 else str(int(value))


def portfolio(rows, prices, now, interval, last, failed):
    """Fiat totals and shares require complete data. Unknown values never count as zero."""
    with localcontext() as ctx:
        ctx.prec = 400
        totals = {'sol':Decimal(0),'chen':Decimal(0)}
        quotes = {k: Decimal(v) if 0 <= now-stamp <= 180 else None
                  for k,(v,stamp) in prices.items()}
        counts = {'funded':0,'empty':0,'unknown':0}
        priced = Decimal(0)
        for row in rows:
            usd = Decimal(0)
            stale = False
            positive = False
            for asset in totals:
                stamp = row[asset+'_at']
                value = Decimal(row[asset]) if stamp else None
                expired = not stamp or not 0 <= now-stamp <= interval*2 or stamp <= failed
                stale |= expired
                if expired:
                    value = None
                if totals[asset] is not None:
                    totals[asset] = None if value is None else totals[asset]+value
                if value:
                    positive = True
                price = quotes.get(asset)
                if value and price:
                    priced += value*price
                if value is None or (value and not price):
                    usd = None
                elif value and usd is not None:
                    usd += value*price
            row['stale'] = stale
            row['usd'] = number(usd)
            row['funding'] = 'unknown' if stale else 'funded' if positive else 'empty'
            counts[row['funding']] += 1
        for row in rows:
            row['share'] = (format(Decimal(row['chen'])*100/totals['chen'],'.6f')
                            if totals['chen'] and row['chen'] is not None else None)
        usd = sum((Decimal(row['usd']) for row in rows),Decimal(0)) if all(
            row['usd'] is not None for row in rows) else None
        return dict(wallets=rows, counts=counts, sol=number(totals['sol']), chen=number(totals['chen']),
                    usd=number(usd), partial=number(priced) if usd is None and priced else None,
                    last=last, stale=bool(counts['unknown']),
                    prices={k:number(quotes.get(k)) for k in totals})
