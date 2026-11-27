import test from 'node:test';
import assert from 'node:assert/strict';
import {reserve,validateRequest,MODEL,MAX_REQUESTS} from './live-budget.mjs';
const ledger=()=>({expiresAt:100,capMicroRub:14_000_000,reservedMicroRub:0,requests:[],closed:false});
test('reserve before sending; third call rejected, cancellation not refunded',()=>{
 const l=ledger();reserve(l,'1',1).status='aborted_unknown_cost';reserve(l,'2',1);
 assert.throws(()=>reserve(l,'3',1),/Ruble/);assert.equal(l.requests.length,2);
});
test('closed, expired, or exhausted run cannot call a provider',()=>{
 const l=ledger();l.closed=true;assert.throws(()=>reserve(l,'1',1),/closed/);
 l.closed=false;assert.throws(()=>reserve(l,'1',101),/expired/);
 l.requests=Array(MAX_REQUESTS).fill({});assert.throws(()=>reserve(l,'1',1),/count/);
});
test('enforce exact model, text-only content, tool allowlist and request bounds',()=>{
 const b={model:MODEL,stream:true,messages:[{role:'user',content:'synthetic'}]};
 const v=validateRequest(b,100);assert.equal(v.max_tokens,4096);assert.deepEqual(v.provider.only,['openai']);assert.equal(v.provider.allow_fallbacks,false);
 for(const bad of [{...b,model:'other'},{...b,stream:false},{...b,tools:[{type:'web_search'}]},
   {...b,messages:[{role:'user',content:[{type:'image_url'}]}]}])assert.throws(()=>validateRequest(bad,100));
 assert.throws(()=>validateRequest(b,100000));
});
