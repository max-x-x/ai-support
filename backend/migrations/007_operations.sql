CREATE TABLE update_schedules (
    kind text PRIMARY KEY CHECK(kind IN ('catalog','knowledge')),
    enabled boolean NOT NULL DEFAULT true, revision integer NOT NULL DEFAULT 1,
    next_run_at timestamptz NOT NULL DEFAULT now()+interval '24 hours',
    changed_at timestamptz NOT NULL DEFAULT now(), changed_by uuid REFERENCES staff_users
);
INSERT INTO update_schedules(kind) VALUES('catalog'),('knowledge');
CREATE TABLE update_jobs (
    id uuid PRIMARY KEY, kind text NOT NULL REFERENCES update_schedules,
    trigger text NOT NULL CHECK(trigger IN ('manual','scheduled')),
    scheduled_day date, requested_by uuid REFERENCES staff_users,
    status text NOT NULL DEFAULT 'queued' CHECK(status IN ('queued','fetching','importing','unchanged','succeeded','failed')),
    attempts integer NOT NULL DEFAULT 0, import_id uuid REFERENCES import_runs,
    created_at timestamptz NOT NULL DEFAULT now(), started_at timestamptz, checked_at timestamptz, finished_at timestamptz,
    bytes bigint, checksum text, error_code text,
    UNIQUE(kind,scheduled_day)
);
CREATE UNIQUE INDEX one_pending_update ON update_jobs(kind) WHERE status IN ('queued','fetching','importing');
CREATE TABLE conversation_outcomes (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    conversation_id uuid NOT NULL REFERENCES conversations,
    customer_seq integer NOT NULL, answer_id uuid NOT NULL REFERENCES messages,
    outcome text NOT NULL CHECK(outcome IN ('resolved','not_resolved')),
    actor_kind text NOT NULL CHECK(actor_kind IN ('customer','staff')),
    actor_id uuid NOT NULL, request_id uuid NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(), UNIQUE(conversation_id,request_id)
);
CREATE TABLE measurement_samples (
    conversation_id uuid PRIMARY KEY REFERENCES conversations,
    label text NOT NULL, actor_id uuid NOT NULL REFERENCES staff_users,
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE economic_settings (
    id boolean PRIMARY KEY DEFAULT true CHECK(id), revision integer NOT NULL DEFAULT 1,
    settings jsonb NOT NULL,
    changed_at timestamptz NOT NULL DEFAULT now(), changed_by uuid REFERENCES staff_users
);
INSERT INTO economic_settings(id,settings) VALUES(true,
    '{"conversations":500,"months":6,"hosting_monthly_rub":null,"maintenance_monthly_rub":null,"labor_hour_rub":null,"manual_minutes":20,"automation_share":"0.30"}');
ALTER TABLE provider_requests ADD COLUMN model text NOT NULL DEFAULT 'openai/gpt-6-luna-pro';
ALTER TABLE provider_requests ADD COLUMN first_content_at timestamptz;
