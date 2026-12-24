import {useEffect,useRef,useState,type FormEvent,type ReactNode} from 'react'
import {createRoot} from 'react-dom/client'
import {Activity, ArrowUpRight, Check, ChevronDown, CircleAlert, Copy, ExternalLink,
  Columns3, LayoutGrid, List, LockKeyhole, Pencil, Plus, RefreshCw, Search,
  Settings2, Trash2, WalletCards, X} from 'lucide-react'
import {format, pad, short, publicLines, providers, safeDraft, visible,
  type Wallet, type Portfolio, type Amount} from './portfolio.ts'
import {request} from './phantom.ts'
import {Payments,Handoff,type Action} from './payments.tsx'
import './style.css'
export {approve,matching,connectPhantom,watchAccount} from './phantom.ts'
export {Summary,Payments,Handoff} from './payments.tsx'

type Panel = 'add'|'bulk'|'settings'|'edit'|'open'|'remove'
type Notice = (message:string)=>void
const money=(v:Amount)=>format(v,2,true)
const when=(stamp:number|null)=>stamp?new Date(stamp*1000).toLocaleString():'No successful refresh yet'
const palette=['#c8b4ff','#8973ef','#68d3c1','#8cbafc','#f5ba8c','#e093d1','#758096']

function Brand(){
  return <span className="brand flex items-center gap-3"><span className="logo"><WalletCards size={23}/></span>WalletDesk</span>
}
function Art(){
  return <svg viewBox="0 0 340 240" className="art" aria-hidden="true">
    <defs><linearGradient id="lid" x2="1" y2="1"><stop stopColor="#dfd1ff"/><stop offset=".44" stopColor="#a68aff"/><stop offset="1" stopColor="#5034a0"/></linearGradient>
    <linearGradient id="edge"><stop stopColor="#49326e"/><stop offset=".53" stopColor="#d9c2ff"/><stop offset="1" stopColor="#7452c4"/></linearGradient></defs>
    {[0,1,2,3,4].map(i=><ellipse key={i} cx="170" cy="139" rx={112+i*23} ry={48+i*16} stroke="#c7b4ff" strokeOpacity=".11" fill="none" transform="rotate(-18 170 139)"/>)}
    {[68,34,0].map(i=><g transform={'translate(0 '+i+')'} key={i}>
      <path d="M64 82Q63 75 73 71L180 27Q189 23 198 28L274 66Q281 69 281 78V86Q281 93 270 98L162 141Q153 145 144 140L70 102Q64 99 64 92Z" fill="url(#edge)"/>
      <path d="M70 76L181 31Q188 28 198 33L275 72Q284 78 271 84L161 129Q152 132 144 128L70 90Q57 82 70 76Z" fill={i?'#31254f':'url(#lid)'} stroke="#e9ddff" strokeOpacity=".6"/>
    </g>)}
    <path d="M132 79l70-28 12 6-70 28zm11 13 70-28 12 6-70 28zm11 13 70-28 12 6-70 28z" fill="#2d2049" opacity=".8"/>
  </svg>
}

function Pair({connect}:{connect:Notice}){
  const [code,setCode]=useState(''),[error,setError]=useState('')
  async function submit(event:FormEvent){
    event.preventDefault()
    try{connect((await request<{token:string}>('pair',{code})).token)}
    catch(e){setError((e as Error).message); setCode('')}
  }
  return <main className="gate"><div className="gatepanel"><section className="gateart">
    <Brand/><Art/><div><h1>One view for every wallet.</h1>
    <p>Track SOL and CHEN on Solana mainnet. Keep signing inside Phantom.</p></div>
  </section><form onSubmit={submit} className="pair">
    <div className="eyebrow"><LockKeyhole/> Local connection</div>
    <h2>Pair this tab</h2>
    <p>Enter the latest one-time code shown in the Start-Web window. This is never a wallet password.</p>
    <label>Pairing code<input value={code} autoFocus autoComplete="off" spellCheck={false} placeholder="12 characters"
      onChange={e=>setCode(/^[a-f0-9]{0,12}$/i.test(e.target.value)?e.target.value.toLowerCase():'')}/></label>
    {error&&<div className="warning" role="alert">{error}</div>}
    <button className="primary" disabled={code.length!==12}>Connect dashboard <ArrowUpRight/></button>
    <button type="button" onClick={()=>request('recover').then(()=>setError('Check the Start-Web console for the current code.')).catch(()=>setError('Check that WalletDesk is running.'))}>Show code again in console</button>
    <small>Public addresses only. Never enter a key or recovery phrase.</small>
  </form></div></main>
}

