#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
analyze_missing_hints_vs_llm.py

Võrdleb iter17 "välja jäänud vihjelausesid" (out/missing_hint_sentences_iter17.jsonl)
LLM-kaskaadi reeglitega kolmest allikast:
  - out/master_rules_long.csv                      (kõik 42 432 LLM-reeglit)
  - documentation/cascade_vs_deterministic_20261027/gap_classified.jsonl  (det-i poolt katmata LLM-reeglid)
  - analysis/judge_improvement_20261007/llm_katvus_katmata.jsonl          (katmata LLM-reeglid, hint+passage)

Segmendi-ID-d erinevad: vihjelaused kasutavad healed-ID-sid (H......), LLM-andmed
paragrahvi-ID-sid (P......). Seo ehitatakse out/segments_healed.jsonl põhjal
(väli `heals`: H-segmendi algparagrahvid; None => segment on P ise).

Väljund: out/missing_hints_vs_llm.jsonl  +  stdout-kokkuvõte.
"""
import csv
import json
import re
import sys
from collections import Counter, defaultdict

csv.field_size_limit(10**9)

MISSING = "out/missing_hint_sentences_iter17.jsonl"
GAP = "documentation/cascade_vs_deterministic_20261027/gap_classified.jsonl"
MASTER = "out/master_rules_long.csv"
KATMATA = "analysis/judge_improvement_20261007/llm_katvus_katmata.jsonl"
HEALED = "out/segments_healed.jsonl"
OUT = "out/missing_hints_vs_llm.jsonl"

JACCARD_MIN = 0.5
BEST_MATCH_MAXLEN = 250

_ws = re.compile(r"\s+")
_tok = re.compile(r"[a-z0-9]+")


def norm(s):
    return _ws.sub(" ", (s or "").lower()).strip()


def tokens(s):
    return set(_tok.findall(norm(s)))


def jaccard(a, b):
    if not a or not b:
        return 0.0
    inter = len(a & b)
    return inter / (len(a) + len(b) - inter)


def main():
    # --- 1. Segmendiseos: healed H-id -> algparagrahvid (P-id) ---
    segmap = {}
    with open(HEALED, encoding="utf-8") as f:
        for line in f:
            d = json.loads(line)
            heals = d.get("heals") or []
            segmap[d["segment_id"]] = set(heals) if heals else {d["segment_id"]}

    def mapped_pids(seg_id):
        return segmap.get(seg_id, {seg_id})

    # --- 2. LLM-andmete laadimine ---
    master_by_seg = defaultdict(list)      # P-id -> [rule_text]
    master_text_by_seg = {}                # P-id -> segment_text (unikaalne)
    n_master = 0
    with open(MASTER, encoding="utf-8") as f:
        for row in csv.DictReader(f):
            n_master += 1
            sid = row["segment_id"]
            master_by_seg[sid].append(row["rule"])
            master_text_by_seg.setdefault(sid, row.get("segment_text") or "")

    gap_by_seg = defaultdict(list)         # P-id -> [kirje]
    n_gap = 0
    with open(GAP, encoding="utf-8") as f:
        for line in f:
            d = json.loads(line)
            n_gap += 1
            gap_by_seg[d["segment_id"]].append(d)

    katmata_by_seg = defaultdict(list)     # P-id -> [kirje]
    katmata_passage_by_seg = {}
    n_katmata = 0
    with open(KATMATA, encoding="utf-8") as f:
        for line in f:
            d = json.loads(line)
            n_katmata += 1
            katmata_by_seg[d["segment_id"]].append(d)
            katmata_passage_by_seg.setdefault(d["segment_id"], d.get("passage") or "")

    # --- 3. Kandidaat-tekstide korpus lause-taseme match'imiseks ---
    # Iga kandidaat: (norm_text, token_set, label, seg_id, klass_või_None)
    candidates = []

    def add_cand(text, label, seg_id, klass=None):
        nt = norm(text)
        if not nt:
            return
        candidates.append((nt, tokens(text), label, seg_id, klass))

    for sid, recs in gap_by_seg.items():
        for r in recs:
            add_cand(r.get("source_sentence"), "gap:source_sentence", sid, r.get("class"))
    for sid, recs in katmata_by_seg.items():
        for r in recs:
            h = r.get("hint") or {}
            add_cand(h.get("lause"), "katmata:hint", sid)
    # Nõrgad (pikad) kontekstitekstid lõppu: võrdse skoori korral võidab tugev allikas
    for sid, txt in master_text_by_seg.items():
        add_cand(txt, "master:segment_text", sid)
    for sid, txt in katmata_passage_by_seg.items():
        add_cand(txt, "katmata:passage", sid)

    # Globaalne inverted-index fallback'iks (harvad tokenid -> kandidaadid)
    df = Counter()
    for _, ts, _, _, _ in candidates:
        for t in ts:
            df[t] += 1
    inv = defaultdict(list)
    for i, (_, ts, _, _, _) in enumerate(candidates):
        for t in ts:
            if df[t] <= 3000:  # ära indekseeri super-sagedaseid sõnu
                inv[t].append(i)

    def score_against(hint_norm, hint_toks, cand_idx):
        """Tagasta (score, klass) parima kandidaadi jaoks antud indeksite hulgast."""
        best_score, best_text, best_label, best_class = 0.0, None, None, None
        for ci in cand_idx:
            nt, ts, label, sid, klass = candidates[ci]
            if hint_norm and (hint_norm in nt or nt in hint_norm):
                sc = 1.0
            else:
                sc = jaccard(hint_toks, ts)
            if sc > best_score:
                best_score, best_text, best_label, best_class = sc, nt, label, klass
        return best_score, best_text, best_label, best_class

    # --- 4. Vihjelausete läbimine ---
    rows = []
    with open(MISSING, encoding="utf-8") as f:
        for line in f:
            rows.append(json.loads(line))

    STRONG_LABELS = {"gap:source_sentence", "katmata:hint"}

    out_rows = []
    stats = Counter()
    gap_class_on_matched = Counter()
    match_label_dist = Counter()

    for d in rows:
        seg_id = d["segment_id"]
        sentence = d.get("sentence") or ""
        note = d.get("note") or ""
        pids = mapped_pids(seg_id)
        skey = "note_clean" if note == "" else "note_other"
        stats[f"total::{skey}"] += 1
        stats["total"] += 1

        # a) segmendi tase
        seg_has_master = any(p in master_by_seg for p in pids)
        gap_recs = [r for p in pids for r in gap_by_seg.get(p, ())]
        seg_has_katmata = any(p in katmata_by_seg for p in pids)
        if seg_has_master:
            stats[f"seg_llm_rule::{skey}"] += 1
            stats["seg_llm_rule"] += 1
        if gap_recs:
            stats[f"seg_gap::{skey}"] += 1
            stats["seg_gap"] += 1

        # b) lause tase — kõigepealt sama segmendi kandidaadid
        hint_norm = norm(sentence)
        hint_toks = tokens(sentence)
        seg_cand_idx = [i for i, c in enumerate(candidates) if c[3] in pids]
        best = score_against(hint_norm, hint_toks, seg_cand_idx)

        # globaalne fallback, kui segmendilt ei leitud
        if best[0] < JACCARD_MIN and hint_toks:
            rare = sorted(hint_toks, key=lambda t: df.get(t, 0))[:3]
            glob_idx = set()
            for t in rare:
                glob_idx.update(inv.get(t, ()))
            glob_idx.difference_update(seg_cand_idx)
            gbest = score_against(hint_norm, hint_toks, glob_idx)
            if gbest[0] > best[0]:
                best = gbest

        score, btext, blabel, bclass = best
        matched = score >= JACCARD_MIN
        if matched:
            stats[f"sent_matched::{skey}"] += 1
            stats["sent_matched"] += 1
            match_label_dist[blabel] += 1
            if blabel in STRONG_LABELS:
                stats[f"strong_matched::{skey}"] += 1
                stats["strong_matched"] += 1

        # gap-klass: parim gap:source_sentence match sellel segmendil (sõltumata üldparimast)
        seg_gap_idx = [i for i, c in enumerate(candidates)
                       if c[3] in pids and c[2] == "gap:source_sentence"]
        gscore, _, _, gclass = score_against(hint_norm, hint_toks, seg_gap_idx)
        if gscore >= JACCARD_MIN and gclass:
            gap_class_on_matched[gclass] += 1
            gap_class = gclass
        elif gap_recs:
            gap_class = gap_recs[0].get("class")
        else:
            gap_class = None
        nothing = not (seg_has_master or gap_recs or seg_has_katmata or matched)
        if nothing:
            stats[f"llm_also_missed::{skey}"] += 1
            stats["llm_also_missed"] += 1

        out = dict(d)
        out["llm_rule_on_segment"] = bool(seg_has_master)
        out["gap_record_on_segment"] = bool(gap_recs)
        out["gap_class"] = gap_class
        out["llm_best_match"] = (f"{blabel}: {btext[:BEST_MATCH_MAXLEN]}" if matched and btext else None)
        out["llm_match_score"] = round(score, 4) if matched else round(score, 4)
        out["llm_sentence_matched"] = bool(matched)
        out_rows.append(out)

    with open(OUT, "w", encoding="utf-8") as f:
        for r in out_rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")

    # --- 5. Kokkuvõte ---
    def row(key):
        return f"{key:>45s}  kokku={stats[key]:>6d}  note=''={stats[key + '::note_clean']:>6d}  muu note={stats[key + '::note_other']:>6d}"

    print("=== SISENDID ===")
    print(f"missing-hint laused: {len(rows)} (segmente: {len({r['segment_id'] for r in rows})})")
    print(f"master LLM-reeglid: {n_master} (segmente: {len(master_by_seg)})")
    print(f"gap_classified kirjed: {n_gap} (segmente: {len(gap_by_seg)})")
    print(f"katmata kirjed: {n_katmata} (segmente: {len(katmata_by_seg)})")
    print(f"lause-kandidaadid match'imiseks: {len(candidates)}")
    print()
    print("=== TULEMUSED (vihjelaused) ===")
    print(row("total"))
    print(row("seg_llm_rule"))
    print(row("seg_gap"))
    print(row("sent_matched"))
    print(row("strong_matched"))
    print(row("llm_also_missed"))
    print()
    t = stats["total"] or 1
    tc = stats["total::note_clean"] or 1
    print(f"seg LLM-reegel olemas : {stats['seg_llm_rule'] / t:.1%} kokku, {stats['seg_llm_rule::note_clean'] / tc:.1%} note=''")
    print(f"lause-taseme match    : {stats['sent_matched'] / t:.1%} kokku, {stats['sent_matched::note_clean'] / tc:.1%} note=''")
    print(f"  neist TUGEV match (LLM-reegel just sellest lausest):")
    print(f"                      : {stats['strong_matched'] / t:.1%} kokku, {stats['strong_matched::note_clean'] / tc:.1%} note=''")
    print(f"LLM samuti vahele jätnud: {stats['llm_also_missed'] / t:.1%} kokku, {stats['llm_also_missed::note_clean'] / tc:.1%} note=''")
    print()
    print("=== MATCH'I ALLIKA JAOTUS (parim match) ===")
    for label, n in match_label_dist.most_common():
        print(f"  {label:<25s} {n}")
    print()
    print("=== GAP-KLASSIDE JAOTUS laustel, mille gap:source_sentence match'ib ===")
    for klass, n in gap_class_on_matched.most_common():
        print(f"  {klass or '(none)':<35s} {n}")
    print()
    print(f"Väljund kirjutatud: {OUT}")


if __name__ == "__main__":
    sys.exit(main())
