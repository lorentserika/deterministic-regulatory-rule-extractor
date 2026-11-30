#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Sonnet 4.6 hindab Pass A->B muudatusi: kas muutmine oli otstarbekas ja põhjendatud?

Hinnatakse KÕIK aktiivsed diff-segmendid (781; kategooriad reworded, rule->NULL,
merged-or-removed, split, NULL->rule, else_*). SOURCE on sama ekserpt, mida
Pass B ise nägi (input-tabeli veerg), seega hinnang käib B tegevuse kohta
sama informatsiooni pealt, mis B-l oli.

Batch-töövoog (nagu verify_ablation_orig_sonnet46_20260927.py):

    python verify_passAB_sonnet_review_20260927.py --action dry-run
    python verify_passAB_sonnet_review_20260927.py --action submit
    python verify_passAB_sonnet_review_20260927.py --action status
    python verify_passAB_sonnet_review_20260927.py --action collect
    python verify_passAB_sonnet_review_20260927.py --action run

ANTHROPIC_API_KEY peab olema keskkonnas.
Väljund: out_verify/passAB_sonnet_20260927/{eval_input.jsonl, sonnet_verdicts.jsonl, report.txt}
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import time
from collections import Counter
from pathlib import Path

import anthropic

MODEL = "claude-sonnet-4-6"
OUT_DIR = Path("out_verify/passAB_sonnet_20260927")
DIFF_JSONL = Path("out/passAB_diff_20260927.jsonl")
B_INPUT = Path("out/batch_input_passB.jsonl")
B_OUTPUT = Path("out/passB_output.jsonl")
EVAL_JSONL = OUT_DIR / "eval_input.jsonl"
VERDICTS_JSONL = OUT_DIR / "sonnet_verdicts.jsonl"
REPORT_TXT = OUT_DIR / "report.txt"

SKIP_CATS = {"null->null", "verbatim-unchanged"}
SEG_RE = re.compile(r"^(DOC2026_01:P\d+)")

SYSTEM_PROMPT = (
    "You are an evaluation engine auditing the edits of a rule-normalization stage "
    "(Pass B) in a rule-extraction pipeline. Pass B receives a source text excerpt and "
    "the rule(s) produced by the previous stage (Pass A), and is allowed only to: "
    "(1) normalize rule form to IF ... THEN ... [ELSE ...]; (2) split concatenated "
    "rules into separate rules; (3) remove exact duplicates; (4) remove a generic or "
    "unsupported ELSE branch; (5) return NULL if no rule is justifiable from the source. "
    "Pass B must preserve deontic force, numbers and references, and must not invent content. "
    "Your task: decide whether Pass B's edit was purposeful and justified given the SOURCE. "
    "Reply with ONLY one JSON object, no markdown fences, no commentary."
)

PROMPT_HASH = hashlib.sha256(SYSTEM_PROMPT.encode("utf-8")).hexdigest()
sys.stdout.reconfigure(encoding="utf-8")


def user_msg(source: str, a_rules: str, b_rules: str) -> str:
    return f"""SOURCE (excerpt exactly as seen by Pass B):
<<<{source}>>>

PASS A RULE(S) (input to Pass B):
{a_rules}

PASS B RULE(S) (output of Pass B):
{b_rules}

Judge the edit from PASS A to PASS B:
- "justified": the edit removes non-normative or unsupported content or formatting artefacts, corrects form (splitting, de-duplication), removes an unsupported ELSE, recovers a rule clearly stated in the SOURCE, or rewords without changing meaning (deontic force, numbers, conditions preserved).
- "not_justified": the edit loses normative content present in the SOURCE, adds content not supported by the SOURCE, changes deontic force or meaning, or deletes a rule that should have been kept.
- "unclear": the SOURCE excerpt is insufficient to decide.

Return ONLY JSON:
{{"verdict": "justified" | "not_justified" | "unclear",
  "reason": "<= 40 words",
  "confidence": "high" | "medium" | "low"}}"""


# --- sisendtabelite parsimine (sama loogika mis analyze_passAB_diff_20260927) -
def split_md_row(line):
    line = line.strip()
    if line.startswith("|"):
        line = line[1:]
    if line.endswith("|"):
        line = line[:-1]
    cells = re.split(r"(?<!\\)\|", line)
    return [c.replace("\\|", "|").strip() for c in cells]