function Distribution({data}:{data:Portfolio}){
  const wallets=data.wallets.filter(w=>w.share!==null&&w.share!=='0.000000')
    .sort((a,b)=>Number(b.share)-Number(a.share))
  const slices=wallets.slice(0,6).map(w=>({name:w.name,value:Number(w.share)}))
  if(wallets.length>6)slices.push({name:'Other wallets',value:wallets.slice(6).reduce((n,w)=>n+Number(w.share),0)})
  let offset=0
  return <div className="distribution">
    <div className="flex items-center justify-between gap-2"><h3>CHEN distribution</h3><Activity size={17}/></div>
    <svg viewBox="0 0 320 18" width="100%" height="18" preserveAspectRatio="none" role="img" aria-label="CHEN share by wallet">
      <rect width="320" height="18" fill="#30303e"/>
      {slices.map((s,i)=>{const left=offset;offset+=s.value*3.2
        return <rect key={i} x={left} width={s.value*3.2} height={18} fill={palette[i]}><title>{s.name+' · '+s.value+'%'}</title></rect>})}
    </svg>
    <div className="legend">{slices.slice(0,3).map((s,i)=><span key={i}><svg width="9" height="9"><circle cx="4.5" cy="4.5" r="4.5" fill={palette[i]}/></svg>{s.name} · {s.value.toFixed(2)}%</span>)}
    {!slices.length&&<small>{data.chen===null?'Waiting for all balances':'No CHEN holdings'}</small>}</div>
  </div>
}

export function Overview({data:d}:{data:Portfolio}){
  return <section className="overview">
    <div className="hero"><div><div className="eyebrow">{d.partial?'Partial estimate':'Estimated portfolio'} · USD</div>
      <h1 title={d.usd??d.partial??'Unavailable'}>{money(d.usd??d.partial??null)}</h1>
      <small>{d.partial?'Fresh, priced balances only · incomplete total':d.usd===null?'Incomplete balances or unavailable prices':'SOL + CHEN only · indicative prices'}</small></div><Art/></div>
    <div className="holdings">{(['sol','chen'] as const).map(k=><div key={k} className="holding">
      <span aria-hidden className={'coin '+k}>{k==='sol'?<i/>:'C'}</span>
      <div><small>{k.toUpperCase()} holdings</small><strong title={d[k]??'Unavailable'}>{format(d[k])}</strong>
        <small>{d.prices[k]?'USD '+format(d.prices[k],10)+' / '+k.toUpperCase():'Price unavailable'}</small></div></div>)}</div>
    <div className="breakdown"><div className="counts">{[[d.wallets.length,'Registered'],[d.counts.funded,'Funded'],[d.counts.empty,'Empty'],[d.counts.unknown,'Unknown']].map(([n,k])=>
      <div key={k}><strong>{n}</strong><small>{k}</small></div>)}</div><Distribution data={d}/></div>
  </section>
}

function Select({value,onChange,options,title}:{value:string,onChange:Notice,options:Record<string,string>,title:string}){
  return <div className="select"><select value={value} aria-label={title} onChange={e=>onChange(e.target.value)}>
    {Object.entries(options).map(([k,v])=><option key={k} value={k}>{v}</option>)}</select><ChevronDown/></div>
}

