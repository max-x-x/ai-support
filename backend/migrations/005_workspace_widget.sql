CREATE TABLE widget_sites (
    id text PRIMARY KEY, name text NOT NULL, origins jsonb NOT NULL,
    enabled boolean NOT NULL DEFAULT true, revision integer NOT NULL DEFAULT 1,
    updated_at timestamptz NOT NULL DEFAULT now()
);
INSERT INTO widget_sites(id,name,origins) VALUES
 ('demo-store','Softline · демосайт','["http://127.0.0.1:21882"]'),
 ('demo-partner','Партнёрский сайт','["http://localhost:21882"]');
CREATE TABLE widget_site_versions (
    site_id text NOT NULL REFERENCES widget_sites, revision integer NOT NULL,
    configuration jsonb NOT NULL, actor_id uuid REFERENCES staff_users,
    created_at timestamptz NOT NULL DEFAULT now(), PRIMARY KEY(site_id,revision)
);
INSERT INTO widget_site_versions(site_id,revision,configuration)
 SELECT id,revision,jsonb_build_object('name',name,'origins',origins,'enabled',enabled) FROM widget_sites;
ALTER TABLE client_sessions ADD COLUMN auth_kind text NOT NULL DEFAULT 'cookie' CHECK(auth_kind IN ('cookie','widget'));
ALTER TABLE client_sessions ADD COLUMN embedding_origin text;
ALTER TABLE conversations ADD COLUMN selected_offers jsonb NOT NULL DEFAULT '[]';
CREATE TABLE agent_profiles (
    revision bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    settings jsonb NOT NULL, prompt text NOT NULL, actor_id uuid REFERENCES staff_users,
    created_at timestamptz NOT NULL DEFAULT now()
);
INSERT INTO agent_profiles(settings,prompt) VALUES
 ('{"tone":"friendly","detail":"concise","clarify_limit":2,"greeting":"Поможем выбрать продукт и разобраться в условиях лицензии."}',
 'Тон: доброжелательный. Отвечай кратко. Не более 2 уточняющих вопросов за ход. Обязательная политика Store и серверные ограничения остаются в силе.');
CREATE TABLE agent_profile_head (id boolean PRIMARY KEY DEFAULT true CHECK(id), revision bigint NOT NULL REFERENCES agent_profiles);
INSERT INTO agent_profile_head(id,revision) SELECT true,max(revision) FROM agent_profiles;
ALTER TABLE agent_turns ADD COLUMN profile_revision bigint REFERENCES agent_profiles;
CREATE TABLE widget_limits (bucket text PRIMARY KEY, attempts integer NOT NULL, started_at timestamptz NOT NULL DEFAULT now());
