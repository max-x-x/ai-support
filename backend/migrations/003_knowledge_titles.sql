ALTER TABLE knowledge_chunks ADD COLUMN title text NOT NULL DEFAULT '';
UPDATE knowledge_chunks c SET title=d.title FROM knowledge_documents d
WHERE d.import_id=c.import_id AND d.source_id=c.source_id;
ALTER TABLE knowledge_chunks DROP COLUMN search_vector;
ALTER TABLE knowledge_chunks ADD COLUMN search_vector tsvector GENERATED ALWAYS AS (
    setweight(to_tsvector('russian',title || ' ' || heading),'A') ||
    setweight(to_tsvector('simple',title || ' ' || heading),'A') ||
    setweight(to_tsvector('russian',body),'B')
) STORED;
CREATE INDEX knowledge_search ON knowledge_chunks USING gin(search_vector);
