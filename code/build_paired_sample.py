#!/usr/bin/env python3
"""
Moodustab ÜHE kihitatud valimi, mida kasutavad MÕLEMAD hindamisjooksud:
LLM-kaskaadi kontroll ja deterministliku ekstraktori kontroll.

Miks üks ühine valim: kaks sõltumatut valimit annaksid kaks eraldi
hinnangut, mille vahe segunes valimi juhuslikkusega. Sama lähtematerjali
peal tehtud paarisvõrdlus on tundlikum ja lubab öelda, kus KUMBKI haru
sama teksti peal eksib.

Sidumine: iga kaskaadi rida on seotud segmendiga (`segment_id`), iga
deterministlik reegel lehega (`row_id`). Segment leitakse lehe tekstist
normaliseeritud alamstringina, mistõttu tekib seos
    kaskaadi rida  ->  segment_id  ->  det_row_id (leht)
Seda kasutades saab hiljem võtta SAMADE lehtede deterministlikud reeglid
`rules.sqlite`-ist, ilma ekstraktorit uuesti jooksutamata.

Kihid (kaskaadi seisund):
  det_fail          — determ. eelfilter lükkas tagasi (ei jõudnud Nemotronini)
  nemotron_flagged  — Nemotron märkis struktuuri või semantika vigaseks
  nemotron_changed  — lipuvaba, aga Nemotron muutis sõnastust
  clean             — lipuvaba ja muutmata

Väljund:
  out_verify/paired_sample.xlsx   — valim koos kihi, päritolu ja lippudega
  out_verify/paired_sample.json   — seeme, kihtide suurused, ajatempel
                                     (kordamiseks ja artiklis viitamiseks)

Kasutus:
  python build_paired_sample.py --n 2000
  python build_paired_sample.py --n 2000 --seed 20260825
"""
import argparse
import bisect
import json
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

CASCADE_XLSX = Path("out_verify/master_rules_long_verified.xlsx")
PAGES_XLSX = Path("out_verify_v1/master_rules_table_claude_verified.xlsx")
OUT_XLSX = Path("out_verify/paired_sample.xlsx")
OUT_JSON = Path("out_verify/paired_sample.json")

SEED = 20260825
EXCEL_CELL_LIMIT = 32767      # merge_passB_outputs.py kärbib siin
PROBE_LEN = 120               # alamstringi pikkus lehe leidmiseks
MIN_PER_STRATUM = 30


def _truthy(v) -> bool:
    return str(v).strip().lower() == "true"


def assign_strata(df: pd.DataFrame) -> pd.DataFrame:
    """Lisab `stratum`, `judged_field`, `judged_text`, `segment_truncated`."""
    df = df.copy()
    det_pass = (df["det_pass"].map(_truthy) if df["det_pass"].dtype == object
                else df["det_pass"].astype(bool))
    done = df["batch_status"].astype(str) == "done"
    flagged = ~(df["verify_structure_ok"].map(_truthy)
                & df["verify_semantic_ok"].map(_truthy))
    rule = df["rule"].fillna("").astype(str).str.strip()
    fixed = df["fixed_rule"].fillna("").astype(str).str.strip()
    changed = (fixed != "") & (fixed.str.upper() != "NULL") & (fixed != rule)

    stratum = pd.Series("other", index=df.index, dtype=object)
    stratum[~det_pass] = "det_fail"
    stratum[det_pass & done & flagged] = "nemotron_flagged"
    stratum[det_pass & done & ~flagged & changed] = "nemotron_changed"
    stratum[det_pass & done & ~flagged & ~changed] = "clean"
    df["stratum"] = stratum

    # det_fail read ei labinud parandusastet -> hinnatakse algset reeglit
    df["judged_field"] = "fixed_rule"
    df.loc[stratum == "det_fail", "judged_field"] = "rule"
    df["judged_text"] = fixed.where(df["judged_field"] == "fixed_rule", rule)
    empty = (df["judged_text"].str.strip() == "") | \
            (df["judged_text"].str.upper() == "NULL")
    df.loc[empty, "judged_text"] = rule[empty]

    seg = df["segment_text"].fillna("").astype(str)
    df["segment_truncated"] = seg.str.len() >= EXCEL_CELL_LIMIT
    return df[df["stratum"] != "other"]


def stratified_sample(df: pd.DataFrame, n_total: int, seed: int) -> pd.DataFrame:
    """Proportsionaalne kihitatud valim; iga kiht vähemalt MIN_PER_STRATUM."""
    parts = []
    counts = df["stratum"].value_counts().sort_index()   # determinismi jaoks
    for stratum, size in counts.items():
        take = min(size, max(MIN_PER_STRATUM,
                             int(round(n_total * size / len(df)))))
        block = df[df["stratum"] == stratum].sort_values("rule_id")
        parts.append(block.sample(n=take, random_state=seed))
    return pd.concat(parts).sort_values(["segment_id", "rule_id"])


