CREATE TABLE import_runs (
    id uuid PRIMARY KEY,
    kind text NOT NULL CHECK(kind IN ('catalog','knowledge')),
    source_key text NOT NULL, source_sha256 text NOT NULL CHECK(length(source_sha256)=64),
    parser_version integer NOT NULL, source_metadata jsonb NOT NULL,
    status text NOT NULL DEFAULT 'queued' CHECK(status IN ('queued','running','succeeded','failed')),
    attempts integer NOT NULL DEFAULT 0, progress integer NOT NULL DEFAULT 0,
    stats jsonb NOT NULL DEFAULT '{}', error_code text, error_message text,
    requested_by uuid REFERENCES staff_users,
    requested_at timestamptz NOT NULL DEFAULT now(), started_at timestamptz, finished_at timestamptz,
    UNIQUE(kind,source_sha256,parser_version), UNIQUE(id,kind)
);
CREATE INDEX import_queue ON import_runs(requested_at) WHERE status IN ('queued','running');
CREATE TABLE data_heads (
    kind text PRIMARY KEY CHECK(kind IN ('catalog','knowledge')), import_id uuid NOT NULL,
    activated_at timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY(import_id,kind) REFERENCES import_runs(id,kind)
);
CREATE TABLE catalog_categories (
    import_id uuid NOT NULL REFERENCES import_runs, category_id text NOT NULL,
    parent_id text, name text NOT NULL, PRIMARY KEY(import_id,category_id)
);
CREATE TABLE catalog_offers (
    import_id uuid NOT NULL REFERENCES import_runs, offer_id text NOT NULL,
    product_key text NOT NULL, group_id text, category_id text,
    name text NOT NULL, name_normalized text NOT NULL, name_hash text NOT NULL,
    vendor text NOT NULL, vendor_code text NOT NULL, vendor_code_normalized text NOT NULL,
    product_type text NOT NULL, url text, price numeric(22,4), price_raw text,
    price_state text NOT NULL CHECK(price_state IN ('positive','zero','missing','invalid')),
    currency text, currency_raw text NOT NULL,
    available boolean, needs_confirmation boolean NOT NULL,
    license_kind text NOT NULL CHECK(license_kind IN ('new','renewal','upgrade','unknown')),
    license jsonb NOT NULL, params jsonb NOT NULL, attributes jsonb NOT NULL,
    description text NOT NULL, source_data jsonb NOT NULL, flags jsonb NOT NULL,
    content_hash text NOT NULL, search_text text NOT NULL,
    search_vector tsvector GENERATED ALWAYS AS (
        setweight(to_tsvector('simple',name || ' ' || vendor_code),'A') ||
        setweight(to_tsvector('russian',search_text),'B')
    ) STORED,
    PRIMARY KEY(import_id,offer_id),
    FOREIGN KEY(import_id,category_id) REFERENCES catalog_categories(import_id,category_id)
);
CREATE INDEX catalog_name_exact ON catalog_offers(import_id,name_hash);
CREATE INDEX catalog_sku_exact ON catalog_offers(import_id,vendor_code_normalized) WHERE vendor_code_normalized<>'';
CREATE INDEX catalog_search ON catalog_offers USING gin(search_vector);
CREATE INDEX catalog_filters ON catalog_offers(import_id,product_type,license_kind,vendor);
CREATE INDEX catalog_group ON catalog_offers(import_id,product_key);
CREATE INDEX catalog_category ON catalog_offers(import_id,category_id);
CREATE TABLE knowledge_sources (
    source_id text PRIMARY KEY, url text NOT NULL UNIQUE,
    state text NOT NULL DEFAULT 'published' CHECK(state IN ('published','revoked')),
    state_changed_at timestamptz NOT NULL DEFAULT now(), state_changed_by uuid REFERENCES staff_users,
    reason text NOT NULL DEFAULT ''
);
CREATE TABLE knowledge_documents (
    import_id uuid NOT NULL REFERENCES import_runs, source_id text NOT NULL REFERENCES knowledge_sources,
    title text NOT NULL, url text NOT NULL, product text NOT NULL CHECK(product IN ('store','lk','id')),
    audience text NOT NULL CHECK(audience IN ('buyer','customer','org_admin')),
    fetched_at timestamptz NOT NULL, content_hash text NOT NULL, html_sha256 text NOT NULL,
    links jsonb NOT NULL, PRIMARY KEY(import_id,source_id)
);
CREATE TABLE knowledge_chunks (
    import_id uuid NOT NULL, chunk_id text NOT NULL, source_id text NOT NULL,
    position integer NOT NULL, heading text NOT NULL, body text NOT NULL, url text NOT NULL,
    content_hash text NOT NULL,
    search_vector tsvector GENERATED ALWAYS AS (
        setweight(to_tsvector('russian',heading),'A') || setweight(to_tsvector('simple',heading),'A') ||
        setweight(to_tsvector('russian',body),'B')
    ) STORED,
    PRIMARY KEY(import_id,chunk_id),
    FOREIGN KEY(import_id,source_id) REFERENCES knowledge_documents(import_id,source_id)
);
CREATE INDEX knowledge_search ON knowledge_chunks USING gin(search_vector);
CREATE INDEX knowledge_applicability ON knowledge_documents(import_id,product,audience);
