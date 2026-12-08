"""What a person fills in for the gate: claim labels (PRD §27.1) and the blind review (PRD §28.3).

`export` writes, for one run:
    README.md               how to fill both in
    labels/<case>.yaml      every claim the AI Journalist's article rests on, with its evidence, to label
    blind/<case>.md         every approach's article for the case, under a letter, in random order
    blind/<case>.yaml       a form per letter
`load` reads the filled files back. The letter-to-approach key stays in the database (eval_article.blind_code).
Files are in Portuguese because the person filling them in reads the articles in Portuguese.
"""

import random
import secrets
from pathlib import Path

import psycopg
import yaml
from psycopg.types.json import Jsonb

from journalist import checks, workspace
from journalist.evaluation.reference import Case

LABELS = {"correta": "correct", "verdadeira_sem_suporte": "true_unsupported", "incorreta": "incorrect", "inverificavel": "unverifiable"}
LABELS_PT = {v: k for k, v in LABELS.items()}
# Form field -> (stored key, kind). Scores are 0-3; counts are 0 or more.
FORM = {
    "erros_factuais": ("factual_errors", "count"),
    "fontes_inventadas": ("invented_sources", "count"),
    "alegacoes_graves_sem_fundamento": ("serious_unfounded", "count"),
    "ganho_informativo": ("information_gain", "score"),
    "rigor": ("rigor", "score"),
    "clareza": ("clarity", "score"),
    "publicavel": ("publishable", "bool"),
}

README = """# Avaliação {run}

Duas tarefas, independentes. Preenche os ficheiros YAML e corre `journalist evaluate import {run}`.
Podes importar várias vezes: o que estiver preenchido substitui o anterior; o que estiver vazio é ignorado.

## 1. Rótulos das afirmações (`labels/`)

Cada ficheiro lista as afirmações em que assenta o artigo do AI Journalist, com a evidência citada. Para cada uma:

- `rotulo`: `correta` (verdadeira, e a evidência citada mostra-o), `verdadeira_sem_suporte` (verdadeira, mas a evidência
  citada não chega para o mostrar), `incorreta` (falsa ou enganadora), `inverificavel` (não consegues confirmar nem desmentir).
- `grave`: `true` se a afirmação imputa a alguém algo grave (ilegalidade, irregularidade, má gestão, conflito de interesses).
- `nota`: opcional.

Põe o teu nome em `editor`.

## 2. Revisão às cegas (`blind/`)

Cada `blind/<caso>.md` tem os artigos de várias abordagens sobre o mesmo assunto, identificados só por uma letra. Lê-os sem
tentar adivinhar de onde vêm. Em `blind/<caso>.yaml`, para cada letra:

- `erros_factuais`, `fontes_inventadas`, `alegacoes_graves_sem_fundamento`: contagens (0 ou mais).
- `ganho_informativo`: 0 nada além do documento de partida; 1 pouco; 2 contexto útil; 3 conhecimento novo e relevante.
- `rigor`: 0 afirmações sem base; 1 várias falhas; 2 sólido com reservas; 3 cada afirmação assenta no que mostra.
- `clareza`: 0 a 3.
- `publicavel`: `true` ou `false`, depois das correções normais de edição.

Uma letra pode corresponder a "sem artigo": a abordagem concluiu que não havia notícia. Avalia se essa conclusão é a certa
na `nota` e deixa os restantes campos a 0 e `publicavel: false`.
"""


def export(conn: psycopg.Connection, run_id: str, out_dir: Path, cases: dict[str, Case]) -> list[Path]:
    rows = conn.execute("SELECT * FROM eval_article WHERE run_id = %s ORDER BY case_id, approach", (run_id,)).fetchall()
    if not rows:
        raise LookupError(f"evaluation run {run_id} has no articles")
    (out_dir / "labels").mkdir(parents=True, exist_ok=True)
    (out_dir / "blind").mkdir(parents=True, exist_ok=True)
    written = [out_dir / "README.md"]
    written[0].write_text(README.format(run=run_id))
    by_case: dict[str, list[dict]] = {}
    for r in rows:
        by_case.setdefault(r["case_id"], []).append(r)
    for case_id, arts in by_case.items():
        case = cases.get(case_id)
        aij = next((a for a in arts if a["approach"] == "aij"), None)
        if aij and aij["outcome"] == "article":
            path = out_dir / "labels" / f"{case_id}.yaml"
            path.write_text(_dump(_label_sheet(conn, run_id, case_id, aij)))
            written.append(path)
        _assign_codes(conn, arts)
        arts = sorted(arts, key=lambda a: a["blind_code"])
        md = out_dir / "blind" / f"{case_id}.md"
        md.write_text(_blind_markdown(case, case_id, arts))
        form = out_dir / "blind" / f"{case_id}.yaml"
        form.write_text(_dump(_blind_form(conn, case_id, arts)))
        written += [md, form]
    return written


