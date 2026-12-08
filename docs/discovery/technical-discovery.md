# AI Journalist — Technical Discovery (Phase 0)

**Date:** 2026-12-05 · **Input:** PRD v0.1 · **Status:** draft for owner review; increment 1 (skeleton) built

Findings about News Radar come from reading its repository and querying its local database on 2026-12-05. Nothing here has been run against a model yet: no API credentials were available in this session.

---

## 1. Summary

1. **The §31 vertical slice is feasible now, on real data, without waiting for News Radar's API.** News Radar already holds a case that needs investigation rather than summarising: the works contract for the Rossio de São Brás, 1.ª fase, in Évora (§7).
2. **News Radar has no REST API, MCP server or signals yet.** AI Journalist reaches it through one interface, `RadarClient`, currently implemented over News Radar's own read layer, read-only. Five contract tests against the live database pass.
3. **Recommended architecture:** one Python application, one PostgreSQL database, an archive of fetched sources by hash, and a research loop of our own whose state is in the database. No agent framework, no multi-agent orchestration, one model provider behind one interface.
4. **Verification is mostly code, not model.** Quotes, numbers, calculations and sentence-to-claim coverage are checked deterministically (§4.4). The model reviews what code cannot: relevance, omissions, proportion.
5. **Three things need the owner** (§11): who acts as editor, the spending ceiling per investigation, and whether a journalist is available for the human baseline.

---

## 2. PRD review

### 2.1 Contradictions and gaps

| # | Issue | Where | Resolution |
|---|---|---|---|
| C1 | The slice starts from a News Radar signal; News Radar has no signals (its increment 6). | §31.2 | Slice input is a notice item id, a contract id, or a manual subject. Signals are accepted when they exist. |
| C2 | MVP "demonstrates L1–L4"; continuous autonomous selection is listed as P1. | §18, §26.4 | MVP = L1–L3 plus a one-off `discover` over a period. Continuous L4 stays P1. |
| C3 | MVP domains include legislation and parliament; News Radar ingests neither. | §26.2 | First domain: municipal decisions and public procurement, Évora. |
| C4 | Quality targets need a claim-level labelled set; no owner or size is given. | §27.1, §28.2 | Built in increment 6 from slice cases; about 10 cases, at least 2 negative; the owner labels. |
| C5 | Human journalist baseline and blind review, with no person named. | §28.1, §28.3 | Baselines 1–3 automated. Baseline 4 and blind review wait for a journalist. |
| C6 | "Information gain" has no measure. | §27.2, §33 | Slice measure: verified claims in the article that are absent from the triggering document, each marked useful or not by the reviewer. |
| C7 | No number for the research budget. | §10.1, §29.4 | Hard caps (iterations, tool calls, cost) in the editorial policy file; values set after the first measured runs. |
| C8 | Contraditório is required, contact is forbidden. | §7, §15.3 | The agent outputs a draft information request for a person to send; the article says no response was sought or obtained. |
| C9 | Twelve agents listed, "no multi-agent complexity without benefit". | §21 | One loop with stage-specific instructions. The reviewer runs in a separate context because §17 requires independence. |
| C10 | "Claim" granularity is undefined, but traceability is measured per claim. | §14.3, §27.1 | A claim is one checkable proposition: one subject, one predicate, one value or object, one date or period. A sentence may carry several. |

### 2.2 Risks

| Risk | Evidence | Mitigation |
|---|---|---|
| News Radar's schema moves under us. | 3 commits, all on 2026-12-05; uncommitted work in progress. | Only `radar/db_adapter.py` imports `radar`; contract tests fail first. |
| Notice text is OCR output. | "1.ª Fase" appears as "ia Fase", "la Fase", "P Fase"; "RE-C04-I02" as "RE-004-I02". | Quotes are checked against the archived text as stored; the article quotes the official wording only where the OCR is clean, and the limitation is recorded. |
| Notices state decisions, rarely amounts. | None of the nine Rossio items gives a value. | The slice article reports what was decided and what is not public; amounts need the full minutes or a request to the council. |
| Prompt injection through fetched pages. | Third-party text reaches the model. | Fetched text is passed as data, the loop has no tool with external effects, and model output is validated against a schema before it is stored. |
| A plausible but wrong inference about a named company. | Contract changes can read as suspicion. | Policy triggers mandatory human review (§18.1); inferences are stored and written as inferences. |
| Copyright in web sources. | §29.3. | Archive for verification, quote minimally, link to the original. |