SHA1_RE = re.compile(r"sha1:[0-9a-f]{40}")


def extract_source(s, rule_cell):
    """Lähteteksti-ekserpt tabelirealt: sha1 ja reeglilahtri vaheline osa.
    <<< >>> märgid on osadel ridadel, osadel mitte; eemaldame, kui on."""
    m = SHA1_RE.search(s)
    if m:
        src = s[m.end():]
        src = src.lstrip(" |\\")
    else:
        cells = split_md_row(s)
        src = " | ".join(cells[1:-1]) if len(cells) > 2 else ""
    src = src.rstrip()
    if src.endswith("|"):
        src = src[:-1].rstrip()
    if rule_cell and src.endswith(rule_cell) and len(rule_cell) > 3:
        src = src[: -len(rule_cell)].rstrip()
        if src.endswith("|"):
            src = src[:-1].rstrip()
    if src.startswith("<<<") and src.endswith(">>>"):
        src = src[3:-3]
    return src.strip()


def parse_table(text):
    """{segment_id: (excerpt, rule_cell)}; reegel = rea viimane lahter."""
    rows = {}
    for line in text.splitlines():
        s = line.strip()
        if not s.startswith("|"):
            continue
        if s.startswith("| Source Text Segment") or re.match(r"^\|[\s\-|]+\|$", s):
            continue
        if "[QC_CHUNK]" in s:
            continue
        m = SEG_RE.match(s.lstrip("| "))
        if not m:
            continue
        cells = split_md_row(s)
        rule_cell = cells[-1].strip()
        rows[m.group(1)] = (extract_source(s, rule_cell), rule_cell)
    return rows


def load_eval_rows():
    diff = [json.loads(l) for l in DIFF_JSONL.read_text(encoding="utf-8").splitlines() if l.strip()]
    active = [r for r in diff if r["cats"] not in SKIP_CATS]
    a_tabs, b_tabs = {}, {}
    with B_INPUT.open(encoding="utf-8") as fh:
        for line in fh:
            d = json.loads(line)
            a_tabs[d.get("custom_id", "")] = parse_table(d["body"]["input"][1]["content"])
    with B_OUTPUT.open(encoding="utf-8") as fh:
        for line in fh:
            d = json.loads(line)
            body = (d.get("response") or {}).get("body") or {}
            for item in body.get("output") or []:
                if item.get("type") == "message":
                    b_tabs[d.get("custom_id", "")] = parse_table(item["content"][0]["text"])
    rows = []
    for r in active:
        cid, seg = r["custom_id"], r["segment_id"]
        a_excerpt, a_cell = (a_tabs.get(cid) or {}).get(seg, ("", ""))
        b_excerpt, b_cell = (b_tabs.get(cid) or {}).get(seg, ("", ""))
        a_rules = a_cell.replace("<br>", "\n").replace("<br/>", "\n")
        b_rules = b_cell.replace("<br>", "\n").replace("<br/>", "\n")
        source = a_excerpt or b_excerpt
        fallback = False
        if not source:
            # A-väljundi vormiviga: reegli lahtris on "EXCERPT: ..." lähtetekst;
            # B nägi ainult seda -> hinnangu aluseks sama tekst
            source = a_cell or b_cell
            fallback = True
        rows.append({
            "segment_id": seg, "custom_id": cid, "cats": r["cats"],
            "source": source, "source_fallback": fallback,
            "a_rules": a_rules, "b_rules": b_rules,
        })
    return rows


def fingerprint(rows):
    digest = hashlib.sha256()
    for r in rows:
        for v in (r["segment_id"], r["cats"], r["source"], r["a_rules"], r["b_rules"]):
            digest.update(str(v).encode("utf-8"))
            digest.update(b"\x1f")
        digest.update(b"\n")
    return digest.hexdigest()


def custom_id(row) -> str:
    # segment_id kordub eri batch'ides (kattuvad chunk'id) -> lisa batchi id
    cid = row["custom_id"].replace("DOC2026_01:", "").replace("_B", "")
    seg = row["segment_id"].replace("DOC2026_01:", "")
    return f"PAB_{cid}_{seg}"


