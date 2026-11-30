#!/usr/bin/env python3
"""
Sõltumatu Claude-verifitseerimine Anthropic MESSAGE BATCHES API-ga (v2, 06.07.2026).

Asendab verify_with_claude.py sünkroonse toru reegli-tasemel jooksudel:
  - Batch API = -50% hind, pole 0,5s/kutse und
  - SIHITUD VALIK: Sonnetile ei lähe kõik det_pass reeglid (~$200), vaid
      (a) targeted: parandaja muutis reeglit VÕI ütles not-ok VÕI parandus
          kukkus deterministlikus järelkontrollis VÕI det-filtri pehme lipp
      (b) control: juhuslik ~5% valim puhastest ridadest (miss-rate'i hinnang)
  - Vaidlusalused (Sonnet: structure VÕI semantic not-ok) -> Opus 4.8 batch

Rollid: OpenAI genereeris, NVIDIA parandas, Anthropic hindab (kolm sugupuud).

Kasutus:
  python verify_with_claude_batch.py --dry-run     # valiku suurused + kuluprognoos
  python verify_with_claude_batch.py               # esita Sonnet-batch, oota, merge
  python verify_with_claude_batch.py --escalate    # + Opus-batch vaidlusalustele

Vajab: ANTHROPIC_API_KEY keskkonnas.
"""
import argparse
import json
import time
from pathlib import Path

import pandas as pd
import anthropic

MODEL = "claude-sonnet-4-6"
ESCALATION_MODEL = "claude-opus-4-8"

INPUT_XLSX = "out_verify/master_rules_long_verified.xlsx"
OUTPUT_XLSX = "out_verify/master_rules_long_claude_verified.xlsx"
STATE_DIR = Path("out_verify/claude_batch")
CONTROL_FRAC = 0.05
SEED = 42
POLL_SEC = 60
EXCEL_CELL_LIMIT = 32767

# Batch-hinnad $/1M tokenit (50% tavahinnast)
PRICE = {MODEL: (1.50, 7.50), ESCALATION_MODEL: (2.50, 12.50)}

SYSTEM_PROMPT = """You are an independent verifier of decision rules.
You will receive:
1. ORIGINAL text (source passage)
2. ORIGINAL_RULE (the initial rule extracted)
3. FIXED_RULE (a corrected version of the rule)

Your task:
1. Verify if FIXED_RULE has correct structure: IF ... THEN ..., with an OPTIONAL
   ELSE. A rule WITHOUT ELSE is structurally complete. An ELSE that is NOT
   grounded in the ORIGINAL (an invented generic fallback like "the requirement
   does not apply", "safe", "do nothing") is a STRUCTURE + SEMANTIC failure.
2. Verify if FIXED_RULE is semantically supported by ORIGINAL text:
   - every number, date, threshold and citation must appear in ORIGINAL;
   - the deontic force must match ORIGINAL exactly (must/may/should/must not);
   - the rule must be self-contained (no "this page", "listed below" etc.).
3. Compare FIXED_RULE to ORIGINAL_RULE - is it an improvement?
4. If FIXED_RULE still has issues, propose your own correction (same rules:
   ELSE only if ORIGINAL states an alternative; never invent one).

Return JSON only:
{
  "claude_structure_ok": true|false,
  "claude_semantic_ok": true|false,
  "claude_issues": ["list of issues found"],
  "is_improvement": true|false,
  "improvement_notes": "explanation of why it is or isn't an improvement",
  "claude_fixed_rule": "your corrected rule if needed, or NULL if FIXED_RULE is good",
  "confidence": "high|medium|low"
}"""


def user_msg(original: str, orig_rule: str, fixed_rule: str) -> str:
    return (f"ORIGINAL:\n<<<\n{original}\n>>>\n\nORIGINAL_RULE:\n<<<\n{orig_rule}\n>>>\n\n"
            f"FIXED_RULE:\n<<<\n{fixed_rule}\n>>>\n\nReturn JSON only.")


def normalize_cell(val):
    if not isinstance(val, str):
        return val
    txt = " ".join(val.replace("\r", " ").replace("\n", " ").split())
    return txt[:EXCEL_CELL_LIMIT - 3] + "..." if len(txt) > EXCEL_CELL_LIMIT else txt


