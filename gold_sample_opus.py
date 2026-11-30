#!/usr/bin/env python3
"""
Kuldvalimi ÜHEKORDNE Opus-hindamine (v2, 03.07.2026).

Eesmärk: kalibratsioon, MITTE masstootmine — tippmudel (claude-opus-4-8)
hindab stratifitseeritud ~200 reegli valimit, et mõõta, kui hea on odav
kontrollija (Sonnet) ja deterministlik eelfilter tegelikult. Tulemus on ka
käsitsi hindamise alusfail (tühi `hinnang` veerg inimesele).

Stratifitseerimine (proportsionaalselt, aga iga kiht esindatud):
  - det_pass True/False (deterministliku filtri otsus)
  - claude_semantic_ok True/False (kui olemas)
  - det_else_present True/False (ELSE-ga reeglid eraldi kihina)

Sisend : out_verify/master_rules_long_claude_verified.xlsx (vaikimisi;
         töötab ka varasemate reegli-tasemel failidega)
Väljund: out_verify/gold_sample_opus.xlsx

Jooksutamine on TEADLIKULT eraldi käsk (kulu!): python gold_sample_opus.py
"""
import argparse
import json
import time
from pathlib import Path

import pandas as pd
import anthropic

MODEL = "claude-opus-4-8"
SAMPLE_SIZE = 200
SEED = 42

client = anthropic.Anthropic()

SYSTEM_PROMPT = """You are an expert evaluator of controlled-language decision rules
extracted from regulatory text. You will receive a SOURCE passage and a RULE.

Evaluate the RULE against the SOURCE on four independent dimensions:

1. structure_ok: the rule has the form IF <condition> THEN <action>, optionally
   followed by ELSE <alternative>. A rule without ELSE is complete. Nested
   IF/THEN inside a branch is a structure failure.
2. semantic_faithful: every claim in the rule is supported by the SOURCE.
   Specifically check: (a) every number/date/threshold/citation appears in the
   SOURCE; (b) the deontic force matches exactly (must/may/should/must not) -
   e.g. epistemic "may not be accurate" rendered as prohibition is a failure;
   (c) any ELSE branch is explicitly grounded in the SOURCE (an invented
   fallback like "the requirement does not apply" is a failure); (d) the rule
   does not restate a mere fact/description as a pseudo-rule.
3. self_contained: the rule is understandable without the page - no unresolved
   pronouns, no references like "this page", "listed below", "as stated".
4. operational: the THEN part prescribes an action/decision (not a description),
   such that the rule could be converted to a Horn clause (action(Agent) :- condition).

Return JSON only:
{
  "structure_ok": true|false,
  "semantic_faithful": true|false,
  "self_contained": true|false,
  "operational": true|false,
  "error_classes": ["hallucinated_number"|"force_mismatch"|"invented_else"|
                    "tautology"|"meta_reference"|"not_operational"|
                    "unresolved_reference"|"other", ...],
  "explanation": "1-3 sentences, concrete",
  "verdict": "accept"|"fix"|"reject"
}"""


def call_opus(source: str, rule: str) -> dict:
    user = f"SOURCE:\n<<<\n{source}\n>>>\n\nRULE:\n<<<\n{rule}\n>>>\n\nReturn JSON only."
    try:
        resp = client.messages.create(
            model=MODEL, max_tokens=1500, system=SYSTEM_PROMPT,
            messages=[{"role": "user", "content": user}])
        content = resp.content[0].text
        if "```json" in content:
            content = content.split("```json")[1].split("```")[0]
        elif "```" in content:
            content = content.split("```")[1].split("```")[0]
        return json.loads(content.strip())
    except Exception as e:
        return {"error": str(e)}


def stratified_sample(df: pd.DataFrame, n: int, seed: int) -> pd.DataFrame:
    """Proportsionaalne stratifitseeritud valim; iga mittetühi kiht >= 3 rida."""
    strata_cols = [c for c in ("det_pass", "claude_semantic_ok", "det_else_present")
                   if c in df.columns]
    if not strata_cols:
        return df.sample(min(n, len(df)), random_state=seed)
    key = df[strata_cols].astype(str).agg("|".join, axis=1)
    groups = df.groupby(key, group_keys=False)
    parts = []
    for _, g in groups:
        share = max(3, round(n * len(g) / len(df)))
        parts.append(g.sample(min(share, len(g)), random_state=seed))
    out = pd.concat(parts)
    if len(out) > n:                       # kärbi proportsionaalselt tagasi
        out = out.sample(n, random_state=seed)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--input", default="out_verify/master_rules_long_claude_verified.xlsx")
    ap.add_argument("--output", default="out_verify/gold_sample_opus.xlsx")
    ap.add_argument("--n", type=int, default=SAMPLE_SIZE)
    ap.add_argument("--dry-run", action="store_true",
                    help="ainult valim, ilma Opus-kutseteta (kulu-eelvaade)")
    args = ap.parse_args()

    in_path = Path(args.input)
    if not in_path.exists():
        raise SystemExit(f"Input not found: {in_path}")
    df = pd.read_excel(in_path, engine="openpyxl")

    rule_col = "rule" if "rule" in df.columns else "fixed_rule"
    src_col = "segment_text" if "segment_text" in df.columns else "original"
    df = df[df[rule_col].astype(str).str.strip().ne("")
            & df[rule_col].notna()].copy()
    print(f"[gold] {len(df)} reeglit sisendis; valim n={args.n}")

    sample = stratified_sample(df, args.n, SEED).copy()
    print(f"[gold] Valim: {len(sample)} reeglit "
          f"({len(sample.groupby(sample.index))} unikaalset rida)")

    cache_path = Path(args.output).with_suffix(".cache.jsonl")
    cached = {}
    if cache_path.exists():
        with cache_path.open("r", encoding="utf-8") as f:
            for line in f:
                if line.strip():
                    o = json.loads(line)
                    cached[o["key"]] = o["result"]
        print(f"[gold] Cache: {len(cached)} tulemust")

    results = []
    for i, (idx, row) in enumerate(sample.iterrows(), 1):
        key = str(row.get("rule_id", idx))
        if args.dry_run:
            results.append({})
            continue
        if key in cached:
            results.append(cached[key])
            continue
        print(f"[gold] {i}/{len(sample)} {key}...")
        res = call_opus(str(row[src_col]), str(row[rule_col]))
        results.append(res)
        with cache_path.open("a", encoding="utf-8") as f:
            f.write(json.dumps({"key": key, "result": res}, ensure_ascii=False) + "\n")
        time.sleep(0.5)

    for field in ("structure_ok", "semantic_faithful", "self_contained",
                  "operational", "verdict", "explanation"):
        sample[f"opus_{field}"] = [str(r.get(field, r.get("error", ""))) for r in results]
    sample["opus_error_classes"] = [";".join(r.get("error_classes", [])) for r in results]
    sample["hinnang"] = ""          # inimese käsitsi hinnang (kuld-standard)
    sample["hinnang_kommentaar"] = ""

    out_path = Path(args.output)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    sample.to_excel(out_path, index=False, engine="openpyxl")
    print(f"[gold] -> {out_path}")

    if not args.dry_run and results:
        ok = sum(1 for r in results if r.get("verdict") == "accept")
        print(f"[gold] Opus accept: {ok}/{len(results)} "
              f"({ok/max(len(results),1)*100:.0f}%)")


if __name__ == "__main__":
    main()
