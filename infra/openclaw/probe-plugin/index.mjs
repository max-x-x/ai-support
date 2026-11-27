// New project code. Uses the public OpenClaw v2026.11.10 plugin contract.
export function probeResult(ctx, args, binding) {
  if (!args || Object.keys(args).some(key => key !== 'echo') || typeof args.echo !== 'string' || args.echo.length > 100) {
    throw new Error('Only echo is accepted; model arguments cannot supply authority');
  }
  if (!ctx.runId || !ctx.sessionId || !ctx.sessionKey || ctx.agentId !== 'store-probe'
    || binding?.sessionKey !== ctx.sessionKey || binding.runId !== ctx.runId || typeof binding.conversationId !== 'string'
    || !Number.isSafeInteger(binding.ownerEpoch) || binding.ownerEpoch < 1
    || typeof ctx.assertInvocationCurrent !== 'function') {
    throw new Error('Missing trusted run/session binding');
  }
  ctx.assertInvocationCurrent();
  return {echo: args.echo, agentId: ctx.agentId, sessionKey: ctx.sessionKey,
    sessionId: ctx.sessionId, runId: ctx.runId,
    conversationId: binding.conversationId, ownerEpoch: binding.ownerEpoch};
}

export default {
  id: 'phase0-probe',
  register(api) {
    api.registerTool({contextVersion: 2, create(ctx) {
      return {
        name: 'phase0_context_probe',
        label: 'Read trusted context',
        description: 'Read-only Phase 0 probe. Echo a short marker; identity comes from the host.',
        parameters: {type: 'object', properties: {echo: {type: 'string', maxLength: 100}},
          required: ['echo'], additionalProperties: false},
        async execute(_callId, args) {
          // Session/run identity comes from the SDK, never from args. The real
          // backend will resolve current ownership from its own DB in phase 1/3.
          ctx.assertInvocationCurrent();
          const authority = process.env.PROBE_AUTHORITY_URL ?? 'http://mock-provider:8080';
          const response = await fetch(authority + '/bindings/' + encodeURIComponent(ctx.sessionKey), {
            headers: {Authorization: `Bearer ${process.env.OPENCLAW_GATEWAY_TOKEN}`},
            signal: AbortSignal.timeout(3000),
          });
          const binding = response.ok ? await response.json() : undefined;
          const result = probeResult(ctx, args, binding);
          return {content: [{type: 'text', text: JSON.stringify(result)}], details: result};
        },
      };
    }}, {name: 'phase0_context_probe', workspaceAccess: false});
  },
};
