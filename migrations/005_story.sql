-- Increment 5: the article and its versions with a sentence-to-claim map (PRD §16, §20.2), the critical review (§17),
-- human actions on it (§18), corrections (§25) and follow-ups.
-- A story version is never edited: a revision or a correction is a new version, so every version that was reviewed,
-- approved or corrected stays on record with the claims it was written from.

-- A correction makes a new analysis version by code (claims copied with the change applied), with no model call.
ALTER TABLE analysis ALTER COLUMN model_call_id DROP NOT NULL;

-- Evidence withdrawn by a correction stays on record but is no longer shown to analysis.
ALTER TABLE evidence ADD COLUMN withdrawn_reason text;

CREATE TABLE story (
    id            text PRIMARY KEY,
    assignment_id text NOT NULL UNIQUE REFERENCES assignment(id),
    created_at    timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE story_version (
    id                  text PRIMARY KEY,
    story_id            text NOT NULL REFERENCES story(id),
    assignment_id       text NOT NULL REFERENCES assignment(id),
    version             integer NOT NULL,
    kind                text NOT NULL CHECK (kind IN ('draft', 'revision', 'correction')),
    analysis_id         text NOT NULL REFERENCES analysis(id),   -- the claims its sentences map to
    skill               text NOT NULL,
    policy_version      text NOT NULL,
    model_call_id       text REFERENCES model_call(id),
    input               jsonb NOT NULL,
    output              jsonb NOT NULL,
    content_type        text NOT NULL,       -- PRD §16.2
    story_brief         jsonb NOT NULL,      -- PRD §16.1
    information_request jsonb NOT NULL,      -- contraditório: a draft for a person to send (PRD §15.3); {targets, questions, draft}
    corrections         jsonb NOT NULL DEFAULT '[]',   -- reader-facing notes, cumulative: [{correction_id, notice, at}]
    notes_for_reviewer  text NOT NULL DEFAULT '',
    rejected            jsonb NOT NULL DEFAULT '[]',   -- parts of the output code refused, with the reason
    correction_id       text,                -- set on kind correction
    created_at          timestamptz NOT NULL DEFAULT now(),
    UNIQUE (story_id, version)
);
CREATE INDEX story_version_assignment ON story_version (assignment_id, version);

CREATE TABLE story_sentence (
    id               text PRIMARY KEY,
    story_version_id text NOT NULL REFERENCES story_version(id),
    ordinal          integer NOT NULL,       -- reading order across the whole article, from 1
    part             text NOT NULL CHECK (part IN ('headline', 'subheadline', 'lead', 'body', 'limitations')),
    paragraph        integer NOT NULL,       -- within the part, from 1
    kind             text NOT NULL CHECK (kind IN ('fact', 'transition', 'limitation', 'response')),   -- response: written by code
    text             text NOT NULL,
    UNIQUE (story_version_id, ordinal)
);

CREATE TABLE story_claim (
    sentence_id text NOT NULL REFERENCES story_sentence(id),
    claim_id    text NOT NULL REFERENCES claim(id),
    PRIMARY KEY (sentence_id, claim_id)
);
CREATE INDEX story_claim_claim ON story_claim (claim_id);

-- Article-level checks share check_run and check_result with the claim-level ones.
ALTER TABLE check_run ADD COLUMN story_version_id text REFERENCES story_version(id);   -- NULL: a run on the claims
ALTER TABLE check_result DROP CONSTRAINT check_result_subject_kind_check;
ALTER TABLE check_result ADD CONSTRAINT check_result_subject_kind_check
    CHECK (subject_kind IN ('claim', 'evidence', 'calculation', 'sentence', 'story'));

CREATE TABLE review (
    id                    text PRIMARY KEY,
    assignment_id         text NOT NULL REFERENCES assignment(id),
    story_version_id      text NOT NULL REFERENCES story_version(id),
    check_run_id          text REFERENCES check_run(id),   -- the article checks the reviewer was shown
    skill                 text NOT NULL,
    policy_version        text NOT NULL,
    model_call_id         text NOT NULL REFERENCES model_call(id),
    input                 jsonb NOT NULL,
    output                jsonb NOT NULL,
    summary               text NOT NULL,
    proposed_outcome      text NOT NULL,     -- the reviewer's
    outcome               text NOT NULL CHECK (outcome IN ('ready_for_approval', 'requires_research', 'requires_corrections',
                          'requires_specialist_review', 'requires_human_investigation', 'insufficient_evidence', 'rejected')),   -- PRD §17.3
    adjustments           jsonb NOT NULL DEFAULT '[]',   -- why code changed the outcome or the next state
    framework             jsonb NOT NULL,    -- PRD §17.1, one assessment per question
    information_gain      jsonb NOT NULL DEFAULT '[]',   -- technical-discovery C6: [{claim, useful, why}]
    human_review_triggers jsonb NOT NULL DEFAULT '[]',
    rejected              jsonb NOT NULL DEFAULT '[]',
    created_at            timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX review_assignment ON review (assignment_id, created_at);

CREATE TABLE review_finding (
    id         text PRIMARY KEY,
    review_id  text NOT NULL REFERENCES review(id),
    ordinal    integer NOT NULL,
    question   text NOT NULL,                -- a PRD §17.1 key
    severity   text NOT NULL CHECK (severity IN ('blocker', 'major', 'minor')),
    sentences  jsonb NOT NULL DEFAULT '[]',  -- sentence ordinals in the reviewed version
    claims     jsonb NOT NULL DEFAULT '[]',  -- claim keys
    detail     text NOT NULL,
    suggestion text NOT NULL DEFAULT '',
    UNIQUE (review_id, ordinal)
);

-- PRD §18: what a person did. No story reaches `approved` without an `approve` row for its latest version
-- (enforced in workspace.transition).
CREATE TABLE human_action (
    id               text PRIMARY KEY,
    assignment_id    text NOT NULL REFERENCES assignment(id),
    story_version_id text REFERENCES story_version(id),
    review_id        text REFERENCES review(id),
    action           text NOT NULL CHECK (action IN ('approve', 'reject', 'return')),
    to_state         text NOT NULL,
    actor            text NOT NULL,
    note             text NOT NULL DEFAULT '',
    created_at       timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX human_action_assignment ON human_action (assignment_id, created_at);

CREATE TABLE correction (
    id                   text PRIMARY KEY,
    assignment_id        text NOT NULL REFERENCES assignment(id),
    target_kind          text NOT NULL CHECK (target_kind IN ('claim', 'evidence')),
    target               text NOT NULL,      -- claim key, or evidence id
    change               jsonb NOT NULL,     -- {withdraw} or {text, class} for a claim; {withdraw} for evidence
    reason               text NOT NULL,
    actor                text NOT NULL,
    from_analysis_id     text NOT NULL REFERENCES analysis(id),
    to_analysis_id       text NOT NULL REFERENCES analysis(id),
    from_story_version_id text NOT NULL REFERENCES story_version(id),
    to_story_version_id  text REFERENCES story_version(id),
    affected_claims      jsonb NOT NULL,     -- [{key, text, distance}]
    affected_sentences   jsonb NOT NULL,     -- ordinals in from_story_version
    created_at           timestamptz NOT NULL DEFAULT now()
);

ALTER TABLE story_version ADD CONSTRAINT story_version_correction FOREIGN KEY (correction_id) REFERENCES correction(id);

CREATE TABLE followup (
    id               text PRIMARY KEY,
    assignment_id    text NOT NULL REFERENCES assignment(id),
    story_version_id text REFERENCES story_version(id),
    review_id        text REFERENCES review(id),
    what             text NOT NULL,
    why              text NOT NULL DEFAULT '',
    status           text NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'done', 'dropped')),
    created_at       timestamptz NOT NULL DEFAULT now()
);
