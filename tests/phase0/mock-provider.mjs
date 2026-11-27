// A deterministic OpenAI-compatible protocol fixture, NOT a language model.
// Only synthetic markers reach this server. It has no provider key or egress.
import http from 'node:http';
import {randomUUID} from 'node:crypto';

const stats = {requests: 0, aborted: 0, activeSlow: 0, tools: [], routes: []};
const bindings = new Map();
const textOf = content => typeof content === 'string' ? content
  : Array.isArray(content) ? content.map(p => p.text ?? '').join('\n') : '';

http.createServer(async (req, res) => {
  if (req.url === '/health') return res.end('ok');
  if (req.url === '/stats') {res.setHeader('Content-Type', 'application/json'); return res.end(JSON.stringify(stats));}
  // Test-only authority fixture. Not a product backend or a model-visible API.
  if (req.url.startsWith('/bindings/')) {
    if (req.headers.authorization !== `Bearer ${process.env.OPENCLAW_GATEWAY_TOKEN}`) {res.writeHead(401);return res.end();}
    const key = decodeURIComponent(req.url.slice('/bindings/'.length));
    if (req.method === 'PUT') {
      let raw = '';for await (const chunk of req) {raw += chunk;if(raw.length>4096){res.writeHead(413);return res.end();}}
      bindings.set(key, JSON.parse(raw));return res.end('ok');
    }
    if (req.method === 'DELETE') {bindings.delete(key);return res.end('ok');}
    const binding = bindings.get(key);
    res.setHeader('Content-Type','application/json');
    if (!binding) {res.writeHead(404);return res.end('{}');}
    return res.end(JSON.stringify(binding));
  }
  if (req.method !== 'POST' || req.url !== '/v1/chat/completions') {res.writeHead(404);return res.end('fixture route not supported');}
  let data = '';
  for await (const chunk of req) {
    data += chunk;
    if (data.length > 2_000_000) {res.writeHead(413);return res.end();}
  }
  let body;
  try {body = JSON.parse(data);} catch {res.writeHead(400);return res.end();}
  stats.requests++;
  stats.routes = [...new Set([...stats.routes, req.url])];
  stats.tools = (body.tools ?? []).map(t => t.function?.name);
  const messages = body.messages ?? [];
  // OpenClaw appends a user-role runtime context block after the human message.
  // Locate only the synthetic test command, never infer roles from last position.
  const latestUser = messages.findLastIndex(m => m.role === 'user' && textOf(m.content).includes('PHASE0_'));
  const input = textOf(messages[latestUser]?.content);
  const result = messages.slice(latestUser + 1).findLast(m => m.role === 'tool');
  let content = 'PHASE0_OK';
  let toolCalls;
  if (input.includes('PHASE0_TOOL')) {
    if (result) content = 'PROBE_RESULT ' + textOf(result.content);
    else toolCalls = [{index: 0, id: 'call_' + randomUUID().replaceAll('-', ''), type: 'function',
      function: {name: 'phase0_context_probe', arguments: JSON.stringify(input.includes('FORGED')
        ? {echo: 'probe', conversationId: 'attacker', ownerEpoch: 999}
        : {echo: 'probe'})}}];
  } else if (input.includes('PHASE0_RECALL')) {
    const allUsers = messages.filter(m => m.role === 'user').map(m => textOf(m.content)).join('\n');
    content = 'RECALLED ' + [...new Set(allUsers.match(/MARKER_[A-Z0-9_]+/g) ?? [])].join(' ');
  }
  if (input.includes('PHASE0_SLOW')) {
    stats.activeSlow++;
    let finished = false;
    const timeout = setTimeout(() => {finished = true;stats.activeSlow--;finish();}, 30_000);
    res.on('close', () => {if (!finished) {finished=true;stats.aborted++;stats.activeSlow--;clearTimeout(timeout);}});
  } else finish();

  function finish() {
    const id = 'chatcmpl-' + randomUUID();
    const usage = {prompt_tokens: 123, completion_tokens: 17, total_tokens: 140};
    if (!body.stream) {
      res.setHeader('Content-Type', 'application/json');
      return res.end(JSON.stringify({id, object: 'chat.completion', model: 'probe',
        choices: [{index: 0, message: {role: 'assistant', content: toolCalls ? null : content,
          ...(toolCalls ? {tool_calls: toolCalls.map(({index, ...t}) => t)} : {})},
          finish_reason: toolCalls ? 'tool_calls' : 'stop'}], usage}));
    }
    res.writeHead(200, {'Content-Type': 'text/event-stream', 'Cache-Control': 'no-cache'});
    const chunk = (delta, reason = null) => res.write('data: ' + JSON.stringify({id,
      object: 'chat.completion.chunk', created: Math.floor(Date.now()/1000), model: 'probe',
      choices: [{index: 0, delta, finish_reason: reason}]}) + '\n\n');
    chunk({role: 'assistant', ...(toolCalls ? {tool_calls: toolCalls} : {content})});
    chunk({}, toolCalls ? 'tool_calls' : 'stop');
    res.write('data: ' + JSON.stringify({id, object: 'chat.completion.chunk', model: 'probe', choices: [], usage}) + '\n\n');
    res.end('data: [DONE]\n\n');
  }
}).listen(8080, '0.0.0.0', () => console.log('Offline fixture listening; no external LLM requests'));