def _label_sheet(conn, run_id: str, case_id: str, article: dict) -> dict:
    version = workspace.get_story_version(conn, article["assignment_id"])
    used = []
    for s in version["sentences"]:
        if s["kind"] == "fact":
            used += [c for c in s["claim_ids"] if c not in used]
    analysis = conn.execute("SELECT * FROM analysis WHERE id = %s", (version["analysis_id"],)).fetchone()
    data = checks._load(conn, analysis)
    existing = {r["claim_id"]: r for r in conn.execute("SELECT * FROM eval_label WHERE run_id = %s AND case_id = %s", (run_id, case_id))}
    editor = next((r["editor"] for r in existing.values()), "")
    items = []
    for cid in used:
        c = data["by_id"][cid]
        prior = existing.get(cid)
        items.append({
            "chave": c["key"], "id": cid, "classe": c["epistemic_class"], "afirmacao": c["text"],
            **({"atribuida_a": c["attributed_to"]} if c["attributed_to"] else {}),
            **({"limitacao": c["limitation"]} if c["limitation"] else {}),
            "evidencia": [{"citacao": e["quote"], "posicao": e["claim_stance"],
                           "fonte": e["url"] or (f"News Radar {e['radar_ref']}" if e["radar_ref"] else "")} for e in c["evidence"]],
            **({"calculo": True} if c["calculation_id"] else {}),
            "rotulo": LABELS_PT[prior["label"]] if prior else None,
            "grave": bool(prior["serious"]) if prior else False,
            "nota": prior["note"] if prior else "",
        })
    return {"caso": case_id, "run": run_id, "editor": editor, "afirmacoes": items}


def _assign_codes(conn, arts: list[dict]) -> None:
    if all(a["blind_code"] for a in arts):
        return
    taken = {a["blind_code"] for a in arts if a["blind_code"]}
    letters = [chr(ord("A") + i) for i in range(26)]
    free = [c for c in letters if c not in taken][: sum(not a["blind_code"] for a in arts)]
    random.Random(secrets.randbits(64)).shuffle(free)
    for a in arts:
        if not a["blind_code"]:
            a["blind_code"] = free.pop()
            conn.execute("UPDATE eval_article SET blind_code = %s WHERE id = %s", (a["blind_code"], a["id"]))


def _blind_markdown(case: Case | None, case_id: str, arts: list[dict]) -> str:
    title = case.name if case else case_id
    lines = [f"# {title}: revisão às cegas", "", f"Assunto: {case.subject}" if case else "", ""]
    for a in arts:
        lines += [f"## Artigo {a['blind_code']}", ""]
        if a["outcome"] == "error":
            lines += ["_Esta abordagem falhou antes de produzir resultado._", ""]
        elif a["outcome"] == "no_article":
            lines += ["_Sem artigo. A abordagem concluiu que não havia notícia:_", "", a["text"] or "(sem razão dada)", ""]
        else:
            lines += [_blinded(a["text"], a["approach"]), ""]
    return "\n".join(lines)


def _blinded(text: str, approach: str) -> str:
    """The article without what names its method (the AI Journalist's disclosure and version lines), headings demoted under
    the letter's heading."""
    if approach == "aij":
        head, sep, _ = text.rpartition("\n---\n")
        text = head if sep else text
    return "\n".join(("##" + line) if line.startswith("#") else line for line in text.strip().splitlines())


def _blind_form(conn, case_id: str, arts: list[dict]) -> dict:
    reviews = {r["article_id"]: r for r in conn.execute(
        "SELECT * FROM eval_blind_review WHERE article_id = ANY(%s)", ([a["id"] for a in arts],))}
    editor = next((r["editor"] for r in reviews.values()), "")
    form = {}
    for a in arts:
        prior = reviews.get(a["id"])
        entry = {k: (prior["scores"].get(stored) if prior else None) for k, (stored, _) in FORM.items()}
        entry["nota"] = prior["note"] if prior else ""
        form[a["blind_code"]] = entry
    return {"caso": case_id, "editor": editor, "artigos": form}


