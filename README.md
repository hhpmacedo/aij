# AI Journalist

An investigation and editorial intelligence agent. It takes a subject (from News Radar or typed in), plans and runs research, maps claims to evidence, verifies them, and produces an article for human approval.

- Product spec: [docs/PRD-0.1.md](docs/PRD-0.1.md)
- Architecture and build plan: [docs/discovery/technical-discovery.md](docs/discovery/technical-discovery.md)

## Status

Increment 2 of 6: assess and plan. A subject can be assessed for newsworthiness and turned into a research brief. No research or writing yet.

## Setup

Needs Python 3.12+, `uv`, Docker, and a checkout of News Radar at `../newradar` with its database running.

```bash
cp .env.example .env
docker compose up -d --wait
uv sync
uv run journalist db migrate
uv run pytest
```

CI (GitHub Actions) runs the tests against a fresh Postgres without News Radar: it skips installing `radar` and leaves out `tests/test_radar_adapter.py`, which needs News Radar's live database. Run those locally.

Model credentials: put `ANTHROPIC_API_KEY=…` in `.env` (not committed), or sign in with `ant auth login` if the `ant` CLI is installed.

## Commands

```bash
journalist radar search "Rossio de S. Brás"      # council notice items in News Radar
journalist radar notice 2026-11-26               # one notice with its items
journalist radar contracts --buyer 504828576     # contracts by buyer NIF
journalist radar contract 14783014               # one contract with statements and evidence
journalist assign "Subject" --notice-item itm_…  # create an assignment
journalist assignments
journalist history asg_…
journalist assess asg_…                          # newsworthiness assessment and decision (one model call)
journalist plan asg_…                            # research brief, questions, hypotheses (one model call)
journalist brief asg_… [--version N]             # show a stored brief
journalist skills                                # skills and their versions
journalist radar item itm_…                      # one notice item
journalist llm ping                              # one minimal model request, logged
journalist llm spend [asg_…]                     # calls, tokens and cost
```

## Editorial policy and skills

- `policy/editorial-policy.yaml` is the editorial policy (PRD §19). Skills read its editorial parts; code enforces the rest: decision gates, where each decision moves the assignment, question limits, the cost ceiling per investigation and the model per stage. Every assessment and brief records the policy version.
- `skills/<name>/` holds one skill: `skill.yaml`, `instructions.md`, input and output JSON schemas, `examples/` shown to the model, and `cases/` for evaluation. Schemas use a small JSON Schema subset (`src/journalist/schema.py`) so the schema the model is held to is the one we validate with.
- A skill's output is rejected, and nothing is stored, if it fails its schema, cites a News Radar record it was not given, or breaks a policy limit. The model call is still logged with its cost.
