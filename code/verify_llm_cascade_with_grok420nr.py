#!/usr/bin/env python3
"""
LLM-KASKAADI väljundi kontroll grok420nr abil, kihitatud valimil.

Valimit see skript ISE ei moodusta — see loeb ühise valimi manifestist
`out_verify/paired_sample.xlsx` (vt build_paired_sample.py). Sama valimit
kasutab ka deterministliku ekstraktori kontroll, mistõttu kaks haru on
seotud sama lähtematerjaliga (manifesti veerg `det_row_id`) ja tulemused
on paarisvõrreldavad, mitte kaks eraldi juhuvalimit.

ERINEVUS determ. skriptist (ja see on ise tulemus): LLM-kaskaadi väljundis EI
OLE struktureeritud komponente (agent/condition/action/modal_type) — ainult
reegli tekst. Komponendi-tasandi kontrolli siin seetõttu teha ei saa; determ.
haru puhul saab. Hinnatakse ainult reegli tasandit.

KIHID (kaskaadi seisund, analoog determ. skripti method-kihtidele):
  det_fail          — determ. eelfilter lükkas tagasi; Nemotronini ei jõudnud
                      (hinnatakse veergu `rule`). Mõõdab FILTRI TÄPSUST:
                      kas tagasilükkamine oli põhjendatud.
  nemotron_flagged  — det_pass, Nemotron märkis struktuuri või semantika vigaseks
  nemotron_changed  — det_pass, lipuvaba, aga Nemotron muutis reegli sõnastust
  clean             — det_pass, lipuvaba, muutmata (kaskaad ei leidnud midagi)
Kolm viimast on KOHALETOIMETATUD väljund (hinnatakse veergu `fixed_rule`).

Väljund: out_verify/llm_cascade_grok420nr_precheck.xlsx
  veerud: rule_id, stratum, judged_field, segment_text, rule, fixed_rule,
          grok420nr_verdict (ok/not_ok/parse_error), grok420nr_issues,
          grok420nr_reason

Jätkatav cache: out_verify/llm_cascade_grok420nr_cache_<promptiversioon>.jsonl
(failinimes on SYSTEM_PROMPT-i räsi: prompti muutmine alustab uut cache'i ja
vanad verdiktid jäävad eraldi failina alles, et kaks kriteeriumistikku ei
saaks vaikselt seguneda)

Kasutus:
  python build_paired_sample.py --n 2000          # üks kord, valim + manifest
  python verify_llm_cascade_with_grok420nr.py --concurrency 6
  python verify_llm_cascade_with_grok420nr.py --limit 40 --concurrency 4  (test)

NB: rate limit on siin tegelik kitsaskoht (mitte krediit). Concurrency 6 juures
tuli testis 15 % ridadest tagasi teatega "rate limit retries exhausted".
Kordusproov kasutab eksponentsiaalset backoffi; katkemisel piisab sama käsu
uuesti käivitamisest, sest cache hoiab ainult õnnestunud vastuseid.

Ühendus: OTSE xAI-ga (https://api.x.ai/v1/responses), mitte Cloudflare
AI Gateway kaudu. Vajab keskkonnas võtit XAI_API_KEY, GROK_API_KEY või
"GROK API KEY".
"""
import argparse
import hashlib
import json
import os
import random
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from urllib.request import Request, urlopen

import pandas as pd

from verify_with_claude_batch import parse_json_reply

# Otseühendus xAI-ga (mitte Cloudflare AI Gateway kaudu) — sama kuju, mida
# kasutab verify_extractor_with_xai_direct.py: Responses API, mudeli id ilma
# gateway eesliiteta `grok/`.
ENDPOINT = "https://api.x.ai/v1/responses"
MODEL = "grok-4.20-0309-non-reasoning"
MANIFEST_XLSX = Path("out_verify/paired_sample.xlsx")
OUTPUT_XLSX = Path("out_verify/llm_cascade_grok420nr_precheck.xlsx")

