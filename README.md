# AI Journalist

An investigation and editorial intelligence agent. It takes a subject (from News Radar or typed in), plans and runs research, maps claims to evidence, verifies them, and produces an article for human approval.

- Product spec: [docs/PRD-0.1.md](docs/PRD-0.1.md)
- Architecture and build plan: [docs/discovery/technical-discovery.md](docs/discovery/technical-discovery.md)

## Status

Increment 4 of 6: claims, analysis and deterministic checks. A subject can be assessed, planned, researched and analysed: research records evidence as quotes checked against archived text; analysis turns it into classed claims and calculations; code checks quotes, numbers, calculations and support before anything may be drafted. No writing or review yet. Everything so far has run against a fake model only.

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
journalist research asg_… [--steps N]            # run or resume the research loop (one model call per step)
journalist steps asg_…                           # research log: focus question, action, tool outcome, rejections
journalist sources asg_…                         # sources and their archived documents
journalist evidence asg_… [--question N]         # evidence with quotes and locators
journalist analyse asg_…                         # claims, calculations and checks (one model call)
journalist claims asg_… [--version N]            # claims with class, evidence, dependencies, check status
journalist check asg_… [--all]                   # re-run the deterministic checks (no model call; exit 2 if any fails)
journalist affected evd_…                        # claims that rest on a piece of evidence
journalist skills                                # skills and their versions
journalist radar item itm_…                      # one notice item
journalist llm ping                              # one minimal model request, logged
journalist llm spend [asg_…]                     # calls, tokens and cost
```

## Editorial policy and skills

- `policy/editorial-policy.yaml` is the editorial policy (PRD §19). Skills read its editorial parts; code enforces the rest: decision gates, where each decision moves the assignment, question limits, the cost ceiling per investigation and the model per stage. Every assessment and brief records the policy version.
- `skills/<name>/` holds one skill: `skill.yaml`, `instructions.md`, input and output JSON schemas, `examples/` shown to the model, and `cases/` for evaluation. Schemas use a small JSON Schema subset (`src/journalist/schema.py`) so the schema the model is held to is the one we validate with.
- A skill's output is rejected, and nothing is stored, if it fails its schema, cites a News Radar record it was not given, or breaks a policy limit. The model call is still logged with its cost.

## Research loop

`journalist research` runs steps until a stop criterion (PRD §11.4). Each step is one model call (`research-step` skill) that reads what the last action returned, records evidence, updates questions and hypotheses, and names the next action; code then runs the action. Tools: News Radar (`radar_search`, `radar_item`, `radar_contracts`, `radar_contract`), `web_search`, `fetch`, and `read` (further into an archived document). None has an effect outside the workspace.

- **Evidence** is a literal quote. Code finds it in the text the model was shown (whitespace and quote marks normalised, OCR errors kept) and stores the exact span as the locator; a quote that is not there is rejected and logged on the step. A question cannot be marked answered with no evidence for it.
- **Sources** are archived on fetch: the body under `$AIJ_DATA_DIR/archive/<sha[:2]>/<sha256>`, its text in `source_document`. Only public http(s) addresses are fetched, redirects included.
- **Web search** uses the model provider's hosted search tool: one logged call per search, billed at $10 per 1,000 searches plus tokens. Search only finds URLs; the page is fetched and archived by our code before anything from it can be evidence.
- **Stops**, checked by code before each step: the brief's step and tool-call limits, the research share of the cost ceiling (`research.max_cost_share`), several steps without progress, no open question left under its step cap. The model can stop too. Where the assignment goes next depends on the reason (`research.next_state` in the policy): usually `analysing`; `awaiting_human_review` when the answer needs contacting someone or an editorial decision; `suspended` at the hard cost ceiling.
- **Resuming**: every step and tool call is a row. `--steps N` pauses after N steps; a crash or a refused output leaves the run `failed`; running `journalist research` again continues the same run. A new brief version starts a new run.

## Analysis, claims and checks

`journalist analyse` makes one model call (`analysis` skill) over the research record and stores a new analysis version: claims, calculations, the state of each hypothesis, contradictions and gaps. It works from `analysing`, and again from `verifying` when checks failed.

- **Claims** carry one of the seven epistemic classes of PRD §15.2, the evidence that supports or contradicts them, the claims they depend on, and a limitation. References the skill makes to evidence, claims or calculations that do not exist are dropped and recorded on the analysis (`rejected`); a dependency that would close a cycle is dropped too.
- **Calculations** are an arithmetic expression over named inputs, each input tied to a claim. Code computes the result (`tools/calc.py`, decimal arithmetic, nothing but arithmetic parses); the model's own result is only compared and a difference is recorded.
- **Checks** (`src/journalist/checks.py`) run right after, with no model: each quote is re-read from the archive (and the archived file re-hashed) or from News Radar; each claim has what its class requires; every number in a claim is in its evidence, a claim it depends on or its calculation (`tools/numbers.py` reads Portuguese number formats and accepts visible rounding); each calculation re-run gives the stored result; supporting evidence is grouped by origin (same file, publisher, News Radar record, or a relation the analysis declared) and counted once per origin; claims classed as inference, hypothesis, estimate or attributed are flagged when worded as plain assertions.
- A result is pass, fail, warn or skip. A claim fails if a check on it fails, or on evidence it cites, its calculation, or a claim it depends on. With no failure the assignment moves to `drafting`; otherwise it stays in `verifying` and the next `analyse` is shown the failures (`checks.next_state` in the policy). Warnings are for the reviewer and do not block.
- The article-level checks of technical-discovery §4.4 (every sentence maps to a claim, every number in the article maps to a claim) come with the article in increment 5.
