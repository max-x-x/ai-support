// Integer ruble reservation for a bounded, synthetic Phase 0 run.
// Reservations are never refunded, including errors, retries and cancellation.
export const MODEL = 'openai/gpt-6-luna-pro';
export const REQUEST_RESERVE_MICRO_RUB = 7_000_000;
export const MAX_BODY_BYTES = 65_536;
export const MAX_OUTPUT_TOKENS = 4096;
export const MAX_REQUESTS = 24;

export function validateRequest(body, bytes) {
  if (bytes > MAX_BODY_BYTES || body.model !== MODEL || body.stream !== true) throw new Error('Request outside live probe contract');
  if (!Array.isArray(body.messages) || body.messages.length > 64 || !body.messages.length) throw new Error('Invalid message list');
  for (const msg of body.messages) {
    if (!['system','developer','user','assistant','tool'].includes(msg.role)) throw new Error('Unsupported role');
    if (msg.content != null && typeof msg.content !== 'string'
      && (!Array.isArray(msg.content) || msg.content.some(p=>p.type!=='text' || typeof p.text!=='string'))) throw new Error('Text-only probes required');
  }
  if ((body.tools ?? []).some(t=>t.type!=='function' || t.function?.name!=='phase0_context_probe')) throw new Error('Only the read-only probe tool is permitted');
  const request = {model:MODEL, messages:body.messages, stream:true,
    stream_options:{include_usage:true}, max_tokens:MAX_OUTPUT_TOKENS,
    provider:{only:['openai'],allow_fallbacks:false,max_price:{prompt:50,completion:250}}};
  if (body.tools?.length) {request.tools=body.tools;request.tool_choice='auto';request.parallel_tool_calls=false;}
  // Leave the selected Pro model's default reasoning intact.
  return request;
}

export function reserve(ledger, requestId, now=Date.now()) {
  if (ledger.closed || now>ledger.expiresAt) throw new Error('Live permit closed or expired');
  if (ledger.requests.length>=MAX_REQUESTS) throw new Error('Request count limit reached');
  if (ledger.reservedMicroRub+REQUEST_RESERVE_MICRO_RUB>ledger.capMicroRub) throw new Error('Ruble reservation limit reached');
  ledger.reservedMicroRub+=REQUEST_RESERVE_MICRO_RUB;
  const entry={id:requestId,status:'reserved',startedAt:now,reserveMicroRub:REQUEST_RESERVE_MICRO_RUB};
  ledger.requests.push(entry);
  return entry;
}