---

## 3. News Radar dependency

**What exists** (increments 1–3): Portal BASE contracts 2023–2026 (889,936 records; 899 Évora contracts built into the knowledge layer), 22 Évora council notices split into 1,809 items, a `statement`/`evidence` layer with provenance, and a Python read layer (`radar.queries`). No model calls, no signals, no API.

**What AI Journalist uses today** (`src/journalist/radar/port.py`): `get_entity`, `search_items`, `get_notice`, `contracts`, `get_contract`. Each returns ids, official URLs and document hashes.

**What AI Journalist will need from News Radar's API** (input to its increment 7):

- Notice item → candidate contracts, with a confidence (its increment 5 linking). Today the journalist has to search by text.
- The archived text of a document version by id, so a quote can be re-checked without fetching again.
- Timeline for an entity or a works project.
- Signals with their evidence, when they exist.
- A write path for proposals (new source, entity, relation, correction) that goes through News Radar's validation (PRD §4.3).

---

## 4. Architecture

### 4.1 Decisions

| # | Decision | Reason |
|---|---|---|
| D1 | Python ≥3.12, uv, typer, psycopg 3, PostgreSQL 16, numbered SQL migrations, pytest. | Same as News Radar; one way of working across both repos. |
| D2 | Own database (`journalist`, port 54330). News Radar is read through `RadarClient` only. | The products stay independent (PRD §4); the coupling is one file. |
| D3 | No agent framework. A loop in `engine/` with state in Postgres. | Resumable runs, budgets and per-stage evaluation need the state to be ours (§22, §29.1, §29.4, §28.4). |
| D4 | One model interface, `llm.ModelClient`; first implementation is Claude through the Anthropic SDK, default model `claude-opus-5-5`. | Single vendor seam (§29.5). A second provider is added there when §28 needs comparisons. |
| D5 | Every model request goes through `llm.call`, which writes a `model_call` row even on failure. | Cost per investigation and per approved article (§27.4). |
| D6 | Structured output by JSON schema for every stage result. | Output is validated before it is stored; no parsing of prose. |
| D7 | Fetched sources are archived by SHA-256 with fetch time; evidence points at a locator in the archived text. | A quote can be re-verified later; corrections can find affected claims (§14.3). |
| D8 | News Radar ids are stored as references. A News Radar statement is evidence with its own provenance; our article never becomes evidence for it. | PRD §4.3. |
| D9 | Editorial policy is a versioned YAML file, separate from prompts. | PRD §19. |
| D10 | Skills are folders of files, versioned in git, loaded by name. | PRD §21.1; independent of the engine. |

**Web search provider (increment 3):** the model provider's hosted search tool by default, because it needs no second account. It sits behind `tools.search.Searcher`, so a separate search API can be added and compared on the slice case once there are real runs. Either way pages are fetched and archived by our own code (D7).

### 4.2 Layout

```
src/journalist/
  config.py db.py ids.py      settings, connection and migrations, identifiers
  llm.py                      model interface, call log, cost
  radar/port.py               what we need from News Radar
  radar/db_adapter.py         today's implementation
  workspace.py                assignments and state; later brief, questions, sources, claims, evidence
  cli.py
  engine/                     triage (assess), plan, research, analyse (with verify), draft, review, approval, correct
  tools/                      search, fetch and archive, html and pdf text, quote location, numbers, calculator
  checks.py                   deterministic verification of claims and of each article version
  skills/  policy/  eval/     (increments 2, 2, 6)
```

### 4.3 Research loop (PRD §11.3)

One iteration: pick the open question with the highest expected value → choose a tool → run it → archive what came back → extract evidence with locators → update claims, questions and hypotheses → decide whether to continue. Every iteration is a row; a run resumes from the last completed row. The loop stops on any §11.4 criterion; the budget criterion is enforced by code, not by the model.

As built (increment 3): code picks the focus question (the one the last action served if still open, else lowest priority number, then fewest steps); one model call reads the last tool result, records evidence and names the next action; code checks quotes, applies updates and runs the action. Extraction and the next decision share one call to keep a step to one request. Claims start in increment 4; until then evidence attaches to questions and hypotheses.

### 4.4 Deterministic checks (PRD §15.1, §17.2)

