export type Amount = string | null
export type Wallet = {
  id:number; slot:number; name:string; address:string; verified:number
  check?:'match'|'saved'|'mismatch'
  sol:Amount; chen:Amount; share:Amount; usd:Amount; stale:boolean
  chen_note?:string|null
  sol_at:number|null; chen_at:number|null; funding:'funded'|'empty'|'unknown'
}
export type Portfolio = {
  handoffs:Record<number,{id:string,purpose:'connect'|'sign'}>
  partial:Amount
  wallets:Wallet[]; sol:Amount; chen:Amount; usd:Amount; stale:boolean; busy:boolean
  counts: Record<Wallet['funding'],number>; prices:{sol:Amount;chen:Amount}
  last:number|null; provider:'solana'|'publicnode'; interval:number; quotes:boolean; error:boolean
}
export const providers = {solana:'Solana Labs',publicnode:'PublicNode'}
export const pad = (n:number) => String(n).padStart(2,'0')
export const short = (s:string) => s.slice(0,5)+'…'+s.slice(-5)

export function format(v:Amount, places=6, currency=false):string {
  if (v===null) return '—'
  const [a,b=''] = v.split('.')
  const unit = 10n**BigInt(places)
  const raw = BigInt(a)*unit + BigInt(b.padEnd(places,'0').slice(0,places))
  const tiny = raw===0n && /[1-9]/.test(b)
  const rounded = tiny ? 1n : raw + (Number(b[places])>=5 ? 1n : 0n)
  const fraction = String(rounded%unit).padStart(places,'0')
  const digits = currency ? fraction : fraction.replace(/0+$/,'')
  return (tiny?'<':'')+(currency?'$':'')+(rounded/unit).toLocaleString('en-US')+(digits?'.'+digits:'')
}

export function compare(a:Amount,b:Amount) {
  if (a===null || b===null) return Number(a===null)-Number(b===null)
  const [i,m='']=a.split('.'),[j,n='']=b.split('.')
  const size=Math.max(m.length,n.length)
  const diff=BigInt(j+n.padEnd(size,'0'))-BigInt(i+m.padEnd(size,'0'))
  return diff>0n?1:diff<0n?-1:0
}
export function visible(wallets:Wallet[],query:string,filter:string,order:string) {
  const q=query.trim().toLowerCase()
  return wallets.filter(w=>(filter==='all'||filter===w.funding||
    (filter==='unverified'&&!w.verified)) &&
    [w.address,w.name,pad(w.slot)].some(s=>s.toLowerCase().includes(q)))
    .sort((a,b)=>order==='name'?a.name.localeCompare(b.name):
      order==='sol'||order==='chen'||order==='usd'?compare(a[order],b[order]):a.slot-b.slot)
}

const alphabet='123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz'
export function validAddress(text:string) {
  if(text.length<32 || text.length>44) return false
  let n=0n
  for(const c of text){
    const digit=alphabet.indexOf(c)
    if(digit<0)return false
    n=n*58n+BigInt(digit)
  }
  return (text.match(/^1*/)?.[0].length??0)+(n?Math.ceil(n.toString(2).length/8):0)===32
}
export function publicLines(value:string) {
  const lines=value.split(/\r?\n/).map(s=>s.trim()).filter(Boolean)
  if(!lines.length || lines.length>999 || !lines.every(validAddress))
    throw Error('Enter only valid public Solana addresses, one per line.')
  if(new Set(lines).size!==lines.length)throw Error('Duplicate address in this import.')
  return lines
}
export function safeDraft(value:string) {
  return value.length<=50000 && value.split(/\r?\n/).every(line=>
    line.trim().length<=44 && [...line.trim()].every(c=>alphabet.includes(c)))
}
