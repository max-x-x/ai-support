// Minimal test client for the public Gateway protocol v4. No internal state reads.
import {createHash, generateKeyPairSync, sign, randomUUID} from 'node:crypto';
import fs from 'node:fs';

const DEVICE = '/home/node/.openclaw/phase0-device.json';
function identity() {
  if (fs.existsSync(DEVICE)) return JSON.parse(fs.readFileSync(DEVICE, 'utf8'));
  const keys = generateKeyPairSync('ed25519');
  const publicKey = keys.publicKey.export({format: 'der', type: 'spki'}).subarray(-32);
  const value = {id: createHash('sha256').update(publicKey).digest('hex'),
    publicKey: publicKey.toString('base64url'),
    privateKey: keys.privateKey.export({format: 'pem', type: 'pkcs8'})};
  fs.writeFileSync(DEVICE, JSON.stringify(value), {mode: 0o600});
  return value;
}

export class Gateway {
  pending = new Map();
  events = [];
  async connect(token = process.env.OPENCLAW_GATEWAY_TOKEN) {
    this.ws = new WebSocket('ws://127.0.0.1:18789');
    const challenge = new Promise((resolve, reject) => {
      const timer = setTimeout(() => reject(new Error('Gateway handshake timeout')), 30_000);
      this.ws.addEventListener('message', ({data}) => {
        const frame = JSON.parse(String(data));
        if (frame.event === 'connect.challenge') {clearTimeout(timer);resolve(frame.payload);}
        if (frame.type === 'event') this.events.push(frame);
        if (frame.type === 'res') {
          const pending = this.pending.get(frame.id);
          if (!pending) return;
          this.pending.delete(frame.id);clearTimeout(pending.timer);
          if (frame.ok) pending.resolve(frame.payload);
          else pending.reject(new Error(JSON.stringify(frame.error)));
        }
      });
      this.ws.addEventListener('error', () => {clearTimeout(timer);reject(new Error('Gateway connection failed'));});
      this.ws.addEventListener('close', () => {
        clearTimeout(timer);
        reject(new Error('Gateway closed during connect'));
        for (const p of this.pending.values()) {clearTimeout(p.timer);p.reject(new Error('Gateway disconnected; reconcile before retry'));}
        this.pending.clear();
      });
    });
    const {nonce, ts} = await challenge;
    if (!nonce || !Number.isSafeInteger(ts)) throw new Error('Invalid Gateway challenge');
    const device = identity();
    const scopes = ['operator.read', 'operator.write'];
    const client = {id: 'cli', version: 'ai-support-phase0', platform: 'linux', mode: 'cli'};
    const signed = ['v3', device.id, client.id, client.mode, 'operator', scopes.join(','),
      String(ts), token, nonce, client.platform, ''].join('|');
    this.hello = await this.request('connect', {minProtocol: 4, maxProtocol: 4, client,
      role: 'operator', scopes, caps: [], auth: {token},
      device: {id: device.id, publicKey: device.publicKey,
        signature: sign(null, Buffer.from(signed), device.privateKey).toString('base64url'),
        signedAt: ts, nonce}});
    return this;
  }
  request(method, params, timeout = 30_000) {
    const id = randomUUID();
    return new Promise((resolve, reject) => {
      const timer = setTimeout(() => {this.pending.delete(id);reject(new Error(`RPC timeout: ${method}`));}, timeout);
      this.pending.set(id, {resolve, reject, timer});
      this.ws.send(JSON.stringify({type: 'req', id, method, params}));
    });
  }
  async terminal(runId, timeout = 60_000) {
    const until = Date.now() + timeout;
    while (Date.now() < until) {
      const e = this.events.find(e => e.event === 'chat' && e.payload?.runId === runId
        && ['final', 'aborted', 'error'].includes(e.payload.state));
      if (e) return e.payload;
      await new Promise(resolve => setTimeout(resolve, 30));
    }
    throw new Error(`No terminal chat event for ${runId}; observed: ` + JSON.stringify(this.events.map(e => ({event:e.event, state:e.payload?.state})).slice(-12)));
  }
  close() {this.ws?.close();}
}
