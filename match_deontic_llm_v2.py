#!/usr/bin/env python3
"""
match_deontic_llm_v2.py  (VARIANT 1: võrdlus ORIGINAALTEKSTI vastu)

Erinevus v1-st: v1 kontrollis, kas deontic.source_sentence on llm.best_passage
substring. best_passage on aga BGE-ga *otsitud* kitsas lõik — kui deontic'u lause
polnud just selles lõigus, vastet ei tekkinud (kunstlikult palju orphane).

v2 ankurdab MÕLEMAD reeglid ORIGINAALLEHE teksti külge (positsioonid) ja seob
need kattuvuse järgi:
  - iga deontic-reegli source_sentence -> [d_start, d_end] originaalis
  - iga LLM-reegli best_passage (paisimarkerid eemaldatud) -> [l_start, l_end]
  - VASTE (same_source), kui deontic-lause asub LLM-passage'i vahemikus (kattub).
    Üks LLM-passage katab tihti mitu deontic-lauset -> mitu-ühele (granulaarsus).

Cosine fallback (≥0.75 sama row_id sees, BGE embeddings) jääb v1-ga samaks.

Sisend:  refix_results_BGE.xlsx (juba link/nav-puhastatud), output_rules.xlsx,
         original tekst master_rules_table_clean.xlsx-ist (row_id == positsioon).
Väljund: methodology_comparison_v2.xlsx
"""

import re
import shutil
import sys
import time
from collections import defaultdict
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.metrics.pairwise import cosine_similarity as cos_sim

# Windows cp1252-konsool ei oska UTF-8 märke (nt '←') -> reconfigure, et
# väljatrükk ei kukuks kokku ega esitaks täpitähti valesti.
try:
    sys.stdout.reconfigure(encoding="utf-8")
except (AttributeError, ValueError):
    pass

BGE_XLSX = "prolog_out/semantic_refix/refix_results_BGE.xlsx"
DEONTIC_XLSX = "prolog_out/deontic_extract/output_rules.xlsx"
MASTER_XLSX = "out/master_rules_table_clean.xlsx"  # 'original', row_id == iloc
OUTPUT_XLSX = "prolog_out/deontic_extract/methodology_comparison_v2.xlsx"

BGE_RULE_NPZ = "prolog_out/semantic_refix/rule_embeddings_BGE.npz"
DEONTIC_EMB_NPZ = "prolog_out/deontic_extract/deontic_embeddings_BGE.npz"

COSINE_THRESHOLD = 0.75
MIN_LEN = 12          # lühemaid tekste ei ankurda (liiga mürarikkad)
OVERLAP_MARGIN = 20   # tähemärki: lubatud "lähedus" kattuvuseks

_WS_RE = re.compile(r"\s+")
_HEADER_RE = re.compile(r"(START_URL|BASE_DOMAIN|URL|TITLE)\s*:\s*\S*", re.IGNORECASE)


def norm(text: str) -> str:
    """Lowercase + kokkusurutud whitespace (positsioonid jäävad mõttekaks)."""
    if text is None or (isinstance(text, float) and pd.isna(text)):
        return ""
    return _WS_RE.sub(" ", str(text)).lower().strip()


def strip_header(passage: str) -> str:
    return norm(_HEADER_RE.sub(" ", str(passage)))


def find_span(needle: str, haystack: str):
    """Tagastab (start, end) või None. Proovib täis-needle't, siis prefiksit."""
    if len(needle) < MIN_LEN:
        return None
    i = haystack.find(needle)
    if i >= 0:
        return (i, i + len(needle))
    # fallback: pikim prefiks mis leidub (passage võib olla pikem kui originaalis)
    frag = needle[:80]
    i = haystack.find(frag)
    if i >= 0:
        return (i, i + len(frag))
    return None


def overlaps(a, b, margin=OVERLAP_MARGIN):
    """Kas vahemikud [a0,a1] ja [b0,b1] kattuvad (lubatud väike margin)."""
    if a is None or b is None:
        return False
    return a[0] - margin <= b[1] and b[0] - margin <= a[1]


