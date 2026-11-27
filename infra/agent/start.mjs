import fs from 'node:fs';
import {spawn} from 'node:child_process';
import {once} from 'node:events';
const ready = '/home/node/.openclaw/worker-ready';
fs.rmSync(ready, {force:true});
const child = spawn(process.execPath, ['/app/openclaw.mjs','gateway','--bind','lan','--port','18789'], {stdio:'inherit'});
let stopping = false;
for (const signal of ['SIGINT','SIGTERM']) process.on(signal, () => {stopping=true;child.kill(signal);});
const completed = once(child,'exit');
try {
  let healthy = false;
  for (let i=0;i<90&&!stopping;i++) {
    if (child.exitCode !== null) throw new Error('Gateway exited before readiness');
    try {healthy=(await fetch('http://127.0.0.1:18789/healthz',{signal:AbortSignal.timeout(1000)})).ok;} catch {}
    if (healthy) break;
    await new Promise(r=>setTimeout(r,1000));
  }
  if (!healthy || stopping) throw new Error('Gateway readiness interrupted');
  const bootstrap = spawn(process.execPath,['/agent/bootstrap.mjs'],{stdio:'inherit'});
  const [code] = await once(bootstrap,'exit');
  if (code!==0) throw new Error('Worker identity bootstrap failed');
  fs.writeFileSync(ready,'paired\n',{mode:0o600});
} catch(error) {
  console.error(error.message); child.kill('SIGTERM'); process.exitCode=1;
}
const [exitCode] = await completed;
process.exitCode ||= exitCode ?? 0;
