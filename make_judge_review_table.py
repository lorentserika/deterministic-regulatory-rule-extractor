#!/usr/bin/env python3
"""
Kohtunike käsitsi ülevaatuse tabel (kasutaja ettepanek, 07.07.2026).

300 piloodi-reeglit + KÕIGI kohtunike otsused kõrvuti; read, kus vähemalt
üks vastanud mudel arvab teisiti, saavad kollase tausta ja filtri-lipu.
Etalon EI ole Sonnet — etalon on kasutaja käsitsi hinnang (tühjad veerud
'minu_hinnang' ja 'minu_kommentaar').

Väljund: out_verify/pilot_judge/kohtunike_vordlus_300.xlsx
Jooksuta uuesti, kui mõne mudeli cache täieneb (nt Gemma) — kirjutab üle.
"""
import json
from pathlib import Path

import pandas as pd
from openpyxl.styles import PatternFill, Font
from openpyxl.utils import get_column_letter

from verify_with_claude_batch import select_rows

PILOT_DIR = Path("out_verify/pilot_judge")
OUT_XLSX = PILOT_DIR / "kohtunike_vordlus_300.xlsx"
SEED = 42

JUDGES = {  # veerunimi -> cache-fail
    "haiku45":   "judge_claude_haiku_4_5.jsonl",
    "sonnet46":  "judge_claude_sonnet_4_6.jsonl",
    "sonnet5":   "judge_claude_sonnet_5.jsonl",
    "gemini_fl": "judge_google_ai_studio_gemini_2.5_flash.jsonl",
    "grok4":     "judge_grok_grok_4.jsonl",
    "grok43":    "judge_grok_grok_4.3.jsonl",
    "grok420nr": "judge_grok_grok_4.20_0309_non_reasoning.jsonl",
    "gemma4":    "judge_cf_google_gemma_4_26b_a4b_it.jsonl",
}


def load_judgments():
    out = {}
    for tag, fname in JUDGES.items():
        d = {}
        p = PILOT_DIR / fname
        if not p.exists():
            out[tag] = d
            continue
        for line in p.open(encoding="utf-8"):
            if not line.strip():
                continue
            o = json.loads(line)
            r = o["result"]
            if not r.get("_parse_ok"):
                d[o["rule_id"]] = ("parse-viga", "")
                continue
            ok = bool(r.get("claude_structure_ok")) and bool(r.get("claude_semantic_ok"))
            issues = "; ".join(map(str, r.get("claude_issues", [])))[:400]
            d[o["rule_id"]] = ("OK" if ok else "not-ok", issues)
        out[tag] = d
    return out


def main():
    df = pd.read_excel("out_verify/master_rules_long_verified.xlsx", engine="openpyxl")
    targeted, control = select_rows(df, 0.05)
    sel = df.loc[list(targeted) + list(control)]
    sample = sel.sample(min(300, len(sel)), random_state=SEED)
    sample = sample.set_index("rule_id", drop=False)

    judges = load_judgments()

    rows = []
    for rid, r in sample.iterrows():
        fixed = str(r["fixed_rule"]).strip()
        if not fixed or fixed.upper() in ("NULL", "NAN"):
            fixed = str(r["rule"]).strip()
        nemo_ok = (str(r["verify_structure_ok"]) == "True"
                   and str(r["verify_semantic_ok"]) == "True")
        row = {
            "rule_id": rid,
            "lahtelõik": str(r["segment_text"]),
            "reegel_algne": str(r["rule"]),
            "reegel_parandatud": fixed,
            "det_lipud": "" if str(r.get("det_issues", "")) in ("nan", "") else str(r.get("det_issues", "")),
            "nemotron": "OK" if nemo_ok else "not-ok",
        }
        verdicts = [row["nemotron"]]
        issues_parts = []
        for tag in JUDGES:
            v, iss = judges[tag].get(str(rid), ("—", ""))
            row[tag] = v
            if v in ("OK", "not-ok"):
                verdicts.append(v)
            if v == "not-ok" and iss:
                issues_parts.append(f"[{tag}] {iss}")
        n_notok = sum(v == "not-ok" for v in verdicts)
        n_resp = sum(v in ("OK", "not-ok") for v in verdicts)
        row["notok_arv"] = n_notok
        row["vastanuid"] = n_resp
        row["ERIARVAMUS"] = 1 if 0 < n_notok < n_resp else 0
        row["mudelite_pohjendused"] = " | ".join(issues_parts)[:2000]
        row["minu_hinnang"] = ""
        row["minu_kommentaar"] = ""
        rows.append(row)

    out = pd.DataFrame(rows)
    # järjekord: eriarvamused ette, suurema not-ok arvuga eespool
    out = out.sort_values(["ERIARVAMUS", "notok_arv"], ascending=[False, False])
    out.to_excel(OUT_XLSX, index=False, engine="openpyxl")

    # ---- vormindus: kollane taust eriarvamuse ridadele + autofilter ----
    from openpyxl import load_workbook
    wb = load_workbook(OUT_XLSX)
    ws = wb.active
    yellow = PatternFill(start_color="FFF3B0", end_color="FFF3B0", fill_type="solid")
    red_font = Font(color="9C0006", bold=True)
    cols = {c.value: i + 1 for i, c in enumerate(ws[1])}
    eri_col = cols["ERIARVAMUS"]
    for row_i in range(2, ws.max_row + 1):
        if ws.cell(row=row_i, column=eri_col).value == 1:
            for col_i in range(1, ws.max_column + 1):
                ws.cell(row=row_i, column=col_i).fill = yellow
        for tag in list(JUDGES) + ["nemotron"]:
            c = ws.cell(row=row_i, column=cols[tag])
            if c.value == "not-ok":
                c.font = red_font
    ws.auto_filter.ref = ws.dimensions
    ws.freeze_panes = "B2"
    for name, width in (("lahtelõik", 60), ("reegel_algne", 50),
                        ("reegel_parandatud", 50), ("mudelite_pohjendused", 60)):
        ws.column_dimensions[get_column_letter(cols[name])].width = width
    wb.save(OUT_XLSX)

    n = len(out)
    eri = int(out["ERIARVAMUS"].sum())
    uk_ok = int(((out["notok_arv"] == 0) & (out["vastanuid"] > 0)).sum())
    uk_bad = int((out["notok_arv"] == out["vastanuid"]).sum())
    print(f"[review] {n} reeglit -> {OUT_XLSX}")
    print(f"  üksmeelselt OK: {uk_ok}")
    print(f"  üksmeelselt not-ok: {uk_bad}")
    print(f"  ERIARVAMUS (kollased, käsitsi üle vaadata): {eri}")
    print(f"  notok_arv jaotus: {dict(out['notok_arv'].value_counts().sort_index())}")


if __name__ == "__main__":
    main()
