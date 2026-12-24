// Preload before importing the frontend. No network, subprocess or real browser.
import net from 'node:net'
import child from 'node:child_process'
import {syncBuiltinESMExports} from 'node:module'
let violations=0
function blocked(){
  violations++
  throw Error('External access blocked in offline test')
}
net.Socket.prototype.connect=blocked
net.Server.prototype.listen=blocked
globalThis.fetch=blocked
globalThis.WebSocket=blocked
for(const method of ['spawn','spawnSync','exec','execFile','execSync','execFileSync','fork'])child[method]=blocked
syncBuiltinESMExports()
process.on('exit',()=>{if(violations)process.exitCode=1})
