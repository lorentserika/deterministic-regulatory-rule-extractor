# -*- coding: utf-8 -*-
"""diagnose_inline_cond.py — inline-tingimuste sihtmärgi juurpõhjuste analüüs.

Loeb out/inline_cond_targets.jsonl (fallback919 + ctier71), ajab N näidist
läbi PRAEGUSE process_row + assess_rule_risk + finalize_risk ja prindib iga
rea kohta:
  - lause mustri klassifikatsioon (fronted_if / trailing_cond / question /
    temporal_ving / muu)
  - kas process_row annab reegli üldse (fallback = ekstraktor-vaikune)
  - rule_text, method
  - acc/level, lipud
  - D-kriteeriumide staatused + evidence
  - kas fixRF6 (inline_condition) oleks pidanud püüdma (klauselmarker
    rule_text'is või lauses)

Kasutus:
  .venv/Scripts/python.exe -X utf8 diagnose_inline_cond.py [n_fallback] [n_ctier]
"""
import json
import os
import re
import sys
import time

os.environ['RULE_EXTRACTOR_ENABLE_SOFT'] = '1'
os.environ['RULE_EXTRACTOR_KEEP_DUPLICATES'] = '1'

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)

TARGETS = os.path.join(BASE, 'out', 'inline_cond_targets.jsonl')

COND_MARKER = re.compile(
    r"\b(?:if|when|whenever|where|unless|once|as\s+long\s+as)\b",
    re.IGNORECASE)
TEMPORAL_VING = re.compile(
    r"\b(?:before|after)\s+(?:\w+\s+){0,2}\w+ing\b", re.IGNORECASE)


def classify(sentence):
    s = sentence.strip()
    if s.endswith('?'):
        return 'question'
    if re.match(r'^(?:if|when|whenever|unless|once)\b', s, re.IGNORECASE):
        return 'fronted_cond'
    if TEMPORAL_VING.search(s):
        return 'temporal_ving'
    if COND_MARKER.search(s):
        return 'trailing_or_inline_cond'
    return 'no_marker'


def main():
    n_fb = int(sys.argv[1]) if len(sys.argv) > 1 else 15
    n_ct = int(sys.argv[2]) if len(sys.argv) > 2 else 12

    import rule_extractor as rx
    from deterministic_rule_risk import assess_rule_risk, finalize_risk

    fb_rows, ct_rows = [], []
    with open(TARGETS, encoding='utf-8') as f:
        for line in f:
            r = json.loads(line)
            (fb_rows if r['origin'] == 'fallback919' else ct_rows).append(r)
    # juhuslik, kuid reprodutseeritav valim
    import random
    rng = random.Random(42)
    fb_sample = rng.sample(fb_rows, min(n_fb, len(fb_rows)))
    ct_sample = rng.sample(ct_rows, min(n_ct, len(ct_rows)))

    from collections import Counter
    stats = Counter()
    t0 = time.time()
    for origin, sample in (('fallback919', fb_sample), ('ctier71', ct_sample)):
        print(f'\n########## {origin} ({len(sample)} näidist) ##########')
        for i, r in enumerate(sample, 1):
            sent = r['source_sentence']
            cls = classify(sent)
            stats[f'{origin}/cls/{cls}'] += 1
            print(f'\n--- {origin} #{i} [{cls}] {r["segment_id"]} ---')
            print(f'SRC:  {sent}')
            print(f'LLMc: {r["llm_condition"]}')
            print(f'LLMr: {r["llm_rule"]}')
            try:
                rules, _ = rx.process_row(sent)
            except Exception as exc:  # noqa: BLE001
                print(f'process_row ERROR: {type(exc).__name__}: {exc}')
                stats[f'{origin}/error'] += 1
                continue
            if not rules:
                print('process_row: REEGLIT POLE (fallback)')
                stats[f'{origin}/no_rule'] += 1
                continue
            stats[f'{origin}/has_rule'] += 1
            # hinda kõiki reegleid, prindi igaühe kohta lühidalt
            for j, cand in enumerate(rules, 1):
                rt = cand.get('rule_text') or ''
                marker_in_rule = bool(COND_MARKER.search(rt))
                risk = assess_rule_risk(
                    cand.get('source_sentence') or '', rt,
                    rx._build_deontic(cand), cand.get('annotation'),
                    cand.get('method') or '')
                m = risk.get('metrics') or {}
                acc = m.get('deterministic_acceptance_status') or 'unknown'
                level = finalize_risk(risk.get('flags') or [], m)['risk_level']
                flags = risk.get('flags') or []
                print(f'  rule#{j} [{acc}/{level}] method={cand.get("method")}'
                      f' marker_in_rule={marker_in_rule}')
                print(f'    RT: {rt[:250]}')
                print(f'    flags: {sorted(flags)}')
                stats[f'{origin}/acc/{acc}/{level}'] += 1
                comp = risk.get('comparison') or {}
                acc_detail = comp.get('deterministic_acceptance') or {}
                crit = acc_detail.get('criteria') or {}
                for key in ('D0', 'D1', 'D2', 'D3', 'D4'):
                    c = crit.get(key) or {}
                    if c.get('status') and c['status'] != 'pass':
                        ev = str(c.get('evidence') or '')[:200]
                        print(f'    {key}={c["status"]}: {ev}')
                fail = comp.get('failures') or []
                unres = comp.get('unresolved') or []
                if fail:
                    print(f'    failures: {fail}')
                if unres:
                    print(f'    unresolved: {unres}')
        print(f'\n(vaheaeg: {(time.time() - t0):.0f} s)')

    print('\n=== KOKKUVÕTE ===')
    for k, n in sorted(stats.items()):
        print(f'  {k}: {n}')


if __name__ == '__main__':
    main()
