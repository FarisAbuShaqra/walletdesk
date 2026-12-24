import test from 'node:test'
import assert from 'node:assert/strict'
import {createElement} from 'react'
import {renderToStaticMarkup} from 'react-dom/server'
import {getWallets} from '@wallet-standard/app'

test('account change or disconnect permanently revokes that review',async()=>{
  for(const event of ['accountChanged','disconnect','change']){
    const address=fixtures[0].address,handlers={}
    const account={address,chains:['solana:mainnet']}
    const provider={accounts:[account],features:{'standard:events':{on:(name,cb)=>{handlers[name]=cb;return ()=>delete handlers[name]}}}}
    const c={address,provider,extension:{isPhantom:true,publicKey:address,on:(name,cb)=>handlers[name]=cb,removeListener:name=>delete handlers[name]}}
    const reasons=[]
    const stop=watchAccount(c,reason=>reasons.push(reason))
    try{
      handlers[event]({accounts:[]})
      handlers.disconnect()
      assert.equal(reasons.length,1)
      assert.throws(()=>matching(c),/mismatch/)
      await assert.rejects(approve(c,''),/mismatch/)
    }finally{stop()}
    assert.deepEqual(handlers,{})
  }
})

test('signature count and modified instruction bytes must match the reviewed message',async()=>{
  const address=fixtures[0].address
  const bytes=Buffer.alloc(200)
  bytes[0]=1
  const input=bytes.toString('base64')
  for(const position of [0,65,104,188,199]){
    const signTransaction=async({transaction})=>{
      transaction[position]++
      return [{signedTransaction:transaction}]
    }
    const provider={accounts:[{address,chains:['solana:mainnet']}],features:{
      'solana:signTransaction':{signTransaction,supportedTransactionVersions:['legacy']}
    }}
    await assert.rejects(approve({provider,address,extension:{isPhantom:true,publicKey:address}},input),/different message/)
  }
})

test('two and eighteen cards distinguish address, profile, manual note and recent check',()=>{
  for(const n of [2,18]){
    const cards=fixtures.slice(0,n).map((w,i)=>renderToStaticMarkup(createElement(WalletRow,{
      w:{...w,check:i===0?'mismatch':undefined,verified:i%2,usd:null,share:null,chen:'0'},profile:'Open'})))
    assert.equal(cards.filter(s=>s.includes('Profile open')&&s.includes('Address saved')).length,n)
    assert(cards[0].includes('Account mismatch'))
    assert(cards[1].includes('Reconnect to check')&&cards[1].includes('Manually compared'))
    assert(!cards.join('').includes('Unverified'))
  }
})
test('setup skips mapped and reserved slots and distinguishes the pairing code',()=>{
  const html=renderToStaticMarkup(createElement(Payments,{action:'setup',wallets:fixtures.slice(0,1),reserved:{2:{}}}))
  assert(html.includes('value="3"')&&html.includes('Chrome occupancy is unknown'))
  const page=renderToStaticMarkup(createElement(Handoff,{route:'#handoff/2/connect'}))
  assert(page.includes('Profile 02')&&page.includes('console pairing code'))
})
test('partial USD total is labelled separately from unavailable token price',()=>{
  const html=renderToStaticMarkup(createElement(Overview,{data:{wallets:[],counts:{funded:1,empty:0,unknown:0},
    partial:'12',usd:null,prices:{sol:'12',chen:null},sol:'1',chen:'5'}}))
  assert(html.includes('Partial estimate')&&html.includes('Price unavailable')&&html.includes('$12.00'))
})
import {Overview, WalletRow, Handoff, Payments, Summary, approve, matching, connectPhantom, watchAccount} from './.test-build/main.js'
import {format,compare,validAddress,publicLines,safeDraft,visible} from './portfolio.ts'

const fixtures=Array.from({length:100},(_,i)=>({
  id:i+1,
  address:'1'.repeat(30)+'B'+(i<57?'1':'2')+('23456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz'[i%57]),
  name:'Test '+(i+1),slot:i+1,sol:String(i),verified:i%2,funding:i%2?'funded':'empty'
}))
test('base58 length, whitespace, duplicates and rejected input',()=>{
  const a=fixtures[0].address,b=fixtures[1].address
  assert(validAddress(a))
  assert.deepEqual(publicLines(a+'\r\n'+b+'\n'),[a,b])
  assert.throws(()=>publicLines(a+'\n'+a))
  for (const v of ['x'.repeat(88),'not a public address','[1,2,3]','0'.repeat(44),'','z'.repeat(44)]) {
    assert(!validAddress(v))
    assert.throws(()=>publicLines(v))
  }
  assert(!safeDraft('word '.repeat(12)))
  assert(!safeDraft('a'.repeat(64)))
})
test('exact display arithmetic and unavailable values',()=>{
  assert.equal(format(null),'—')
  assert.equal(format('0',2,true),'$0.00')
  assert.equal(format('0.00000001',2,true),'<$0.01')
  assert.equal(format('9007199254740993.999',2,true),'$9,007,199,254,740,994.00')
  assert.equal(format('0.000000001',9),'0.000000001')
  assert(compare('9007199254740992.1','9007199254740992.10000001')>0)
  assert(compare(null,'0')>0)
})
test('CHEN diagnostics retain the stale warning and distinguish a cached amount from a missing one',()=>{
  for(const chen of [null,'12.345']){
    const w={...fixtures[10],slot:14,stale:true,sol_at:123,chen_at:chen?100:null,
      usd:null,share:null,chen,chen_note:'HTTP 429 rate limit'}
    const html=renderToStaticMarkup(createElement(WalletRow,{w,profile:'Configured'}))
    assert(html.includes('Stale / partial'))
    assert(html.includes((chen??'Unavailable')+' · CHEN · HTTP 429 rate limit'))
    assert(!html.includes('$0.00'))
  }
})
test('static markup escapes labels and exposes only a public explorer link',()=>{
  const w={...fixtures[0],name:'<script>unsafe</script>',stale:true,usd:null,share:null,chen:null}
  const html=renderToStaticMarkup(createElement(WalletRow,{w,profile:'Configured'}))
  assert(!html.includes('<script>'))
  assert(html.includes('https://solscan.io/account/'+w.address))
  assert(html.includes('Pending') && html.includes('Open Phantom'))
  assert(html.includes('Connect Phantom') && html.includes('Send'))
  const overview=renderToStaticMarkup(createElement(Overview,{data:{
    wallets:[w],counts:{empty:0,funded:0,unknown:1},prices:{sol:null,chen:null},sol:null,chen:null,usd:null
  }}))
  assert(!overview.includes('$0.00'))
  assert(overview.includes('Price unavailable'))
})
for (const n of [1,2,10,18,36,100]) test('filter and sort '+n+' rows',()=>{
  const rows=fixtures.slice(0,n)
  assert.equal(publicLines(rows.map(w=>w.address).join('\n')).length,n)
  assert.equal(visible(rows,'','all','sol')[0].slot,n)
  assert.equal(visible(rows,'Test ','funded','slot').length,Math.floor(n/2))
  assert.equal(visible(rows,'','unverified','name').length,Math.ceil(n/2))
  assert.equal(visible(rows,'missing','all','name').length,0)
  assert.equal(rows[0].slot,1)
})