def build_page_index(pages: list[str]):
    """Üks pikk normaliseeritud tekst + lehepiiride massiiv kiireks otsinguks."""
    sep = "\n\x00PAGE\x00\n"
    norm = [" ".join(p.split()) for p in pages]
    joined = sep.join(norm)
    offsets, pos = [], 0
    for t in norm:
        offsets.append(pos)
        pos += len(t) + len(sep)
    return joined, offsets


def resolve_row_ids(seg_texts: dict[str, str], joined: str,
                    offsets: list[int]) -> dict[str, int | None]:
    """segment_id -> lehe row_id (esimene vaste) või None.

    Proovib mitut kohta segmendi sees: segmendi algus võib lehe tekstiga
    lahkneda (segmenteerimine lõikab lause keskelt, päised, tühikute
    normaliseerimine), kuid keskosa langeb kokku.
    """
    out = {}
    for sid, text in seg_texts.items():
        norm = " ".join(text.split())
        row = None
        for frac in (0.0, 0.25, 0.5, 0.75):
            start = int(len(norm) * frac)
            probe = norm[start:start + PROBE_LEN]
            if len(probe) < 40:        # liiga lühike, et üheselt siduda
                continue
            i = joined.find(probe)
            if i != -1:
                row = bisect.bisect_right(offsets, i) - 1
                break
        out[sid] = row
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=2000, help="valimi suurus")
    ap.add_argument("--seed", type=int, default=SEED)
    args = ap.parse_args()

    print(f"[sample] Loading {CASCADE_XLSX} ...")
    df = assign_strata(pd.read_excel(CASCADE_XLSX, engine="openpyxl"))
    print(f"[sample] populatsioon: {len(df)} rida")
    print(df["stratum"].value_counts().to_string())

    sel = stratified_sample(df, args.n, args.seed)
    print(f"\n[sample] valim: {len(sel)} rida "
          f"({len(sel)/len(df)*100:.1f} % populatsioonist), seed={args.seed}")
    print(sel["stratum"].value_counts().to_string())

    print(f"\n[sample] Sidun segmendid lehtedega ({PAGES_XLSX.name}) ...")
    pages = pd.read_excel(PAGES_XLSX, engine="openpyxl")["original"] \
        .fillna("").astype(str).tolist()
    joined, offsets = build_page_index(pages)
    seg_texts = (sel.drop_duplicates("segment_id")
                    .set_index("segment_id")["segment_text"]
                    .fillna("").astype(str).to_dict())
    mapping = resolve_row_ids(seg_texts, joined, offsets)
    sel["det_row_id"] = sel["segment_id"].map(mapping)
    ok = sel["det_row_id"].notna().sum()
    print(f"[sample] lehele seotud: {ok}/{len(sel)} rida "
          f"({ok/len(sel)*100:.1f} %); "
          f"segmente {len(seg_texts)}, seotud "
          f"{sum(v is not None for v in mapping.values())}")

    cut = int(sel["segment_truncated"].sum())
    print(f"[sample] kärbitud lähtelõiguga (>= {EXCEL_CELL_LIMIT} tm): "
          f"{cut} rida ({cut/len(sel)*100:.1f} %) — märgitud lipuga, "
          f"raporteeri tulemus ka nendeta")

    cols = ["rule_id", "stratum", "judged_field", "segment_id", "det_row_id",
            "segment_truncated", "segment_text", "rule", "fixed_rule",
            "judged_text"]
    OUT_XLSX.parent.mkdir(parents=True, exist_ok=True)
    sel[cols].to_excel(OUT_XLSX, index=False, engine="openpyxl")

    meta = {
        "created": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "seed": args.seed,
        "n_requested": args.n,
        "n_selected": int(len(sel)),
        "population": int(len(df)),
        "population_strata": {k: int(v) for k, v in
                              df["stratum"].value_counts().items()},
        "sample_strata": {k: int(v) for k, v in
                          sel["stratum"].value_counts().items()},
        "segments_in_sample": int(sel["segment_id"].nunique()),
        "linked_to_page": int(ok),
        "truncated_rows": cut,
        "source_cascade": str(CASCADE_XLSX),
        "source_pages": str(PAGES_XLSX),
        "min_per_stratum": MIN_PER_STRATUM,
        "note": ("Sama valimit kasutavad LLM-kaskaadi ja deterministliku "
                 "ekstraktori hindamisjooksud. det_row_id viitab lehele "
                 "master_rules_table_claude_verified.xlsx-is (indeks), mis on "
                 "rule_extractor.py row_id."),
    }
    OUT_JSON.write_text(json.dumps(meta, ensure_ascii=False, indent=2),
                        encoding="utf-8")
    print(f"\n[sample] -> {OUT_XLSX}")
    print(f"[sample] -> {OUT_JSON}")


if __name__ == "__main__":
    main()