| Check | How |
|---|---|
| Quote exists | The quote equals the archived text at its locator. |
| Numbers match | Every number in the article equals the value of a claim it is mapped to. |
| Calculations hold | Each stored calculation is re-run from its inputs. |
| Coverage | Every factual sentence in the article maps to at least one claim; every claim has evidence or is marked inference or hypothesis. |
| Independence | Sources that share an origin (same publisher, same hash, one cites the other) count once. |
| Language matches class | A claim classed inference or hypothesis is not written as a plain assertion (model-assisted; flagged for the reviewer). |

As built (increment 4), on claims, since there is no article yet. One model call (`analysis` skill) writes the claims and calculations; code resolves every reference, computes every calculation and then runs the checks. Quote exists: also re-hashes the archived file, and re-reads News Radar records (skipped when News Radar is not reachable). Numbers match: every number in a claim is in its evidence, a claim it depends on, or its calculation, allowing visible rounding. Calculations hold: re-run, and each input traced to a number in the claim it cites. Coverage: each claim has what its class requires. Independence: same archived file, same publisher (host when no publisher is recorded) or same News Radar record count once; "one cites the other" is declared by the analysis and applied by code; a News Radar record and a page from the same body are not joined unless the analysis says so. Language matches class: a word-list heuristic that warns; the model-assisted version comes with review.

As built (increment 5), on the article. The drafting skill writes sentences and names the claims each rests on, so coverage is checked on a map the model declares and code verifies, not on sentence splitting. Coverage: every `fact` sentence maps to at least one claim; headline and lead are `fact`; transitions and limitations past a policy share warn. Numbers match: every number in a sentence stands for a value of a claim it maps to (its text, evidence, dependencies or calculation), with visible rounding. A sentence mapped to a claim that failed its checks fails. Language matches class: the same word-list heuristic per sentence (warns), and the review answers "proportionate language" and "facts separate from inference" with the evidence in front of it. Contraditório: required by policy triggers; the no-response sentence is written by code.

### 4.5 Operating without a journalist (increment 5b)

The owner asked that the system assume there may be no journalist. The agent never contacted anyone before this
either, but two steps assumed a person would: research stopped on `needs_human_contact` and waited, and the article
said a request for comment had been prepared for someone to send. The policy now has a `mode`:

| | `journalist` | `no_journalist` (default) |
|---|---|---|
| Who contacts people | A person, from drafts the agent prepares | Nobody |
| Research stops on `needs_human_contact` | `awaiting_human_review` | `analysing`; what is missing becomes a gap |
| A question can be marked answered | With any evidence | Only when triangulated (below); otherwise it stays `partially_answered` |
| Claim checks | As in increment 4 | Plus `triangulation`: a `documented_fact` fails without it |
| Contraditório in the article | "a request was prepared, not sent, no answer" | "they were not contacted" and "what stayed open with them: …", both in the policy's words |
| Disclosure under every version | AI disclosure | AI disclosure and "nobody involved was contacted to verify this" |

**Triangulation signal.** Supporting evidence is triangulated when it includes a primary record (a News Radar record,
or a source whose kind is in `triangulation.primary_kinds`: minutes, BASE, legislation, funding programme, court or
audit, official data) or comes from at least `min_independent_origins` (2) independent origins, grouped as in the
independence check. Each research step is shown the signal per question; the analysis is told the rule; the review
answers it under "verifiable claims". A fact that only one press report supports must be classed `attributed`
("segundo …") or lower.

**Right of reply without contact.** The drafting skill names who is concerned and what would have been asked; code
publishes both. Research and drafting look for the position those concerned have already taken in public
(statements, minutes, press) and use it as attributed claims, never as a reply to this article. A new
`no_contact_claims` check fails any sentence saying the agent contacted or heard from someone, and warns on other
contact wording.

**What it does not change.** Approval is still a person's (`autonomy.auto_publish: false`): no journalist does not
mean no editor. The mode a version was written in is stored with it (`story_version.verification_mode`), so the
article says the right thing after the policy changes. `AIJ_MODE` overrides the policy's mode for a run.

---

## 5. Information model

Built so far: `assignment`, `state_transition`, `model_call` (001); candidate, assessment, brief, question, hypothesis (002); research runs, tasks, tool calls, sources, archived documents, evidence (003). Analysis, claims with their evidence and dependencies, calculations, source relations, check runs and results (004). Story, versions, sentences and their claims, reviews and findings, human actions, corrections and follow-ups (005). Evaluation runs, their articles per case and approach, component case results, claim labels and blind reviews (007).