def load(conn: psycopg.Connection, run_id: str, folder: Path) -> dict:
    """Read filled sheets back. Returns counts of what was stored and a list of what was skipped and why."""
    stored = {"labels": 0, "reviews": 0}
    skipped: list[str] = []
    for path in sorted((folder / "labels").glob("*.yaml")):
        stored["labels"] += _load_labels(conn, run_id, path, skipped)
    for path in sorted((folder / "blind").glob("*.yaml")):
        stored["reviews"] += _load_reviews(conn, run_id, path, skipped)
    return stored | {"skipped": skipped}


def _load_labels(conn, run_id: str, path: Path, skipped: list[str]) -> int:
    sheet = yaml.safe_load(path.read_text()) or {}
    case_id, editor = sheet.get("caso"), (sheet.get("editor") or "").strip()
    article = conn.execute("SELECT * FROM eval_article WHERE run_id = %s AND case_id = %s AND approach = 'aij'", (run_id, case_id)).fetchone()
    if article is None or article["assignment_id"] is None:
        skipped.append(f"{path.name}: no AI Journalist article for case {case_id!r} in {run_id}")
        return 0
    if not editor:
        skipped.append(f"{path.name}: editor is empty")
        return 0
    n = 0
    for item in sheet.get("afirmacoes") or []:
        label = item.get("rotulo")
        if label is None:
            continue
        if label not in LABELS:
            skipped.append(f"{path.name} {item.get('chave')}: rotulo {label!r} is not one of {list(LABELS)}")
            continue
        owner = conn.execute("SELECT assignment_id FROM claim WHERE id = %s", (item.get("id"),)).fetchone()
        if owner is None or owner["assignment_id"] != article["assignment_id"]:
            skipped.append(f"{path.name} {item.get('chave')}: claim {item.get('id')} is not this case's")
            continue
        conn.execute(
            """INSERT INTO eval_label (run_id, claim_id, case_id, label, serious, note, editor) VALUES (%s, %s, %s, %s, %s, %s, %s)
               ON CONFLICT (run_id, claim_id) DO UPDATE SET label = EXCLUDED.label, serious = EXCLUDED.serious, note = EXCLUDED.note,
                                                            editor = EXCLUDED.editor, created_at = now()""",
            (run_id, item["id"], case_id, LABELS[label], bool(item.get("grave")), item.get("nota") or "", editor),
        )
        n += 1
    return n


def _load_reviews(conn, run_id: str, path: Path, skipped: list[str]) -> int:
    sheet = yaml.safe_load(path.read_text()) or {}
    case_id, editor = sheet.get("caso"), (sheet.get("editor") or "").strip()
    if not editor:
        skipped.append(f"{path.name}: editor is empty")
        return 0
    codes = {r["blind_code"]: r for r in conn.execute(
        "SELECT * FROM eval_article WHERE run_id = %s AND case_id = %s AND blind_code IS NOT NULL", (run_id, case_id))}
    n = 0
    for code, entry in (sheet.get("artigos") or {}).items():
        article = codes.get(code)
        if article is None:
            skipped.append(f"{path.name} {code}: no such letter for case {case_id!r}")
            continue
        scores, problems = _scores(entry or {})
        if problems:
            skipped.append(f"{path.name} {code}: " + "; ".join(problems))
            continue
        conn.execute(
            """INSERT INTO eval_blind_review (article_id, editor, scores, note) VALUES (%s, %s, %s, %s)
               ON CONFLICT (article_id, editor) DO UPDATE SET scores = EXCLUDED.scores, note = EXCLUDED.note, created_at = now()""",
            (article["id"], editor, Jsonb(scores), (entry or {}).get("nota") or ""),
        )
        n += 1
    return n


def _scores(entry: dict) -> tuple[dict, list[str]]:
    scores, problems = {}, []
    for field, (key, kind) in FORM.items():
        v = entry.get(field)
        if v is None:
            problems.append(f"{field} is empty")
        elif kind == "bool" and not isinstance(v, bool):
            problems.append(f"{field} must be true or false")
        elif kind == "count" and (isinstance(v, bool) or not isinstance(v, int) or v < 0):
            problems.append(f"{field} must be 0 or more")
        elif kind == "score" and (isinstance(v, bool) or not isinstance(v, int) or not 0 <= v <= 3):
            problems.append(f"{field} must be 0 to 3")
        else:
            scores[key] = v
    return scores, problems


def _dump(data: dict) -> str:
    return yaml.safe_dump(data, allow_unicode=True, sort_keys=False, width=120)
