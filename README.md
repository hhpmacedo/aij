# AI Journalist

An investigation and editorial intelligence agent. It takes a subject (from News Radar or typed in), plans and runs research, maps claims to evidence, verifies them, and produces an article for human approval.

- Product spec: [docs/PRD-0.1.md](docs/PRD-0.1.md)
- Architecture and build plan: [docs/discovery/technical-discovery.md](docs/discovery/technical-discovery.md)

## Status

Increment 1 of 6: skeleton. No research or writing yet.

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
journalist llm ping                              # one minimal model request, logged
journalist llm spend [asg_…]                     # calls, tokens and cost
```
