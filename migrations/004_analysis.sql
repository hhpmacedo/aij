-- Increment 4: analysis (PRD §12), claims with their evidence and dependencies (§14.3, §15.2), calculations, and
-- the deterministic checks (§15.1; technical-discovery §4.4).
-- An analysis is one model call over the research record; a new analysis is a new version and its claims replace
-- the previous version's as the current ones. Check runs are kept, so what was checked and when stays on record.

CREATE TABLE analysis (
    id                    text PRIMARY KEY,
    assignment_id         text NOT NULL REFERENCES assignment(id),
    brief_id              text NOT NULL REFERENCES brief(id),
    version               integer NOT NULL,
    skill                 text NOT NULL,
    policy_version        text NOT NULL,
    model_call_id         text NOT NULL REFERENCES model_call(id),
    input                 jsonb NOT NULL,
    output                jsonb NOT NULL,
    summary               text NOT NULL,
    frameworks            jsonb NOT NULL DEFAULT '[]',   -- PRD §12.9: which were applied and why
    contradictions        jsonb NOT NULL DEFAULT '[]',   -- [{claims: [key], note}]
    gaps                  jsonb NOT NULL DEFAULT '[]',   -- information still missing
    human_review_triggers jsonb NOT NULL DEFAULT '[]',
    rejected              jsonb NOT NULL DEFAULT '[]',   -- parts of the output code refused or corrected, with the reason
    created_at            timestamptz NOT NULL DEFAULT now(),
    UNIQUE (assignment_id, version)
);

CREATE TABLE calculation (
    id            text PRIMARY KEY,
    assignment_id text NOT NULL REFERENCES assignment(id),
    analysis_id   text NOT NULL REFERENCES analysis(id),
    key           text NOT NULL,             -- the skill's label, unique within the analysis
    description   text NOT NULL,
    expression    text NOT NULL,             -- arithmetic over the input names (tools/calc.py)
    inputs        jsonb NOT NULL,            -- [{name, value, unit, claim (key), claim_id}]
    result        numeric NOT NULL,          -- computed by code, never taken from the model
    decimals      integer NOT NULL,          -- places the result is reported with
    unit          text NOT NULL DEFAULT '',
    created_at    timestamptz NOT NULL DEFAULT now(),
    UNIQUE (analysis_id, key)
);

CREATE TABLE claim (
    id              text PRIMARY KEY,
    assignment_id   text NOT NULL REFERENCES assignment(id),
    analysis_id     text NOT NULL REFERENCES analysis(id),
    key             text NOT NULL,           -- the skill's label, unique within the analysis
    text            text NOT NULL,
    epistemic_class text NOT NULL CHECK (epistemic_class IN
                    ('documented_fact', 'attributed', 'estimate', 'inference', 'hypothesis', 'contested', 'unknown')),   -- PRD §15.2
    attributed_to   text NOT NULL DEFAULT '',   -- who says it, for class attributed
    limitation      text NOT NULL DEFAULT '',
    question_id     text REFERENCES question(id),
    calculation_id  text REFERENCES calculation(id),
    check_status    text NOT NULL DEFAULT 'unchecked' CHECK (check_status IN ('unchecked', 'passed', 'failed')),
    created_at      timestamptz NOT NULL DEFAULT now(),
    UNIQUE (analysis_id, key)
);
CREATE INDEX claim_assignment ON claim (assignment_id, analysis_id);

CREATE TABLE claim_evidence (
    claim_id    text NOT NULL REFERENCES claim(id),
    evidence_id text NOT NULL REFERENCES evidence(id),
    stance      text NOT NULL CHECK (stance IN ('supports', 'contradicts', 'context')),
    PRIMARY KEY (claim_id, evidence_id)
);
CREATE INDEX claim_evidence_evidence ON claim_evidence (evidence_id);

-- A claim depends on the claims it is derived from, including the inputs of its calculation.
CREATE TABLE claim_dependency (
    claim_id      text NOT NULL REFERENCES claim(id),
    depends_on_id text NOT NULL REFERENCES claim(id),
    PRIMARY KEY (claim_id, depends_on_id),
    CHECK (claim_id <> depends_on_id)
);
CREATE INDEX claim_dependency_on ON claim_dependency (depends_on_id);

-- Sources the analysis found to share an origin beyond what code can see (one reproduces or cites the other).
CREATE TABLE source_relation (
    id            text PRIMARY KEY,
    assignment_id text NOT NULL REFERENCES assignment(id),
    analysis_id   text NOT NULL REFERENCES analysis(id),
    refs          jsonb NOT NULL,            -- document refs as shown to the skill: doc:<id> or radar:...
    relation      text NOT NULL CHECK (relation IN ('same_origin', 'cites')),
    note          text NOT NULL DEFAULT ''
);

CREATE TABLE check_run (
    id            text PRIMARY KEY,
    assignment_id text NOT NULL REFERENCES assignment(id),
    analysis_id   text NOT NULL REFERENCES analysis(id),
    passed        boolean NOT NULL,          -- no result with status fail
    counts        jsonb NOT NULL,            -- {pass, fail, warn, skip}
    created_at    timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX check_run_assignment ON check_run (assignment_id, created_at);

CREATE TABLE check_result (
    id           bigserial PRIMARY KEY,
    check_run_id text NOT NULL REFERENCES check_run(id),
    check_name   text NOT NULL,
    subject_kind text NOT NULL CHECK (subject_kind IN ('claim', 'evidence', 'calculation')),
    subject_id   text NOT NULL,
    status       text NOT NULL CHECK (status IN ('pass', 'fail', 'warn', 'skip')),
    detail       text NOT NULL DEFAULT ''
);
CREATE INDEX check_result_run ON check_result (check_run_id, status);
