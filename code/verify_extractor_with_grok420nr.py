#!/usr/bin/env python3
"""
Deterministliku rule_extractor.py väljundi (rules.sqlite) automaatne
sisulise vastavuse EELKONTROLL grok420nr abil.

See EI OLE kuldstandardi hindamine (vt eraldi
build_extractor_annotation_sample.py / score_extractor_annotations.py
inimmärgenduse + täpsuse/saagise/F1 jaoks). Grok420nr on siin ainult
odav automaatne sõel, mis märgib kahtlased read (struktuur vale,
väljamõeldud sisu, vale deontiline jõud, tingimuse/tegevuse segamine,
metatekstuaalne müra) üle vaatamiseks — mitte lõplik hinnang ega
võrdlusmeetod inimkontrollita.

Mudel: grok/grok-4.20-0309-non-reasoning (grok420nr) Cloudflare AI
Gateway kaudu — vt memory judge-pilot-models.md valikupõhjenduse kohta
(vale-OK määralt parim/odavaim testitud 9 mudelist teise, LLM-toru
konteksti pilootvõrdluse alusel; determ. ekstraktori kontekstis on see
siin AINULT eelsõel, mitte lõplik täpsuse hinnang).

Kontrollib KAHTE asja korraga:
  1. RULE-tase: kas loomulikust keelest (SOURCE) tuletatud inimloetav
     reegel (rule_text, "IF...THEN...") on tähendust rikkumata ja
     struktuurselt korrektne.
  2. KOMPONENDI-tase: kas struktureeritud väljad (agent/condition/action/
     modal_type), mis rule_text'i renderdamise aluseks on, on ise
     lähtetekstist õigesti eraldatud (õiged piirid, mitte hallutsineeritud).

Väljund: out_verify/extractor_grok420nr_precheck.xlsx
  veerud: rule_id, method, source_sentence, rule_text, agent, condition,
          action, modal_type,
          grok420nr_verdict / grok420nr_issues / grok420nr_reason (RULE-tase),
          grok420nr_component_verdict / grok420nr_component_issues /
          grok420nr_component_reason (KOMPONENDI-tase),
          verification_source (grok420nr või local_span_precheck)

Jätkatav cache: out_verify/extractor_grok420nr_precheck_cache.jsonl
(katkemisel piisab sama käsu uuesti käivitamisest — juba õnnestunud
read jäetakse vahele).

Kasutus:
  python verify_extractor_with_grok420nr.py --n 2000 --concurrency 12
  python verify_extractor_with_grok420nr.py --all --concurrency 12
  python verify_extractor_with_grok420nr.py --method deontic_modal --n 500

Valim on vaikimisi kihitud (stratified) meetodi (M1..M5a) järgi, nii et
harvad meetodid (nt heading_conditional, 141 rida) ei kaoks juhuvalimis
ära. --n on KOGU valimi suurus, jaotatud meetodite vahel proportsionaalselt
(min 1 rida meetodi kohta, kui meetodil on vähemalt 1 rida).

Vajab: CLOUDFLARE_ACCOUNT_ID, CLOUDFLARE_AIG_TOKEN.
"""
import argparse
import json
import math
import os
import random
import re
import sqlite3
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import pandas as pd
from openai import OpenAI

from deterministic_rule_risk import textual_risk_flags
from verify_with_claude_batch import parse_json_reply

MODEL = "grok/grok-4.20-0309-non-reasoning"
CF_GATEWAY = "rules"
DB_PATH = Path("rules.sqlite")
CACHE_PATH = Path("out_verify/extractor_grok420nr_precheck_cache.jsonl")
OUTPUT_XLSX = Path("out_verify/extractor_grok420nr_precheck.xlsx")
SEED = 20260823