# Reegli-tasandi kriteeriumid vastavad verify_extractor_with_grok420nr.py
# PART 1 omadele (sh kriteerium normatiivse allika kohta, sama sildiga
# `non_normative_source`), et kahe haru tulemusi saaks hiljem kõrvutada.
# NB: kohtunik naeb siin lõiku (mediaan 9096 tm), determ. poolel ühte lauset
# (mediaan 158 tm) — normatiivsuse kriteerium on seetõttu siin LEEBEM ja
# seda tuleb tulemuste tõlgendamisel arvestada.
SYSTEM_PROMPT = """You are an independent verifier of automatically extracted decision
rules from regulatory text.

You will receive:
1. SOURCE: the source passage the rule was derived from.
2. RULE: an "IF <condition> THEN <action> [ELSE <alternative>]" rule that an
   automated pipeline produced from SOURCE.

Judge whether the pipeline produced a rule that SOURCE actually supports.

Some transformations are legitimate and must NOT be flagged as errors by
themselves:
- Re-ordering a postposed conditional: a sentence of the form "Y if X" may
  legitimately be rendered as "IF X THEN Y". This is correct, not a
  condition/action swap.
- Making an implicit imperative explicit: a bare imperative in the source
  ("Do not X.", "Always X.") may legitimately be rendered with an explicit
  modal ("You must not X.", "You must X."). This is mood-to-modality
  normalization, not invented content — unless it also changes WHICH action is
  regulated or adds conditions absent from SOURCE.
- A definitional or counts-as statement ("X constitutes Y") legitimately has no
  deontic modality and may lack an IF/THEN structure.

Judge the following:

1. STRUCTURE: is RULE well formed as "IF ... THEN ..." (ELSE optional), or, for
   a definitional source statement, a well-formed definitional statement? A rule
   without ELSE is structurally complete.
2. FAITHFULNESS: does every entity, number, date and citation in RULE actually
   appear in SOURCE? The pipeline must never invent content.
3. DEONTIC FORCE: does the modal force in RULE (must / must not / may / should /
   prohibited) match what SOURCE states? Silently strengthening "may" to "must",
   or dropping a negation, is an error.
4. CONDITION/ACTION ASSIGNMENT: is the condition the activating circumstance and
   the action the regulated act — not swapped, and not the condition duplicated
   inside the action?
5. GROUNDED ELSE: if RULE has an ELSE branch, does SOURCE explicitly state that
   alternative? An invented generic fallback ("the requirement does not apply",
   "otherwise proceed safely", "consult other resources") is an error.
6. NOT META-TEXTUAL: RULE must not restate a description of the SOURCE DOCUMENT
   ("this fact sheet provides guidance on...", "this page lists...") as if it
   were a norm.
7. NOT AN EMPTY FRAGMENT: RULE must not be a dangling, uninterpretable fragment
   with no recoverable referent.
8. NORMATIVE AT ALL: SOURCE must actually express an obligation, permission,
   prohibition, recommendation, exemption or operational instruction. If SOURCE
   is purely descriptive (background, news, definitions of scope, organizational
   facts) then no rule should have been produced at all — that is an error.

Return JSON only:
{
  "structure_ok": true|false,
  "semantic_ok": true|false,
  "issues": ["short_machine_tag", ...],
  "verdict": "ok"|"not_ok",
  "reason": "one short sentence explaining the verdict",
  "confidence": "high|medium|low"
}

Use these issue tags where applicable (combine as needed):
wrong_modal_force, condition_action_swap, hallucinated_content,
ungrounded_else, meta_document_noise, fragment_incomplete,
non_normative_source, wrong_span_boundary, duplicated_condition, other."""


# Cache-faili nimi sisaldab prompti versiooni. Kui SYSTEM_PROMPT muutub, algab
# UUS cache ja vanad verdiktid jäävad alles eraldi failina — nii ei saa kaks eri
# kriteeriumistikku ühte tabelisse vaikselt seguneda.
PROMPT_VERSION = hashlib.sha256(SYSTEM_PROMPT.encode("utf-8")).hexdigest()[:8]
CACHE_PATH = Path(f"out_verify/llm_cascade_grok420nr_cache_{PROMPT_VERSION}.jsonl")


def user_msg(source: str, rule: str) -> str:
    return (f"SOURCE:\n<<<\n{source}\n>>>\n\nRULE:\n<<<\n{rule}\n>>>\n\n"
            f"Return JSON only.")


def resolve_api_key() -> str:
    """xAI võti keskkonnast. Toetatud on ka nimi tühikutega ('GROK API KEY'),
    sest Windowsi keskkonnas on see praegu just sellisel kujul."""
    for name in ("XAI_API_KEY", "GROK_API_KEY", "GROK API KEY"):
        key = os.environ.get(name)
        if key and key.strip():
            return key.strip()
    raise SystemExit(
        "xAI võti puudub keskkonnast. Oodatakse üht järgmistest: "
        "XAI_API_KEY, GROK_API_KEY, 'GROK API KEY'.")


