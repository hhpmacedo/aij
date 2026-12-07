-- Increment 2: candidates and their newsworthiness assessment (PRD §9.2, §9.3); research brief, questions and
-- hypotheses (PRD §10). Every row produced by a skill records the skill, policy and model call behind it.

CREATE TABLE candidate (
    id            text PRIMARY KEY,
    subject       text NOT NULL,
    origin        text NOT NULL CHECK (origin IN ('manual', 'radar', 'discover')),
    radar_ref     jsonb,                     -- a reference into News Radar, never a copy
    assignment_id text UNIQUE REFERENCES assignment(id),   -- NULL while it is only a candidate (later: `discover`)
    created_at    timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE assessment (
    id                    text PRIMARY KEY,
    candidate_id          text NOT NULL REFERENCES candidate(id),
    assignment_id         text REFERENCES assignment(id),
    skill                 text NOT NULL,     -- name@version
    policy_version        text NOT NULL,
    model_call_id         text NOT NULL REFERENCES model_call(id),
    input                 jsonb NOT NULL,    -- exactly what the skill was given
    output                jsonb NOT NULL,    -- exactly what the skill returned, after schema validation
    scores                jsonb NOT NULL,    -- {dimension: {score 0-3, reason}}
    proposed_decision     text NOT NULL,     -- the skill's decision
    decision              text NOT NULL,     -- after the policy's gates
    reason                text NOT NULL,
    policy_adjustments    jsonb NOT NULL DEFAULT '[]',   -- why decision differs from proposed_decision
    human_review_triggers jsonb NOT NULL DEFAULT '[]',   -- PRD §18.1 triggers seen at this stage
    aggregate_with        text,
    created_at            timestamptz NOT NULL DEFAULT now(),
    CHECK (proposed_decision IN ('factual_news', 'investigate', 'explainer', 'monitor', 'aggregate', 'route_to_human', 'archive', 'do_not_proceed')),
    CHECK (decision IN ('factual_news', 'investigate', 'explainer', 'monitor', 'aggregate', 'route_to_human', 'archive', 'do_not_proceed'))
);
CREATE INDEX assessment_candidate ON assessment (candidate_id, created_at);

CREATE TABLE brief (
    id                  text PRIMARY KEY,
    assignment_id       text NOT NULL REFERENCES assignment(id),
    version             integer NOT NULL,
    assessment_id       text NOT NULL REFERENCES assessment(id),
    skill               text NOT NULL,
    policy_version      text NOT NULL,
    model_call_id       text NOT NULL REFERENCES model_call(id),
    input               jsonb NOT NULL,
    output              jsonb NOT NULL,
    subject             text NOT NULL,
    relevance           text NOT NULL,
    main_question       text NOT NULL,
    known_facts         jsonb NOT NULL,      -- [{fact, refs}]; every ref is one the skill was given
    unknowns            jsonb NOT NULL,
    potential_sources   jsonb NOT NULL,
    methods             jsonb NOT NULL,
    limitations         jsonb NOT NULL,
    editorial_risks     jsonb NOT NULL,
    budget              jsonb NOT NULL,      -- copied from the policy by code, never chosen by the model
    completion_criteria jsonb NOT NULL,
    created_at          timestamptz NOT NULL DEFAULT now(),
    UNIQUE (assignment_id, version)
);

CREATE TABLE question (
    id                text PRIMARY KEY,
    assignment_id     text NOT NULL REFERENCES assignment(id),
    brief_id          text NOT NULL REFERENCES brief(id),
    ordinal           integer NOT NULL,
    text              text NOT NULL,
    category          text NOT NULL,         -- PRD §10.2: what, who, ..., disconfirming, domain
    priority          integer NOT NULL CHECK (priority BETWEEN 1 AND 5),   -- 1 = most important
    rationale         text NOT NULL,
    suggested_sources jsonb NOT NULL DEFAULT '[]',
    status            text NOT NULL DEFAULT 'open'
                      CHECK (status IN ('open', 'partially_answered', 'answered', 'unanswerable', 'dropped')),
    created_at        timestamptz NOT NULL DEFAULT now(),
    updated_at        timestamptz NOT NULL DEFAULT now(),
    UNIQUE (brief_id, ordinal)
);

CREATE TABLE hypothesis (
    id            text PRIMARY KEY,
    assignment_id text NOT NULL REFERENCES assignment(id),
    brief_id      text NOT NULL REFERENCES brief(id),
    ordinal       integer NOT NULL,
    statement     text NOT NULL,
    would_support jsonb NOT NULL DEFAULT '[]',
    would_refute  jsonb NOT NULL DEFAULT '[]',
    status        text NOT NULL DEFAULT 'open'
                  CHECK (status IN ('open', 'supported', 'refuted', 'inconclusive', 'dropped')),
    created_at    timestamptz NOT NULL DEFAULT now(),
    updated_at    timestamptz NOT NULL DEFAULT now(),
    UNIQUE (brief_id, ordinal)
);