SYSTEM_PROMPT = """You are an independent verifier of a DETERMINISTIC (non-generative,
extractive) rule extractor for regulatory text.

You will receive:
1. SOURCE: a single source sentence.
2. RULE: an "IF <condition> THEN <action> [ELSE <alternative>]" rule that a
   rule-based algorithm extracted from SOURCE by selecting and lightly
   normalizing spans of SOURCE (agent, action, condition, modal). The
   algorithm never generates new content and never paraphrases freely; it
   only selects, reorders, and lightly normalizes existing text.

Because the extractor is extractive, your job is to check whether it
selected and assembled the RIGHT spans, not whether the wording is elegant.

Three transformations are INTENTIONAL parts of the extractor's design and
must NOT be flagged as errors by themselves:
- Postposed conditionals: a sentence of the form "Y if X" (or "Y when X",
  "Y unless X") is deliberately re-ordered to "IF X THEN Y". This is the
  correct extraction for this construction, not a condition/action swap.
- Constitutive rules: a sentence of the form "X constitutes/means/is defined
  as/counts as Y" is extracted WITHOUT an IF/THEN structure, as a bare
  "X CONSTITUTES Y" (or similar) statement. This represents a definitional
  / counts-as relation, not a deontic obligation, and correctly has no
  modal force and no IF/THEN — do not flag it for missing structure or
  missing modality.
- Imperative normalization: a bare imperative in the source ("Do not X.",
  "Always X.", "Never X.", "Immediately X.") is deliberately rewritten with
  an explicit modal ("You must not X.", "You must X.") to make the implicit
  deontic force explicit. This is a standard mood-to-modality normalization,
  not invented content — do not flag it as wrong_modal_force UNLESS the
  normalization also changes WHICH action is regulated or adds conditions
  not present in the source.

You will ALSO receive the structured COMPONENTS the extractor used to build
RULE: AGENT (the norm's addressee), CONDITION (the activating circumstance,
may be empty for a categorical rule), ACTION (the regulated act), and
MODAL_TYPE (the extractor's own label: obligation / permission / prohibition
/ recommendation / exemption / explicit_conditional / constitutive). These
are the exact spans the renderer combined into RULE. Check them separately
from RULE, because a component can be wrong even when the final rendered
sentence still happens to read acceptably (e.g. a slightly too-wide or
too-narrow span), and RULE can look fine while a component was actually
misassigned.

Judge TWO separate things:

PART 1 -- the rendered RULE (natural-language -> human-readable rule):
1. STRUCTURE: is RULE a well-formed "IF ... THEN ..." (ELSE optional), OR
   (for a constitutive source sentence) a well-formed "X CONSTITUTES Y"
   statement? A rule without ELSE, or a constitutive rule without IF/THEN,
   is structurally complete.
2. FAITHFULNESS: does every entity, number, date, and citation in RULE
   actually appear in SOURCE? The extractor must never invent content.
3. DEONTIC FORCE: does the modal force in RULE (must / must not / may /
   should / prohibited, etc.) match what SOURCE actually states? A common
   extractor bug is silently flipping "may not" to "must not" or dropping
   "not".
4. CONDITION/ACTION ASSIGNMENT: is the condition clause actually the
   activating circumstance, and the action clause actually the
   obligation/permission/prohibition — not swapped, and not the condition
   duplicated inside the action text?
5. NOT META-TEXTUAL: RULE must not be a description of the SOURCE DOCUMENT
   itself (e.g. "This fact sheet provides guidance on...", "This page lists
   the following requirements") misextracted as if it were a norm.
6. NOT AN EMPTY FRAGMENT: RULE must not be a dangling, uninterpretable
   fragment (e.g. a bare deictic noun phrase like "This approach is
   required." with no recoverable referent).
7. NORMATIVE STATUS: SOURCE must actually express a norm: an obligation,
   permission, prohibition, recommendation, exemption, imperative instruction,
   or constitutive/definitional relation. If SOURCE is purely descriptive,
   historical, informational, organizational, or background text, no rule
   should have been extracted. In that case verdict must be "not_ok" and
   issues must include "non_normative_source". Constitutive/definitional
   relations are the explicit exception: they are not deontic obligations,
   but they are valid formalization targets when MODAL_TYPE is constitutive.

PART 2 -- the structured COMPONENTS (span-level extraction):
8. AGENT correctness: is AGENT the actual normative addressee (who the rule
   applies to), copied (not paraphrased) from SOURCE, with the right
   boundary (not too wide, not missing a needed modifier)? Empty AGENT is
   only acceptable when SOURCE genuinely has no expressed addressee.
9. CONDITION correctness: is CONDITION the actual activating circumstance
   copied from SOURCE, with the right boundary? Empty CONDITION is only
   acceptable when the rule is genuinely categorical (unconditional) in
   SOURCE.
10. ACTION correctness: is ACTION the actual regulated act copied from
   SOURCE, with the right boundary — not including the condition, not
   including the agent, not truncated mid-clause?
11. MODAL_TYPE correctness: does MODAL_TYPE match the deontic category
    SOURCE actually expresses (see the imperative-normalization note above
    for when "obligation"/"prohibition" from a bare imperative is correct)?

Return JSON only:
{
  "structure_ok": true|false,
  "semantic_ok": true|false,
  "issues": ["short_machine_tag", ...],
  "verdict": "ok"|"not_ok",
  "reason": "one short sentence explaining the RULE-level verdict",
  "component_ok": {
    "agent": true|false,
    "condition": true|false,
    "action": true|false,
    "modal_type": true|false
  },
  "component_issues": ["short_machine_tag", ...],
  "component_reason": "one short sentence explaining any component problem, empty if all ok",
  "confidence": "high|medium|low"
}

Use these issue tags when applicable (you may combine several) for "issues":
wrong_modal_force, condition_action_swap, hallucinated_content,
meta_document_noise, fragment_incomplete, wrong_span_boundary,
duplicated_condition, non_normative_source, other.

Use these issue tags for "component_issues":
agent_wrong_span, agent_missing, agent_hallucinated,
condition_wrong_span, condition_missing, condition_hallucinated,
action_wrong_span, action_hallucinated, action_truncated,
modal_type_wrong, other."""


