# -*- coding: utf-8 -*-
"""extract_corpus_v2.py — täiskorpuse (healed-segmenendid) uus ekstraktsioon.

Sama ekstraktsiooniloogika ja konfiguratsioon mis artikli lõplikul jooksul
(extract_healed_full_iter19_allhints.py), kuid turvalise uue jooksu nõuetega:

  * deterministlik killustatus:  extract_corpus_v2.py <K> <N> [--limit M]
    töötleb keep[K::N]; iga killu väljund on sõltumatu;
  * checkpoint iga segmendi kohta (ka 0-reegliga sisendid ja vead);
    jätkamine loeb AINULT oma killu checkpointi — vanade iteratsioonide
    skip-hulka ei kasutata;
  * vigade korral EI kasutata vaikset `except: flags=[]`; vea tekst,
    sisendi ID ja etapp registreeritakse checkpointis ja reegli kirjetes;
  * rikas kirje: lähtetekst, annotatsioon, struktureeritud deontic-väljad,
    meetod, kontrollistaatus, riskiväljad ja D0–D4 tõendid, provenants.

Väljundid (run_dir = out/recompute_full_20261126_kimi01):
  corpus/part<KK>.jsonl               — reegli-kirjed
  corpus/part<KK>.checkpoint.jsonl    — segmendi staatused
  corpus/part<KK>.log                 — progressilogi
  corpus/non_english.jsonl            — keelefiltriga välja jäetud (ainult K=0)

Käivitamine (repo juurest):
    .venv/Scripts/python.exe -X utf8 \
        documentation/springer_extractor_20261114/kimi_full_rerun/extract_corpus_v2.py 0 8
"""
import argparse
import json
import os
import sys
import time
from pathlib import Path

# Lipud peavad olema seatud ENNE rule_extractor importi (artikli lõplik
# täiskorpuse konfiguratsioon — sama mis iter19_allhints jooksul).
os.environ["RULE_EXTRACTOR_ENABLE_SOFT"] = "1"
os.environ["RULE_EXTRACTOR_KEEP_DUPLICATES"] = "1"
os.environ["RULE_EXTRACTOR_EMIT_UNRESOLVED_COND"] = "1"
os.environ["RULE_EXTRACTOR_EMIT_HINT_FALLBACK"] = "1"

CODE_ROOT = Path(__file__).resolve().parents[1]
BASE = Path(os.environ["PUBLICATION_DATA_ROOT"])
sys.path.insert(0, str(CODE_ROOT))
from verify_frozen import verify
verify()

RUN_DIR = Path(os.environ["PUBLICATION_RUN_DIR"])
CORPUS_DIR = RUN_DIR / "corpus"

# Keelefilter imporditakse muutmata ajaloolisest skriptist, et filtri
# käitumine oleks bitiühtne artikli lõpliku jooksuga (SHA on manifestis).
from extract_healed_full_iter19_allhints import non_english_reason  # noqa: E402


def build_keep_list():
    """Sama sisendite ettevalmistus mis iter19: healed aktiivsed segmendid,
    H-komposiitide tekst overrides'iga, mitte-inglise filter."""
    old_raw = {}
    with (BASE / "out" / "segments.jsonl").open(encoding="utf-8") as f:
        for line in f:
            r = json.loads(line)
            old_raw[r["segment_id"]] = r["text"]
    ovr = {}
    ov_path = BASE / "analysis" / "judge_improvement_20261007" / "source_overrides.jsonl"
    if ov_path.exists():
        with ov_path.open(encoding="utf-8") as f:
            for line in f:
                r = json.loads(line)
                ovr[r["segment_id"]] = r["text"]
    joiner = {}
    jm = BASE / "out" / "segments_healing_map.jsonl"
    if jm.exists():
        with jm.open(encoding="utf-8") as f:
            for line in f:
                m = json.loads(line)
                joiner[m["new_id"]] = m["joiner"]

    active = []
    with (BASE / "out" / "segments_healed.jsonl").open(encoding="utf-8") as f:
        for line in f:
            r = json.loads(line)
            if r.get("status") == "active":
                active.append(r)

    segtext = {}
    for h in active:
        sid = h["segment_id"]
        comps = h.get("heals")
        if comps and any(c in ovr for c in comps):
            a, b = comps[0], comps[-1]
            j = joiner.get(sid, " ")
            segtext[sid] = ((ovr.get(a) or old_raw.get(a, "")).strip() + j
                            + (ovr.get(b) or old_raw.get(b, "")).strip())
        else:
            segtext[sid] = h.get("text") or ""

    keep, dropped = [], []
    for h in active:
        sid = h["segment_id"]
        reason = non_english_reason(segtext[sid])
        if reason:
            dropped.append({"segment_id": sid, "reason": reason,
                            "text_algus": segtext[sid][:150]})
        else:
            keep.append(h)
    return keep, dropped, segtext