export function WalletRow({w,profile,show,notify,pay}:{w:Wallet,profile:string,show:(panel:Panel,w:Wallet)=>void,notify:Notice,pay:(action:Action,w:Wallet)=>void}){
  const tokenDetail = w.chen_note ? ' · CHEN · '+w.chen_note : ''
  async function copy(){
    try{await navigator.clipboard.writeText(w.address);notify('Public address copied')}
    catch{notify('Copy unavailable. Select the address in Edit.')}
  }
  return <article className="wallet">
    <div className="identity"><div className="avatar">{pad(w.slot)}</div><div className="min-w-0">
      <h3 title={w.name}>{w.name}</h3><div className="address">
        <span title={w.address}>{short(w.address)}</span>
        <button className="plain" title="Copy public address" onClick={copy}><Copy/></button>
        <a href={'https://solscan.io/account/'+w.address} target="_blank" rel="noopener noreferrer" title="View public address on Solscan"><ExternalLink/></a>
      </div></div><button className="plain edit" onClick={()=>show('edit',w)} title="Edit profile or rename"><Pencil/></button></div>
    <div className="valuation"><strong title={w.usd??'Unavailable'}>{money(w.usd)}</strong>
      {w.stale&&<small className="amber" title={'SOL · '+when(w.sol_at)+' / CHEN · '+when(w.chen_at)+tokenDetail}>{!w.sol_at&&!w.chen_at?'Pending':'Stale / partial'}</small>}</div>
    <div className="balance"><small>SOL</small><b title={w.sol??'Unavailable'}>{format(w.sol,9)}</b></div>
    <div className="balance"><small title={w.chen_note??undefined}>CHEN</small><b title={(w.chen??'Unavailable')+tokenDetail}>{format(w.chen,8)}</b></div>
    <div className="share"><small>CHEN share</small><progress max="100" value={Number(w.share??0)}/><b>{w.share===null?'—':format(w.share,2)+'%'}</b></div>
    <div className="profile">
      <span className={'dot '+profile}/><span>Profile {profile==='Unused'?'not set up':profile.toLowerCase()}</span>
      <small>Address saved{w.verified?' · Manually compared':''}</small>
      <small className={w.check==='mismatch'?'amber':''}>{w.check==='mismatch'?'Account mismatch · reconnect':
        w.check==='match'?'Last check matched · reconnect to recheck':
        w.check==='saved'?'Received from Phantom · compare address':'Reconnect to check'}</small>
    </div>
    <div className="actions">
      <button className="open" onClick={()=>show('open',w)}>Open Phantom <ArrowUpRight/></button>
      <button title="Connect Phantom" onClick={()=>pay('connect',w)}>Connect</button>
      <button className="primary" onClick={()=>pay('send',w)}>Send</button>
    </div>
  </article>
}

function Dialog({title,close,children}:{title:string,close:()=>void,children:ReactNode}){
  const ref=useRef<HTMLDialogElement>(null)
  useEffect(()=>{ref.current?.showModal()},[])
  return <dialog ref={ref} onCancel={close}><div className="flex items-center justify-between"><h2>{title}</h2>
    <button type="button" aria-label="Close" onClick={close}><X/></button></div>{children}</dialog>
}

