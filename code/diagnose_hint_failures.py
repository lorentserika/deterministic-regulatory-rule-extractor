#!/usr/bin/env python3
"""diagnose_hint_failures.py — kus ja miks vihjelaused iter17 ekstraktoris kaovad.

Sisend:
  out/missing_hint_sentences_iter17.jsonl  (segment_id, segment_type, sentence,
                                            cues, note, n_unresolved_candidates)
  out/segments_healed.jsonl                (status=='active', vali 'text')

Valjund:
  out/hint_failure_diagnosis.jsonl — rida iga diagnoositud vihjelause kohta:
    {segment_id, sentence, cues, drop_point, detail}
  stdout — drop_point'ide sagedustabel + naited.

Keskkonnamuutujad:
  DIAG_MAX_SEGMENTS=N   — too ainult esimesed N segmenti (0 = koik; smoke-test)
  DIAG_HINTS / DIAG_SEGMENTS / DIAG_OUT — teed

Meetod:
  * RULE_EXTRACTOR_ENABLE_SOFT=1 ja RULE_EXTRACTOR_EMIT_UNRESOLVED_COND=1
    seatakse ENNE rule_extractor importi (molemad on kutse-aja valvurid).
  * process_row() on autoriteetne reegliallikas; diagnostika jaoks
    monkeypatchitakse rx._fast_repair_and_coref ja neli lause-ekstraktorit
    kaantega, mis salvestavad lopliku Doc-i ja iga lause kohta ekstraktorite
    tagastatud reeglite arvu (0 = gate lükkas tagasi). Nii valtige
    topelt-parsimist ja signatuuride lahknemist.
  * >50k segmendid: process_row sisemine tykeldis (RULE_EXTRACTOR_CHUNK_LONG=1,
    _split_long_text) on vaikimisi SEES — skript jooksutab need samuti labi
    ja markib drop_point='spacy_max_length' ainult siis, kui vihjet ei kaeta;
    detail naitab, kas tykeldis reegleid andis.
"""

import json
import os
import re
import sys
import time
import collections

os.environ["RULE_EXTRACTOR_ENABLE_SOFT"] = "1"
os.environ["RULE_EXTRACTOR_EMIT_UNRESOLVED_COND"] = "1"

HINTS_PATH = os.environ.get("DIAG_HINTS", "out/missing_hint_sentences_iter17.jsonl")
SEGMENTS_PATH = os.environ.get("DIAG_SEGMENTS", "out/segments_healed.jsonl")
OUT_PATH = os.environ.get("DIAG_OUT", "out/hint_failure_diagnosis.jsonl")
MAX_SEGMENTS = int(os.environ.get("DIAG_MAX_SEGMENTS", "0"))

import rule_extractor as rx  # noqa: E402  (spaCy trf laadimine ~30 s)

# ---------------------------------------------------------------------------
# Vihje-regex: deontilised modaalid + normatiivverbid + tingimus-sidesonad.
# ---------------------------------------------------------------------------
_NORM_VERB_RE = re.compile(
    r"\b(?:"
    + "|".join(sorted(
        (re.escape(v) for v in (rx.OBLIGATION_VERBS | rx.PROHIBITION_VERBS)),
        key=len, reverse=True))
    + r")(?:s|d|es|ed|ing)?\b",
    re.IGNORECASE,
)


def has_cue(text):
    """Kas tekstis on reegli-vihje (modaal / normatiivverb / tingimus)?"""
    return bool(
        rx.DEONTIC_RE.search(text)
        or _NORM_VERB_RE.search(text)
        or rx.CONDITION_STARTERS.search(text)
    )


# ---------------------------------------------------------------------------
# Tekstivordlus: normaliseeritud whitespace + token-kattuvus (multiset).
# ---------------------------------------------------------------------------
def norm_ws(s):
    return re.sub(r"\s+", " ", str(s or "")).strip()


def toks(s):
    return re.findall(r"[a-z0-9]+", norm_ws(s).lower())


def containment(a_toks, b_toks):
    """|A ∩ B| / min(|A|, |B|) — 1.0 kui lyhem on pikema alammultihulk."""
    if not a_toks or not b_toks:
        return 0.0
    ca, cb = collections.Counter(a_toks), collections.Counter(b_toks)
    inter = sum((ca & cb).values())
    return inter / min(len(a_toks), len(b_toks))


def covers(hint_norm, hint_toks, cand_text, thresh=0.8):
    """Kas reegli source_sentence 'katab' vihjelause (substring/ulekanne)?"""
    cand_norm = norm_ws(cand_text)
    if not cand_norm:
        return False
    if (hint_norm.lower() in cand_norm.lower()
            or cand_norm.lower() in hint_norm.lower()):
        return True
    return containment(hint_toks, toks(cand_norm)) >= thresh


# ---------------------------------------------------------------------------
# Monkeypatch-kaaned: salvesta loplik Doc ja ekstraktorite per-lause tulemused.
# ---------------------------------------------------------------------------
captured_docs = []  # loplikud Doc-id (paranduse + koreferentsi jarel)
extractor_calls = collections.defaultdict(dict)  # sent_text_norm -> {nimi: n}