test('connect reads only the selected public address and rejects an unexpected account',async()=>{
  const address=fixtures[0].address
  const chains=['solana:mainnet']
  const provider={name:'Phantom',chains,accounts:[],features:{
    'standard:connect':{connect:async()=>{provider.accounts=[{address,chains}]}}
  }}
  const remove=getWallets().register(provider)
  globalThis.window={phantom:{solana:{isPhantom:true,publicKey:address}}}
  try{
    assert.equal((await connectPhantom(null)).address,address)
    await assert.rejects(connectPhantom(fixtures[1].address),/Wrong Phantom/)
    globalThis.window.phantom.solana.isPhantom=false
    await assert.rejects(connectPhantom(address),/official Phantom/)
  }finally{remove();delete globalThis.window}
})

test('sign-only provider refuses account changes and altered messages',async()=>{
  const bytes=new Uint8Array(110)
  bytes[0]=1
  bytes[90]=37
  const wire=Buffer.from(bytes).toString('base64')
  const address=fixtures[0].address
  const account={address,chains:['solana:mainnet']}
  let calls=0
  const feature={supportedTransactionVersions:['legacy'],signTransaction:async input=>{
    calls++
    assert.equal(input.account,account)
    assert.equal(input.chain,'solana:mainnet')
    assert.deepEqual(input.transaction,bytes)
    const signedTransaction=bytes.slice()
    signedTransaction[1]=3
    return [{signedTransaction}]
  }}
  const provider={accounts:[account],features:{'solana:signTransaction':feature}}
  const c={address,provider,extension:{isPhantom:true,publicKey:address}}
  assert.equal(matching(c),account)
  assert.throws(()=>matching({...c,extension:{isPhantom:true,publicKey:fixtures[1].address}}))
  const result=Buffer.from(await approve(c,wire),'base64')
  assert.equal(result.length,64)
  assert.equal(result[0],3)
  await assert.rejects(approve({...c,address:fixtures[1].address},wire))
  provider.accounts=[account,account]
  await assert.rejects(approve({...c},wire))
  assert.equal(calls,1)
  provider.accounts=[account]
  feature.signTransaction=async({transaction})=>{
    transaction[90]++
    return [{signedTransaction:transaction}]
  }
  await assert.rejects(approve(c,wire),/different message/)
  feature.signTransaction=async()=>[{signedTransaction:bytes.slice()}]
  await assert.rejects(approve(c,wire),/Missing Phantom signature/)
  feature.signTransaction=async()=>{provider.accounts=[];return [{signedTransaction:bytes}]}
  await assert.rejects(approve({...c},wire),/matching/)
  provider.accounts=[account]
  feature.signTransaction=async()=>{throw Error('untrusted provider detail')}
  await assert.rejects(approve(c,wire),/declined/)
})

test('onboarding, transfer and handoff gates render without a browser',()=>{
  for(const [action,text] of Object.entries({connect:'Connect Phantom in profile',setup:'Open official listing',
    send:'External public address',distribute:'Custom per wallet',history:'Transaction history'})){
    const html=renderToStaticMarkup(createElement(Payments,{action,wallets:fixtures.slice(0,2),token:'not-for-markup'}))
    assert(html.includes(text))
    assert(!html.includes('not-for-markup'))
  }
  const page=renderToStaticMarkup(createElement(Handoff))
  assert(page.includes('Handoff code'))
  assert(!page.includes('Submit signed'))
  const plan={asset:'CHEN',sender:fixtures[0].address,total:'1.01',fees:'0.000005',rent:'0.002',
    items:[{address:fixtures[1].address,amount:'1.01',status:'pending',attempts:[{signature:'example',created:1,status:'pending'}]}]}
  const receipt=renderToStaticMarkup(createElement(Summary,{plan}))
  for(const v of ['1.01','0.000005','0.002','pending',fixtures[1].address,'https://solscan.io/tx/example'])
    assert(receipt.includes(v))
})
