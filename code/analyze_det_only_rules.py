"""Mida leidis deterministlik ekstraktor, aga LLM-kaskaad mitte?

Seob kaks väljundit lehe kaudu:
  kaskaad (out_verify/master_rules_long_verified.xlsx)  segment_text -> leht
  determ. (rules.sqlite)                                row_id       -> leht

Kaskaadi poolel arvestatakse ainult TARNITUD väljundit: det_pass ja
batch_status == "done". Eelfiltris tagasi lükatud read (det_fail) ei jõudnud
lõppväljundisse ja neid ei saa lugeda "kaskaad leidis".

Kaks mõõdet:
  A. LEHE tasand  - lehed, kus determ. andis reegleid ja kaskaad mitte ühtegi
  B. SEGMENDI tasand - determ. reeglid, mille lähtelause jääb segmenti,
     millest kaskaad EI tootnud ühtegi tarnitud reeglit

Väljund: out_verify/det_only_analysis.xlsx + kokkuvõte konsooli.
"""
from __future__ import annotations

import bisect
import json
import re
import sqlite3
import sys
from collections import defaultdict
from pathlib import Path

import pandas as pd

CASCADE_XLSX = Path("out_verify/master_rules_long_verified.xlsx")
PAGES_XLSX = Path("out_verify_v1/master_rules_table_claude_verified.xlsx")
RULES_DB = "file:rules.sqlite?mode=ro"
OUT_XLSX = Path("out_verify/det_only_analysis.xlsx")

PROBE_LEN = 120
_WS = re.compile(r"\s+")


def norm(text: str) -> str:
    return _WS.sub(" ", str(text or "")).strip().casefold()


def build_page_index(pages: list[str]):
    """Liida lehed üheks stringiks + nihkete tabel, et leida leht alamstringiga."""
    parts, offsets, pos = [], [], 0
    for page in pages:
        n = norm(page)
        offsets.append(pos)
        parts.append(n)
        pos += len(n) + 1
    return " ".join(parts), offsets