function Editor({panel,w,data,close,save}:{panel:Panel,w?:Wallet,data:Portfolio,close:()=>void,
  save:(action:string,body:unknown)=>Promise<void>}){
  const [name,setName]=useState(w?.name??''),[address,setAddress]=useState(w?.address??'')
  const [slot,setSlot]=useState(w?String(w.slot):''),[checked,setChecked]=useState(!!w?.verified)
  const [provider,setProvider]=useState<string>(data.provider),[interval,setIntervalSeconds]=useState(String(data.interval))
  const [quotes,setQuotes]=useState(data.quotes),[busy,setBusy]=useState(false),[error,setError]=useState('')
  const unchanged=w?.address===address&&w?.slot===Number(slot)
  const titles={add:'Monitor public address',bulk:'Import addresses',edit:'Edit wallet',remove:'Remove wallet?',open:'Open Phantom',settings:'Refresh settings'}
  const [remove,setRemove]=useState(false)
  const mode=remove?'remove':panel
  async function submit(event:FormEvent){
    event.preventDefault()
    if(busy)return
    setBusy(true);setError('')
    try{
      const link={ident:w?.id,previous:w?.address}
      if(mode==='settings')await save(mode,{provider,interval:Number(interval),quotes})
      else if(mode==='remove')await save(mode,link)
      else if(mode==='open')await save(mode,{...link,slot:w?.slot,confirm:'open-profile'})
      else{
        const addresses=publicLines(address)
        if(mode!=='bulk'&&addresses.length!==1)throw Error('Enter one public address.')
        if(mode==='edit')await save(mode,{...link,address:addresses[0],name,slot:Number(slot),verified:!!unchanged&&checked})
        else await save('add',{addresses,name:name||null,slot:slot?Number(slot):null})
      }
      close()
    }catch(e){setError((e as Error).message)}finally{setBusy(false)}
  }
  return <Dialog title={titles[mode]} close={close}><form onSubmit={submit} autoComplete="off">
    {mode==='settings'?<>
      <label>Solana mainnet RPC<Select title="RPC provider" value={provider} options={providers} onChange={setProvider}/></label>
      <label>Refresh interval in seconds<input required type="number" min="30" max="3600" value={interval} onChange={e=>setIntervalSeconds(e.target.value)}/></label>
      <label className="check"><input type="checkbox" checked={quotes} onChange={e=>setQuotes(e.target.checked)}/>Request USD estimates from CoinGecko</label>
      <p>The selected RPC receives your public addresses and CHEN mint. CoinGecko receives only asset identifiers. Solscan receives an address when you follow its link.</p>
    </>:mode==='open'||mode==='remove'?<>
      <p>{w?.name} · Chrome profile {pad(w!.slot)}</p><code>{w?.address}</code>
      {mode==='remove'?<p>Remove this local entry and its cached balances? Chrome data and funds are untouched.</p>:
        <p>Opening a browser does not check the account. Compare the full address inside Phantom. Unlock manually there. Use Connect for a fresh comparison.</p>}
    </>:<>
      <p>Public addresses only. Never paste private keys or recovery phrases. {providers[data.provider]} receives the addresses for balance checks.</p>
      <label>{mode==='bulk'?'One public address per line':'Solana public address'}
        <textarea rows={mode==='bulk'?7:2} value={address} spellCheck={false} required placeholder="Public address" onChange={e=>{
          const v=e.target.value
          if(!safeDraft(v)){setAddress('');setError('Invalid public address format. Field cleared.')}
          else{setAddress(v);setError('')}
        }}/></label>
      {mode!=='bulk'?<>
        <label>Display name<input value={name} required={mode==='edit'} placeholder="Automatic" onChange={e=>{
          const v=e.target.value
          if(v.length>24||v.trim().split(/\s+/).length>3){setName('');setError('Use a short public label only.')}
          else{setName(v);setError('')}
        }}/></label>
        <label>Chrome profile number<input required={mode==='edit'} type="number" min="1" max="999" placeholder="Next free profile" value={slot} onChange={e=>setSlot(e.target.value)}/></label>
        {mode==='edit'&&unchanged&&<label className="check"><input type="checkbox" checked={checked} onChange={e=>setChecked(e.target.checked)}/>I compared this address manually (personal note only)</label>}
      </>:<small>Uses sequential names and the first free profile numbers. Duplicates cancel the entire import.</small>}
      <small>Monitoring saves an address and number only. Chrome data may already exist. Use Connect on the card to check the signer.</small>
    </>}
    {error&&<div className="warning" role="alert">{error}</div>}
    <div className="flex gap-2">{mode==='edit'&&<button type="button" title="Remove wallet" onClick={()=>setRemove(true)}><Trash2/></button>}
    <button className={mode==='remove'?'danger grow':'primary grow'} disabled={busy}>{busy?'Working…':mode==='open'?'Open or focus profile':mode==='remove'?'Remove entry':mode==='bulk'?'Import wallets':'Save'}</button></div>
  </form></Dialog>
}

