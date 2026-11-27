// Pair only the prepared worker identity against this container's loopback Gateway.
// No model call, no copied production state and no remote approval shortcut.
import fs from 'node:fs';
import {sign, randomUUID} from 'node:crypto';
const identity = JSON.parse(fs.readFileSync('/run/secrets/agent_device', 'utf8'));
const token = process.env.OPENCLAW_GATEWAY_TOKEN;
const ws = new WebSocket('ws://127.0.0.1:18789');
const deadline = setTimeout(() => {console.error('Worker pairing timed out');process.exit(1);}, 20000);
ws.addEventListener('message', ({data}) => {
  const frame = JSON.parse(String(data));
  if (frame.event === 'connect.challenge') {
    const {ts, nonce} = frame.payload;
    const scopes = ['operator.read', 'operator.write'];
    const client = {id:'cli',version:'ai-support-phase3',platform:'linux',mode:'cli'};
    const signed = ['v3',identity.id,'cli','cli','operator',scopes.join(','),String(ts),token,nonce,'linux',''].join('|');
    ws.send(JSON.stringify({type:'req',id:randomUUID(),method:'connect',params:{
      minProtocol:4,maxProtocol:4,client,role:'operator',scopes,caps:[],auth:{token},
      device:{id:identity.id,publicKey:identity.publicKey,signature:sign(null,Buffer.from(signed),identity.privateKey).toString('base64url'),signedAt:ts,nonce},
    }}));
  } else if (frame.type === 'res') {
    clearTimeout(deadline);
    if (!frame.ok || frame.payload?.protocol !== 4) {
      console.error('Worker pairing rejected:', frame.error?.code ?? 'protocol');process.exitCode=1;
    } else console.log('Local worker identity paired; protocol v4; read/write scopes. No model call.');
    ws.close();
  }
});
ws.addEventListener('error', () => {clearTimeout(deadline);console.error('Local pairing connection failed');process.exit(1);});