def user_msg(source: str, rule: str, agent: str, condition: str,
             action: str, modal_type: str) -> str:
    return (f"SOURCE:\n<<<\n{source}\n>>>\n\nRULE:\n<<<\n{rule}\n>>>\n\n"
            f"COMPONENTS:\n"
            f"AGENT: <<<{agent}>>>\n"
            f"CONDITION: <<<{condition}>>>\n"
            f"ACTION: <<<{action}>>>\n"
            f"MODAL_TYPE: <<<{modal_type}>>>\n\n"
            f"Return JSON only.")


def _cell_text(value) -> str:
    """Convert database NULL/NaN cells to empty text for span checks."""
    if value is None:
        return ""
    try:
        if pd.isna(value):
            return ""
    except (TypeError, ValueError):
        pass
    return str(value)


def _span_tokens(text: str) -> list[str]:
    """Tokenise spanide kiireks, kirjavahemärgist sõltumatuks võrdluseks."""
    return re.findall(r"[a-z0-9]+(?:['’][a-z0-9]+)?", str(text).casefold())


def _is_ordered_subsequence(needles: list[str], haystack: list[str]) -> bool:
    """Allow extractive normalization to omit harmless function words."""
    if not needles:
        return True
    pos = 0
    for token in haystack:
        if token == needles[pos]:
            pos += 1
            if pos == len(needles):
                return True
    return False


def local_span_precheck(item: tuple) -> list[str]:
    """Leia reeglist lokaalselt tuvastatavad struktuuri- ja riskivead.

    Kontroll ei asenda semantilist hindamist. See kasutab ainult lähte- ja
    väljundteksti, komponentide kattuvust ning meetodi/modaalitüübi signaale.
    """
    _, method, source, rule, agent, condition, action, modal_type = item
    return textual_risk_flags(
        _cell_text(method), _cell_text(source), _cell_text(rule),
        _cell_text(agent), _cell_text(condition), _cell_text(action),
        _cell_text(modal_type),
    )


def local_pass_result(reason: str) -> dict:
    """Tähista lokaalselt puhas rida, mida Grokile ei saadetud."""
    return {
        "_parse_ok": True,
        "_verification_source": "local_span_precheck",
        "structure_ok": True,
        "semantic_ok": True,
        "verdict": "local_ok",
        "issues": [],
        "reason": reason,
        "component_ok": {"agent": True, "condition": True,
                          "action": True, "modal_type": True},
        "component_issues": [],
        "component_reason": "",
    }


