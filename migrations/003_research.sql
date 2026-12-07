-- Increment 3: the research loop (PRD §11.3, technical-discovery §4.3), archived sources (D7) and evidence.
-- A run is a sequence of tasks; each task is one model call that reads the last tool result, records evidence and
-- decides the next action; the action becomes a tool_call. A run resumes from its last task.

ALTER TABLE model_call ADD COLUMN web_search_requests integer NOT NULL DEFAULT 0;

CREATE TABLE research_run (
    id             text PRIMARY KEY,
    assignment_id  text NOT NULL REFERENCES assignment(id),
    brief_id       text NOT NULL REFERENCES brief(id),
    policy_version text NOT NULL,
    status         text NOT NULL DEFAULT 'running' CHECK (status IN ('running', 'paused', 'completed', 'failed')),
    stop_reason    text,                     -- why it ended (completed) or stopped (paused, failed)
    detail         text,
    started_at     timestamptz NOT NULL DEFAULT now(),
    ended_at       timestamptz
);
CREATE INDEX research_run_assignment ON research_run (assignment_id, started_at);

CREATE TABLE task (
    id             text PRIMARY KEY,
    run_id         text NOT NULL REFERENCES research_run(id),
    assignment_id  text NOT NULL REFERENCES assignment(id),
    ordinal        integer NOT NULL,         -- per assignment, across runs
    question_id    text REFERENCES question(id),   -- the focus question chosen for this step
    skill          text NOT NULL,
    policy_version text NOT NULL,
    model_call_id  text NOT NULL REFERENCES model_call(id),
    input          jsonb NOT NULL,
    output         jsonb NOT NULL,
    action         jsonb NOT NULL,           -- next_action as returned
    rejected       jsonb NOT NULL DEFAULT '[]',   -- parts of the output code refused, with the reason
    progress       integer NOT NULL DEFAULT 0,    -- evidence accepted plus question status changes
    created_at     timestamptz NOT NULL DEFAULT now(),
    UNIQUE (assignment_id, ordinal)
);

CREATE TABLE source (
    id            text PRIMARY KEY,
    assignment_id text NOT NULL REFERENCES assignment(id),
    url           text NOT NULL,
    publisher     text,                      -- host until the model names the author or institution
    title         text,
    kind          text,                      -- as in the brief's potential_sources
    published_on  text,                      -- as stated by the source; free text
    relation      text,                      -- to the subject (PRD §11.2)
    limitations   text,
    created_at    timestamptz NOT NULL DEFAULT now(),
    updated_at    timestamptz NOT NULL DEFAULT now(),
    UNIQUE (assignment_id, url)
);

CREATE TABLE source_document (
    id           text PRIMARY KEY,
    source_id    text NOT NULL REFERENCES source(id),
    sha256       text NOT NULL,
    content_type text NOT NULL,
    bytes        integer NOT NULL,
    path         text NOT NULL,              -- archived body on disk, named by its hash
    final_url    text NOT NULL,
    http_status  integer NOT NULL,
    fetched_at   timestamptz NOT NULL,
    text         text NOT NULL,              -- extracted text; locators point into it
    extractor    text NOT NULL,
    created_at   timestamptz NOT NULL DEFAULT now(),
    UNIQUE (source_id, sha256)
);

CREATE TABLE tool_call (
    id            text PRIMARY KEY,
    task_id       text NOT NULL UNIQUE REFERENCES task(id),
    assignment_id text NOT NULL REFERENCES assignment(id),
    tool          text NOT NULL,
    args          jsonb NOT NULL,
    status        text NOT NULL CHECK (status IN ('ok', 'error')),
    result        jsonb,                     -- what the next task is shown: documents (full text) and listings
    error         text,
    model_call_id text REFERENCES model_call(id),   -- web search goes through a model call
    duration_ms   integer NOT NULL,
    created_at    timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE evidence (
    id                 text PRIMARY KEY,
    assignment_id      text NOT NULL REFERENCES assignment(id),
    task_id            text NOT NULL REFERENCES task(id),
    question_id        text REFERENCES question(id),
    hypothesis_id      text REFERENCES hypothesis(id),
    source_document_id text REFERENCES source_document(id),
    radar_ref          text,                 -- a News Radar record, kept as a reference (D8)
    locator            jsonb NOT NULL,       -- {start, end[, page]} in the text the quote was checked against
    quote              text NOT NULL,        -- exactly the located span of the archived text
    stance             text NOT NULL CHECK (stance IN ('supports', 'contradicts', 'context')),
    note               text NOT NULL DEFAULT '',
    created_at         timestamptz NOT NULL DEFAULT now(),
    CHECK ((source_document_id IS NULL) <> (radar_ref IS NULL))
);
CREATE INDEX evidence_assignment ON evidence (assignment_id, question_id);

ALTER TABLE question ADD COLUMN answer text NOT NULL DEFAULT '';
ALTER TABLE question ADD COLUMN added_by_task_id text REFERENCES task(id);
ALTER TABLE hypothesis ADD COLUMN status_reason text NOT NULL DEFAULT '';