def response_text(payload: dict) -> str:
    """Tekst Responses API vastusest, selle eri kujusid arvestades."""
    if isinstance(payload.get("output_text"), str):
        return payload["output_text"]
    chunks = []
    for item in payload.get("output") or []:
        for content in item.get("content") or []:
            text = content.get("text")
            if isinstance(text, str):
                chunks.append(text)
    return "\n".join(chunks)


def call_judge(api_key: str, source: str, rule: str) -> dict:
    body = {
        "model": MODEL,
        "input": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": user_msg(source, rule)},
        ],
        "temperature": 0,
        "max_output_tokens": 1000,
    }
    request = Request(
        ENDPOINT,
        data=json.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json",
                 "Authorization": f"Bearer {api_key}"},
        method="POST",
    )
    with urlopen(request, timeout=180) as response:
        payload = json.loads(response.read().decode("utf-8"))
    txt = response_text(payload)
    try:
        out = parse_json_reply(txt)
        out["_parse_ok"] = True
    except Exception as e:
        out = {"_parse_ok": False, "_error": f"json: {e}", "_raw": txt[:300]}
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--manifest", type=Path, default=MANIFEST_XLSX,
                     help="valimi manifest (build_paired_sample.py väljund)")
    ap.add_argument("--limit", type=int, default=None,
                     help="hinda ainult esimest N rida (test)")
    ap.add_argument("--concurrency", type=int, default=12)
    args = ap.parse_args()

    if not args.manifest.exists():
        raise SystemExit(
            f"Valimi manifest puudub: {args.manifest}\n"
            f"Koosta see kõigepealt:  python build_paired_sample.py --n 2000")

    sel = pd.read_excel(args.manifest, engine="openpyxl")
    if args.limit:
        sel = sel.head(args.limit)
    print(f"[cascade-check] valim manifestist {args.manifest}: {len(sel)} rida")
    print(sel["stratum"].value_counts().to_string())
    cut = int(sel["segment_truncated"].astype(str).str.lower().eq("true").sum()
              or sel["segment_truncated"].sum())
    print(f"[cascade-check] kärbitud lähtelõiguga: {cut} rida "
          f"(raporteeritakse ka eraldi)")

    # Manifest on juba segment_id jargi sorteeritud: sama lõigu paringud
    # lahevad jarjest, mis lubab teenusepoolsel prompt-cache'il toimida.
    items = [(str(r.rule_id), str(r.stratum), str(r.judged_field),
              str(r.segment_text), str(r.rule), str(r.fixed_rule),
              str(r.judged_text)) for r in sel.itertuples()]

    cached = {}
    if CACHE_PATH.exists():
        with CACHE_PATH.open("r", encoding="utf-8") as f:
            for line in f:
                if line.strip():
                    o = json.loads(line)
                    if o["result"].get("_parse_ok"):
                        cached[o["rule_id"]] = o["result"]
    todo = [it for it in items if it[0] not in cached]
    print(f"[cascade-check] cache: {len(cached)}, teha: {len(todo)}")

    api_key = resolve_api_key()
    CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)
    f_cache = CACHE_PATH.open("a", encoding="utf-8")

    def work(it):
        rid, stratum, field, seg, rule, fixed, judged = it
        # Rate limit on siin tegelik kitsaskoht (mitte krediit ega parsimine),
        # seega eksponentsiaalne backoff + jitter, et kordusproovid ei satuks
        # sunkrooni ja ei kaotaks ridu ainult ajastuse tottu.
        for attempt in range(8):
            try:
                return rid, call_judge(api_key, seg, judged)
            except Exception as e:
                msg = str(e)
                if any(t in msg.lower()
                       for t in ("429", "rate", "503", "502", "timeout")):
                    time.sleep(min(60.0, 2.0 * (2 ** attempt))
                               + random.uniform(0, 3))
                    continue
                return rid, {"_parse_ok": False, "_error": msg[:300]}
        return rid, {"_parse_ok": False, "_error": "rate limit retries exhausted"}

    t0 = time.time()
    n_done = 0
    with ThreadPoolExecutor(max_workers=args.concurrency) as ex:
        futs = {ex.submit(work, it): it for it in todo}
        for fut in as_completed(futs):
            rid, res = fut.result()
            cached[rid] = res
            f_cache.write(json.dumps({"rule_id": rid, "result": res},
                                      ensure_ascii=False) + "\n")
            f_cache.flush()
            n_done += 1
            if n_done % 200 == 0:
                el = time.time() - t0
                rate = n_done / el if el else 0
                left = (len(todo) - n_done) / max(rate, 1e-3)
                print(f"[cascade-check] {n_done}/{len(todo)} "
                      f"({rate:.2f}/s, ~{left/60:.0f} min left)", flush=True)
    f_cache.close()

    rows = []
    for rid, stratum, field, seg, rule, fixed, judged in items:
        res = cached.get(rid, {"_parse_ok": False, "_error": "missing"})
        if res.get("_parse_ok"):
            ok = bool(res.get("structure_ok")) and bool(res.get("semantic_ok"))
            verdict = res.get("verdict") or ("ok" if ok else "not_ok")
            issues = res.get("issues") or []
            reason = str(res.get("reason", ""))
        else:
            verdict, issues = "parse_error", []
            reason = str(res.get("_error", ""))[:300]
        rows.append({
            "rule_id": rid, "stratum": stratum, "judged_field": field,
            "segment_text": seg, "rule": rule, "fixed_rule": fixed,
            "grok420nr_verdict": verdict,
            "grok420nr_issues": "; ".join(str(i) for i in issues),
            "grok420nr_reason": reason,
        })

    out = pd.DataFrame(rows)
    out.to_excel(OUTPUT_XLSX, index=False, engine="openpyxl")
    print(f"\n[cascade-check] Saved {OUTPUT_XLSX}")

    jud = out[out["grok420nr_verdict"] != "parse_error"].copy()
    jud["not_ok"] = (jud["grok420nr_verdict"] == "not_ok").astype(int)
    print(f"[cascade-check] hinnatud {len(jud)}/{len(out)} "
          f"(parse_error {len(out)-len(jud)})")
    print("\n[cascade-check] not_ok kihi kaupa:")
    g = jud.groupby("stratum")["not_ok"].agg(["mean", "count"])
    print(g.assign(pct=(g["mean"] * 100).round(1))[["pct", "count"]].to_string())

    # Kaalutud hinnang KOHALETOIMETATUD vaeljundile (det_fail on filtri poolt
    # juba tagasi lukatud, seega peastatistikasse ei kuulu). Kihtide kaalud
    # tulevad populatsioonist, mis on kirjas valimi manifestis.
    meta_path = args.manifest.with_suffix(".json")
    pop = {}
    if meta_path.exists():
        pop = json.loads(meta_path.read_text(encoding="utf-8")) \
            .get("population_strata", {})
    delivered = [s for s in ("nemotron_flagged", "nemotron_changed", "clean")
                 if s in g.index and s in pop]
    if delivered:
        den = sum(pop[s] for s in delivered)
        num = sum(g.loc[s, "mean"] * pop[s] for s in delivered)
        print(f"\n[cascade-check] kaalutud not_ok kohaletoimetatud valjundil: "
              f"{num/den*100:.1f} % (N={den})")
    if "det_fail" in g.index:
        print(f"[cascade-check] det_fail kihis not_ok "
              f"{g.loc['det_fail','mean']*100:.1f} % — korge vaartus kinnitab, "
              f"et filtri tagasilukkamine oli pohjendatud")

    # Sama arv ilma karbitud lahtelõiguga ridadeta (vt build_paired_sample.py)
    tr = sel.set_index("rule_id")["segment_truncated"]
    jud["truncated"] = jud["rule_id"].map(tr).fillna(False).astype(bool)
    if jud["truncated"].any():
        g2 = jud[~jud["truncated"]].groupby("stratum")["not_ok"].mean()
        d2 = [s for s in delivered if s in g2.index]
        if d2:
            den2 = sum(pop[s] for s in d2)
            num2 = sum(g2[s] * pop[s] for s in d2)
            print(f"[cascade-check] sama ilma karbitud ridadeta: "
                  f"{num2/den2*100:.1f} % (valimist valja {int(jud['truncated'].sum())} rida)")


if __name__ == "__main__":
    main()
