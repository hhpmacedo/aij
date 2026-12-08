-- Increment 6: evaluation and the go/no-go gate (PRD §27, §28; technical-discovery §8).
-- An evaluation run takes the reference set end to end through the AI Journalist and the baselines, records what each
-- produced with its cost, checks the skills' cases, and collects a person's claim labels and blind review. The gate reads
-- all of it. Every run records the versions it measured, so two runs can be compared.

CREATE TABLE eval_run (
    id             text PRIMARY KEY,
    status         text NOT NULL DEFAULT 'running' CHECK (status IN ('running', 'done', 'failed')),
    mode           text NOT NULL CHECK (mode IN ('journalist', 'no_journalist')),
    policy_version text NOT NULL,
    model          text NOT NULL,
    skills         jsonb NOT NULL,          -- {name: version}
    code_version   text,                    -- git commit, when known
    cases          jsonb NOT NULL,          -- reference case ids, in order
    approaches     jsonb NOT NULL,          -- aij, baseline_1, baseline_2 (human is added by import)
    note           text NOT NULL DEFAULT '',
    gate           jsonb,                   -- the last gate decision with every criterion
    gate_at        timestamptz,
    created_at     timestamptz NOT NULL DEFAULT now(),
    finished_at    timestamptz
);

-- One article (or the decision not to write one) per case and approach.
CREATE TABLE eval_article (
    id            text PRIMARY KEY,
    run_id        text NOT NULL REFERENCES eval_run(id),
    case_id       text NOT NULL,
    expected      text NOT NULL CHECK (expected IN ('article', 'no_article')),
    approach      text NOT NULL CHECK (approach IN ('aij', 'baseline_1', 'baseline_2', 'human')),
    assignment_id text REFERENCES assignment(id),    -- aij only
    outcome       text NOT NULL CHECK (outcome IN ('article', 'no_article', 'error')),
    final_state   text,                              -- aij: where the assignment stopped
    text          text NOT NULL DEFAULT '',          -- the article as a reader sees it, or why there is none
    cost_usd      numeric(12, 6),
    model_calls   integer NOT NULL DEFAULT 0,
    duration_ms   integer,
    metrics       jsonb NOT NULL DEFAULT '{}',
    error         text,
    blind_code    text,                              -- letter shown in the blind review; the key stays here
    created_at    timestamptz NOT NULL DEFAULT now(),
    UNIQUE (run_id, case_id, approach)
);

-- A skill's case (skills/<name>/cases/*.yaml) checked against the output stored by the run, or a new call on the same input.
CREATE TABLE eval_component (
    id            text PRIMARY KEY,
    run_id        text NOT NULL REFERENCES eval_run(id),
    skill         text NOT NULL,                     -- name@version
    case_file     text NOT NULL,
    case_id       text,                              -- the reference case it belongs to
    source        text NOT NULL CHECK (source IN ('stored', 'rerun')),
    status        text NOT NULL CHECK (status IN ('pass', 'fail', 'skip', 'error')),
    failures      jsonb NOT NULL DEFAULT '[]',
    detail        text NOT NULL DEFAULT '',
    model_call_id text REFERENCES model_call(id),
    created_at    timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX eval_component_run ON eval_component (run_id, created_at);

-- A person's judgement of one claim the article rests on (PRD §27.1).
CREATE TABLE eval_label (
    run_id     text NOT NULL REFERENCES eval_run(id),
    claim_id   text NOT NULL REFERENCES claim(id),
    case_id    text NOT NULL,
    label      text NOT NULL CHECK (label IN ('correct', 'true_unsupported', 'incorrect', 'unverifiable')),
    serious    boolean NOT NULL DEFAULT false,       -- a grave allegation (wrongdoing, illegality) about someone
    note       text NOT NULL DEFAULT '',
    editor     text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (run_id, claim_id)
);

-- A person's blind review of one article (PRD §28.3): they see a letter, not the approach.
CREATE TABLE eval_blind_review (
    article_id text NOT NULL REFERENCES eval_article(id),
    editor     text NOT NULL,
    scores     jsonb NOT NULL,
    note       text NOT NULL DEFAULT '',
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (article_id, editor)
);