def parse_json_reply(text: str) -> dict:
    t = text.strip()
    if "```" in t:
        for part in t.split("```"):
            part = part.strip().removeprefix("json").strip()
            if part.startswith("{"):
                t = part
                break
    s, e = t.find("{"), t.rfind("}")
    if s == -1 or e <= s:
        raise ValueError("no JSON object")
    return json.loads(t[s:e + 1])


def truthy(v) -> bool:
    return str(v).strip().lower() == "true"


def select_rows(df: pd.DataFrame, control_frac: float = CONTROL_FRAC):
    """Tagasta (targeted_idx, control_idx). Sihitud = parandaja/filtri lipp."""
    done = df["batch_status"].astype(str) == "done"
    # NB: mitte fix_applied lipp — Nemotron täidab fixed_rule ALATI (piloodis
    # 197/200), ka muutmata kujul. Sihitud = parandus PÄRISELT erineb.
    fixed = df["fixed_rule"].astype(str).str.strip()
    orig = df["rule"].astype(str).str.strip()
    actually_changed = fixed.ne(orig) & ~fixed.str.upper().isin(["", "NULL", "NAN"])
    nemo_not_ok = ~df["verify_structure_ok"].map(truthy) | ~df["verify_semantic_ok"].map(truthy)
    det_fix_fail = df["det_fix_pass"].astype(str) == "False"
    # tühjad tulevad Excelist NaN-ina — puhasta enne võrdlust
    s = df["det_issues"].fillna("").astype(str).str.strip()
    soft_flags = ~s.isin(["", "nan", "None"])

    targeted = done & (actually_changed | nemo_not_ok | det_fix_fail | soft_flags)
    clean = done & ~targeted
    control = clean[clean].sample(frac=control_frac, random_state=SEED).index
    return df.index[targeted], control


def estimate_cost(df, idx, model) -> float:
    pin, pout = PRICE[model]
    tok_in = sum(len(SYSTEM_PROMPT) + len(str(df.at[i, "segment_text"]))
                 + len(str(df.at[i, "rule"])) + len(str(df.at[i, "fixed_rule"])) + 200
                 for i in idx) / 4
    tok_out = len(idx) * 280
    return (tok_in * pin + tok_out * pout) / 1e6


def build_requests(df, idx):
    reqs = []
    for i in idx:
        fixed = str(df.at[i, "fixed_rule"]).strip()
        if not fixed or fixed.upper() in ("NULL", "NAN"):
            fixed = str(df.at[i, "rule"]).strip()
        reqs.append({
            "custom_id": "CV_" + str(df.at[i, "rule_id"]).replace(":", "_"),
            "params": {
                "model": MODEL,
                "max_tokens": 1500,
                "system": SYSTEM_PROMPT,
                "messages": [{"role": "user", "content": user_msg(
                    str(df.at[i, "segment_text"]), str(df.at[i, "rule"]), fixed)}],
            },
        })
    return reqs


def run_batch(client, reqs, tag: str) -> dict:
    """Esita (või taasleia) batch, oota lõpuni, tagasta {custom_id: result}."""
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    id_file = STATE_DIR / f"{tag}_batch_id.txt"
    if id_file.exists():
        batch_id = id_file.read_text().strip()
        print(f"[claude-batch] {tag}: jätkan olemasoleva batchiga {batch_id}")
    else:
        batch = client.messages.batches.create(requests=reqs)
        batch_id = batch.id
        id_file.write_text(batch_id)
        print(f"[claude-batch] {tag}: esitatud {batch_id} ({len(reqs)} päringut)")

    while True:
        b = client.messages.batches.retrieve(batch_id)
        c = b.request_counts
        print(f"[claude-batch] {tag}: {b.processing_status} "
              f"(ok={c.succeeded}, err={c.errored}, exp={c.expired})")
        if b.processing_status == "ended":
            break
        time.sleep(POLL_SEC)

    results = {}
    for entry in client.messages.batches.results(batch_id):
        cid = entry.custom_id
        if entry.result.type == "succeeded":
            txt = "".join(blk.text for blk in entry.result.message.content
                          if getattr(blk, "type", "") == "text")
            try:
                results[cid] = parse_json_reply(txt)
            except Exception as e:
                results[cid] = {"error": f"json: {e}", "raw": txt[:300]}
        else:
            results[cid] = {"error": entry.result.type}
    (STATE_DIR / f"{tag}_results.json").write_text(
        json.dumps(results, ensure_ascii=False), encoding="utf-8")
    return results


