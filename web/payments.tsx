import {useEffect,useRef,useState} from 'react'
import {ArrowUpRight, History, ShieldCheck, X} from 'lucide-react'
import {request,approve,connectPhantom,matching,watchAccount,type Connection} from './phantom.ts'
import {pad,short,validAddress,safeDraft,type Wallet} from './portfolio.ts'

export type Action='connect'|'setup'|'send'|'distribute'|'history'
type Ticket={slot:number,code:string,purpose:'connect'|'sign'}
type Claim={slot:number,sender:string|null,token:string,plan:string|null}
type Item={amount:string,address:string,fee:string,rent:string,status?:string,
  attempts?:{signature:string,status:string,created:number}[]}
type Plan={id:string,asset:string,total:string,fees:string,rent:string,sender:string,items:Item[],
  retained?:string,allocated?:string,equal?:boolean,
  active?:boolean,created?:number,slot?:number,decimals:number,balance:string}
type Simulation={nonce:string,transaction:string,quote:Plan,position:number}
const title={send:'Send',distribute:'Distribute',connect:'Connect Phantom',setup:'Set up wallet',history:'Transaction history'}
const stamp=(v:number)=>new Date(v*1000).toLocaleString()
const name=(w:Wallet)=>'#'+pad(w.slot)+' · '+w.name+' · '+short(w.address)
const mint='88b1ZAR9286M7EdZsM5excgt42jbw8EArVLnupDyeyww'
function useTask(){
  const [busy,setBusy]=useState(false),[error,setError]=useState('')
  const active=useRef(false)
  async function run(job:()=>Promise<void>){
    if(active.current)return
    active.current=true;setBusy(true);setError('')
    try{await job()}catch(e){setError((e as Error).message)}
    finally{active.current=false;setBusy(false)}
  }
  return {busy,error,run,setError}
}

export function Summary({plan:p}:{plan:Plan}){
  return <section className="receipt">
    <div className="eyebrow">Solana mainnet · {p.slot?'Profile '+pad(p.slot):'Simulation'}</div>
    <h2>Send {p.total} {p.asset}</h2>
    {p.retained&&<strong>Keep {p.retained} CHEN at source · {p.allocated} CHEN allocated</strong>}
    {p.equal&&(p.items.length>1||p.retained)&&<small>Extra base units go to the first selected recipients. A retained source share comes last.</small>}
    <small>From · {p.created?stamp(p.created):'Balance '+p.balance+' '+p.asset}</small><code>{p.sender}</code>
    {p.asset==='CHEN'&&<><small>CHEN mint · {p.decimals} decimals</small><code>{mint}</code></>}
    <div>Network fees ≈ {p.fees} SOL<br/>Account creation ≈ {p.rent} SOL</div>
    {p.items.map((item,i)=><div className="allocation" key={item.address}>
      <strong>#{i+1} · {item.amount} {p.asset}</strong> <span className={'phase '+item.status}>{item.status}</span>
      <code>{item.address}</code>
      <small>Fee ≈ {item.fee} SOL · Rent ≈ {item.rent} SOL</small>
      {item.attempts?.map(a=><a key={a.signature} href={'https://solscan.io/tx/'+a.signature}
        target="_blank" rel="noopener noreferrer">{stamp(a.created)} · {a.status} · Solscan <ArrowUpRight size={14}/></a>)}
    </div>)}
  </section>
}

function Amount({value,set}:{value:string,set:(s:string)=>void}){
  return <input inputMode="decimal" aria-label="Amount" placeholder="0.00" autoComplete="off"
    value={value} onChange={e=>{const s=e.target.value;set(/^[0-9]{0,20}(\.[0-9]{0,18})?$/.test(s)?s:'')}}/>
}

