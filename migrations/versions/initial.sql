CREATE EXTENSION IF NOT EXISTS vector;
CREATE TABLE users (
 id serial PRIMARY KEY, login text UNIQUE NOT NULL, password_hash text NOT NULL);
CREATE TABLE sessions (
 token_hash text PRIMARY KEY, owner int REFERENCES users NOT NULL, expires timestamptz NOT NULL);
CREATE TABLE courses (
 id serial PRIMARY KEY, owner int NOT NULL REFERENCES users, name text NOT NULL,
 semester text NOT NULL, timezone text NOT NULL, UNIQUE(owner,name,semester));
CREATE TABLE trusted_authors (
 course_id int NOT NULL REFERENCES courses ON DELETE CASCADE, chat_id text NOT NULL,
 author_id text NOT NULL, PRIMARY KEY(course_id,chat_id,author_id));
CREATE TABLE rules (
 id serial PRIMARY KEY, course_id int NOT NULL REFERENCES courses ON DELETE CASCADE,
 pattern text NOT NULL, UNIQUE(course_id,pattern));
CREATE TABLE lessons (
 id serial PRIMARY KEY, course_id int NOT NULL REFERENCES courses ON DELETE CASCADE,
 day date, clock time, precision text NOT NULL, title text NOT NULL, topic text NOT NULL DEFAULT '',
 basis text NOT NULL, grouping text, edited boolean DEFAULT false, UNIQUE(course_id,grouping));
CREATE INDEX timeline ON lessons(course_id,day,clock);
CREATE TABLE sources (
 id serial PRIMARY KEY, course_id int NOT NULL REFERENCES courses ON DELETE CASCADE,
 name text NOT NULL, kind text NOT NULL, sha text NOT NULL, size bigint NOT NULL, file_key text UNIQUE NOT NULL,
 created timestamptz DEFAULT now(), language text, chat_id text, duration_ms int,
 status text NOT NULL DEFAULT 'queued', manual boolean DEFAULT false,
 UNIQUE(course_id,sha));
CREATE TABLE lesson_sources (
 lesson_id int REFERENCES lessons ON DELETE CASCADE, source_id int REFERENCES sources ON DELETE CASCADE,
 part int DEFAULT 1, PRIMARY KEY(lesson_id,source_id));
CREATE TABLE batches (
 id serial PRIMARY KEY, owner int NOT NULL REFERENCES users, course_id int REFERENCES courses ON DELETE CASCADE,
 created timestamptz DEFAULT now(), completed boolean DEFAULT false);
CREATE TABLE items (
 id serial PRIMARY KEY, batch_id int NOT NULL REFERENCES batches ON DELETE CASCADE,
 course_id int REFERENCES courses ON DELETE CASCADE, name text NOT NULL, size bigint NOT NULL,
 received bigint DEFAULT 0, sha text, options jsonb NOT NULL, source_id int REFERENCES sources ON DELETE SET NULL,
 state text DEFAULT 'waiting', reason text, parent int REFERENCES items ON DELETE CASCADE);
CREATE INDEX batch_lookup ON items(batch_id);
CREATE TABLE jobs (
 id serial PRIMARY KEY, source_id int UNIQUE NOT NULL REFERENCES sources ON DELETE CASCADE,
 request_id text NOT NULL, state text DEFAULT 'queued', step text DEFAULT 'validate',
 attempts int DEFAULT 0, token text, lease timestamptz, heartbeat timestamptz, available timestamptz DEFAULT now(),
 error text, created timestamptz DEFAULT now(), finished timestamptz, offset_ms int DEFAULT 0);
CREATE INDEX queue ON jobs(state,available,lease);
CREATE TABLE steps (
 id serial PRIMARY KEY, job_id int REFERENCES jobs ON DELETE CASCADE, step text NOT NULL,
 attempt int NOT NULL, version text DEFAULT '1', recorded timestamptz DEFAULT now(), stats jsonb);
CREATE TABLE uploads (
 course_id int REFERENCES courses ON DELETE CASCADE, key text NOT NULL, payload text NOT NULL,
 source_id int REFERENCES sources ON DELETE CASCADE, PRIMARY KEY(course_id,key));
CREATE TABLE fragments (
 id serial PRIMARY KEY, source_id int NOT NULL REFERENCES sources ON DELETE CASCADE,
 seq int NOT NULL, text text NOT NULL, locator jsonb NOT NULL, embedding vector(384), model text,
 cleaned text NOT NULL, version int DEFAULT 1, current boolean DEFAULT true,
 UNIQUE(source_id,seq));
CREATE INDEX fts ON fragments USING gin(to_tsvector('russian',cleaned));
CREATE TABLE revisions (
 id serial PRIMARY KEY, course_id int NOT NULL REFERENCES courses ON DELETE CASCADE,
 chat_id text NOT NULL, message_id bigint NOT NULL, fingerprint text NOT NULL,
 modified timestamptz, revision int NOT NULL,
 UNIQUE(course_id,chat_id,message_id,fingerprint));
CREATE TABLE origins (
 revision_id int REFERENCES revisions ON DELETE CASCADE, fragment_id int REFERENCES fragments ON DELETE CASCADE,
 PRIMARY KEY(revision_id,fragment_id));
CREATE TABLE assignments (
 id serial PRIMARY KEY, course_id int NOT NULL REFERENCES courses ON DELETE CASCADE,
 title text NOT NULL, version int DEFAULT 1, progress text DEFAULT 'open', UNIQUE(course_id,title));
CREATE TABLE claims (
 id serial PRIMARY KEY, assignment_id int NOT NULL REFERENCES assignments ON DELETE CASCADE,
 attribute text NOT NULL, value text, precision text NOT NULL, reason text,
 state text DEFAULT 'pending', created timestamptz DEFAULT now(),
 UNIQUE NULLS NOT DISTINCT(assignment_id,attribute,value));
CREATE UNIQUE INDEX one_deadline ON claims(assignment_id) WHERE attribute='deadline' AND state='confirmed';
CREATE TABLE evidence (
 claim_id int REFERENCES claims ON DELETE CASCADE, fragment_id int REFERENCES fragments ON DELETE CASCADE,
 quote text NOT NULL, PRIMARY KEY(claim_id,fragment_id));
CREATE TABLE decisions (
 id serial PRIMARY KEY, owner int REFERENCES users, assignment_id int REFERENCES assignments ON DELETE CASCADE,
 lesson_id int REFERENCES lessons ON DELETE CASCADE, claim_id int REFERENCES claims ON DELETE CASCADE,
 action text NOT NULL, reason text, version int, created timestamptz DEFAULT now(), details jsonb);
CREATE TABLE conversations (
 id serial PRIMARY KEY, course_id int NOT NULL REFERENCES courses ON DELETE CASCADE, created timestamptz DEFAULT now());
CREATE TABLE turns (
 id serial PRIMARY KEY, conversation_id int NOT NULL REFERENCES conversations ON DELETE CASCADE,
 question text NOT NULL, response jsonb NOT NULL, created timestamptz DEFAULT now());