To be added with the increment that first needs them:

| Table | Holds | Increment |
|---|---|---|
| `candidate`, `assessment` | A subject and its §9.2 assessment with the decision and its reason | 2 |
| `brief` (versioned), `question`, `hypothesis` | §10.1 | 2 |
| `research_run`, `task`, `tool_call` | Loop runs, iterations and what each tool did | 3 (built) |
| `source`, `source_document` | §11.2 metadata; archived copy with hash and fetch time | 3 (built) |
| `analysis`, `claim`, `claim_evidence`, `claim_dependency` | Text, epistemic class (§15.2), check status, limitation, dependencies | 4 (built) |
| `evidence` | Source document or News Radar record, locator, quote, stance; question and hypothesis now, claim in 4 | 3 (built), 4 |
| `calculation` | Inputs, formula, result | 4 (built) |
| `source_relation`, `check_run`, `check_result` | Sources sharing an origin; each run of the deterministic checks and its results | 4 (built) |
| `story`, `story_version`, `story_sentence`, `story_claim` | Article, its versions, sentences, sentence-to-claim map | 5 (built) |
| `review`, `review_finding`, `human_action` | §17 outcome, findings, approvals | 5 (built) |
| `correction`, `followup` | §25 | 5 (built) |

States are the sixteen of PRD §22. Any state may follow any other except that `closed` is final; each move records reason and actor.

---

## 6. Skill format

```
skills/<name>/
  skill.yaml        name, version, purpose, tools allowed, quality criteria
  instructions.md   pt-PT where the output is pt-PT
  input.schema.json output.schema.json
  examples/         worked input/output pairs
  cases/            test cases: input, and assertions on the output
```

First skills, in the order the slice needs them: newsworthiness assessment, research planning, source evaluation, public procurement investigation, claim verification, editorial writing, adversarial review.

---

## 7. Vertical slice

### 7.1 Case: Rossio de São Brás, 1.ª fase (Évora)

What News Radar holds today:

| Date | Source | What it says |
|---|---|---|
| 2026-04-16 | Notice items 1.5, 1.6 | Expenditure authorised; award decision and contract draft approved |
| 2026-05-05 | BASE contract 14783014 | Signed with Domingos da Silva Teixeira, S.A.; price €3,502,899.90; base price €4,100,000; execution 100 days |
| 2026-06-11, 06-25 | Notice items 9.1, 7.2 | Safety plan; work plan, payment plan and financial schedule |
| 2026-09-03 | Notice items 10.2, 10.3 | "Trabalhos a Menos 01"; extension of the execution period |
| 2026-09-17 | Notice item 9.1 | "Trabalhos Complementares 01" and draft contract modification |
| 2026-10-15 | Notice item 8.2 | Extension of 60 more days |
| 2026-11-12 | Notice item 8.2 | "Trabalhos Complementares 02" |
| 2026-11-26 | Notice item 8.3 | Partial price revision |

Why it is a good first case:

- **A real question.** A contract with a 100-day execution period, signed on 5 May, has since had two extensions, two rounds of additional works, one reduction and a price revision. No notice states an amount, and the BASE record shows no modification.
- **It needs research outside News Radar:** full council minutes, the funding programme (the title cites PRR measure C04-I02), the legal limits on additional works, any press coverage.
- **It has traps the method must handle.** The 100 days run from the site handover, not from signing, and that date is not in the data, so "the deadline passed in August" is an inference. A second works contract (the "Interface Modal") and a second tender ("Requalificação e Renaturalização") share the name and must not be merged with this one.
- **It triggers mandatory human review** (a named company, contract changes).

Checked arithmetic for the case: the contract price is 85.4% of the base price (3,502,899.90 / 4,100,000).

### 7.2 Negative case

Notice item 9.3 of 2026-05-28: "Requalificação do Rossio de São Brás, fase 02. Processo 16. Aprovada por unanimidade." It does not say what was approved. Expected result: assessment recorded, research bounded, outcome "insufficient evidence", no article.

### 7.3 Acceptance (PRD §31.3)