def compact_d0_d4(risk):
    """D0–D4 kontrollistaatus + tõendid (kompaktne, ilma signatuurideta)."""
    comparison = risk.get("comparison") or {}
    acc = comparison.get("deterministic_acceptance") or {}
    criteria = {}
    for name, item in (acc.get("criteria") or {}).items():
        criteria[name] = {
            "status": item.get("status"),
            "evidence": list(item.get("evidence") or []),
        }
    return {
        "version": acc.get("version"),
        "status": acc.get("status"),
        "method": acc.get("method"),
        "criteria": criteria,
    }


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("shard", type=int)
    parser.add_argument("shards", type=int)
    parser.add_argument("--limit", type=int, default=None,
                        help="töötle ainult esimesed M killu segmenti (proov)")
    args = parser.parse_args()
    if not (0 <= args.shard < args.shards):
        parser.error("shard peab olema vahemikus [0, shards)")

    CORPUS_DIR.mkdir(parents=True, exist_ok=True)
    out_path = CORPUS_DIR / f"part{args.shard:02d}.jsonl"
    ckpt_path = CORPUS_DIR / f"part{args.shard:02d}.checkpoint.jsonl"
    log_path = CORPUS_DIR / f"part{args.shard:02d}.log"

    def log(msg):
        line = f"{time.strftime('%H:%M:%S')} {msg}"
        with log_path.open("a", encoding="utf-8") as f:
            f.write(line + "\n")
        print(line, flush=True)

    keep, dropped, segtext = build_keep_list()
    if args.shard == 0:
        with (CORPUS_DIR / "non_english.jsonl").open("w", encoding="utf-8") as f:
            for r in dropped:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")

    shard_keep = keep[args.shard::args.shards]
    if args.limit is not None:
        shard_keep = shard_keep[:args.limit]
    log(f"shard {args.shard}/{args.shards}: {len(shard_keep)} segmenti "
        f"(kokku keep={len(keep)}, non_english={len(dropped)})")

    # Resume AINULT oma killu checkpointist (segmendi ID põhine, mitte
    # positsioonipõhine — dubleerimine ja vahelejäämine on välistatud).
    done = set()
    if ckpt_path.exists() and args.limit is None:
        with ckpt_path.open(encoding="utf-8") as f:
            for line in f:
                try:
                    done.add(json.loads(line)["segment_id"])
                except (json.JSONDecodeError, KeyError):
                    continue
        if done:
            log(f"RESUME: {len(done)} segmenti juba checkpointis")

    import rule_extractor as rx

    t0 = time.time()
    n_rules = 0
    n_ok = n_zero = n_err = 0
    with out_path.open("a", encoding="utf-8") as out, \
            ckpt_path.open("a", encoding="utf-8") as ckpt:
        for i, h in enumerate(shard_keep):
            sid = h["segment_id"]
            if sid in done:
                continue
            try:
                rules, genre = rx.process_row(segtext[sid])
            except Exception as e:  # vead registreeritakse, mitte ei varjata
                n_err += 1
                ckpt.write(json.dumps({
                    "segment_id": sid, "status": "error",
                    "stage": "process_row", "error": repr(e),
                }, ensure_ascii=False) + "\n")
                ckpt.flush()
                continue

            for rule_index, rule in enumerate(rules):
                record = {
                    "run_id": RUN_DIR.name,
                    "segment_id": sid,
                    "rule_index": rule_index,
                    "old_segment_ids": h.get("heals"),
                    "heal_type": h.get("heal_type"),
                    "segment_type": h.get("segment_type"),
                    "segment_text": segtext[sid],
                    "rule_text": rule.get("rule_text") or "",
                    "source_sentence": rule.get("source_sentence") or "",
                    "method": rule.get("method") or "",
                    "annotation": rule.get("annotation") or "[]",
                    "agent_inherited": bool(rule.get("agent_inherited")),
                    "coordination_split": bool(rule.get("coordination_split")),
                    "relcl_extended": bool(rule.get("relcl_extended")),
                    "nominal_deontic": bool(rule.get("nominal_deontic")),
                    "rule_class": rule.get("rule_class") or "",
                    "soft_modal": bool(rule.get("soft_modal")),
                    "modal_strength": rule.get("modal_strength") or "",
                    "there_be": bool(rule.get("there_be")),
                    "review_comment": rule.get("review_comment") or "",
                    "duplicate_group_id": rule.get("duplicate_group_id") or "",
                    "duplicate_count": rule.get("duplicate_count") or 0,
                    "hint_types": list(rule.get("hint_types") or []),
                    "unresolved_gate": rule.get("unresolved_gate") or "",
                }
                try:
                    # _build_deontic arvutab ka quality_risk'i (vt
                    # rule_extractor.py:10546) — eraldi assess-kutset ei ole.
                    deontic = rx._build_deontic(rule)
                    risk = deontic.get("quality_risk") or {}
                    record["deontic"] = {
                        k: v for k, v in deontic.items()
                        if k != "quality_risk"
                    }
                    record["risk"] = {
                        "risk_version": risk.get("risk_version"),
                        "risk_level": risk.get("risk_level"),
                        "risk_score": risk.get("risk_score"),
                        "manual_review_required": bool(
                            risk.get("manual_review_required")),
                        "acceptance_status": risk.get("acceptance_status"),
                        "flags": list(risk.get("flags") or []),
                        "original_flags": list(risk.get("original_flags") or []),
                        "resolved_flags": list(risk.get("resolved_flags") or []),
                        "summary": risk.get("summary") or "",
                        "metrics": risk.get("metrics") or {},
                        "comparison": risk.get("comparison") or {},
                    }
                    record["d0_d4"] = compact_d0_d4(risk)
                except Exception as e:
                    record["deontic"] = None
                    record["risk"] = None
                    record["d0_d4"] = None
                    record["risk_error"] = repr(e)
                out.write(json.dumps(record, ensure_ascii=False) + "\n")
                n_rules += 1

            n_ok += 1
            if not rules:
                n_zero += 1
            ckpt.write(json.dumps({
                "segment_id": sid,
                "status": "ok" if rules else "zero_rules",
                "n_rules": len(rules),
            }, ensure_ascii=False) + "\n")

            if (i + 1) % 100 == 0:
                out.flush()
                ckpt.flush()
                el = time.time() - t0
                eta = el / (i + 1) * (len(shard_keep) - i - 1) / 60
                log(f"{i + 1}/{len(shard_keep)} seg, {n_rules} reeglit, "
                    f"{el / 60:.1f} min, ETA {eta:.0f} min")

    el = time.time() - t0
    log(f"SHARD_DONE shard={args.shard} seg_ok={n_ok} zero_rules={n_zero} "
        f"errors={n_err} rules={n_rules} minutes={el / 60:.1f}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