_orig_repair = rx._fast_repair_and_coref


def _wrap_repair(doc0):
    out = _orig_repair(doc0)
    captured_docs.append(out)
    return out


rx._fast_repair_and_coref = _wrap_repair

_TRACKED_EXTRACTORS = (
    "extract_deontic_from_sentence",          # M1
    "extract_modalless_from_sentence",        # M3
    "extract_nominal_deontic_from_sentence",  # M8 (fixM8)
    "extract_soft_modal_from_sentence",       # soft (should/may)
)

for _name in _TRACKED_EXTRACTORS:
    _orig = getattr(rx, _name)

    def _make(orig, name):
        def _wrapped(sent_text, doc_sent, *args, **kwargs):
            res = orig(sent_text, doc_sent, *args, **kwargs)
            extractor_calls[norm_ws(sent_text)][name] = len(res or [])
            return res
        return _wrapped

    setattr(rx, _name, _make(_orig, _name))


# ---------------------------------------------------------------------------
# Sisendite laadimine
# ---------------------------------------------------------------------------
def load_hints(path):
    by_segment = collections.OrderedDict()
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            r = json.loads(line)
            by_segment.setdefault(r["segment_id"], []).append(r)
    return by_segment


def load_segments(path):
    segs = {}
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            r = json.loads(line)
            if r.get("status") != "active":
                continue
            segs[r["segment_id"]] = r.get("text", "")
    return segs


# ---------------------------------------------------------------------------
# Diagnoos ihe vihjelause kohta
# ---------------------------------------------------------------------------
def _diagnose(hint, rules, unresolved, sents_info, over_limit,
              cleaned_len, n_rules_total, error):
    """Tagasta (drop_point, detail)."""
    h_norm = norm_ws(hint["sentence"])
    h_toks = toks(hint["sentence"])

    # 0) kaetud moni reegli poolt? (sh soft-modaalid, mis iter17-s valjas;
    #    unresolved-kandidaadid EI loe katmiseks)
    for r in rules:
        if covers(h_norm, h_toks, r.get("source_sentence")):
            return ("kaetud_soft_env",
                    f"method={r.get('method')}; modal={r.get('modal')!r}; "
                    f"leitud alles ENABLE_SOFT=1 / EMIT_UNRESOLVED=1 all")

    # 1) >50k segment (vaatamata sisemisele tykeldisele vihjet ei kaetud)
    if over_limit:
        return ("spacy_max_length",
                f"cleaned len={cleaned_len} > {rx.nlp.max_length}; "
                f"process_row andis {n_rules_total} reeglit "
                f"(sisemine tykeldis RULE_EXTRACTOR_CHUNK_LONG aktiivne)"
                + (f"; {error}" if error else ""))

    if error:
        return ("muu", error)

    if not sents_info:
        return ("spaCy ei tuvastanud lauset",
                "process_row ei andnud uhtegi lauset (doc.sents tyhi / "
                "nlp-erind enne repair'i)")

    # 2) leia parim kattuv spaCy-lause loplikust Doc-ist
    best, best_score = None, 0.0
    for s_norm, s_raw in sents_info:
        if h_norm.lower() in s_norm.lower() or s_norm.lower() in h_norm.lower():
            score = 1.0
        else:
            score = containment(h_toks, toks(s_norm))
        if score > best_score:
            best, best_score = (s_norm, s_raw), score

    if best is None or best_score < 0.5:
        return ("spaCy ei tuvastanud lauset",
                f"uhelgi loplikul lausel pole vihjega ulekatet "
                f"(parim skoor {best_score:.2f}); vihje kadus tõenäoliselt "
                f"clean_text/repair puhastuses")

    s_norm, s_raw = best

    # 3) is_noise (signatuur: is_noise(sent_text, modal_text, action_text, ...))
    m = rx.DEONTIC_RE.search(s_raw)
    modal_text = m.group(0) if m else ""
    action_text = s_raw[m.end():].strip() if m else s_raw
    try:
        if rx.is_noise(s_raw, modal_text, action_text):
            return ("is_noise lükkas tagasi",
                    f"modal={modal_text!r}; action[:80]={action_text[:80]!r}; "
                    f"match_score={best_score:.2f}")
    except Exception as exc:
        return ("muu", f"is_noise erind: {exc}")

    # 4) vihje kadunud parast run-on-parandust/segmenteerimist
    if has_cue(h_norm) and not has_cue(s_raw):
        return ("vihjet pole pärast run-on/segmenteerimist",
                f"kattuv lause ilma vihjeta: {s_raw[:160]!r} "
                f"(score={best_score:.2f})")

    # 5) unresolved-tingimuskandidaat katab (pole tegelikult kadunud)
    for r in unresolved:
        if covers(h_norm, h_toks, r.get("source_sentence")):
            return ("unresolved_conditional olemas",
                    f"gate={r.get('unresolved_gate')}; "
                    f"origin={r.get('unresolved_origin')}; "
                    f"rule_text[:120]={str(r.get('rule_text'))[:120]!r}")

    # 6) M1/M3/M8/soft väravad: koik tagastasid [] (tegelikud salvestatud kutsed)
    calls = extractor_calls.get(s_norm)
    if calls is None:
        return ("M1/M3/soft gate lükkas tagasi",
                "laust ekstraktoritesse ei kutsutud (process_row pikkusevärav "
                "len<15 voi soft-duplikaadi filter)")
    return ("M1/M3/soft gate lükkas tagasi",
            f"ekstraktorite valjundid: {dict(sorted(calls.items()))}; "
            f"match_score={best_score:.2f}; sent[:120]={s_raw[:120]!r}")