def cf_gateway_client() -> OpenAI:
    acct = os.environ["CLOUDFLARE_ACCOUNT_ID"]
    tok = os.environ["CLOUDFLARE_AIG_TOKEN"]
    return OpenAI(api_key=tok,
                   base_url=f"https://gateway.ai.cloudflare.com/v1/{acct}/{CF_GATEWAY}/compat",
                   default_headers={"cf-aig-authorization": f"Bearer {tok}"})


def call_judge(client, source: str, rule: str, agent: str, condition: str,
                action: str, modal_type: str) -> dict:
    resp = client.chat.completions.create(
        model=MODEL, max_tokens=1200, temperature=0,
        messages=[{"role": "system", "content": SYSTEM_PROMPT},
                  {"role": "user", "content": user_msg(
                      source, rule, agent, condition, action, modal_type)}])
    choice = resp.choices[0]
    txt = choice.message.content or ""
    if not txt.strip():
        txt = str((choice.message.model_extra or {}).get("reasoning_content") or "")
    try:
        out = parse_json_reply(txt)
        out["_parse_ok"] = True
    except Exception as e:
        out = {"_parse_ok": False, "_error": f"json: {e}", "_raw": txt[:300]}
    return out


def _parse_deontic(raw: str) -> pd.Series:
    try:
        d = json.loads(raw) if raw else {}
    except Exception:
        d = {}
    modal_type = str(d.get("modal_type") or "").strip().lower()
    if d.get("rule_type") == "constitutive":
        modal_type = "constitutive"
    return pd.Series({
        "agent": str((d.get("agent") or {}).get("text", "")),
        "condition": str((d.get("condition") or {}).get("text", "")),
        "action": str((d.get("action") or {}).get("text", "")),
        "modal_type": modal_type,
    })


def load_rows(db_path: Path) -> pd.DataFrame:
    con = sqlite3.connect(str(db_path))
    df = pd.read_sql_query(
        "SELECT id, row_id, rule_index, method, source_sentence, rule_text, deontic "
        "FROM rules", con)
    con.close()
    parsed = df["deontic"].apply(_parse_deontic)
    return pd.concat([df.drop(columns=["deontic"]), parsed], axis=1)


