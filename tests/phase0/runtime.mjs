import assert from 'node:assert/strict';
import fs from 'node:fs';
import {randomUUID} from 'node:crypto';
import {Gateway} from './gateway-client.mjs';
import {probeResult} from '/probe-plugin/index.mjs';

const statePath = '/home/node/.openclaw/phase0-checkpoint.json';
const resultPath = '/home/node/.openclaw/phase0-results.json';
const results = [];
const check = (name, details = {}) => {results.push({name, status: 'passed', ...details});console.log('PASS ' + name);};
let gateway;
const extract = msg => typeof msg?.content === 'string' ? msg.content
  : (msg?.content ?? []).filter(p => p.type === 'text').map(p => p.text).join('\n');
const stats = () => fetch('http://mock-provider:8080/stats').then(r => r.json());
async function turn(key, message, binding, id = randomUUID()) {
  await fetch('http://mock-provider:8080/bindings/' + encodeURIComponent(key), {
    method: binding ? 'PUT' : 'DELETE',
    headers: {Authorization: `Bearer ${process.env.OPENCLAW_GATEWAY_TOKEN}`},
    ...(binding ? {body:JSON.stringify({...binding,runId:id})} : {}),
  }).then(r=>assert.ok(r.ok));
  const admitted = await gateway.request('chat.send', {sessionKey: key, message,
    agentId:'store-probe', idempotencyKey: id, deliver: false, thinking: 'off', timeoutMs: 45_000});
  assert.ok(admitted.runId, JSON.stringify(admitted));
  const end = await gateway.terminal(admitted.runId);
  assert.equal(end.state, 'final', JSON.stringify(end));
  return {admitted, end, text: extract(end.message)};
}