function Dashboard({token,lock}:{token:string,lock:()=>void}){
  const [data,setData]=useState<Portfolio>(),[profiles,setProfiles]=useState<Record<number,string>>({})
  const [query,setQuery]=useState(''),[filter,setFilter]=useState('all'),[order,setOrder]=useState('slot')
  const [view,setView]=useState('grid'),[density,setDensity]=useState('regular')
  const [dialog,setDialog]=useState<{panel:Panel,w?:Wallet}>(),[message,notify]=useState('')
  const [offline,setOffline]=useState(false)
  const [payment,setPayment]=useState<{action:Action,w?:Wallet}>()
  const pay=(action:Action,w?:Wallet)=>setPayment({action,w})
  const version=useRef(0)
  const api=<T,>(action:string,body:unknown={})=>request<T>(action,body,token)
  async function load(scan=false){
    const seq=++version.current
    try{
      const next=await api<Portfolio>('state')
      if(seq===version.current){
        setData(next);setOffline(false)
        const slots=next.wallets.map(w=>w.slot).join(',')
        if(scan||slots!==lastSlots.current){
          lastSlots.current=slots
          api<Record<number,string>>('profiles').then(setProfiles).catch(()=>setProfiles({}))
        }
      }
    }catch(e){if((e as Error).message==='Session expired')lock();else setOffline(true)}
  }
  const lastSlots=useRef('')
  useEffect(()=>{
    let n=0
    void load(true)
    const check=()=>api('reconcile').catch(()=>notify('Confirmation check unavailable. Pending transfers stay locked.'))
    void check()
    const poll=window.setInterval(check,12000)
    const timer=window.setInterval(()=>void load(++n%10===0),3000)
    return ()=>{window.clearInterval(timer);window.clearInterval(poll)}
  },[])
  useEffect(()=>{
    if(!message)return
    const timer=window.setTimeout(()=>notify(''),4500)
    return ()=>window.clearTimeout(timer)
  },[message])
  async function save(action:string,body:unknown){
    const result=await api<{message?:string,started?:boolean}>(action,body)
    if(result.message)notify(result.message)
    if(result.started===false)notify('Refresh already in progress or on cooldown.')
    await load(action!=='refresh')
  }
  const show=(panel:Panel,w?:Wallet)=>setDialog({panel,w})
  const rows=visible(data?.wallets??[],query,filter,order)
  return <>
    <header><div className="wrap flex items-center justify-between gap-4"><Brand/>
      <div className="flex items-center gap-2"><span className="network"><span className="dot Configured"/>Solana mainnet</span>
        <button title="Settings" onClick={()=>show('settings')} disabled={!data}><Settings2/></button>
        <button title="Disconnect this tab" onClick={()=>{void api('disconnect').catch(()=>{});lock()}}><LockKeyhole/></button></div>
    </div></header>
    <main className="wrap">
      {offline&&<div role="alert" className="warning"><CircleAlert/>Local server offline. Displayed values may be stale.</div>}
      <div className="titlebar flex items-center justify-between gap-3 flex-wrap">
        <div><h2>Portfolio overview</h2><small>{data?.busy?'Refreshing balances…':data?.last?'Last complete refresh · '+when(data.last):'Waiting for first complete refresh'}</small></div>
        <button disabled={data?.busy||!data?.wallets.length} onClick={()=>save('refresh',{}).catch(()=>notify('Refresh failed'))}>
          <RefreshCw className={data?.busy?'animate-spin':''}/>Refresh</button>
      </div>
      {data&&<>
        <Overview data={data}/>
        {(data.error||data.stale)&&<div className="warning"><CircleAlert/>Pending or stale readings stay out of totals. Cached readings appear on cards. Unknown wallets are excluded from funded and empty counts.</div>}
        {Object.entries(data.handoffs).map(([slot,h])=><div className="warning flex-wrap" key={h.id}>
          Profile {pad(Number(slot))} · {h.purpose==='sign'?'Transfer review':'Connection'} in progress
          <button onClick={()=>save('end',{id:h.id}).catch(()=>notify('Could not end handoff'))}>End this handoff</button>
        </div>)}
        <div className="titlebar flex items-center justify-between gap-3 flex-wrap">
          <h2>Wallets <span className="pill">{data.wallets.length}</span></h2>
          <div className="flex gap-2 flex-wrap">
            <button onClick={()=>pay('history')}>History</button>
            <button disabled={data.wallets.length<2} onClick={()=>pay('distribute')}>Distribute</button>
            <button onClick={()=>pay('setup')}>Set up wallet</button>
            <button onClick={()=>pay('connect')}>Connect Phantom</button>
            <button onClick={()=>show('bulk')}>Bulk import</button>
            <button className="primary" onClick={()=>show('add')}><Plus/>Monitor address</button></div>
        </div>
        <div className="filters flex items-center gap-2 flex-wrap">
          <div className="search"><Search/><input type="search" aria-label="Search wallets" value={query} autoComplete="off"
            placeholder="Search name, address or profile" onChange={e=>{const s=e.target.value;setQuery(s.length<=44&&s.trim().split(/\s+/).length<=3?s:'')}}/></div>
          <Select title="Filter wallets" value={filter} onChange={setFilter} options={{all:'All wallets',funded:'Funded',empty:'Empty',unknown:'Unknown',unverified:'No manual comparison'}}/>
          <Select title="Sort wallets" value={order} onChange={setOrder} options={{slot:'Profile number',name:'Name A–Z',usd:'Highest USD',sol:'Most SOL',chen:'Most CHEN'}}/>
          <div className="switch">{['grid','table'].map(v=><button title={v+' view'} key={v} aria-pressed={view===v} onClick={()=>setView(v)}>{v==='grid'?<LayoutGrid/>:<List/>}</button>)}</div>
          <button title={'Density: '+density} onClick={()=>setDensity(density==='regular'?'compact':density==='compact'?'roomy':'regular')}><Columns3/><span className="capitalize">{density}</span></button>
        </div>
        {rows.length?<div className={'wallets '+view+' '+density}>
          {rows.map(w=><WalletRow w={w} key={w.id} profile={profiles[w.slot]??'Checking'} show={show} pay={pay} notify={notify}/>)}
        </div>:<div className="empty">
          <WalletCards/><h2>{data.wallets.length?'No matches':'Choose how to add a wallet'}</h2>
          <p>{data.wallets.length?'Change your search or filters.':'Set up a new profile or connect an existing Phantom account. A public address alone is enough to monitor balances.'}</p>
          {!data.wallets.length&&<div className="flex flex-wrap gap-2"><button className="primary" onClick={()=>pay('setup')}>Set up wallet</button>
            <button onClick={()=>pay('connect')}>Connect Phantom</button><button onClick={()=>show('add')}>Monitor address</button></div>}
        </div>}
        {payment&&<Payments {...payment} reserved={data.handoffs} wallets={data.wallets} token={token} close={()=>setPayment(undefined)}/>}
        <footer>Solana mainnet · {providers[data.provider]} receives public addresses · {data.quotes?'Quotes by CoinGecko':'Quotes disabled'} · Estimates exclude slippage and do not guarantee sale proceeds</footer>
        {dialog&&<Editor {...dialog} data={data} close={()=>setDialog(undefined)} save={save}/>}
      </>}
      {message&&<div className="toast" role="status"><Check/>{message}</div>}
    </main></>
}

function App(){
  const [token,setToken]=useState('')
  return token?<Dashboard token={token} lock={()=>setToken('')}/>:<Pair connect={setToken}/>
}
if (typeof document!=='undefined')createRoot(document.getElementById('root')!).render(location.hash.startsWith('#handoff')?<Handoff route={location.hash}/>:<App/>)
