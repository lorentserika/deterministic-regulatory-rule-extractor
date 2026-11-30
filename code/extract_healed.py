# -*- coding: utf-8 -*-
"""extract_healed.py — re-ekstrakt AINULT parandatud (healed) segmentidel.

Sisend: out/segments_healed.jsonl (status='active' ja id DOC2026_01:H######).
Override-komposiit: kui healed segmendi komponent(id) A/B on
analysis/judge_improvement_20261007/source_overrides.jsonl-is, kasutatakse
raw-teksti asemel join(ovr_voi_raw(A), ovr_voi_raw(B)) sama joiner'iga.
Komposiidid logitakse out/segments_healed_overrides.jsonl-i.

Väljund: out/segments_healed_rules.jsonl
  (segment_id=H-id, old_segment_ids=[A,B], heal_type, rule_text,
   source_sentence, method, flags)

Käivitamine: .venv/Scripts/python.exe -X utf8 extract_healed.py
"""
import json
import os
import sys
import time

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)

OUT = os.path.join(BASE, 'out', 'segments_healed_rules.jsonl')
LOG = os.path.join(BASE, 'out', 'segments_healed_rules.log')
OUT_OVR = os.path.join(BASE, 'out', 'segments_healed_overrides.jsonl')


def log(msg):
    with open(LOG, 'a', encoding='utf-8') as f:
        f.write(msg + '\n')
    print(msg, flush=True)


# vanad raw-tekstid + override'id komposiidi jaoks
old_raw = {}
with open(os.path.join(BASE, 'out', 'segments.jsonl'), encoding='utf-8') as f:
    for line in f:
        r = json.loads(line)
        old_raw[r['segment_id']] = r['text']
ovr = {}
ov_path = os.path.join(BASE, 'analysis', 'judge_improvement_20261007',
                       'source_overrides.jsonl')
if os.path.exists(ov_path):
    with open(ov_path, encoding='utf-8') as f:
        for line in f:
            r = json.loads(line)
            ovr[r['segment_id']] = r['text']

# healed segmendid
healed = []
with open(os.path.join(BASE, 'out', 'segments_healed.jsonl'),
          encoding='utf-8') as f:
    for line in f:
        r = json.loads(line)
        if r.get('status') == 'active' and ':H' in r['segment_id']:
            healed.append(r)
log(f'healed segmente: {len(healed)}')

# mapping joiner'ite kohta
joiner = {}
with open(os.path.join(BASE, 'out', 'segments_healing_map.jsonl'),
          encoding='utf-8') as f:
    for line in f:
        m = json.loads(line)
        joiner[m['new_id']] = m['joiner']

# komposiit-override'id
segtext = {}
n_ovr = 0
ovr_rows = []
for h in healed:
    hid = h['segment_id']
    A, B = h['heals']
    j = joiner.get(hid, ' ')
    if A in ovr or B in ovr:
        txt = ((ovr.get(A) or old_raw.get(A, '')).strip() + j
               + (ovr.get(B) or old_raw.get(B, '')).strip())
        ovr_rows.append({'segment_id': hid, 'old_segment_ids': [A, B],
                         'override_sources': [x for x in (A, B) if x in ovr],
                         'text': txt})
        n_ovr += 1
    else:
        txt = h['text']
    segtext[hid] = txt
log(f'komposiit-override\'id: {n_ovr}')
with open(OUT_OVR, 'w', encoding='utf-8') as f:
    for r in ovr_rows:
        f.write(json.dumps(r, ensure_ascii=False) + '\n')

import rule_extractor as rx
from deterministic_rule_risk import assess_rule_risk

t0 = time.time()
n_rules = 0
with open(OUT, 'w', encoding='utf-8') as out:
    for i, h in enumerate(healed):
        hid = h['segment_id']
        try:
            rules, genre = rx.process_row(segtext[hid])
        except Exception as e:
            log(f'{i}/{len(healed)} {hid} VIGA: {e}')
            continue
        for rule in rules:
            try:
                deontic = rx._build_deontic(rule)
            except Exception:
                deontic = {}
            try:
                risk = assess_rule_risk(rule.get('source_sentence') or '',
                                        rule.get('rule_text') or '',
                                        deontic, rule.get('annotation'),
                                        rule.get('method') or '')
                flags = [str(x) for x in (risk.get('flags') or [])]
            except Exception:
                flags = []
            out.write(json.dumps({
                'segment_id': hid,
                'old_segment_ids': h['heals'],
                'heal_type': h.get('heal_type'),
                'rule_text': rule.get('rule_text') or '',
                'source_sentence': rule.get('source_sentence') or '',
                'method': rule.get('method') or '',
                'flags': flags,
            }, ensure_ascii=False) + '\n')
            n_rules += 1
        if (i + 1) % 50 == 0:
            el = time.time() - t0
            log(f'{i+1}/{len(healed)} seg, {n_rules} reeglit, {el:.0f}s, '
                f'ETA {el/(i+1)*(len(healed)-i-1)/3600:.1f} h')
log(f'VALMIS: {len(healed)} seg, {n_rules} reeglit, {time.time()-t0:.0f}s')