def state_dir(fp: str) -> Path:
    return OUT_DIR / f"sonnet46_passAB_batch_{PROMPT_HASH[:8]}_{fp[:8]}"


def ensure_state(rows, fp, create):
    directory = state_dir(fp)
    state_file = directory / "state.json"
    expected = {"model": MODEL, "prompt_sha256": PROMPT_HASH, "input_sha256": fp,
                "rows": len(rows), "side": "PassAB active-diff justification review"}
    if state_file.exists():
        existing = json.loads(state_file.read_text(encoding="utf-8"))
        if existing != expected:
            raise SystemExit(f"State fingerprint mismatch in {state_file}; keeldun jooksude segamisest.")
    elif create:
        directory.mkdir(parents=True, exist_ok=True)
        state_file.write_text(json.dumps(expected, ensure_ascii=False, indent=2), encoding="utf-8")
    return directory


def build_requests(rows):
    return [{
        "custom_id": custom_id(r),
        "params": {"model": MODEL, "max_tokens": 1000, "temperature": 0,
                   "system": SYSTEM_PROMPT,
                   "messages": [{"role": "user",
                                 "content": user_msg(r["source"], r["a_rules"], r["b_rules"])}]},
    } for r in rows]


def get_client():
    try:
        return anthropic.Anthropic()
    except Exception as exc:
        raise SystemExit(f"Anthropic kliendi loomine ebaõnnestus: {exc}") from exc


def submit(rows, fp):
    directory = ensure_state(rows, fp, create=True)
    batch_id_file = directory / "batch_id.txt"
    if batch_id_file.exists():
        print(f"[pab] Batch juba olemas: {batch_id_file.read_text(encoding='utf-8').strip()}")
        return
    requests = build_requests(rows)
    batch = get_client().messages.batches.create(requests=requests)
    batch_id_file.write_text(batch.id, encoding="utf-8")
    print(f"[pab] Esitatud {batch.id}, {len(requests)} päringut. State: {directory}")


def retrieve(rows, fp):
    directory = ensure_state(rows, fp, create=False)
    batch_id_file = directory / "batch_id.txt"
    if not batch_id_file.exists():
        raise SystemExit("Batchi pole esitatud (batch_id.txt puudub).")
    client = get_client()
    return directory, client, client.messages.batches.retrieve(batch_id_file.read_text(encoding="utf-8").strip())


def print_status(batch):
    c = batch.request_counts
    print(f"[pab] batch={batch.id} status={batch.processing_status} "
          f"processing={c.processing} succeeded={c.succeeded} errored={c.errored} "
          f"expired={c.expired} canceled={c.canceled}")


def parse_reply(text):
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        raise ValueError("JSON puudub")
    return json.loads(m.group(0))


