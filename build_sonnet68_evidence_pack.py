# -*- coding: utf-8 -*-
"""Ehita 68 reegli (ainult Sonnet hc-lipp, meie lipp puudub) tõendipakett läbivaatuseks."""
import json, sys

IDS = json.load(open("out_verify/_sonnet68_ids.json", encoding="utf-8"))
ids = {r["rule_id"]: r for r in IDS}

link = {}
with open("out_verify/linkage_check_1809_20260925.jsonl", encoding="utf-8") as f:
    for line in f:
        d = json.loads(line)
        if d["rule_id"] in ids:
            link[d["rule_id"]] = d

# kaskaadi Excel: sonnet46_reason jt
from openpyxl import load_workbook
wb = load_workbook("out_verify/llm_cascade_grok420nr_vs_sonnet46_vs_glm53flash_evidence_bold.xlsx", read_only=True)
ws = wb["Kaskaad_1809"] if "Kaskaad_1809" in wb.sheetnames else wb[wb.sheetnames[0]]
hdr = [c.value for c in next(ws.iter_rows(min_row=1, max_row=1))]
col = {h: i for i, h in enumerate(hdr)}
casc = {}
for row in ws.iter_rows(min_row=2, values_only=True):
    rid = row[col["rule_id"]]
    if rid in ids:
        casc[rid] = {h: row[i] for h, i in col.items()}

order = sys.argv[1:] if len(sys.argv) > 1 else list(ids)
for n, rid in enumerate(order, 1):
    d = link.get(rid)
    c = casc.get(rid, {})
    meta = ids[rid]
    print("=" * 100)
    print(f"### {n}/68  {rid}   grok_hc={meta['grok_hc']} glm_hc={meta['glm_hc']}")
    print(f"SONNET_ISSUES: {meta['sonnet46_issues']}")
    if d is None:
        print("!! linkage kirje puudub")
        continue
    print(f"LINKAGE: {d['linkage_type']} | v2_faith={d.get('v2_faithfulness')} | guard={d.get('v2_guard')} | nli={d.get('linkage_nli')} | trunc={d.get('judge_input_truncated')} | seg_chars={d.get('segment_chars')}")
    if d.get("erika_hinnang"):
        print(f"ERIKA: {d['erika_hinnang']}")
    print(f"SONNET_REASON: {str(c.get('sonnet46_reason'))[:700]}")
    gr = str(c.get('grok420nr_reason') or '')
    gl = str(c.get('glm53flash_reason') or '')
    if meta['grok_hc']:
        print(f"GROK_REASON: {gr[:300]}")
    if meta['glm_hc']:
        print(f"GLM_REASON: {gl[:300]}")
    print(f"LLM_RULE: {str(d['llm_rule'])[:600]}")
    for i, cl in enumerate(d.get("claims", []), 1):
        print(f"  CLAIM{i} [{cl.get('component')}] v2={cl.get('v2_entailment')} loc={cl.get('loc_method')}@{cl.get('loc_idx')} nli={cl.get('nli_best_score')}@{cl.get('nli_best_idx')} lex={cl.get('lex_jagu')}@{cl.get('lex_best_idx')}")
        print(f"    text: {str(cl['text'])[:250]}")
        ev = cl.get("evidence")
        if ev:
            print(f"    evid: {str(ev)[:250]}")
    ps = d.get("premise_sentences") or []
    if ps:
        print("  PREMISES(top):")
        for s in ps[:3]:
            print(f"    - {str(s)[:200]}")
