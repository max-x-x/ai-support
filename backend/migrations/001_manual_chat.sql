CREATE TABLE staff_users (
    id uuid PRIMARY KEY, email text NOT NULL UNIQUE, display_name text NOT NULL,
    role text NOT NULL CHECK (role IN ('admin','manager')), password_hash text NOT NULL,
    enabled boolean NOT NULL DEFAULT true, created_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE staff_sessions (
    id uuid PRIMARY KEY, token_hash text NOT NULL UNIQUE, user_id uuid NOT NULL REFERENCES staff_users,
    expires_at timestamptz NOT NULL, revoked boolean NOT NULL DEFAULT false,
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE client_sessions (
    id uuid PRIMARY KEY, token_hash text NOT NULL UNIQUE, site_id text NOT NULL,
    display_name text NOT NULL, expires_at timestamptz NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE conversations (
    id uuid PRIMARY KEY, customer_id uuid NOT NULL UNIQUE REFERENCES client_sessions,
    status text NOT NULL DEFAULT 'waiting_for_manager' CHECK (status IN ('waiting_for_manager','manager_active','closed')),
    owner_id uuid REFERENCES staff_users, owner_epoch integer NOT NULL DEFAULT 0 CHECK(owner_epoch>=0),
    subject text NOT NULL DEFAULT 'Новое обращение', revision integer NOT NULL DEFAULT 0,
    last_message_seq integer NOT NULL DEFAULT 0,
    created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now(),
    CHECK ((status='manager_active' AND owner_id IS NOT NULL) OR status<>'manager_active'),
    CHECK (status<>'waiting_for_manager' OR owner_id IS NULL)
);
CREATE INDEX conversations_queue ON conversations(status,updated_at DESC);
CREATE TABLE channel_bindings (
    id uuid PRIMARY KEY, conversation_id uuid NOT NULL UNIQUE REFERENCES conversations,
    channel text NOT NULL, account_id text NOT NULL, external_thread_id text NOT NULL,
    UNIQUE(channel,account_id,external_thread_id)
);
CREATE TABLE messages (
    id uuid PRIMARY KEY, conversation_id uuid NOT NULL REFERENCES conversations,
    seq integer NOT NULL, author_role text NOT NULL CHECK(author_role IN ('customer','manager','system')),
    sender_key text NOT NULL, author_label text NOT NULL, body text NOT NULL CHECK(char_length(body) BETWEEN 1 AND 4000),
    external_message_id text NOT NULL, created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE(conversation_id,seq), UNIQUE(conversation_id,sender_key,external_message_id)
);
CREATE TABLE outbox (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, conversation_id uuid NOT NULL REFERENCES conversations,
    channel text NOT NULL, kind text NOT NULL, payload jsonb NOT NULL,
    state text NOT NULL DEFAULT 'pending' CHECK(state IN ('pending','delivered','failed')),
    attempts integer NOT NULL DEFAULT 0, available_at timestamptz NOT NULL DEFAULT now(),
    created_at timestamptz NOT NULL DEFAULT now(), delivered_at timestamptz, receipt jsonb,
    last_error text
);
CREATE INDEX outbox_pending ON outbox(available_at,id) WHERE state='pending';
CREATE INDEX outbox_conversation ON outbox(conversation_id,id) WHERE state='pending';
CREATE TABLE stream_events (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, outbox_id bigint NOT NULL UNIQUE REFERENCES outbox,
    conversation_id uuid NOT NULL REFERENCES conversations, kind text NOT NULL, payload jsonb NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX stream_events_conversation ON stream_events(conversation_id,id);
CREATE TABLE audit_events (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, conversation_id uuid REFERENCES conversations,
    actor_id uuid REFERENCES staff_users, action text NOT NULL, metadata jsonb NOT NULL DEFAULT '{}',
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE login_limits (
    bucket text PRIMARY KEY, attempts integer NOT NULL, started_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE worker_heartbeats (name text PRIMARY KEY, last_seen timestamptz NOT NULL DEFAULT now());
CREATE FUNCTION reject_message_mutation() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN RAISE EXCEPTION 'messages are immutable'; END $$;
CREATE TRIGGER messages_immutable BEFORE UPDATE OR DELETE ON messages
    FOR EACH ROW EXECUTE FUNCTION reject_message_mutation();