def collect(rows, fp):
    directory, client, batch = retrieve(rows, fp)
    print_status(batch)
    if batch.processing_status != "ended":
        raise SystemExit("Batch pole lõppenud; proovi hiljem uuesti (--action status).")
    by_cid = {}
    raw_lines = []
    for entry in client.messages.batches.results(batch.id):
        if entry.result.type == "succeeded":
            text = "".join(b.text for b in entry.result.message.content
                           if getattr(b, "type", "") == "text")
            try:
                parsed = parse_reply(text)
                parsed["_parse_ok"] = True
            except Exception as exc:
                parsed = {"_parse_ok": False, "_error": f"json: {exc}", "_raw": text[:500]}
        else:
            parsed = {"_parse_ok": False, "_error": f"batch_result: {entry.result.type}"}
        by_cid[entry.custom_id] = parsed
        raw_lines.append(json.dumps({"custom_id": entry.custom_id, "result": parsed}, ensure_ascii=False))
    (directory / "results_raw.jsonl").write_text("\n".join(raw_lines) + "\n", encoding="utf-8")

    out_lines = []
    verdict_by_cat = Counter()
    n_err = 0
    for r in rows:
        res = by_cid.get(custom_id(r), {})
        if res.get("_parse_ok"):
            verdict = str(res.get("verdict", "")).strip().lower()
            if verdict not in {"justified", "not_justified", "unclear"}:
                verdict = "parse_error"
            rec = {"segment_id": r["segment_id"], "cats": r["cats"], "verdict": verdict,
                   "reason": str(res.get("reason", ""))[:400],
                   "confidence": str(res.get("confidence", ""))}
        else:
            rec = {"segment_id": r["segment_id"], "cats": r["cats"], "verdict": "error",
                   "reason": str(res.get("_error", "missing"))[:400], "confidence": ""}
            n_err += 1
        out_lines.append(json.dumps(rec, ensure_ascii=False))
        first_cat = r["cats"].split(";")[0]
        verdict_by_cat[(first_cat, rec["verdict"])] += 1
    VERDICTS_JSONL.write_text("\n".join(out_lines) + "\n", encoding="utf-8")

    cats = sorted({c for c, _ in verdict_by_cat})
    lines = [f"Sonnet 4.6 PassA->B muudatuste hinnang (n={len(rows)}, vigu {n_err})", ""]
    total_v = Counter()
    for cat in cats:
        j = verdict_by_cat.get((cat, "justified"), 0)
        nj = verdict_by_cat.get((cat, "not_justified"), 0)
        un = verdict_by_cat.get((cat, "unclear"), 0)
        er = verdict_by_cat.get((cat, "error"), 0) + verdict_by_cat.get((cat, "parse_error"), 0)
        tot = j + nj + un
        total_v.update({"justified": j, "not_justified": nj, "unclear": un, "error": er})
        lines.append(f"{cat:20s} n={tot + er:4d}  justified {j:4d} ({j / max(1, tot):.0%})  "
                     f"not_justified {nj:4d} ({nj / max(1, tot):.0%})  unclear {un:3d}  err {er}")
    tj, tnj, tun, ter = (total_v["justified"], total_v["not_justified"],
                         total_v["unclear"], total_v["error"])
    ttot = tj + tnj + tun
    lines.append("")
    lines.append(f"{'KOKKU':20s} n={ttot + ter:4d}  justified {tj:4d} ({tj / max(1, ttot):.0%})  "
                 f"not_justified {tnj:4d} ({tnj / max(1, ttot):.0%})  unclear {tun:3d}  err {ter}")
    report = "\n".join(lines)
    REPORT_TXT.write_text(report + "\n", encoding="utf-8")
    print("\n" + report)
    print(f"\n[pab] -> {VERDICTS_JSONL} ja {REPORT_TXT}")


def dry_run(rows, fp):
    requests = build_requests(rows)
    src = sum(len(r["source"]) for r in rows)
    a = sum(len(r["a_rules"]) for r in rows)
    b = sum(len(r["b_rules"]) for r in rows)
    dup = len(requests) - len({q["custom_id"] for q in requests})
    no_src = sum(1 for r in rows if not r["source"])
    print(f"[dry-run] model={MODEL} prompt={PROMPT_HASH[:12]} input={fp[:12]}")
    print(f"[dry-run] ridu={len(rows)}, korduvad custom_id={dup}, source tühi={no_src}")
    print(f"[dry-run] märke: source={src:,}, a_rules={a:,}, b_rules={b:,}")
    est_in = (src + a + b) / 4 + len(rows) * 450
    print(f"[dry-run] ligikaudne sisend-tokenite arv: ~{int(est_in):,}")
    print(f"[dry-run] {len(requests)} päringut valmis; API-d EI kutsutud")


def run(rows, fp, poll_s=60, max_h=3.0):
    submit(rows, fp)
    deadline = time.time() + max_h * 3600
    while True:
        _, _, batch = retrieve(rows, fp)
        print_status(batch)
        if batch.processing_status == "ended":
            break
        if time.time() > deadline:
            raise SystemExit(f"Timeout {max_h} h; batch pole lõppenud.")
        time.sleep(poll_s)
    collect(rows, fp)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--action", choices=("dry-run", "submit", "status", "collect", "run"),
                    default="dry-run")
    args = ap.parse_args()
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    rows = load_eval_rows()
    EVAL_JSONL.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n",
                          encoding="utf-8")
    fp = fingerprint(rows)
    if args.action == "dry-run":
        dry_run(rows, fp)
    elif args.action == "submit":
        submit(rows, fp)
    elif args.action == "status":
        _, _, batch = retrieve(rows, fp)
        print_status(batch)
    elif args.action == "collect":
        collect(rows, fp)
    elif args.action == "run":
        run(rows, fp)


if __name__ == "__main__":
    main()