def main():
    print(f"Loen {BGE_XLSX} ...")
    df_bge = pd.read_excel(BGE_XLSX)
    print(f"  BGE read: {len(df_bge):,}")
    print(f"Loen {DEONTIC_XLSX} ...")
    df_de = pd.read_excel(DEONTIC_XLSX)
    print(f"  Deontic read: {len(df_de):,}")
    # NB: df_de-d EI dedup'ita siin. Sama (rule_text, source_sentence) esineb
    # tihti mitmel eri lehel (row_id) — need on legitiimsed eraldi esinemised ja
    # neid on vaja matchimiseks. Duplikaadid eemaldatakse alles VÄLJUNDIST
    # (vt range dedup allpool), et matchimine ei kannataks.
    print(f"Loen {MASTER_XLSX} (originaaltekst) ...")
    df_master = pd.read_excel(MASTER_XLSX)
    originals = {i: norm(df_master.iloc[i]["original"]) for i in range(len(df_master))}
    print(f"  Originaale: {len(originals):,}")

    # ── Ankurda mõlemad pooled originaali positsioonidele ────────────────
    print("Ankurdan LLM best_passage'id ja deontic source'id originaali külge ...")
    bge_by_row = defaultdict(list)   # row_id -> [(idx, span)]
    for idx, row in df_bge.iterrows():
        rid = int(row["row_id"])
        span = find_span(strip_header(row["best_passage"]), originals.get(rid, ""))
        bge_by_row[rid].append((idx, span))

    de_by_row = defaultdict(list)
    for idx, row in df_de.iterrows():
        rid = int(row["row_id"])
        span = find_span(norm(row["source_sentence"]), originals.get(rid, ""))
        de_by_row[rid].append((idx, span))

    # ── Laadi ja joonda embeddingud (cosine'i jaoks) ─────────────────────
    Ln = Dn = None
    if Path(BGE_RULE_NPZ).exists() and Path(DEONTIC_EMB_NPZ).exists():
        llm_embs = np.load(BGE_RULE_NPZ)["embeddings"]
        de_embs = np.load(DEONTIC_EMB_NPZ)["embeddings"]
        LINKFLAG = "prolog_out/semantic_refix/refix_results_BGE_linkflag.xlsx"
        if llm_embs.shape[0] != len(df_bge) and Path(LINKFLAG).exists():
            flag_df = pd.read_excel(LINKFLAG, usecols=["link_nav_flag"])
            if len(flag_df) == llm_embs.shape[0]:
                keep_mask = ~flag_df["link_nav_flag"].astype(bool).values
                llm_embs = llm_embs[keep_mask]
                print(f"  embeddingud joondatud linkflag-maskiga -> {llm_embs.shape[0]:,}")
        if llm_embs.shape[0] == len(df_bge):
            Ln = llm_embs / (np.linalg.norm(llm_embs, axis=1, keepdims=True) + 1e-9)
            Dn = de_embs / (np.linalg.norm(de_embs, axis=1, keepdims=True) + 1e-9)
        else:
            print(f"  [HOIATUS] embedding-mõõde ei klapi -> cosine vahele")

    # ── Arvuta MÕLEMAD signaalid sõltumatult iga (llm, deontic) paari kohta ─
    # same_source: positsioonide kattuvus originaalis.
    # cosine_match: iga LLM-reegli parim deontic-vaste samas row_id-s, kui ≥ lävi.
    # Paar võib saada MÕLEMAD True. Kogume paarid + kummagi signaali väärtuse.
    print("Arvutan same_source (positsioon) + cosine_match (embedding) signaalid ...")
    t0 = time.time()
    pos_pairs = set()      # {(l_idx, d_idx)}
    cos_pairs = {}         # {(l_idx, d_idx): score}
    pair_score = {}        # {(l_idx, d_idx): cosine väärtus} kõigi paaride jaoks

    for rid, bge_rows in bge_by_row.items():
        de_rows = de_by_row.get(rid, [])
        if not de_rows:
            continue
        de_idx_list = [d for d, _ in de_rows]
        # positsiooni-kattuvus
        for bge_idx, l_span in bge_rows:
            if l_span is not None:
                for de_idx, d_span in de_rows:
                    if d_span is not None and overlaps(l_span, d_span):
                        pos_pairs.add((bge_idx, de_idx))
            # cosine: parim deontic sellele LLM-reeglile
            if Ln is not None:
                sims = Ln[bge_idx] @ Dn[de_idx_list].T
                bi = int(np.argmax(sims))
                best = float(sims[bi])
                if best >= COSINE_THRESHOLD:
                    cos_pairs[(bge_idx, de_idx_list[bi])] = best
                # salvesta cosine ka kõigile positsiooni-paaridele (match_score jaoks)
                for de_idx, d_span in de_rows:
                    if (bge_idx, de_idx) in pos_pairs:
                        j = de_idx_list.index(de_idx)
                        pair_score[(bge_idx, de_idx)] = float(sims[j])

    all_pairs = pos_pairs | set(cos_pairs.keys())
    llm_matched = {l for l, _ in all_pairs}
    de_matched = {d for _, d in all_pairs}
    print(f"  paare kokku: {len(all_pairs):,} "
          f"(pos: {len(pos_pairs):,}, cosine: {len(cos_pairs):,}, "
          f"mõlemad: {len(pos_pairs & set(cos_pairs.keys())):,}) ({time.time()-t0:.1f}s)")
    print(f"  LLM vastendatud: {len(llm_matched):,}/{len(df_bge):,} | "
          f"deontic vastendatud: {len(de_matched):,}/{len(df_de):,}")

    # ── Väljund: iga tüüp omas boolean-tulbas ────────────────────────────
    def lid(r):
        return f"{int(r['row_id'])}_{int(r['rule_index'])}"

    out = []
    for (bge_idx, de_idx) in all_pairs:
        b, d = df_bge.iloc[bge_idx], df_de.iloc[de_idx]
        score = cos_pairs.get((bge_idx, de_idx), pair_score.get((bge_idx, de_idx)))
        out.append({
            "same_source": (bge_idx, de_idx) in pos_pairs,
            "cosine_match": (bge_idx, de_idx) in cos_pairs,
            "llm_only": False, "deontic_only": False,
            "lause_id_bge": lid(b), "deontic_id": lid(d),
            "deontic_rule": d["rule_text"], "deontic_source_sentence": d["source_sentence"],
            "llm_best_rule": b.get("best_rule"), "llm_best_passage": b["best_passage"],
            "match_score": round(score, 4) if score is not None else None,
            "deontic_modal": d.get("modal"), "deontic_modal_type": d.get("modal_type"),
            "llm_best_source": b.get("best_source"), "bge_cosine": b.get("bge_cosine")})
    for bge_idx in range(len(df_bge)):
        if bge_idx in llm_matched:
            continue
        b = df_bge.iloc[bge_idx]
        out.append({
            "same_source": False, "cosine_match": False,
            "llm_only": True, "deontic_only": False,
            "lause_id_bge": lid(b), "deontic_id": "",
            "deontic_rule": "", "deontic_source_sentence": "",
            "llm_best_rule": b.get("best_rule"), "llm_best_passage": b["best_passage"],
            "match_score": None, "deontic_modal": "", "deontic_modal_type": "",
            "llm_best_source": b.get("best_source"), "bge_cosine": b.get("bge_cosine")})
    for de_idx in range(len(df_de)):
        if de_idx in de_matched:
            continue
        d = df_de.iloc[de_idx]
        out.append({
            "same_source": False, "cosine_match": False,
            "llm_only": False, "deontic_only": True,
            "lause_id_bge": "", "deontic_id": lid(d),
            "deontic_rule": d["rule_text"], "deontic_source_sentence": d["source_sentence"],
            "llm_best_rule": "", "llm_best_passage": "", "match_score": None,
            "deontic_modal": d.get("modal"), "deontic_modal_type": d.get("modal_type"),
            "llm_best_source": "", "bge_cosine": None})

    df_out = pd.DataFrame(out)

    # ── Range dedup: üks rida deontic-reegli kohta (parim LLM-vaste) ──────
    # Üks deontic-reegel võib kattuda mitme LLM-passage'iga (mitu-mitmele) ->
    # see paljundaks deontic-reegli ridu. Hoia igast (rule, source) grupist
    # parima match_score-ga rida. llm_only ridadel pole deontic-poolt -> jäta
    # need puutumata (muidu koonduks kõik üheks).
    n_before = len(df_out)
    is_llm_only = df_out["llm_only"].astype(bool)
    deduped = (
        df_out[~is_llm_only]
        .sort_values("match_score", ascending=False, na_position="last")
        .drop_duplicates(subset=["deontic_rule", "deontic_source_sentence"], keep="first")
    )
    df_out = pd.concat([df_out[is_llm_only], deduped]).sort_index()
    if len(df_out) < n_before:
        print(f"  Range dedup (deontic_rule+source_sentence): {n_before:,} -> "
              f"{len(df_out):,} (eemaldatud {n_before - len(df_out):,})")

    # sorteeri: paarid (mõlemad signaalid) → same_source → cosine → llm_only → deontic_only
    df_out["_s"] = (
        df_out["deontic_only"].astype(int) * 4
        + df_out["llm_only"].astype(int) * 3
        + (~df_out["same_source"] & df_out["cosine_match"]).astype(int) * 2
        + 0
    )
    df_out = df_out.sort_values(["_s", "lause_id_bge", "deontic_id"]).drop(columns="_s").reset_index(drop=True)

    if Path(OUTPUT_XLSX).exists():
        bak = OUTPUT_XLSX.replace(".xlsx", f"_prebackup_{time.strftime('%Y%m%d_%H%M%S')}.xlsx")
        shutil.copy2(OUTPUT_XLSX, bak)
        print(f"Varund: {bak}")
    df_out.to_excel(OUTPUT_XLSX, index=False, engine="openpyxl")

    print("\n" + "=" * 60)
    print("KOKKUVÕTE (v2 — originaalipõhine, boolean-tulbad)")
    print("=" * 60)
    for c in ["same_source", "cosine_match", "llm_only", "deontic_only"]:
        print(f"  {c:16s} True: {int(df_out[c].sum()):6,}")
    both = int((df_out["same_source"] & df_out["cosine_match"]).sum())
    print(f"  {'(same+cosine)':16s} True: {both:6,}  ← mõlemad signaalid korraga")
    print(f"\nLLM vastendatud:     {len(llm_matched):,}/{len(df_bge):,} "
          f"({100*len(llm_matched)/len(df_bge):.1f}%)")
    print(f"Deontic vastendatud: {len(de_matched):,}/{len(df_de):,} "
          f"({100*len(de_matched)/len(df_de):.1f}%)")
    print(f"Salvestatud: {OUTPUT_XLSX} ({len(df_out):,} rida)")


if __name__ == "__main__":
    main()