def resolve_rows(texts: dict, joined: str, offsets: list[int]) -> dict:
    out = {}
    for key, text in texts.items():
        n = norm(text)
        row = None
        for start in (0, len(n) // 4, len(n) // 2, 3 * len(n) // 4):
            probe = n[start:start + PROBE_LEN]
            if len(probe) < 40:
                continue
            i = joined.find(probe)
            if i != -1:
                row = bisect.bisect_right(offsets, i) - 1
                break
        out[key] = row
    return out


def truthy(value) -> bool:
    return str(value).strip().lower() == "true"


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")

    print(f"[det-only] Laen {CASCADE_XLSX.name} ...", flush=True)
    casc = pd.read_excel(CASCADE_XLSX, engine="openpyxl")
    print(f"[det-only] kaskaadi ridu: {len(casc)}", flush=True)

    delivered = casc[
        casc["det_pass"].map(truthy)
        & (casc["batch_status"].astype(str) == "done")
    ].copy()
    print(f"[det-only] tarnitud reegleid: {len(delivered)}", flush=True)

    print(f"[det-only] Laen lehed {PAGES_XLSX.name} ...", flush=True)
    pages = pd.read_excel(PAGES_XLSX, engine="openpyxl")["original"] \
        .fillna("").astype(str).tolist()
    joined, offsets = build_page_index(pages)
    print(f"[det-only] lehti: {len(pages)}", flush=True)

    # Kõik segmendid (ka need, millest kaskaad reeglit ei teinud) lehele.
    seg_all = (casc.drop_duplicates("segment_id")
                   .set_index("segment_id")["segment_text"]
                   .fillna("").astype(str).to_dict())
    print(f"[det-only] unikaalseid segmente: {len(seg_all)}; seon lehtedega ...",
          flush=True)
    seg_page = resolve_rows(seg_all, joined, offsets)
    linked = sum(1 for v in seg_page.values() if v is not None)
    print(f"[det-only] lehele seotud segmente: {linked}/{len(seg_all)}", flush=True)

    # Segmendid, millest kaskaad tootis vähemalt ühe TARNITUD reegli.
    seg_delivered = set(delivered["segment_id"].dropna().unique())
    page_delivered = defaultdict(int)
    for sid in seg_delivered:
        page = seg_page.get(sid)
        if page is not None:
            page_delivered[page] += 1

    print("[det-only] Laen deterministlikud reeglid ...", flush=True)
    con = sqlite3.connect(RULES_DB, uri=True)
    det = list(con.execute(
        "select id, row_id, source_sentence, rule_text, method from rules"))
    print(f"[det-only] determ. reegleid: {len(det)}", flush=True)

    det_by_page = defaultdict(list)
    for rid, row_id, src, text, method in det:
        det_by_page[int(row_id)].append((rid, str(src or ""), str(text or ""), method))

    # --- A. lehe tasand ---
    det_pages = set(det_by_page)
    casc_pages = {p for p, n in page_delivered.items() if n}
    only_det_pages = sorted(det_pages - casc_pages)
    both_pages = sorted(det_pages & casc_pages)

    # --- B. segmendi tasand ---
    # Iga lehe kohta: millised segmendid andsid kaskaadile tarnitud reegli.
    page_segments_delivered = defaultdict(list)
    page_segments_all = defaultdict(list)
    for sid, page in seg_page.items():
        if page is None:
            continue
        page_segments_all[page].append(sid)
        if sid in seg_delivered:
            page_segments_delivered[page].append(sid)

    seg_norm = {sid: norm(text) for sid, text in seg_all.items()}
    rows = []
    covered = uncovered = no_segment = 0
    for page, items in det_by_page.items():
        delivered_norms = [seg_norm[s] for s in page_segments_delivered.get(page, [])
                           if s in seg_norm]
        all_norms = [seg_norm[s] for s in page_segments_all.get(page, [])
                     if s in seg_norm]
        for rid, src, text, method in items:
            s = norm(src)
            probe = s[:PROBE_LEN] if len(s) >= 40 else s
            in_delivered = any(probe and probe in seg for seg in delivered_norms)
            in_any = any(probe and probe in seg for seg in all_norms)
            if in_delivered:
                covered += 1
                continue
            if not in_any:
                no_segment += 1
                status = "lause ei ole üheski kaskaadi segmendis"
            else:
                uncovered += 1
                status = "segment olemas, kaskaad ei tootnud tarnitud reeglit"
            rows.append({
                "det_rule_id": rid, "page_row_id": page, "method": method,
                "status": status, "source_sentence": src[:600],
                "det_rule_text": text[:600],
            })

    out = pd.DataFrame(rows)
    OUT_XLSX.parent.mkdir(parents=True, exist_ok=True)
    out.to_excel(OUT_XLSX, index=False, engine="openpyxl")

    total_det = len(det)
    print("\n" + "=" * 72)
    print("A. LEHE TASAND")
    print(f"  lehti determ. reeglitega          : {len(det_pages)}")
    print(f"  lehti kaskaadi tarnitud reeglitega: {len(casc_pages)}")
    print(f"  AINULT determ. (kaskaad 0)        : {len(only_det_pages)}")
    print(f"  mõlemal                           : {len(both_pages)}")
    print("\nB. DETERM. REEGLI TASAND")
    print(f"  determ. reegleid kokku                              : {total_det}")
    print(f"  kaetud (lause on kaskaadi tarnitud segmendis)       : {covered}"
          f"  ({covered/total_det:.1%})")
    print(f"  segment olemas, aga kaskaad ei tootnud reeglit      : {uncovered}"
          f"  ({uncovered/total_det:.1%})")
    print(f"  lause ei ole üheski kaskaadi segmendis              : {no_segment}"
          f"  ({no_segment/total_det:.1%})")
    print(f"\n  -> {OUT_XLSX}  ({len(out)} rida)")

    summary = {
        "cascade_rows": int(len(casc)),
        "cascade_delivered": int(len(delivered)),
        "pages": len(pages),
        "segments_unique": len(seg_all),
        "segments_linked_to_page": int(linked),
        "det_rules": total_det,
        "pages_det_only": len(only_det_pages),
        "pages_both": len(both_pages),
        "det_covered": covered,
        "det_segment_without_cascade_rule": uncovered,
        "det_sentence_outside_any_segment": no_segment,
    }
    Path("out_verify/det_only_analysis.json").write_text(
        json.dumps(summary, indent=2), encoding="utf-8")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
