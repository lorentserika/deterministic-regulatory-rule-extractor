# -*- coding: utf-8 -*-
"""Mini-ablatsiooni sisendfailid (26.09.2026): 328 nemotron_flagged+changed rida
(+ 74 liputamata-ümberkirjutatud rida) ALGSED Pass B reeglid + lähtetekst.

Väljundid (out_verify/ablation_328_20260926/):
- ablation_input.jsonl  — masinloetav (GLM lokaalne + minu det-kontroll):
  rule_id, segment_id, group, segment_truncated, source_asjudged (sama, mida
  lõpp-poole hindajad nägid), source_full (kärpimatu), rule_original (hinnatav),
  rule_fixed (lõppversioon), olemasolevad verdiktid (grok/sonnet/glm)
- chat_sonnet_grok/partNN.txt — rubriik + nummerdatud SOURCE/RULE, 20 tk failis
  (SOURCE = source_asjudged, et paarikaupa võrdlus oleks matched; trunc-read märgistatud)
- README.md — juhised

Täisteksti allikas: out/segments.jsonl (väli text). Verifitseerimine: kärpimata
ridadel peab kattuma Exceli segment_text-iga."""
import json, re, sys
from pathlib import Path

import openpyxl

sys.stdout.reconfigure(encoding='utf-8')
OUT = Path('out_verify/ablation_328_20260926')
OUT.mkdir(exist_ok=True)

# --- 1. segmendi täistekstid otse segments.jsonl-st ---
seg_text = {}
with open('out/segments.jsonl', encoding='utf-8') as f:
    for line in f:
        o = json.loads(line)
        seg_text[o['segment_id']] = o['text']
print('segmente:', len(seg_text))

def seg_full_text(seg_id):
    return seg_text.get(seg_id)

# --- 3. kaskaadi Excel: 328 + 74 rida ---
wb = openpyxl.load_workbook(
    'out_verify/llm_cascade_grok420nr_vs_sonnet46_vs_glm53flash_evidence_bold.xlsx',
    read_only=True)
ws = wb['Sheet1']
hdr = [c.value for c in ws[1]]
ix = {k: hdr.index(k) for k in
      ['rule_id', 'stratum', 'segment_id', 'segment_truncated', 'segment_text',
       'rule', 'fixed_rule', 'grok420nr_verdict', 'grok420nr_issues',
       'sonnet46_verdict', 'sonnet46_issues', 'glm53flash_verdict', 'glm53flash_issues']}

rows = []
n_match_ok = n_match_bad = n_missing = 0
for row in ws.iter_rows(min_row=2, values_only=True):
    st = str(row[ix['stratum']])
    rule = str(row[ix['rule']] or '')
    fixed = str(row[ix['fixed_rule']] or '')
    if st == 'nemotron_flagged' and fixed and fixed != 'None' and fixed != rule:
        group = 'changed_328'
    elif st == 'nemotron_changed':
        group = 'unflagged_rewritten_74'
    else:
        continue
    seg_id = str(row[ix['segment_id']])
    seg_xlsx = str(row[ix['segment_text']] or '')
    trunc = str(row[ix['segment_truncated']]) == 'True'
    full = seg_full_text(seg_id)
    if full is None:
        n_missing += 1
        full = seg_xlsx
    elif not trunc:
        if full.strip() == seg_xlsx.strip():
            n_match_ok += 1
        else:
            n_match_bad += 1
    rows.append({
        'rule_id': str(row[ix['rule_id']]),
        'segment_id': seg_id,
        'group': group,
        'segment_truncated': trunc,
        'source_asjudged': seg_xlsx,
        'source_full': full,
        'rule_original': rule,
        'rule_fixed': fixed,
        'grok_verdict_fixed': str(row[ix['grok420nr_verdict']]),
        'grok_issues_fixed': str(row[ix['grok420nr_issues']]),
        'sonnet_verdict_fixed': str(row[ix['sonnet46_verdict']]),
        'sonnet_issues_fixed': str(row[ix['sonnet46_issues']]),
        'glm_verdict_fixed': str(row[ix['glm53flash_verdict']]),
        'glm_issues_fixed': str(row[ix['glm53flash_issues']]),
    })

print(f'ridu: {len(rows)} (ootasime 402); seg-text match ok={n_match_ok} bad={n_match_bad} missing={n_missing}')
from collections import Counter
print(Counter(r['group'] for r in rows))
print('trunc:', sum(1 for r in rows if r['segment_truncated']))

# --- 4. JSONL ---
with open(OUT / 'ablation_input.jsonl', 'w', encoding='utf-8') as f:
    for r in rows:
        f.write(json.dumps(r, ensure_ascii=False) + '\n')

# --- 5. chat-batchid (Sonnet/Grok): rubriik + 20 tk failis ---
RUBRIC = open('verify_llm_cascade_with_grok420nr.py', encoding='utf-8').read()
m = re.search(r'SYSTEM_PROMPT = """(.*?)"""', RUBRIC, re.S)
rubric = m.group(1)

HEADER = """Hinda allpool {N} automaatselt eraldatud otsustusreeglit SAMA rubriigi järgi.
Iga üksuse juures on ID, SOURCE ja RULE. Vasta iga ID kohta ÜHE real JSON-objektiga:
{"id": "<ID>", "structure_ok": true|false, "semantic_ok": true|false, "issues": [...], "verdict": "ok"|"not_ok", "reason": "<üks lause>", "confidence": "high|medium|low"}
Väljund ainult JSON-read, ilma lisatekstita.

RUBRIIK (sõna-sõnalt sama mis algkaudis):
=====
""" + rubric + """
=====

"""

def write_batches(group_rows, prefix):
    per = 20
    n = 0
    for i in range(0, len(group_rows), per):
        part = group_rows[i:i + per]
        n += 1
        with open(OUT / f'{prefix}_part{n:02d}.txt', 'w', encoding='utf-8') as f:
            f.write(HEADER.replace('{N}', str(len(part))))
            for j, r in enumerate(part, 1):
                note = ' [MÄRKUS: SOURCE oli algkaudis kärbitud 32 767 märgi peal]\n' if r['segment_truncated'] else ''
                f.write(f"=== ITEM {j:02d} ===\nID: {r['rule_id']}\n{note}"
                        f"SOURCE:\n<<<\n{r['source_asjudged']}\n>>>\n\n"
                        f"RULE:\n<<<\n{r['rule_original']}\n>>>\n\n")
    return n

g328 = [r for r in rows if r['group'] == 'changed_328']
g74 = [r for r in rows if r['group'] == 'unflagged_rewritten_74']
n1 = write_batches(g328, 'chat_main328')
n2 = write_batches(g74, 'chat_optional74')
print(f'chat-faile: main328 {n1}, optional74 {n2}')
print('kokku märki:', sum(len(json.dumps(r, ensure_ascii=False)) for r in rows))