def stratified_sample(df: pd.DataFrame, n: int, seed: int) -> pd.DataFrame:
    if n is None or n >= len(df):
        return df
    methods = df["method"].value_counts()
    n_methods = len(methods)
    base = max(1, n // n_methods)
    parts = []
    remaining_budget = n
    for method, count in methods.items():
        take = min(count, base)
        parts.append(df[df["method"] == method].sample(
            n=take, random_state=seed))
        remaining_budget -= take
    picked = pd.concat(parts)
    if remaining_budget > 0:
        leftover = df.drop(picked.index)
        extra = leftover.sample(n=min(remaining_budget, len(leftover)),
                                 random_state=seed)
        picked = pd.concat([picked, extra])
    return picked.sample(frac=1.0, random_state=seed)  # shuffle


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=2000,
                     help="valimi suurus (vaikimisi 2000, kihitud meetodi järgi)")
    ap.add_argument("--all", action="store_true",
                     help="hinda kõiki rules.sqlite ridu (ignoreerib --n)")
    ap.add_argument("--method", type=str, default=None,
                     help="piira ühe konkreetse method väärtusega")
    ap.add_argument("--concurrency", type=int, default=12)
    ap.add_argument("--seed", type=int, default=SEED)
    ap.add_argument("--db-path", type=Path, default=DB_PATH,
                    help="hinnatava rules.sqlite tee")
    ap.add_argument("--cache-path", type=Path, default=CACHE_PATH,
                    help="Grok-i vastuste vahemälu tee")
    ap.add_argument("--output-xlsx", type=Path, default=OUTPUT_XLSX,
                    help="eelhindamise Exceli väljundtee")
    ap.add_argument("--local-control-fraction", type=float, default=0.10,
                    help="lokaalselt puhaste ridade juhuslik Groki kontrollvalim")
    args = ap.parse_args()

    print(f"[extractor-precheck] Loading {args.db_path}...")
    df = load_rows(args.db_path)
    if args.method:
        df = df[df["method"] == args.method]
    if not args.all:
        df = stratified_sample(df, args.n, args.seed)
    print(f"[extractor-precheck] valim: {len(df)} rida "
          f"(meetodeid: {df['method'].nunique()})")
    print(df["method"].value_counts().to_string())

    items = [(str(r.id), str(r.method), str(r.source_sentence), str(r.rule_text),
              str(r.agent), str(r.condition), str(r.action), str(r.modal_type))
              for r in df.itertuples()]

    if not 0 <= args.local_control_fraction <= 1:
        raise SystemExit("--local-control-fraction peab olema vahemikus 0..1")

    # Grokile lähevad kõik lokaalselt kahtlased read ning kontrolliks väike
    # juhuslik valim lokaalselt puhastest ridadest. Ülejäänud read märgitakse
    # ainult spanitaseme lokaalse kontrolli läbinuks.
    local_results = {}
    suspect_items = []
    clean_items = []
    for item in items:
        flags = local_span_precheck(item)
        if flags:
            suspect_items.append(item)
        else:
            clean_items.append(item)
    control_count = (math.ceil(len(clean_items) * args.local_control_fraction)
                     if clean_items and args.local_control_fraction else 0)
    control_count = min(len(clean_items), max(1, control_count) if clean_items
                        and args.local_control_fraction else 0)
    controls = set()
    if control_count:
        controls = {item[0] for item in random.Random(args.seed).sample(
            clean_items, control_count)}
    for item in clean_items:
        if item[0] in controls:
            suspect_items.append(item)
        else:
            local_results[item[0]] = local_pass_result(
                "Lokaalne spanikontroll läbitud; Grokile saadeti kontrollvalim."
            )
    print(f"[extractor-precheck] local: suspect={len(suspect_items)}, "
          f"control={len(controls)}, local_only={len(local_results)}")

    cached = {}
    if args.cache_path.exists():
        with args.cache_path.open("r", encoding="utf-8") as f:
            for line in f:
                if line.strip():
                    o = json.loads(line)
                    if o["result"].get("_parse_ok"):
                        cached[o["rule_id"]] = o["result"]
    todo = [it for it in suspect_items if it[0] not in cached]
    print(f"[extractor-precheck] cache: {len(cached)}, teha: {len(todo)}")

    client = cf_gateway_client() if todo else None
    args.cache_path.parent.mkdir(parents=True, exist_ok=True)
    f_cache = args.cache_path.open("a", encoding="utf-8")

    def work(it):
        rid, method, source, rule, agent, condition, action, modal_type = it
        for attempt in range(5):
            try:
                return rid, call_judge(client, source, rule, agent, condition,
                                        action, modal_type)
            except Exception as e:
                msg = str(e)
                if any(t in msg.lower() for t in (
                        "429", "rate", "503", "502", "timeout",
                        "connection", "network", "temporarily unavailable")):
                    time.sleep(5 * (attempt + 1))
                    continue
                return rid, {"_parse_ok": False, "_error": msg[:300]}
        return rid, {"_parse_ok": False, "_error": "rate limit retries exhausted"}

    t_start = time.time()
    n_done = 0
    with ThreadPoolExecutor(max_workers=args.concurrency) as ex:
        futs = {ex.submit(work, it): it for it in todo}
        for fut in as_completed(futs):
            rid, res = fut.result()
            cached[rid] = res
            f_cache.write(json.dumps({"rule_id": rid, "result": res}, ensure_ascii=False) + "\n")
            f_cache.flush()
            n_done += 1
            if n_done % 200 == 0:
                elapsed = time.time() - t_start
                rate = n_done / elapsed if elapsed > 0 else 0
                remaining = (len(todo) - n_done) / max(rate, 0.001)
                print(f"[extractor-precheck] {n_done}/{len(todo)} "
                      f"({rate:.2f}/s, ~{remaining/60:.0f} min left)", flush=True)
    f_cache.close()

    # ---- Koosta väljund ----
    rows = []
    n_ok = n_notok = n_parse_fail = 0
    n_comp_ok = n_comp_notok = 0
    for rid, method, source, rule, agent, condition, action, modal_type in items:
        res = local_results.get(rid) or cached.get(
            rid, {"_parse_ok": False, "_error": "missing"})
        if res.get("_parse_ok"):
            ok = bool(res.get("structure_ok")) and bool(res.get("semantic_ok"))
            verdict = res.get("verdict") or ("ok" if ok else "not_ok")
            issues = res.get("issues") or []
            reason = str(res.get("reason", ""))
            if verdict in ("ok", "local_ok"):
                n_ok += 1
            else:
                n_notok += 1

            comp = res.get("component_ok") or {}
            comp_all_ok = all(bool(comp.get(k, True))
                               for k in ("agent", "condition", "action", "modal_type"))
            comp_verdict = "ok" if comp_all_ok else "not_ok"
            comp_issues = res.get("component_issues") or []
            comp_reason = str(res.get("component_reason", ""))
            if comp_verdict in ("ok", "local_ok"):
                n_comp_ok += 1
            else:
                n_comp_notok += 1
        else:
            verdict = "parse_error"
            issues = []
            reason = str(res.get("_error", ""))[:300]
            comp_verdict = "parse_error"
            comp_issues = []
            comp_reason = ""
            n_parse_fail += 1
        rows.append({
            "rule_id": rid,
            "method": method,
            "source_sentence": source,
            "rule_text": rule,
            "agent": agent,
            "condition": condition,
            "action": action,
            "modal_type": modal_type,
            "verification_source": res.get(
                "_verification_source", "grok420nr"),
            "grok420nr_verdict": verdict,
            "grok420nr_issues": "; ".join(str(i) for i in issues),
            "grok420nr_reason": reason,
            "grok420nr_component_verdict": comp_verdict,
            "grok420nr_component_issues": "; ".join(str(i) for i in comp_issues),
            "grok420nr_component_reason": comp_reason,
        })

    out_df = pd.DataFrame(rows)
    args.output_xlsx.parent.mkdir(parents=True, exist_ok=True)
    out_df.to_excel(args.output_xlsx, index=False, engine="openpyxl")
    print(f"[extractor-precheck] Saved {args.output_xlsx}")
    total = len(rows)
    print(f"[extractor-precheck] RULE-tase: ok={n_ok} ({n_ok/total*100:.1f}%), "
          f"not_ok={n_notok} ({n_notok/total*100:.1f}%), "
          f"parse_error={n_parse_fail} ({n_parse_fail/total*100:.1f}%)")
    n_comp_total = n_comp_ok + n_comp_notok
    if n_comp_total:
        print(f"[extractor-precheck] KOMPONENDI-tase: ok={n_comp_ok} "
              f"({n_comp_ok/n_comp_total*100:.1f}%), not_ok={n_comp_notok} "
              f"({n_comp_notok/n_comp_total*100:.1f}%)")
    print("[extractor-precheck] not_ok osakaal meetodi kaupa (RULE-tase):")
    tmp = out_df[out_df["grok420nr_verdict"] != "parse_error"].copy()
    tmp["is_not_ok"] = (tmp["grok420nr_verdict"] == "not_ok").astype(int)
    print(tmp.groupby("method")["is_not_ok"].agg(["mean", "count"])
          .sort_values("mean", ascending=False).to_string())
    print("[extractor-precheck] not_ok osakaal meetodi kaupa (KOMPONENDI-tase):")
    tmp2 = out_df[out_df["grok420nr_component_verdict"] != "parse_error"].copy()
    tmp2["is_not_ok"] = (tmp2["grok420nr_component_verdict"] == "not_ok").astype(int)
    print(tmp2.groupby("method")["is_not_ok"].agg(["mean", "count"])
          .sort_values("mean", ascending=False).to_string())


if __name__ == "__main__":
    main()
