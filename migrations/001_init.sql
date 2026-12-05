-- Increment 1: assignments, their state history, and the log of every model call.

CREATE TABLE assignment (
    id          text PRIMARY KEY,
    subject     text NOT NULL,
    origin      text NOT NULL CHECK (origin IN ('manual', 'radar')),
    radar_ref   jsonb,                       -- e.g. {"kind": "notice_item", "id": "itm_..."}; a reference, never a copy
    state       text NOT NULL,
    created_at  timestamptz NOT NULL DEFAULT now(),
    updated_at  timestamptz NOT NULL DEFAULT now(),
    CHECK ((origin = 'radar') = (radar_ref IS NOT NULL))
);

CREATE TABLE state_transition (
    id            bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    assignment_id text NOT NULL REFERENCES assignment(id),
    from_state    text,
    to_state      text NOT NULL,
    reason        text NOT NULL,
    actor         text NOT NULL,             -- a person, or method@version
    at            timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX state_transition_assignment ON state_transition (assignment_id, id);

CREATE TABLE model_call (
    id                 text PRIMARY KEY,
    assignment_id      text REFERENCES assignment(id),
    stage              text NOT NULL,
    provider           text NOT NULL,
    model              text NOT NULL,        -- requested
    served_model       text,                 -- answered; differs after a refusal fallback
    input_tokens       integer,
    output_tokens      integer,
    cache_write_tokens integer,
    cache_read_tokens  integer,
    cost_usd           numeric(12, 6),       -- NULL when the served model has no known price
    duration_ms        integer NOT NULL,
    stop_reason        text,
    request_id         text,
    error              text,
    created_at         timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX model_call_assignment ON model_call (assignment_id, created_at);
