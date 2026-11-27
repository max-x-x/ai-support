ALTER TABLE conversations DROP CONSTRAINT conversations_status_check;
ALTER TABLE conversations ADD CONSTRAINT conversations_status_check CHECK(status IN ('bot_active','waiting_for_manager','manager_active','closed'));
ALTER TABLE conversations ADD CONSTRAINT bot_has_no_staff_owner CHECK(status<>'bot_active' OR owner_id IS NULL);
ALTER TABLE conversations ADD COLUMN requirements jsonb NOT NULL DEFAULT '{}';
ALTER TABLE conversations ADD COLUMN handoff_reason text;
ALTER TABLE conversations ADD COLUMN discount_requested boolean NOT NULL DEFAULT false;
ALTER TABLE messages DROP CONSTRAINT messages_author_role_check;
ALTER TABLE messages ADD CONSTRAINT messages_author_role_check CHECK(author_role IN ('customer','manager','assistant','system'));
ALTER TABLE messages ADD COLUMN evidence jsonb NOT NULL DEFAULT '[]';
ALTER TABLE messages ADD COLUMN presentation jsonb NOT NULL DEFAULT '{}';

CREATE TABLE agent_control (
    id boolean PRIMARY KEY DEFAULT true CHECK(id), enabled boolean NOT NULL DEFAULT false,
    mode text NOT NULL DEFAULT 'polza' CHECK(mode IN ('polza','fixture')),
    revision integer NOT NULL DEFAULT 0, changed_at timestamptz NOT NULL DEFAULT now()
);
INSERT INTO agent_control(id) VALUES(true);
CREATE TABLE agent_permits (
    id uuid PRIMARY KEY, mode text NOT NULL CHECK(mode IN ('polza','fixture')),
    cap_rub numeric(20,8) NOT NULL CHECK(cap_rub>0), max_requests integer NOT NULL CHECK(max_requests BETWEEN 1 AND 100),
    expires_at timestamptz NOT NULL, closed boolean NOT NULL DEFAULT false,
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX one_open_agent_permit ON agent_permits((true)) WHERE NOT closed;
CREATE TABLE agent_sessions (
    conversation_id uuid NOT NULL REFERENCES conversations, owner_epoch integer NOT NULL,
    session_key text NOT NULL UNIQUE, synced_seq integer NOT NULL DEFAULT 0,
    PRIMARY KEY(conversation_id,owner_epoch)
);
CREATE TABLE agent_turns (
    id uuid PRIMARY KEY, conversation_id uuid NOT NULL REFERENCES conversations,
    input_message_id uuid NOT NULL REFERENCES messages, input_seq integer NOT NULL,
    owner_epoch integer NOT NULL, session_key text NOT NULL,
    status text NOT NULL DEFAULT 'queued' CHECK(status IN ('queued','running','completed','cancelled','failed')),
    nonce text NOT NULL, tool_count integer NOT NULL DEFAULT 0, request_count integer NOT NULL DEFAULT 0,
    created_at timestamptz NOT NULL DEFAULT now(), started_at timestamptz, deadline timestamptz,
    finished_at timestamptz, cancel_requested boolean NOT NULL DEFAULT false,
    error_code text, output_message_id uuid REFERENCES messages,
    gateway_usage jsonb NOT NULL DEFAULT '{}',
    UNIQUE(input_message_id,owner_epoch)
);
CREATE INDEX agent_turn_queue ON agent_turns(created_at) WHERE status IN ('queued','running');
CREATE UNIQUE INDEX one_running_agent_turn ON agent_turns((true)) WHERE status='running';
CREATE TABLE agent_evidence (
    turn_id uuid NOT NULL REFERENCES agent_turns, ref text NOT NULL,
    kind text NOT NULL CHECK(kind IN ('catalog','knowledge')),
    version uuid NOT NULL REFERENCES import_runs, object_id text NOT NULL,
    source_id text, content_hash text NOT NULL, payload jsonb NOT NULL,
    PRIMARY KEY(turn_id,ref)
);
CREATE TABLE agent_tool_calls (
    turn_id uuid NOT NULL REFERENCES agent_turns, call_id text NOT NULL,
    name text NOT NULL, arguments_hash text NOT NULL, result jsonb NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(), PRIMARY KEY(turn_id,call_id)
);
CREATE TABLE sales_quotes (
    id uuid PRIMARY KEY, turn_id uuid NOT NULL REFERENCES agent_turns,
    conversation_id uuid NOT NULL REFERENCES conversations,
    request_hash text NOT NULL, currency text NOT NULL,
    subtotal numeric(22,2) NOT NULL, discount_percent integer NOT NULL CHECK(discount_percent IN (0,5)),
    discount_amount numeric(22,2) NOT NULL, total numeric(22,2) NOT NULL,
    policy_version text NOT NULL, lines jsonb NOT NULL, needs_confirmation boolean NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(), UNIQUE(turn_id,request_hash),
    CHECK(total=subtotal-discount_amount AND total>=0)
);
CREATE TABLE provider_requests (
    id uuid PRIMARY KEY, turn_id uuid NOT NULL REFERENCES agent_turns,
    permit_id uuid NOT NULL REFERENCES agent_permits, mode text NOT NULL,
    reserve_rub numeric(20,8) NOT NULL, cost_rub numeric(20,8),
    status text NOT NULL DEFAULT 'reserved', usage jsonb NOT NULL DEFAULT '{}',
    provider_request_id text, input_bytes integer NOT NULL,
    started_at timestamptz NOT NULL DEFAULT now(), finished_at timestamptz,
    CHECK(cost_rub IS NULL OR cost_rub>=0)
);
CREATE INDEX provider_requests_permit ON provider_requests(permit_id);