def apply_results(df, results, prefix: str):
    key_of = lambda i: ("CV_" if prefix == "claude" else "OP_") + \
        str(df.at[i, "rule_id"]).replace(":", "_")
    # Opus kasutab sama CV_ custom_id-d (sama rule_id) — lihtsustame:
    for i in df.index:
        cid = "CV_" + str(df.at[i, "rule_id"]).replace(":", "_")
        res = results.get(cid)
        if res is None:
            continue
        if "error" in res:
            df.at[i, f"{prefix}_status"] = "error"
            df.at[i, f"{prefix}_error"] = str(res.get("error"))[:300]
            continue
        df.at[i, f"{prefix}_structure_ok"] = str(bool(res.get("claude_structure_ok", False)))
        df.at[i, f"{prefix}_semantic_ok"] = str(bool(res.get("claude_semantic_ok", False)))
        df.at[i, f"{prefix}_issues"] = "; ".join(map(str, res.get("claude_issues", [])))[:2000]
        df.at[i, f"{prefix}_is_improvement"] = str(bool(res.get("is_improvement", False)))
        df.at[i, f"{prefix}_fixed_rule"] = str(res.get("claude_fixed_rule", "NULL"))
        df.at[i, f"{prefix}_confidence"] = str(res.get("confidence", ""))
        df.at[i, f"{prefix}_status"] = "done"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--escalate", action="store_true",
                    help="pärast Sonnetit esita vaidlusalused Opus-batchina")
    ap.add_argument("--control-frac", type=float, default=CONTROL_FRAC)
    args = ap.parse_args()

    df = pd.read_excel(INPUT_XLSX, engine="openpyxl")
    targeted, control = select_rows(df, args.control_frac)
    sel = list(targeted) + list(control)
    print(f"[claude-batch] read kokku {len(df)}; targeted={len(targeted)}, "
          f"control={len(control)} ({args.control_frac*100:.0f}%), Sonnetile={len(sel)}")
    cost = estimate_cost(df, sel, MODEL)
    print(f"[claude-batch] Sonnet-batchi kuluprognoos: ~${cost:.0f} (batch-hinnaga)")

    if args.dry_run:
        det_fix_fail = (df["det_fix_pass"].astype(str) == "False").sum()
        print(f"[dry-run] det_fix_pass=False (hallutsineeritud parandused): {det_fix_fail}")
        return

    for col in ("claude_selected", "claude_status", "claude_error",
                "claude_structure_ok", "claude_semantic_ok", "claude_issues",
                "claude_is_improvement", "claude_fixed_rule", "claude_confidence",
                "opus_status", "opus_error", "opus_structure_ok", "opus_semantic_ok",
                "opus_issues", "opus_is_improvement", "opus_fixed_rule",
                "opus_confidence"):
        if col not in df.columns:
            df[col] = ""
        df[col] = df[col].astype("object")
    df.loc[list(targeted), "claude_selected"] = "targeted"
    df.loc[list(control), "claude_selected"] = "control"

    client = anthropic.Anthropic()
    results = run_batch(client, build_requests(df, sel), "sonnet")
    apply_results(df, results, "claude")

    if args.escalate:
        disputed = df.index[(df["claude_status"].astype(str) == "done")
                            & ((df["claude_structure_ok"].astype(str) == "False")
                               | (df["claude_semantic_ok"].astype(str) == "False"))]
        print(f"[claude-batch] vaidlusaluseid Opusele: {len(disputed)} "
              f"(~${estimate_cost(df, disputed, ESCALATION_MODEL):.0f})")
        if len(disputed):
            reqs = build_requests(df, disputed)
            for r in reqs:
                r["params"]["model"] = ESCALATION_MODEL
            res_o = run_batch(client, reqs, "opus")
            apply_results(df, res_o, "opus")

    for c in df.columns:
        if df[c].dtype == object:
            df[c] = df[c].map(normalize_cell)
    out = Path(OUTPUT_XLSX)
    out.parent.mkdir(parents=True, exist_ok=True)
    df.to_excel(out, index=False, engine="openpyxl")

    done_n = (df["claude_status"] == "done").sum()
    bad = ((df["claude_structure_ok"].astype(str) == "False")
           | (df["claude_semantic_ok"].astype(str) == "False")).sum()
    print(f"[claude-batch] valmis: Sonnet done={done_n}, not-ok={bad} -> {out}")


if __name__ == "__main__":
    main()
