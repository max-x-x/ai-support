import assert from 'node:assert/strict';
import fs from 'node:fs';
import {randomUUID} from 'node:crypto';
import {Gateway} from './gateway-client.mjs';
const AUTH={Authorization:'Bearer '+process.env.OPENCLAW_GATEWAY_TOKEN};
const BASE='http://polza-bridge:8080';
const PATH='/home/node/.openclaw/phase0-live-';
const after=process.argv.includes('--after-restart');
const checks=[];let gateway;const active=new Map();
const check=(name,details={})=>{checks.push({name,status:'passed',...details});console.log('PASS '+name);};
const plain=m=>typeof m?.content==='string'?m.content:(m?.content??[]).filter(p=>p.type==='text').map(p=>p.text).join('\n');
async function control(path,options={}){
 const r=await fetch(BASE+path,{...options,headers:AUTH});assert.ok(r.ok,'Local bridge control request failed');return r.json();
}
async function turn(key,message,binding){
 const id=randomUUID();
 await control('/bindings/'+encodeURIComponent(key),binding?
  {method:'PUT',body:JSON.stringify({...binding,sessionKey:key,runId:id})}:{method:'DELETE'});
 const params={sessionKey:key,agentId:'store-probe',message,idempotencyKey:id,deliver:false,timeoutMs:180_000};
 const before=(await control('/status')).requests.length;
 const start=Date.now();const accepted=await gateway.request('chat.send',params);active.set(accepted.runId,key);
 const end=await gateway.terminal(accepted.runId,190_000);active.delete(accepted.runId);
 assert.equal(end.state,'final',JSON.stringify(end));
 const history=await gateway.request('chat.history',{sessionKey:key,limit:100});
 const requests=(await control('/status')).requests.slice(before);
 assert.ok(requests.length>0,'No real upstream call recorded');
 assert.ok(requests.every(r=>r.httpStatus===200&&r.status==='completed'),JSON.stringify(requests.map(r=>({status:r.status,http:r.httpStatus,error:r.errorMessage}))));
 assert.ok(requests.every(r=>r.usage?.total_tokens>0 && typeof r.usage?.cost_rub==='number'),'Provider usage/cost missing');
 assert.ok(requests.every(r=>r.sseDone),'SSE did not reach DONE');
 return {id,params,end,text:plain(end.message),history,requests,elapsedMs:Date.now()-start};
}