def _emit(out, stats, examples, seg_id, hint, drop_point, detail):
    out.write(json.dumps({
        "segment_id": seg_id,
        "sentence": hint["sentence"],
        "cues": hint.get("cues", []),
        "drop_point": drop_point,
        "detail": detail,
    }, ensure_ascii=False) + "\n")
    out.flush()
    stats[drop_point] += 1
    if len(examples[drop_point]) < 3:
        examples[drop_point].append((seg_id, hint["sentence"], detail))


def _print_summary(stats, examples, n_segments, n_over_limit, elapsed):
    total = sum(stats.values())
    print()
    print("=" * 78)
    print(f"DIAGNOOSI KOKKUVOTE: {total} vihjelauset, {n_segments} segmenti, "
          f"{elapsed / 60:.1f} min")
    print(f"  >50k (cleaned) segmente toodeldud hulgas: {n_over_limit}")
    print("=" * 78)
    for drop, n in stats.most_common():
        print(f"  {drop:45s} {n:6d}  ({100 * n / max(total, 1):5.1f}%)")
    print()
    for drop, n in stats.most_common():
        if n < 5:
            continue
        print(f"--- {drop} ({n}) — näited:")
        for seg_id, sent, detail in examples[drop]:
            print(f"  [{seg_id}] {sent[:200]!r}")
            print(f"      detail: {detail[:240]}")
        print()


def main():
    t0 = time.time()
    hints_by_segment = load_hints(HINTS_PATH)
    segments = load_segments(SEGMENTS_PATH)
    seg_ids = list(hints_by_segment.keys())
    if MAX_SEGMENTS > 0:
        seg_ids = seg_ids[:MAX_SEGMENTS]
    n_hints = sum(len(hints_by_segment[s]) for s in seg_ids)
    print(f"[diag] vihjeid: {n_hints}, segmente: {len(hints_by_segment)} "
          f"(toodeldavaid: {len(seg_ids)})", file=sys.stderr, flush=True)

    stats = collections.Counter()
    examples = collections.defaultdict(list)
    n_over_limit = 0

    with open(OUT_PATH, "w", encoding="utf-8") as out:
        for i, seg_id in enumerate(seg_ids, 1):
            hints = hints_by_segment[seg_id]
            text = segments.get(seg_id)
            captured_docs.clear()
            extractor_calls.clear()

            if text is None:
                for h in hints:
                    _emit(out, stats, examples, seg_id, h,
                          "muu", "segment puudub segments_healed.jsonl aktiivsete hulgast")
                continue

            cleaned_len = len(rx.clean_text(text))
            over_limit = cleaned_len > rx.nlp.max_length
            if over_limit:
                n_over_limit += 1

            error = None
            try:
                rules_all, _genre = rx.process_row(text)
            except Exception as exc:  # process_row neelab enamiku; kindlustus
                rules_all, error = [], f"process_row erind: {type(exc).__name__}: {exc}"

            rules = [r for r in rules_all
                     if r.get("method") != "conditional_unresolved"]
            unresolved = [r for r in rules_all
                          if r.get("method") == "conditional_unresolved"]

            # Lopliku Doc-i laused (paranduse/koreferentsi jarel).
            sents_info = []
            for doc in captured_docs:
                for s in doc.sents:
                    st = s.text.strip()
                    if st:
                        sents_info.append((norm_ws(st), st))

            for h in hints:
                drop, detail = _diagnose(
                    h, rules, unresolved, sents_info, over_limit,
                    cleaned_len, len(rules_all), error)
                _emit(out, stats, examples, seg_id, h, drop, detail)

            if i % 25 == 0 or i == len(seg_ids):
                el = time.time() - t0
                rate = i / el if el else 0
                eta = (len(seg_ids) - i) / rate if rate else 0
                print(f"[diag] {i}/{len(seg_ids)} segmenti, "
                      f"{el:.0f} s, {rate:.2f} seg/s, ETA {eta / 60:.1f} min",
                      file=sys.stderr, flush=True)

    _print_summary(stats, examples, len(seg_ids), n_over_limit, time.time() - t0)


if __name__ == "__main__":
    main()
