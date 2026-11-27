CREATE TABLE sales_documents (
    id uuid PRIMARY KEY, conversation_id uuid NOT NULL REFERENCES conversations,
    request_id uuid NOT NULL, request_hash text NOT NULL,
    kind text NOT NULL CHECK(kind IN ('proposal','invoice')),
    proposal_id uuid REFERENCES sales_documents,
    catalog_version uuid NOT NULL REFERENCES import_runs,
    snapshot_hash text NOT NULL, snapshot jsonb NOT NULL,
    buyer jsonb NOT NULL, pdf bytea NOT NULL CHECK(octet_length(pdf) BETWEEN 100 AND 2097152),
    pdf_sha256 text NOT NULL, created_by uuid REFERENCES staff_users,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE(conversation_id,request_id),
    CHECK((kind='invoice')=(proposal_id IS NOT NULL))
);
CREATE INDEX sales_documents_conversation ON sales_documents(conversation_id,created_at);
CREATE TABLE document_confirmations (
    document_id uuid PRIMARY KEY REFERENCES sales_documents,
    customer_id uuid NOT NULL REFERENCES client_sessions,
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE knowledge_candidates (
    id uuid PRIMARY KEY, conversation_id uuid NOT NULL REFERENCES conversations,
    message_id uuid NOT NULL UNIQUE REFERENCES messages,
    author_id uuid NOT NULL REFERENCES staff_users,
    question text NOT NULL, answer text NOT NULL,
    product text NOT NULL DEFAULT 'store' CHECK(product IN ('store','lk','id')),
    audience text NOT NULL DEFAULT 'buyer' CHECK(audience IN ('buyer','customer','org_admin')),
    state text NOT NULL DEFAULT 'draft' CHECK(state IN ('draft','published','revoked')),
    revision integer NOT NULL DEFAULT 1,
    source_id text UNIQUE REFERENCES knowledge_sources,
    publication_id uuid REFERENCES import_runs,
    created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE knowledge_reviews (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    candidate_id uuid NOT NULL REFERENCES knowledge_candidates,
    revision integer NOT NULL, action text NOT NULL,
    actor_id uuid NOT NULL REFERENCES staff_users, content jsonb NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(), UNIQUE(candidate_id,revision)
);
