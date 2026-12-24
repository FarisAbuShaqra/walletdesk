import {getWallets} from '@wallet-standard/app'
import type {StandardConnectFeature,StandardEventsFeature} from '@wallet-standard/features'
import type {SolanaSignTransactionFeature} from '@solana/wallet-standard-features'
import {validAddress} from './portfolio.ts'

export async function request<T>(action:string,body:unknown={},token=''):Promise<T>{
  const response=await fetch('/api/'+action,{method:'POST',mode:'same-origin',credentials:'omit',cache:'no-store',keepalive:action==='invalidate',
    redirect:'error',headers:{'Content-Type':'application/json','X-WalletDesk':'1',
      ...(token?{Authorization:'Bearer '+token}:{})}, body:JSON.stringify(body)})
  if(response.status===401)throw Error('Session expired')
  if(!response.headers.get('content-type')?.includes('application/json'))throw Error('Local service unavailable')
  const data=await response.json()
  if(!response.ok)throw Error(data.error||'Request rejected')
  return data
}

type Provider=ReturnType<ReturnType<typeof getWallets>['get']>[number]
type Extension={isPhantom:boolean,publicKey?:{toString():string}|null,
  on?:(name:string,cb:()=>void)=>void,removeListener?:(name:string,cb:()=>void)=>void}
export type Connection={provider:Provider,address:string,extension:Extension,revoked?:boolean}

export function matching(c:Connection) {
  const {provider,address,extension}=c
  const accounts=provider.accounts.filter(a=>a.chains.includes('solana:mainnet'))
  if(c.revoked||!extension.isPhantom||extension.publicKey?.toString()!==address||
    accounts.length!==1||accounts[0].address!==address||!validAddress(address)){
    c.revoked=true
    throw Error('Account mismatch or disconnect. Select the matching Solana account and start a new handoff.')
  }
  return accounts[0]
}

export function watchAccount(c:Connection,end:(reason:'disconnect'|'mismatch')=>void){
  let ended=false
  const stop=(reason:'disconnect'|'mismatch')=>{
    if(ended)return
    ended=true
    c.revoked=true
    end(reason)
  }
  const disconnect=()=>stop('disconnect'),changed=()=>stop('mismatch')
  const events=(c.provider.features as Partial<StandardEventsFeature>)['standard:events']
  const unsubscribe=events?.on('change',update=>{
    if(update.accounts)update.accounts.length?changed():disconnect()
  })
  c.extension.on?.('disconnect',disconnect)
  c.extension.on?.('accountChanged',changed)
  const timer=setInterval(()=>{try{matching(c)}catch{changed()}},1000)
  return ()=>{
    ended=true
    clearInterval(timer)
    unsubscribe?.()
    c.extension.removeListener?.('disconnect',disconnect)
    c.extension.removeListener?.('accountChanged',changed)
  }
}

export async function connectPhantom(expected:string|null):Promise<Connection>{
  const extension=(window as Window & {phantom?:{solana?:Extension}}).phantom?.solana
  const candidates=getWallets().get().filter(w=>w.name==='Phantom'&&w.chains.includes('solana:mainnet'))
  if(!extension?.isPhantom||candidates.length!==1)throw Error('Install and unlock only the official Phantom extension, then reload and reconnect.')
  const provider=candidates[0]
  const connect=(provider.features as Partial<StandardConnectFeature>)['standard:connect']
  if(!connect)throw Error('Phantom connection unavailable.')
  try{await connect.connect()}catch{throw Error('Connection declined or unavailable.')}
  const address=provider.accounts.find(a=>a.chains.includes('solana:mainnet'))?.address
  if(!address||expected&&expected!==address)throw Error('Wrong Phantom account. Account mismatch. Restart from the dashboard.')
  matching({provider,address,extension})
  return {provider,address,extension}
}

// Accept one legacy signature over exactly the server-simulated message.
export async function approve(connection:Connection,encoded:string){
  const account=matching(connection)
  const feature=(connection.provider.features as Partial<SolanaSignTransactionFeature>)['solana:signTransaction']
  if(!feature?.supportedTransactionVersions.includes('legacy'))throw Error('Phantom sign-only support is required.')
  const bytes=Uint8Array.from(atob(encoded),c=>c.charCodeAt(0))
  if(bytes.length<=65||bytes[0]!==1||bytes.slice(1,65).some(Boolean))throw Error('Invalid unsigned transaction.')
  const results=await feature.signTransaction({account,chain:'solana:mainnet',transaction:bytes.slice()})
    .catch(()=>{throw Error('Phantom signature declined or unavailable. Nothing submitted.')})
  matching(connection)
  const signed=results[0]?.signedTransaction
  if(results.length!==1||!signed||signed.length!==bytes.length||signed[0]!==1||
    bytes.some((b,i)=>i>=65&&signed[i]!==b))throw Error('Phantom returned a different message. Submission blocked.')
  if(!signed.slice(1,65).some(Boolean))throw Error('Missing Phantom signature. Submission blocked.')
  return btoa(String.fromCharCode(...signed.slice(1,65)))
}
