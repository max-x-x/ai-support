// Test-only forwarding bridge. It never generates or substitutes model output.
import http from 'node:http';
import fs from 'node:fs';
import {randomUUID,timingSafeEqual} from 'node:crypto';
import {once} from 'node:events';
import {reserve,validateRequest,MAX_BODY_BYTES} from './live-budget.mjs';

const key=fs.readFileSync('/run/secrets/polza_key','utf8').trim();
const initial=JSON.parse(fs.readFileSync('/config/permit.json','utf8'));
const ledgerPath='/ledger/ledger.json';
const ledger=fs.existsSync(ledgerPath)?JSON.parse(fs.readFileSync(ledgerPath,'utf8')):
  {...initial,reservedMicroRub:0,closed:false,requests:[]};
if(ledger.runId!==initial.runId) throw new Error('Ledger belongs to another run; refusing budget reset');
for(const entry of ledger.requests) if(entry.status==='reserved'||entry.status==='active') entry.status='interrupted_unknown_cost';
const bindings=new Map();
const active=new Set();
function persist(){
  const temporary=ledgerPath+'.tmp';
  const fd=fs.openSync(temporary,'w',0o600);
  try{fs.writeFileSync(fd,JSON.stringify(ledger,null,2));fs.fsyncSync(fd);}finally{fs.closeSync(fd);}
  fs.renameSync(temporary,ledgerPath);
  const dir=fs.openSync('/ledger','r');try{fs.fsyncSync(dir);}finally{fs.closeSync(dir);}
}
persist();
function authorized(req,token){
  const got=Buffer.from(req.headers.authorization??'');const expected=Buffer.from('Bearer '+token);
  return got.length===expected.length&&timingSafeEqual(got,expected);
}
async function readBody(req,max){req.setEncoding('utf8');let text='';for await(const chunk of req){text+=chunk;if(Buffer.byteLength(text)>max)throw new Error('Body too large');}return text;}
function json(res,status,data){res.writeHead(status,{'Content-Type':'application/json'});res.end(JSON.stringify(data));}

http.createServer(async(req,res)=>{
  try{
    if(req.url==='/health')return res.end('ok');
    if(req.url==='/status'||req.url==='/disarm'||req.url.startsWith('/bindings/')){
      if(!authorized(req,process.env.OPENCLAW_GATEWAY_TOKEN))return json(res,401,{error:'unauthorized'});
      if(req.url==='/status')return json(res,200,{...ledger,activeRequests:active.size});
      if(req.url==='/disarm'&&req.method==='POST'){ledger.closed=true;persist();for(const c of active)c.abort();return json(res,200,{closed:true});}
      if(req.url.startsWith('/bindings/')){
        const session=decodeURIComponent(req.url.slice('/bindings/'.length));
        if(req.method==='PUT'){bindings.set(session,JSON.parse(await readBody(req,4096)));return json(res,200,{ok:true});}
        if(req.method==='DELETE'){bindings.delete(session);return json(res,200,{ok:true});}
        return json(res,bindings.has(session)?200:404,bindings.get(session)??{});
      }
      return json(res,405,{error:'unsupported method'});
    }
    if(req.url!=='/v1/chat/completions'||req.method!=='POST')return json(res,404,{error:'unsupported endpoint'});
    if(!authorized(req,process.env.PHASE0_BRIDGE_TOKEN))return json(res,401,{error:'unauthorized'});
    if(active.size)return json(res,409,{error:{message:'One live request at a time'}});
    const raw=await readBody(req,MAX_BODY_BYTES);
    const body=validateRequest(JSON.parse(raw),Buffer.byteLength(raw));
    if(active.size)return json(res,409,{error:{message:'One live request at a time'}});
    let entry;
    try{entry=reserve(ledger,randomUUID());persist();}catch{return json(res,403,{error:{message:'Live budget or permit exhausted'}});}
    const controller=new AbortController();active.add(controller);
    const started=Date.now();let done=false,buffer='';
    const timer=setTimeout(()=>controller.abort(),180_000);
    res.on('close',()=>{if(!done)controller.abort();});
    entry.status='active';entry.toolNames=(body.tools??[]).map(t=>t.function.name);entry.inputBytes=Buffer.byteLength(raw);persist();
    function inspectFrame(frame){
      for(const line of frame.split('\n')){
        if(!line.startsWith('data:'))continue;
        const data=line.slice(5).trim();if(data==='[DONE]'){entry.sseDone=true;continue;}
        let item;try{item=JSON.parse(data);}catch{continue;}
        if(item.id)entry.providerRequestId=item.id;
        if(item.model)entry.responseModel=item.model;
        if(item.provider)entry.provider=item.provider;
        if(item.usage){entry.usage=item.usage;persist();}
        if(item.error)entry.providerError=true;
        if(item.choices?.some(c=>c.delta?.content))entry.contentChunks=(entry.contentChunks??0)+1;
        if(item.choices?.some(c=>c.delta?.tool_calls))entry.toolCallChunks=(entry.toolCallChunks??0)+1;
      }
    }
    try{
      // The only remote endpoint used by this service. No arbitrary URL/redirect.
      const upstream=await fetch('https://polza.ai/api/v1/chat/completions',{
        method:'POST',headers:{Authorization:'Bearer '+key,'Content-Type':'application/json'},
        body:JSON.stringify(body),signal:controller.signal,redirect:'error'});
      entry.httpStatus=upstream.status;entry.headersMs=Date.now()-started;persist();
      if(!upstream.ok){
        // Preserve only a sanitized provider message; never headers or a key.
        let error;try{error=await upstream.json();}catch{error={};}
        const message=String(error.error?.message??error.message??'Provider rejected request').replaceAll(key,'[redacted]').slice(0,700);
        entry.status='http_error';entry.errorMessage=message;
        return json(res,upstream.status,{error:{message}});
      }
      res.writeHead(200,{'Content-Type':'text/event-stream','Cache-Control':'no-cache'});
      const decoder=new TextDecoder();
      for await(const chunk of upstream.body){
        buffer+=decoder.decode(chunk,{stream:true}).replaceAll('\r\n','\n');
        let boundary;while((boundary=buffer.indexOf('\n\n'))>=0){inspectFrame(buffer.slice(0,boundary));buffer=buffer.slice(boundary+2);}
        if(!res.write(chunk))await Promise.race([once(res,'drain'),once(res,'close').then(()=>{throw new Error('downstream closed');})]);
      }
      if(buffer.trim())inspectFrame(buffer);
      entry.status=entry.sseDone&&!entry.providerError?'completed':'incomplete';done=true;res.end();
    }catch{
      entry.status=controller.signal.aborted?'aborted_unknown_cost':'transport_error_unknown_cost';
      if(!res.headersSent&&!res.destroyed)json(res,502,{error:{message:'Live upstream interrupted; see local ledger'}});
      else res.destroy();
    }finally{
      done=true;clearTimeout(timer);active.delete(controller);entry.elapsedMs=Date.now()-started;persist();
      console.log(JSON.stringify({request:entry.id,status:entry.status,http:entry.httpStatus,costRub:entry.usage?.cost_rub??null}));
    }
  }catch(error){if(!res.headersSent)json(res,400,{error:{message:String(error.message).slice(0,150)}});else res.destroy();}
}).listen(8080,'0.0.0.0',()=>console.log('Bounded Polza bridge ready; no automatic model calls'));
