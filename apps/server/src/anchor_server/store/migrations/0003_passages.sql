-- 0003: keep the documents' passages of a published build next to its vectors, so
-- that search can quote them. Builds published before have none until rebuilt.

ALTER TABLE anchor_indexes ALTER COLUMN vectors DROP NOT NULL;
ALTER TABLE anchor_indexes ADD COLUMN IF NOT EXISTS passages bytea;
