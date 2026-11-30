# -*- coding: utf-8 -*-
"""codex_31_rerun.py — Codexi auditi 3.1 umberjooks.

assess_llm_pairs.py valideeris 5198 trustable-kandidaati LLM-i ENDA teksti
vastu (source = llm_rule). See skript jooksutab sama trust-loogika
(D1_source_grounding + D4_deontic_accuracy pass, acceptance + riskitase)
uuesti, kus source = TOELINE allikas:
  variant A1: paari source_sentence (det-reegli algne EPA lahtelause
              iter19 kirjest — sama lause, millest det-reegel eraldati)
  variant A2: kogu segmendi tekst (out/segments.jsonl + override'id)

Kandidaat on sama mis originaalis: process_row(llm_rule) -> structured[0]
(st LLM-i reegel struktureerituna). Muudetud on AINULT source.

Taisjooks: RULE_EXTRACTOR_GPU=1 .venv/Scripts/python.exe -X utf8 codex_31_rerun.py
Valjund: out/codex_31_rerun.jsonl + stdout kokkuvote.
"""
import json
import os
import sys
import time
from collections import Counter

os.environ.setdefault('RULE_EXTRACTOR_ENABLE_SOFT', '1')
os.environ.setdefault('RULE_EXTRACTOR_KEEP_DUPLICATES', '1')

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)

PAIRS = os.path.join(BASE, 'out', 'c_tier_llm_pairs.jsonl')
TRUSTED = os.path.join(BASE, 'out', 'c_tier_llm_pairs_trusted.jsonl')
OUTPUT = os.path.join(BASE, 'out', 'codex_31_rerun.jsonl')

NINE = ['acceptance_only', 'action_incomplete', 'condition_missing',
        'coordination_scope', 'else_missing', 'modal_force',
        'numeric_parameter', 'other', 'verbatim']

FALLBACK_METHODS = ('hint_fallback', 'conditional_unresolved')


def load_segment_texts():
    seg = {}
    with open(os.path.join(BASE, 'out', 'segments.jsonl'), encoding='utf-8') as f:
        for line in f:
            r = json.loads(line)
            seg[r['segment_id']] = r['text']
    ovp = os.path.join(BASE, 'analysis', 'judge_improvement_20261007',
                       'source_overrides.jsonl')
    if os.path.exists(ovp):
        with open(ovp, encoding='utf-8') as f:
            for line in f:
                r = json.loads(line)
                seg[r['segment_id']] = r['text']
    # healed-segmendid (kui pair segment_id pole vanas failis)
    hp = os.path.join(BASE, 'out', 'segments_healed.jsonl')
    miss0 = None
    if os.path.exists(hp):
        with open(hp, encoding='utf-8') as f:
            for line in f:
                r = json.loads(line)
                sid = r.get('segment_id')
                if sid and sid not in seg:
                    seg[sid] = r.get('text') or ''
    return seg


def main():
    import rule_extractor as rx
    from deterministic_rule_risk import assess_rule_risk, finalize_risk

    segtext = load_segment_texts()

    base_trust = {}
    with open(TRUSTED, encoding='utf-8') as f:
        for line in f:
            r = json.loads(line)
            base_trust[(r['rule_text'], r['source_sentence'])] = r.get(
                'trust_status')

    promoted1598 = set()
    for n in NINE:
        with open(os.path.join(BASE, 'out', f'cluster_movement_{n}.jsonl'),
                  encoding='utf-8') as f:
            for line in f:
                r = json.loads(line)
                if r.get('new_status') == 'accepted/low':
                    promoted1598.add((r['rule_text'], r['source_sentence']))
    print(f'1598-hulk (unikaalseid): {len(promoted1598)}', flush=True)

    rows = [json.loads(l) for l in open(PAIRS, encoding='utf-8')]
    paired = [r for r in rows if r['status'] == 'paired']
    print(f'paired: {len(paired)}', flush=True)

    stats = Counter()
    t0 = time.time()
    with open(OUTPUT, 'w', encoding='utf-8') as out:
        for i, r in enumerate(paired, 1):
            llm_text = r['llm_rule']
            src_sent = r['source_sentence']
            src_seg = segtext.get(r['segment_id'], '')
            key = (r['rule_text'], r['source_sentence'])
            rec = {
                'segment_id': r['segment_id'],
                'rule_text': r['rule_text'],
                'source_sentence': src_sent,
                'llm_rule': llm_text,
                'baseline_trust_llmtekst': base_trust.get(key, '?'),
                'in_1598': key in promoted1598,
            }
            try:
                rules, _ = rx.process_row(llm_text)
            except Exception:  # noqa: BLE001
                rules = []
            structured = [x for x in rules
                          if x.get('method') not in FALLBACK_METHODS]
            if not structured:
                rec['verdict'] = 'llm_not_parseable'
                stats['llm_not_parseable'] += 1
            else:
                cand = structured[0]
                rec['cand_rule_text'] = cand.get('rule_text') or ''
                try:
                    deontic = rx._build_deontic(cand)
                except Exception:  # noqa: BLE001
                    deontic = {}
                for tag, src in (('sent', src_sent), ('seg', src_seg)):
                    try:
                        risk = assess_rule_risk(
                            src, cand.get('rule_text') or '', deontic,
                            cand.get('annotation'), cand.get('method') or '')
                        m = risk.get('metrics') or {}
                        acc = (m.get('deterministic_acceptance_status')
                               or 'unknown')
                        level = finalize_risk(risk.get('flags') or [], m)[
                            'risk_level']
                        da = (risk.get('comparison') or {}).get(
                            'deterministic_acceptance') or {}
                        crit = {nm: (c.get('status') or 'unknown')
                                for nm, c in (da.get('criteria')
                                              or {}).items()}
                    except Exception:  # noqa: BLE001
                        acc, level, crit = 'error', 'high', {}
                    rec[f'acc_{tag}'] = acc
                    rec[f'risk_{tag}'] = level
                    rec[f'crit_{tag}'] = crit
                    trust = (crit.get('D1_source_grounding') == 'pass'
                             and crit.get('D4_deontic_accuracy') == 'pass')
                    rec[f'trust_{tag}'] = trust
                    stats[f'trust_{tag}={trust}'] += 1
                    stats[f'acc_{tag}::{acc}'] += 1
            out.write(json.dumps(rec, ensure_ascii=False) + '\n')
            if i % 500 == 0:
                el = time.time() - t0
                print(f'{i}/{len(paired)} {el/60:.1f} min '
                      f'{dict(stats)}', flush=True)

    print('\n=== SUMMA ===')
    for k, n in sorted(stats.items()):
        print(f'  {k}: {n}')
    print(f'Valmis -> {OUTPUT}')


if __name__ == '__main__':
    main()
