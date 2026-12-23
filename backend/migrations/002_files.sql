-- Uploaded files for hosts without a permanent disk (Vercel) when no S3/R2 bucket is set.
CREATE TABLE files (
  key text PRIMARY KEY,
  data bytea NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now()
);
ALTER TABLE files ALTER COLUMN data SET STORAGE EXTERNAL; -- photos and PDFs are already compressed
