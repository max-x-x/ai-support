-- Capture the entire head token before fetching; timestamps detect an A -> B -> A race.
ALTER TABLE update_jobs ADD COLUMN expected_import_id uuid REFERENCES import_runs;
ALTER TABLE update_jobs ADD COLUMN expected_activated_at timestamptz;
ALTER TABLE update_jobs ADD COLUMN head_captured boolean NOT NULL DEFAULT false;
ALTER TABLE update_jobs DROP CONSTRAINT update_jobs_status_check;
ALTER TABLE update_jobs ADD CONSTRAINT update_jobs_status_check
    CHECK(status IN ('queued','fetching','importing','unchanged','succeeded','failed','superseded'));

ALTER TABLE outbox ADD COLUMN retry_generation integer NOT NULL DEFAULT 0 CHECK(retry_generation>=0);
CREATE INDEX outbox_failed ON outbox(id DESC) WHERE state='failed';
CREATE INDEX outbox_blocking ON outbox(conversation_id,id) WHERE state<>'delivered';
CREATE INDEX conversations_page ON conversations(updated_at DESC,id DESC) WHERE last_message_seq>0;
CREATE INDEX conversations_status_page ON conversations(status,updated_at DESC,id DESC) WHERE last_message_seq>0;
CREATE INDEX conversations_owner_page ON conversations(owner_id,updated_at DESC,id DESC) WHERE last_message_seq>0 AND status='manager_active';
