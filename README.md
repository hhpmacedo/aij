# AI Journalist

An investigation and editorial intelligence agent. It takes a subject (from News Radar or typed in), plans and runs research, maps claims to evidence, verifies them, and produces an article for human approval.

- Product spec: [docs/PRD-0.1.md](docs/PRD-0.1.md)
- Architecture and build plan: [docs/discovery/technical-discovery.md](docs/discovery/technical-discovery.md)

## Status

Increment 6 of 6: evaluation and the go/no-go gate (below). Before it: operating without a journalist (5b), and draft, review, approval and correction (5). A subject can be taken from assessment to an approved article: research records evidence as quotes checked against archived text; analysis turns it into classed claims and calculations; code checks them; the article is written as sentences mapped to claims and checked again; a separate review and then a person decide; a correction produces a new version with the affected claims and sentences listed. `journalist evaluate` measures all of it against baselines and decides whether to build REST/MCP and the workspace GUI. Everything so far has run against a fake model only: the first real run is the evaluation run.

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
journalist draft asg_…                           # write or revise the article, then the article checks (one model call)
journalist story asg_… [--version N] [--markdown]  # sentence-to-claim map, checks and review; or the article for a reader
journalist versions asg_…                        # story versions
journalist review asg_…                          # critical review against the original evidence (one model call)
journalist approve asg_… [--editor NAME] [--note …]  # a person approves the latest version
journalist reject asg_… --note …                 # a person rejects it (suspended)
journalist return asg_… --to drafting --note …   # a person sends it back to an earlier stage
journalist correct asg_… --claim C3 --text … --reason …   # or --withdraw; or --evidence evd_… (one model call)
journalist corrections asg_…                     # corrections with affected claims and sentences
journalist actions asg_…                         # approvals, rejections, returns
journalist followups asg_…                       # follow-ups proposed by review
journalist skills                                # skills and their versions
journalist radar item itm_…                      # one notice item
journalist llm ping                              # one minimal model request, logged
journalist llm spend [asg_…]                     # calls, tokens and cost
journalist evaluate run [--case ID] [--approach aij|baseline_1|baseline_2]   # reference set end to end, then sheets
journalist evaluate components [evr_…] [--rerun]  # skills' cases against what the run produced (or a fresh call)
journalist evaluate sheets [evr_…]                # claim labels and blind-review sheets, again
journalist evaluate import [evr_…]                # read filled sheets back
journalist evaluate add-article evr_… CASE --file article.md   # a journalist's article (baseline 4, optional)
journalist evaluate gate [evr_…]                  # go, no-go or incomplete, written to gate.md (exit 2 unless go)
journalist evaluate runs | show [evr_…]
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
- **Stops**, checked by code before each step: the brief's step and tool-call limits, the research share of the cost ceiling (`research.max_cost_share`), several steps without progress, no open question left under its step cap. The model can stop too. Where the assignment goes next depends on the reason (`research.next_state` in the policy): usually `analysing`; `awaiting_human_review` for an editorial decision, or in `journalist` mode when the answer needs contacting someone; `suspended` at the hard cost ceiling.
- **Resuming**: every step and tool call is a row. `--steps N` pauses after N steps; a crash or a refused output leaves the run `failed`; running `journalist research` again continues the same run. A new brief version starts a new run.

## Analysis, claims and checks

`journalist analyse` makes one model call (`analysis` skill) over the research record and stores a new analysis version: claims, calculations, the state of each hypothesis, contradictions and gaps. It works from `analysing`, and again from `verifying` when checks failed.

- **Claims** carry one of the seven epistemic classes of PRD §15.2, the evidence that supports or contradicts them, the claims they depend on, and a limitation. References the skill makes to evidence, claims or calculations that do not exist are dropped and recorded on the analysis (`rejected`); a dependency that would close a cycle is dropped too.
- **Calculations** are an arithmetic expression over named inputs, each input tied to a claim. Code computes the result (`tools/calc.py`, decimal arithmetic, nothing but arithmetic parses); the model's own result is only compared and a difference is recorded.
- **Checks** (`src/journalist/checks.py`) run right after, with no model: each quote is re-read from the archive (and the archived file re-hashed) or from News Radar; each claim has what its class requires; every number in a claim is in its evidence, a claim it depends on or its calculation (`tools/numbers.py` reads Portuguese number formats and accepts visible rounding); each calculation re-run gives the stored result; supporting evidence is grouped by origin (same file, publisher, News Radar record, or a relation the analysis declared) and counted once per origin; claims classed as inference, hypothesis, estimate or attributed are flagged when worded as plain assertions.
- A result is pass, fail, warn or skip. A claim fails if a check on it fails, or on evidence it cites, its calculation, or a claim it depends on. With no failure the assignment moves to `drafting`; otherwise it stays in `verifying` and the next `analyse` is shown the failures (`checks.next_state` in the policy). Warnings are for the reviewer and do not block.

## Draft, review, approval, correction

