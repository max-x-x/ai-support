ALTER TABLE agent_permits ADD COLUMN kind text NOT NULL DEFAULT 'temporary'
    CHECK(kind IN ('temporary','daily'));
ALTER TABLE agent_permits ADD CONSTRAINT daily_permit_is_live CHECK(kind<>'daily' OR mode='polza');
ALTER TABLE provider_requests ADD COLUMN budget_day date;
UPDATE provider_requests SET budget_day=(started_at AT TIME ZONE 'Europe/Moscow')::date;
ALTER TABLE provider_requests ALTER COLUMN budget_day SET NOT NULL;
ALTER TABLE provider_requests ALTER COLUMN budget_day SET DEFAULT (now() AT TIME ZONE 'Europe/Moscow')::date;
CREATE INDEX provider_requests_daily ON provider_requests(budget_day) WHERE mode='polza';
CREATE INDEX provider_requests_unsettled ON provider_requests(id) WHERE mode='polza' AND cost_rub IS NULL;
