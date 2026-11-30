# -*- coding: utf-8 -*-
"""inspect_cu_clusters.py — valitud segmentide detailne verifikaatori dump.

Kasutus: inspect_cu_clusters.py SEGID...  voi --file <jsonl rea segid>
Prindib iga parima reegli kohta acc/level, lipud, D-kriteeriumid (mitte-pass),
acceptance-detaili (pohjused) ja deontic/modaalsuse.
"""
import json
import os
import sys

os.environ['RULE_EXTRACTOR_ENABLE_SOFT'] = '1'
os.environ['RULE_EXTRACTOR_KEEP_DUPLICATES'] = '1'

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)

ACC_RANK = {'accepted': 0, 'review': 1, 'rejected': 2}
LEVEL_RANK = {'low': 0, 'medium': 1, 'high': 2}


def main():
    args = sys.argv[1:]
    idx_mode = args and args[0] == '--idx'
    if idx_mode:
        wanted = {int(a) for a in args[1:]}
    else:
        segids = set(args)
    import rule_extractor as rx
    from deterministic_rule_risk import assess_rule_risk, finalize_risk

    rows = {}
    order = []
    with open(os.path.join(BASE, 'out', 'condunres_targets.jsonl'),
              encoding='utf-8') as f:
        idx = -1
        for line in f:
            r = json.loads(line)
            if r['origin'] != 'high517':
                continue
            idx += 1
            if idx_mode and idx in wanted:
                rows[str(idx)] = r
                order.append(str(idx))
            elif not idx_mode and r['segment_id'] in segids:
                key = r['segment_id'] + f'#{idx}'
                rows[key] = r
                order.append(key)
    for seg in order:
        r = rows[seg]
        sent = r['source_sentence']
        print(f'\n### {seg} (old {r["old_method"]}/{r["old_acceptance"]})')
        print(f'SRC: {sent[:260]}')
        print(f'OLD: {str(r["old_rule_text"])[:200]}')
        try:
            rules, _ = rx.process_row(sent)
        except Exception as exc:  # noqa: BLE001
            print(f'  ERROR: {exc}')
            continue
        for j, cand in enumerate(rules, 1):
            risk = assess_rule_risk(
                cand.get('source_sentence') or '',
                cand.get('rule_text') or '',
                rx._build_deontic(cand), cand.get('annotation'),
                cand.get('method') or '')
            m = risk.get('metrics') or {}
            acc = m.get('deterministic_acceptance_status') or 'unknown'
            level = finalize_risk(risk.get('flags') or [], m)['risk_level']
            print(f'  rule#{j} [{acc}/{level}] method={cand.get("method")}')
            print(f'    RT: {str(cand.get("rule_text"))[:220]}')
            print(f'    flags: {sorted(risk.get("flags") or [])}')
            comp = risk.get('comparison') or {}
            print(f'    comp.status={comp.get("status")} '
                  f'fail={comp.get("failures")} unres={comp.get("unresolved")}')
            accd = comp.get('deterministic_acceptance') or {}
            print(f'    acceptance: {accd.get("status")} '
                  f'reasons={json.dumps(accd.get("reasons") or accd.get("detail") or {}, ensure_ascii=False)[:400]}')
            for key, val in ((accd.get('criteria') or {}).items()):
                if val.get('status') not in (None, 'pass'):
                    print(f'      {key}={val["status"]}: '
                          f'{str(val.get("evidence"))[:200]}')
            deon = cand.get('deontic') or rx._build_deontic(cand)
            print(f'    deontic: modal={deon.get("modal_type")} agent='
                  f'{str(deon.get("agent"))[:60]} action={str(deon.get("action"))[:80]}')
            print(f'    metrics: modality={m.get("source_modality") or m.get("modality")} '
                  f'bearer={m.get("norm_bearer_status")} '
                  f'normclause={m.get("normative_clause_status")} '
                  f'passive_bearer={m.get("passive_bearer_status")}')


if __name__ == '__main__':
    main()