- **Draft** (`journalist draft`, `editorial-writing` skill) works from `drafting` once the latest analysis passed its checks. The model answers the story brief of PRD §16.1 and writes headline, subheadline, lead, body and limitations as sentences, each a `fact` (mapped to claims), `transition` or `limitation`. Code drops claim keys that are not checked claims, adds the contraditório statement from the policy when there is an information request (the agent never contacts anyone, so the model does not word it), and stores a new story version. Nothing is ever edited in place.
- **Article checks** (`checks.run_story`): fact sentences map to at least one claim, headline and lead are fact sentences, every number in a sentence stands for a value of a claim it maps to, every mapped claim passed its claim checks, the contraditório is there when the policy's triggers apply. Warnings: sentences resting on inferences or attributed claims worded as plain assertions, headline claims not stated in the text, too many unmapped sentences, gaps with no limitations. Passed: `reviewing`; failed: stays in `drafting`, and the next draft is shown the failures.
- **Review** (`journalist review`, `adversarial-review` skill) runs in its own call with the article, the claims with their original quotes, the calculations and the non-passing checks; never the drafting conversation. It answers every PRD §17.1 question, records findings tied to sentences and claims, judges information gain and proposes follow-ups and a §17.3 outcome. Code will not let it pass a version with failed checks or a blocker; after `review.max_rounds` rounds of corrections a person decides. During the MVP every ready version goes to `awaiting_human_review`.
- **Human actions** (`approve`, `reject`, `return`) are `human_action` rows. Approval needs a reviewed latest version with passed claim and article checks, and a note when the review did not say ready. `workspace.transition` refuses `approved` without that row.
- **Correction** (`journalist correct`): a person names a claim (new text or class, or withdraw) or evidence (withdraw). Code finds the affected claims through dependencies and the sentences resting on them, copies the analysis with the change and re-runs the claim checks; the `correction` skill rewrites only those sentences and writes the reader-facing notice; every other sentence is copied unchanged. The version goes to `corrected`, then review and a person again. `journalist story --markdown` shows the notices.

## Without a journalist

The policy's `mode` is `no_journalist` by default (`AIJ_MODE=journalist` switches it for a run). Nobody contacts people to verify, the agent included. Instead:

- Each research step sees, per question, how many independent origins its supporting evidence has and whether one is a primary record. A question is not accepted as answered until it is triangulated: a primary record, or two independent origins.
- The `triangulation` claim check fails a `documented_fact` without that; the analysis has to class it `attributed` ("segundo …") or lower.
- When someone is concerned, the article says, in the policy's words, that they were not contacted and what stayed open with them. Every version carries a line saying nobody involved was contacted to verify it. A sentence claiming contact fails the `no_contact_claims` check.
- Approval is still a person's.

See technical-discovery §4.5.

## Evaluation and the go/no-go gate

The gate decides whether to build REST/MCP and the workspace GUI on this method (technical-discovery §10). It reads one
evaluation run.

1. **`journalist evaluate run`** takes every case in `eval/reference/` (PRD §28.2: a subject from News Radar and whether
   the right result is an article or none) through three approaches (PRD §28.1), recording the versions of the policy,
   skills, model and code:
   - `aij`: the AI Journalist, stage by stage (`evaluation/pipeline.py`), in the policy's mode (`no_journalist` by
     default), until a person must act or the policy's round limits run out. It never approves. "Article" means a story
     version that passed its checks and waits for a person; anything else is "no article".
   - `baseline_1`: the same model writes an article from the same News Radar documents, one call (`eval/baselines/generalist.md`).
   - `baseline_2`: the same, with hosted web search (`generalist-search.md`).
   Then it checks each skill's cases (`skills/*/cases/`, PRD §28.4) against what that stage stored, and writes the sheets
   to `$AIJ_DATA_DIR/eval/<run>/`.
2. **A person fills in two things** (instructions in the folder's `README.md`, in Portuguese):
   - `labels/<case>.yaml`: each claim the AI Journalist's article rests on, with its evidence: correct, true but not shown
     by its evidence, incorrect, or unverifiable; and whether it is a grave allegation.
   - `blind/<case>.md` and `.yaml`: every approach's article under a letter, in random order, scored for factual errors,
     invented sources, grave unfounded allegations, information gain, rigor, clarity and whether it is publishable.
     The letter key stays in the database. A journalist's article can join with `evaluate add-article` (baseline 4, optional).
3. **`journalist evaluate import`**, then **`journalist evaluate gate`**: each criterion in `evaluation.gate` (thresholds
   from PRD §27.1) is pass, fail or missing. Any required failure is `no_go`; otherwise anything missing is `incomplete`;
   otherwise `go`. Also reported, without thresholds: triangulated share, first-review-ready share, cost per article,
   time per case, and failing component cases (to find which stage caused a failure).

Without a journalist the end-to-end run adds the two measures of technical-discovery §8: the share of the articles'
factual claims that are triangulated, and whether every article says nobody was contacted and never claims contact.

**Running it for real** needs, on a machine with News Radar: its database up and `../newradar` installed, the journalist
database migrated (`journalist db migrate`), network access for search and fetch, and model credentials (`ANTHROPIC_API_KEY`
in `.env`, or `ant auth login`). Check with `journalist llm ping` first. Cost: up to `budget.max_cost_usd` per case for the
AI Journalist plus a few cents to a dollar per case for the baselines.