| Criterion | Shown by |
|---|---|
| Real information; News Radar integration | Assignment created from a notice item id; `RadarClient` contract tests |
| Autonomous questions; research outside News Radar; ≥2 sources | Brief and question list; archived external sources in the workspace |
| Common provenance identified | Independence check output |
| Added knowledge or context | C6 measure in the review |
| Facts separate from inferences; traceability | Claim classes; coverage check at 100% |
| Calculations verified | Calculation re-run |
| Complete article; critical review; limitations | Story version, review record, limitations list |
| Costs recorded | `journalist llm spend <assignment>` |
| Human approval | `human_action` row; no story reaches `approved` without one |
| Correct a claim and update the article | `journalist correct`; new story version and affected claims listed |
| Negative case | §7.2 ends without an article |

---

## 8. Evaluation

Component by component (§28.4), each with fixed cases under `skills/<name>/cases/`. End to end against baselines 1–3 of §28.1 on the reference set, with claim-level labels for accuracy and traceability. Run by `journalist evaluate`, results stored with the versions of the skills, policy and model used, and the mode (§4.5). Without a journalist, the end-to-end run is in `no_journalist` mode and adds two measures: the share of facts triangulated, and whether each article's no-contact statements match what was done.

As built (increment 6). The reference set is `eval/reference/` (the slice case and the negative case so far). Baselines 1
and 2 use the same model as the AI Journalist, so a difference measures the method; baseline 4 is optional (§11 question
3) and added by hand. Component cases are checked against the output each stage stored in the run, or against a fresh call
of the current skill on the same input (`--rerun`), which isolates a skill or model change. Claim accuracy and the blind
review need a person: the run writes sheets for them and reads them back. The gate (`evaluation.gate` in the policy)
returns go, no-go or incomplete with every criterion; go means build REST/MCP and the workspace GUI. It needs at least
three article cases and one negative case by default, so with today's reference set it can only say incomplete: one
article is not evidence for the method. Not built: the incremental-value ablations of PRD §28.5 (with and without News
Radar, skills, review, iterative research); baselines 1 and 2 measure the method as a whole.

---

## 9. Cost

**Not measured.** Estimate for one investigation at the default model's list price ($4 input, $20 output per million tokens): 20–40 requests, 30–60 thousand output tokens, most of the prompt read from cache. That is roughly $1–4 per investigation, excluding search fees, which are priced separately and not known here. The estimate is replaced by `model_call` data after the first run in increment 3. Infrastructure is one small Postgres instance.

---

## 10. Build plan

| # | Increment | Status |
|---|---|---|
| 0 | Technical discovery | This document, for review |
| 1 | Skeleton: migrations, model interface with call log, `RadarClient` and adapter, assignments and state, CLI | Built; 15 tests pass |
| 2 | Assess and plan: `journalist assess`, `plan`; editorial policy v0; first two skills | Built with a fake model; not yet run against a real one |
| 3 | Research loop, source archive, evidence | Built with a fake model and fake search; not yet run against a real one |
| 4 | Claims, analysis, deterministic checks | Built with a fake model; checks at claim level, the article-level ones come with increment 5 |
| 5 | Draft, review, approval, correction | Built with a fake model; article-level checks included |
| 5b | Operating without a journalist: `no_journalist` mode, triangulation signals and check, no-contact statements (§4.5) | Built with a fake model |
| 6 | Evaluation and decision gate before REST/MCP and the workspace GUI | Built with a fake model; the first real run is the evaluation run (§8) |

5b comes before 6 because evaluation has to measure the system in the mode it will run in. Triangulation changes which
claims pass and how they are classed, so claim-level accuracy and traceability labels taken before it would not
describe the system after it. It also removes the evaluation's dependence on a journalist being available (§11,
question 3): baseline 4 becomes optional, and the end-to-end evaluation runs in `no_journalist` mode by default.

---

## 11. Open questions for the owner

1. Who is the editor for approvals and for labelling the reference set?
2. Spending ceiling per investigation, as a hard stop.
3. Is a journalist available for baseline 4 and blind review, and when? The system no longer depends on the answer (§4.5): without one, baseline 4 is dropped and blind review falls to the editor.
4. Confirm the slice case (§7.1) and the negative case (§7.2).
5. Model access: the code uses the default credentials of the Anthropic SDK (`ant auth login` or `ANTHROPIC_API_KEY`). None were present, so `journalist llm ping` has not been run.
