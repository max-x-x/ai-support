import fs from 'node:fs';

const specifications = JSON.parse(fs.readFileSync(new URL('./tools.json', import.meta.url), 'utf8'));
export default {
  id: 'store-support',
  register(api) {
    for (const spec of specifications) {
      api.registerTool({contextVersion: 2, create(ctx) {
        return {...spec, async execute(callId, args) {
          if (ctx.agentId !== 'store' || !ctx.runId || !ctx.sessionId || !ctx.sessionKey || typeof ctx.assertInvocationCurrent !== 'function') {
            throw new Error('Trusted Store execution context is required');
          }
          ctx.assertInvocationCurrent();
          const response = await fetch('http://api:8000/internal/agent/tools', {
            method: 'POST',
            headers: {'Content-Type': 'application/json', Authorization: 'Bearer ' + process.env.SUPPORT_INTERNAL_TOKEN},
            signal: AbortSignal.timeout(8000),
            body: JSON.stringify({run_id: ctx.runId, session_key: ctx.sessionKey, session_id: ctx.sessionId,
              agent_id: ctx.agentId, call_id: callId, name: spec.name, arguments: args}),
          });
          if (!response.ok) throw new Error('Store tool rejected: ' + response.status);
          const result = await response.json();
          ctx.assertInvocationCurrent();
          return {content: [{type: 'text', text: JSON.stringify(result)}], details: result};
        }};
      }}, {name: spec.name, workspaceAccess: false});
    }
  },
};