export function Payments({action,wallets,w,token,close,reserved={}}:{action:Action,wallets:Wallet[],w?:Wallet,token:string,close:()=>void,reserved?:Record<number,unknown>}){
  const ref=useRef<HTMLDialogElement>(null)
  const [ticket,setTicket]=useState<Ticket>(),[preview,setPreview]=useState<Plan>()
  const [history,setHistory]=useState<Plan[]>(),[setup,setSetup]=useState(false)
  const [slot,setSlot]=useState(String(w?.slot??Array.from({length:999},(_,i)=>i+1).find(n=>!reserved[n]&&!wallets.some(v=>v.slot===n))??''))
  const conflict=!!reserved[Number(slot)]||(!w&&wallets.some(v=>v.slot===Number(slot)))
  const invalid=conflict||!Number.isInteger(Number(slot))||Number(slot)<1||Number(slot)>999
  const [keep,setKeep]=useState(false)
  const [label,setLabel]=useState('')
  const [sender,setSender]=useState((w??wallets[0])?.address)
  const [recipient,setRecipient]=useState(''),[external,setExternal]=useState('')
  const [selected,setSelected]=useState<Record<string,string>>({})
  const [asset,setAsset]=useState('SOL'),[total,setTotal]=useState(''),[custom,setCustom]=useState(false)
  const {busy,error,run,setError}=useTask()
  const api=<T,>(a:string,b:unknown={})=>request<T>(a,b,token)
  const multi=action==='distribute',source=w??wallets.find(v=>v.address===sender)
  const others=wallets.filter(v=>v.address!==sender)
  const profile={slot:Number(slot),name:label||null,previous:w?.address??null}
  useEffect(()=>{ref.current?.showModal()},[])
  useEffect(()=>{
    if(action!=='history'||ticket)return
    let live=true
    const update=()=>api<Plan[]>('history').then(h=>{if(live)setHistory(h)}).catch(()=>setError('History unavailable.'))
    void update()
    const timer=setInterval(update,4000)
    return ()=>{live=false;clearInterval(timer)}
  },[ticket])
  function review(){
    void run(async()=>{
      const dest=recipient||external
      if(!source||(!multi&&!validAddress(dest)))throw Error('Choose a sender and a valid recipient.')
      const targets=multi?Object.entries(selected).map(([address,amount])=>({address,amount:custom?amount:null})):[{address:dest}]
      if(!targets.length)throw Error('Select at least one recipient.')
      setPreview(await api('preview',{ident:source.id,slot:source.slot,previous:source.address,asset,targets,total:custom?null:total,keep}))
    })
  }
  function handoff(a:string,id:string){void run(async()=>setTicket(await api(a,{id})))}
  return <dialog ref={ref} className="payments" onCancel={close}>
    <div className="flex items-center justify-between"><h2>{ticket?'Profile '+pad(ticket.slot):title[action]}</h2>
      <button aria-label="Close" onClick={close}><X/></button></div>
    <div className="steps">
      {ticket?<><p>Use this {ticket.purpose==='sign'?'transfer':'connection'} code only in the WalletDesk tab for profile {pad(ticket.slot)} within three minutes. The dashboard pairing code is separate.</p>
        <strong className="ticket">{ticket.code}</strong>
        <p>Check the address and connect only in the intended Chrome profile. Never share this code. Keep this dashboard paired.</p>
        <small>Lost the tab? End this handoff on the dashboard, then restart Connect or resume from History.</small><button onClick={close}>Done</button>
      </>:action==='history'?<>
        <small>WalletDesk plans only. Each recipient needs a separate approval. Pending transfers stay locked until finality. Costs shown are estimates per attempt.</small>
        {history?.some(p=>p.items.some(i=>i.status==='pending'))&&<button disabled={busy} onClick={()=>run(async()=>{
          await api('reconcile');setHistory(await api('history'))
        })}>Recheck pending signatures</button>}
        {!history?.length&&<p>{history?'No transfers yet.':'Loading…'}</p>}
        {history?.map(p=><div key={p.id} className="steps">
          <Summary plan={p}/>
          {p.active&&!p.items.some(i=>i.status==='pending')&&<div className="flex gap-2 flex-wrap">
            <button disabled={busy} onClick={()=>handoff('resume',p.id)}>Resume in profile</button>
            <button disabled={busy} onClick={()=>run(async()=>{await api('cancel',{id:p.id});setHistory(await api('history'))})}>Cancel unsent</button>
          </div>}
        </div>)}
      </>:action==='setup'||action==='connect'?<>
        <p>{w?'Reconnect to compare the selected Phantom account with the saved address. Setup is unnecessary after a normal restart.':'The suggestion checks saved mappings and current handoffs only. Chrome occupancy is unknown. Use one dedicated profile per wallet. Stop if you see an unexpected account.'}</p>
        {invalid&&<div className="warning" role="alert">{conflict?'Profile already mapped or in use. Check its wallet card or active handoff.':'Select a number from 1 to 999.'}</div>}
        <label>Chrome profile number<input disabled={!!w||setup} type="number" min="1" max="999" value={slot} onChange={e=>setSlot(e.target.value)}/></label>
        {w?<code>{w.address}</code>:<label>Public label<input value={label} autoComplete="off" placeholder="Automatic" onChange={e=>{
          const v=e.target.value;setLabel(v.length<=24&&v.trim().split(/\s+/).length<=3?v:'')
        }}/></label>}
        <p>Install only official Phantom. Create a wallet there. For an existing wallet use Phantom’s own import option inside the extension. Never enter recovery words, passwords or private keys in WalletDesk.</p>
        {(!setup&&(action==='setup'||w))&&<button disabled={busy||invalid} onClick={()=>run(async()=>{await api('setup',profile);setSetup(true)})}>Open official listing in profile</button>}
        {(action==='connect'||setup)&&
          <><small>After you approve Connect, WalletDesk reads the selected public address. New mappings are saved locally. Check the address manually in Phantom.</small>
          <button className="primary" disabled={busy||invalid} onClick={()=>run(async()=>setTicket(await api('connect',profile)))}>Connect Phantom in profile {pad(Number(slot))}</button></>}
      </>:preview?<><Summary plan={preview}/>
        <p>Check every address and amount. Each transfer needs a separate simulation, signature and submission. Mainnet payments are irreversible.</p>
        <div className="flex flex-wrap gap-2"><button disabled={busy} onClick={()=>{setPreview(undefined);setError('')}}>Back</button>
          <button className="primary" disabled={busy} onClick={()=>handoff('start',preview.id)}>Accept plan & open profile</button></div>
      </>:<>
        <label>From<select disabled={!multi} value={sender} onChange={e=>{setSender(e.target.value);setSelected({})}}>
          {wallets.map(v=><option key={v.id} value={v.address}>{name(v)}</option>)}</select></label>
        <label>Asset<select value={asset} onChange={e=>{setAsset(e.target.value);setTotal('');setSelected({});setKeep(false)}}>
          <option>SOL</option><option>CHEN</option></select></label>
        {multi?<><label>Allocation<select value={custom?'custom':'equal'} onChange={e=>{setCustom(e.target.value==='custom');setKeep(false)}}>
          <option value="equal">Split total equally</option><option value="custom">Custom per wallet</option></select></label>
          {asset==='CHEN'&&!custom&&<label className="check"><input type="checkbox" checked={keep} onChange={e=>setKeep(e.target.checked)}/>Include the source in the total and keep one share there</label>}
          <div className="choices">{others.map(v=><div key={v.id}>
            <label className="check"><input type="checkbox" checked={v.address in selected} onChange={e=>{
              const next={...selected};if(e.target.checked)next[v.address]='';else delete next[v.address];setSelected(next)
            }}/>{name(v)}</label>
            {custom&&v.address in selected&&<Amount value={selected[v.address]} set={s=>setSelected({...selected,[v.address]:s})}/>}
          </div>)}</div>
        </>:<><label>Recipient<select value={recipient} onChange={e=>setRecipient(e.target.value)}>
          <option value="">External public address</option>{others.map(v=><option key={v.id} value={v.address}>{name(v)}</option>)}</select></label>
          {!recipient&&<input aria-label="External public address" placeholder="Solana wallet address only" value={external} autoComplete="off" spellCheck={false}
            onChange={e=>setExternal(safeDraft(e.target.value)?e.target.value.trim():'')}/>}</>}
        {!custom&&<><small>Total {asset}</small><div className="flex gap-2">
          {total==='max'?<button onClick={()=>setTotal('')}>Max · enter another amount</button>:<>
            <Amount value={total} set={setTotal}/><button onClick={()=>setTotal('max')}>Max</button></>}</div></>}
        <small>Review uses current mainnet balances. Max SOL can drain this account. Your RPC receives public addresses, simulations and submitted transactions. Never enter a key or recovery phrase.</small>
        <button className="primary" disabled={busy} onClick={review}>Review amounts & fees</button>
      </>}
      {busy&&<small>Working…</small>}
      {error&&<div role="alert" className="warning">{error}</div>}
    </div>
  </dialog>
}