try {
  gateway = await new Gateway().connect();
  assert.equal(gateway.hello.protocol, 4);
  check('signed_handshake_protocol_4');
  if (process.argv.includes('--after-restart')) {
    const {a, b, markerA, markerB} = JSON.parse(fs.readFileSync(statePath, 'utf8'));
    for (const [key, own, other] of [[a,markerA,markerB],[b,markerB,markerA]]) {
      const answer = await turn(key, 'PHASE0_RECALL');
      assert.ok(answer.text.includes(own), answer.text);assert.ok(!answer.text.includes(other), answer.text);
    }
    check('restart_preserves_both_sessions_and_isolation');
    const history = await gateway.request('chat.history', {sessionKey: a, limit: 100});
    assert.ok(JSON.stringify(history).includes(markerA));
    check('history_reconciliation_after_restart');
  } else {
    const bad = new Gateway();
    try {await assert.rejects(bad.connect('invalid-project-token'), /AUTH|auth|token/i);}
    finally {bad.close();}
    check('invalid_token_rejected');
    const suffix = randomUUID().replaceAll('-','').slice(0,12).toUpperCase();
    const a = `agent:store-probe:phase0-a-${suffix.toLowerCase()}`;
    const b = `agent:store-probe:phase0-b-${suffix.toLowerCase()}`;
    const markerA = `MARKER_A_${suffix}`, markerB = `MARKER_B_${suffix}`;
    const first = await turn(a, 'PHASE0_REMEMBER ' + markerA);
    const firstHistory = await gateway.request('chat.history', {sessionKey:a,limit:20});
    const usage = firstHistory.messages.find(m=>m.__openclaw?.runId===first.admitted.runId && m.usage)?.usage;
    assert.equal(usage?.input,123);assert.equal(usage?.output,17);assert.equal(usage?.totalTokens,140);
    check('usage_visible_via_history_from_fixture', {usage});
    await turn(b, 'PHASE0_REMEMBER ' + markerB);
    for (const [key, own, other] of [[a,markerA,markerB],[b,markerB,markerA]]) {
      const answer = await turn(key, 'PHASE0_RECALL');
      assert.ok(answer.text.includes(own), answer.text);assert.ok(!answer.text.includes(other), answer.text);
    }
    check('two_sessions_isolated_and_continued');
    const binding = {sessionKey: a, conversationId: 'synthetic-conversation-a', ownerEpoch: 7};
    const tool = await turn(a, 'PHASE0_TOOL', binding);
    const match = tool.text.match(/PROBE_RESULT\s+(\{.*\})/s);
    assert.ok(match, tool.text);
    const context = JSON.parse(match[1]);
    assert.equal(context.sessionKey, a);assert.equal(context.conversationId, binding.conversationId);
    assert.equal(context.ownerEpoch, 7);assert.equal(context.runId, tool.admitted.runId);
    assert.ok(context.sessionId);assert.equal(context.agentId, 'store-probe');
    check('plugin_receives_host_bound_session_run_and_binding');
    const fixtureStats = await stats();
    assert.deepEqual(fixtureStats.tools, ['phase0_context_probe']);
    check('only_probe_tool_exposed_no_shell_or_browser');
    const forged = await turn(a, 'PHASE0_TOOL FORGED', binding);
    assert.ok(!forged.text.includes('"conversationId":"attacker"'), forged.text);
    assert.match(forged.text, /error|invalid|Only echo|validation/i);
    check('model_cannot_override_context_arguments');
    const noBinding = await turn(a, 'PHASE0_TOOL');
    assert.match(noBinding.text, /Missing trusted run\/session binding/);
    check('missing_binding_fails_closed');
    assert.throws(() => probeResult({toolBindings: {}}, {echo: 'x'}), /Missing trusted/);
    check('direct_probe_without_authority_rejected');
    const before = await stats();
    const duplicateId = randomUUID();
    const once = await turn(b, 'PHASE0_DUPLICATE', undefined, duplicateId);
    const duplicate = await gateway.request('chat.send', {sessionKey:b, message:'PHASE0_DUPLICATE', idempotencyKey:duplicateId, deliver:false});
    assert.equal(duplicate.runId, once.admitted.runId);
    assert.equal((await stats()).requests, before.requests + 1);
    check('same_idempotency_key_no_second_model_call');
    const abortsBefore = (await stats()).aborted;
    const slow = await gateway.request('chat.send', {sessionKey: b, agentId:'store-probe', message: 'PHASE0_SLOW', idempotencyKey:randomUUID(), deliver:false});
    const startedBefore = Date.now();
    while ((await stats()).activeSlow < 1) {
      if (Date.now() - startedBefore > 15_000) throw new Error('Slow run did not start');
      await new Promise(resolve => setTimeout(resolve, 50));
    }
    await gateway.request('chat.abort', {sessionKey:b, runId:slow.runId, userInitiated:true});
    assert.equal((await gateway.terminal(slow.runId, 15_000)).state, 'aborted');
    check('cancel_active_run');
    const abortDeadline = Date.now()+5000;
    while ((await stats()).aborted===abortsBefore && Date.now()<abortDeadline) await new Promise(resolve=>setTimeout(resolve,50));
    assert.equal((await stats()).aborted,abortsBefore+1);
    check('cancel_reaches_local_provider_request');
    const recovered = await turn(b, 'PHASE0_AFTER_CANCEL');assert.match(recovered.text, /PHASE0_OK/);
    check('session_usable_after_cancel');
    gateway.close();gateway = await new Gateway().connect();
    const continued = await turn(a, 'PHASE0_RECALL');assert.ok(continued.text.includes(markerA));
    check('reconnect_continues_session');
    fs.writeFileSync(statePath, JSON.stringify({a,b,markerA,markerB}), {mode:0o600});
  }
} catch (error) {
  results.push({name:'failure',status:'failed',error:error.message});
  console.error(error.stack);process.exitCode = 1;
} finally {
  gateway?.close();
  const prior = process.argv.includes('--after-restart') && fs.existsSync(resultPath)
    ? JSON.parse(fs.readFileSync(resultPath,'utf8')).checks : [];
  fs.writeFileSync(resultPath, JSON.stringify({mode:'offline_protocol_fixture',
    real_model_tested:false, paid_requests:0, checks:[...prior,...results]},null,2),{mode:0o600});
}