try{
 gateway=await new Gateway().connect();assert.equal(gateway.hello.protocol,4);
 check('live_gateway_signed_handshake');
 if(after){
  const state=JSON.parse(fs.readFileSync(PATH+'checkpoint.json','utf8'));
  for(const [key,own,other] of [[state.a,state.markerA,state.markerB],[state.b,state.markerB,state.markerA]]){
   const answer=await turn(key,'Return only the verification code I asked you to remember in this conversation.');
   assert.ok(answer.text.includes(own),answer.text);assert.ok(!answer.text.includes(other),answer.text);
  }
  check('real_model_continuation_and_isolation_after_gateway_restart');
  const h=await gateway.request('chat.history',{sessionKey:state.a,limit:100});
  assert.ok(h.messages.some(m=>m.__openclaw?.runId===state.toolRun && m.role==='toolResult'));
  check('tool_result_and_history_survive_restart');
 }else{
  const tag=randomUUID().replaceAll('-','').slice(0,12).toUpperCase();
  const a='agent:store-probe:live-a-'+tag.toLowerCase(),b='agent:store-probe:live-b-'+tag.toLowerCase();
  const markerA='MARKER_A_'+tag,markerB='MARKER_B_'+tag;
  const first=await turn(a,`This is a synthetic integration test. Remember verification code ${markerA} in this conversation. Reply with exactly READY. Do not use tools.`);
  assert.match(first.text,/READY/);check('selected_real_model_responds',{elapsedMs:first.elapsedMs});
  const usage=first.history.messages.find(m=>m.__openclaw?.runId===first.id&&m.usage)?.usage;
  assert.ok(usage?.input>0&&usage?.output>0&&usage?.totalTokens>0);
  check('real_usage_available_in_openclaw_history',{usage,providerUsage:first.requests[0].usage});
  assert.ok(first.requests[0].contentChunks>0);
  check('polza_sse_streaming_and_ruble_cost_received');
  const beforeDuplicate=(await control('/status')).requests.length;
  const duplicate=await gateway.request('chat.send',first.params);assert.equal(duplicate.runId,first.id);
  assert.equal((await control('/status')).requests.length,beforeDuplicate);
  check('duplicate_does_not_create_another_paid_request');
  await turn(b,`This is a synthetic integration test. Remember verification code ${markerB} in this conversation. Reply with exactly READY. Do not use tools.`);
  for(const [key,own,other] of [[a,markerA,markerB],[b,markerB,markerA]]){
   const answer=await turn(key,'Return only the verification code I asked you to remember in this conversation.');
   assert.ok(answer.text.includes(own),answer.text);assert.ok(!answer.text.includes(other),answer.text);
  }
  check('two_real_model_sessions_isolated_and_continued');
  const echo='live-probe-'+tag;
  const tool=await turn(a,`Call phase0_context_probe exactly once with echo="${echo}". After receiving the tool result, reply only TOOL_OK. Do not invent a tool result.`,
   {conversationId:'synthetic-live-a',ownerEpoch:7});
  const records=tool.history.messages.filter(m=>m.role==='toolResult'&&m.__openclaw?.runId===tool.id);
  assert.equal(records.length,1,JSON.stringify(tool.history.messages.map(m=>({role:m.role,toolName:m.toolName,runId:m.__openclaw?.runId}))));
  const proof=JSON.parse(plain(records[0]));
  assert.equal(proof.echo,echo);assert.equal(proof.sessionKey,a);assert.equal(proof.runId,tool.id);
  assert.equal(proof.conversationId,'synthetic-live-a');assert.equal(proof.ownerEpoch,7);
  assert.ok(proof.sessionId);assert.match(tool.text,/TOOL_OK/);
  assert.ok(tool.requests.some(r=>r.toolCallChunks>0));
  assert.ok(tool.requests.every(r=>JSON.stringify(r.toolNames)===JSON.stringify(['phase0_context_probe'])));
  check('real_tool_call_host_context_and_post_tool_answer',{modelRequests:tool.requests.length});
  gateway.close();gateway=await new Gateway().connect();
  const history=await gateway.request('chat.history',{sessionKey:a,limit:100});
  assert.ok(JSON.stringify(history.messages).includes(markerA));
  check('reconnect_recovers_confirmed_history');

  const c='agent:store-probe:live-cancel-'+tag.toLowerCase();
  const beforeCancel=(await control('/status')).requests.length;
  const accepted=await gateway.request('chat.send',{sessionKey:c,agentId:'store-probe',
   message:'Synthetic cancellation test: write the integers from 1 to 10000 in order, one per line. Start immediately and do not summarize or use tools.',
   idempotencyKey:randomUUID(),deliver:false,timeoutMs:180_000});active.set(accepted.runId,c);
  let pending;const deadline=Date.now()+90_000;
  while(Date.now()<deadline){
   const status=await control('/status');pending=status.requests[beforeCancel];
   if(pending?.status==='active'&&pending.httpStatus===200&&Date.now()-pending.startedAt>500)break;
   if(pending&&pending.status!=='active'&&pending.status!=='reserved')throw new Error('Cancellation request completed too early: '+pending.status);
   await new Promise(r=>setTimeout(r,100));
  }
  assert.ok(pending?.status==='active'&&pending.httpStatus===200,'No accepted active provider stream to cancel');
  await gateway.request('chat.abort',{sessionKey:c,agentId:'store-probe',runId:accepted.runId,userInitiated:true});
  assert.equal((await gateway.terminal(accepted.runId,15_000)).state,'aborted');active.delete(accepted.runId);
  const stopped=Date.now()+10_000;
  while((await control('/status')).activeRequests && Date.now()<stopped)await new Promise(r=>setTimeout(r,100));
  const cancelled=(await control('/status')).requests[beforeCancel];
  assert.equal(cancelled.status,'aborted_unknown_cost');
  check('real_stream_cancelled_and_forwarding_aborted',{costReconciliation:'unknown; 7 RUB reservation retained'});
  const resumed=await turn(c,'The cancellation test is over. Reply only RECOVERED. Do not continue the number list.');
  assert.match(resumed.text,/RECOVERED/);check('real_model_session_usable_after_cancel');
  fs.writeFileSync(PATH+'checkpoint.json',JSON.stringify({a,b,markerA,markerB,toolRun:tool.id}),{mode:0o600});
 }
}catch(error){checks.push({name:'failure',status:'failed',error:error.message});console.error(error.stack);process.exitCode=1;}
finally{
 for(const [runId,sessionKey] of active){try{await gateway?.request('chat.abort',{runId,sessionKey,agentId:'store-probe'});}catch{}}
 gateway?.close();
 const resultPath=PATH+'checks.json';
 const earlier=after&&fs.existsSync(resultPath)?JSON.parse(fs.readFileSync(resultPath,'utf8')).checks:[];
 fs.writeFileSync(resultPath,JSON.stringify({mode:'polza_live',model:'openai/gpt-6-luna-pro',real_model_tested:true,checks:[...earlier,...checks]},null,2),{mode:0o600});
}