export function Handoff({route=''}:{route?:string}){
  const target=/^#handoff\/([1-9]\d{0,2})\/(connect|sign)$/.exec(route)
  const [code,setCode]=useState(''),[claim,setClaim]=useState<Claim>()
  const [connection,setConnection]=useState<Connection>(),[plan,setPlan]=useState<Plan>()
  const [sim,setSim]=useState<Simulation>(),[signature,setSignature]=useState('')
  const {busy,error,run,setError}=useTask()
  const pending=plan?.items.some(i=>i.status==='pending')
  const api=<T,>(a:string,b:unknown={})=>request<T>(a,b,claim?.token)
  function revoke(reason:'disconnect'|'mismatch'|'cancel'){
    if(connection)connection.revoked=true
    setConnection(undefined);setPlan(undefined);reset();setClaim(undefined)
    setError(reason==='mismatch'?'Account mismatch. Restart from the dashboard.':'Handoff ended. Restart from the dashboard.')
    void api('invalidate',{reason}).catch(()=>{})
  }
  useEffect(()=>{
    if(!claim)return
    const timer=setTimeout(()=>revoke('cancel'),600000)
    return ()=>clearTimeout(timer)
  },[claim])
  useEffect(()=>{
    if(!connection||!claim?.plan)return
    const leave=()=>revoke('disconnect')
    const stop=watchAccount(connection,revoke)
    window.addEventListener('pagehide',leave)
    return ()=>{stop();window.removeEventListener('pagehide',leave)}
  },[connection,claim])
  useEffect(()=>{
    if(!pending)return
    let live=true
    const timer=setInterval(()=>api<Plan>('progress').then(p=>{
      if(live){setPlan(p);setError('')}
    }).catch(()=>{if(live)setError('Status unavailable. Check History before taking further action.')}),5000)
    return ()=>{live=false;clearInterval(timer)}
  },[pending])
  async function connect(){
    try{
      const c=await connectPhantom(claim!.sender)
      const p=await api<Plan>('connected',{address:c.address})
      matching(c)
      setConnection(c)
      if(claim!.plan)setPlan(p)
    }catch(e){
      revoke((e as Error).message.includes('mismatch')?'mismatch':'disconnect')
      throw e
    }
  }
  function reset(){setSim(undefined);setSignature('')}
  async function prepare(position:number){
    const {address}=matching(connection!)
    const result=await api<Simulation>('prepare',{address,position})
    matching(connection!)
    setSim({...result,position})
  }
  function details(){
    const {address}=matching(connection!)
    return {position:sim!.position,nonce:sim!.nonce,address}
  }
  async function discard(){
    try{await api('discard',details())}finally{reset()}
  }
  async function sign(){
    try{
      await api('check',details())
      setSignature(await approve(connection!,sim!.transaction))
    }catch(e){await discard().catch(()=>{});throw e}
  }
  async function submit(){
    try{
      setPlan(await api('submit',{...details(),signature}))
    }catch{
      revoke('cancel')
      throw Error('Submission could not be verified. Check History before proceeding. Never repeat an uncertain payment.')
    }finally{reset()}
  }
  return <main className="signer steps">
    <div className="eyebrow"><ShieldCheck/>WalletDesk · Mainnet</div>
    {!claim?<><h2>Connect this profile</h2>
      <p>{target?'Profile '+pad(Number(target[1]))+' · '+(target[2]==='sign'?'Transfer review':'Connect account'):'Open a fresh handoff from the dashboard.'}</p>
      <p>Use the matching handoff code from your dashboard, never the console pairing code or wallet secrets.</p>
      <input autoComplete="off" aria-label="Handoff code" value={code} onChange={e=>setCode(/^[0-9a-f]{0,12}$/i.test(e.target.value)?e.target.value.toLowerCase():'')}/>
      <button className="primary" disabled={!target||busy||code.length!==12} onClick={()=>run(async()=>{
        setCode('')
        setClaim(await request('claim',{code,slot:Number(target![1]),purpose:target![2]}))
      })}>Continue</button></>:!connection?<><h2>Profile {pad(claim.slot)}</h2>
        {claim.sender?<><small>Expected account</small><code>{claim.sender}</code></>:<p>The selected Solana public address will be saved to this profile.</p>}
        <p>Check the profile number and selected account. Unlock manually in Phantom. Use only the official extension.</p>
        <button className="primary" disabled={busy} onClick={()=>run(connect)}>Connect Phantom</button></>:!plan?
        <><h2>{claim.sender?'Address matched at connection':'Address saved'} · Profile {pad(claim.slot)}</h2><code>{connection.address}</code>
        <p>Compare this address with Phantom. You can close this tab and return to your dashboard.</p></>:sim?
        <><h2>{signature?'Ready to submit':'Simulation passed'}</h2>
        <Summary plan={sim.quote}/>
        <p>Verify the full recipient, amount and costs. The signed transaction can move real funds. Review expires shortly.</p>
        {!signature?<button className="primary" disabled={busy} onClick={()=>run(sign)}>Request Phantom approval</button>:
          <button className="primary" disabled={busy} onClick={()=>run(submit)}>Submit signed transfer to mainnet</button>}
        <button disabled={busy} onClick={()=>run(discard)}>Discard and return</button></>:
        <><h2>{pending?'Waiting for finality':plan.active?'Review transfers':'Plan closed'}</h2>
        <Summary plan={plan}/>
        {pending?<p>Keep this tab open or follow progress in dashboard History. Do not send again.</p>:
          plan.active?plan.items.map((i,n)=>i.status==='ready'||i.status==='failed'?
            <button key={n} disabled={busy} onClick={()=>run(()=>prepare(n))}>
              {i.status==='failed'?'Retry simulation':'Simulate'} #{n+1} · {i.amount} {plan.asset} → {short(i.address)}
            </button>:null):<p>Return to the dashboard to check balances and History.</p>}</>}
    {claim&&(!connection||claim.plan)&&<button disabled={busy} onClick={()=>revoke('cancel')}>End handoff</button>}
    {busy&&<small>Working…</small>}
    {error&&<div role="alert" className="warning">{error}</div>}
    <small><History size={14}/> Handoffs last ten minutes. If expired, resume from dashboard History or restart Connect.</small>
  </main>
}
