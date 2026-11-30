# -*- coding: utf-8 -*-
"""finalize_healed_sql.py — Faas 3 lopetus: healed-reeglite saagi mootmine,
segment_healing_log kirje sisestus ja SQL-verifikatsioon.

Eeldab: extract_healed.py on lppenud (out/segments_healed_rules.jsonl).
Käivitamine: .venv/Scripts/python.exe -X utf8 finalize_healed_sql.py
"""
import datetime
import json
import os
import re
import sqlite3
import sys

BASE = os.path.dirname(os.path.abspath(__file__))
TOK_RX = re.compile(r"[a-zA-Z0-9]+(?:['’][a-zA-Z]+)?")


def nt(t):
    return ' '.join(m.group(0).lower() for m in TOK_RX.finditer(t or ''))


def main():
    rules_path = os.path.join(BASE, 'out', 'segments_healed_rules.jsonl')
    rules = [json.loads(l) for l in open(rules_path, encoding='utf-8')]
    print(f'healed reegleid: {len(rules)}')

    old_raw = {}
    for l in open(os.path.join(BASE, 'out', 'segments.jsonl'), encoding='utf-8'):
        r = json.loads(l)
        old_raw[r['segment_id']] = r['text']

    # mitu reeglit on PIIRI-ülesed: source_sentence ei mahku kummassegi
    # vana komponenti, aga mahub healed teksti = parandusega tekkinud saak
    spanning = []
    no_span = 0
    for r in rules:
        ss = r.get('source_sentence') or ''
        nss = nt(ss)
        if not nss:
            continue
        a, b = r['old_segment_ids']
        na, nb = nt(old_raw.get(a, '')), nt(old_raw.get(b, ''))
        if nss in na or nss in nb:
            no_span += 1
        else:
            spanning.append(r)
    print(f'piiri-ülesed (uued) reeglid: {len(spanning)} | '
          f'vana teksti sees: {no_span}')

    # normi-kandvad piiril: source_sentence sisaldab modaali
    MOD = re.compile(r'\b(must|shall|should|may|required|prohibited|permit|'
                     r'allow|never|always)\b', re.I)
    n_norm = sum(1 for r in spanning if MOD.search(r['source_sentence'] or ''))
    print(f'neist modaal-signaaliga: {n_norm}')

    # diff-statistika
    diff = json.load(open(os.path.join(BASE, 'out', 'segments_healing_diff.json'),
                          encoding='utf-8'))

    # ── SQL: provenance-kirje ────────────────────────────────────────────
    con = sqlite3.connect(os.path.join(BASE, 'rules.sqlite'))
    con.execute(
        'INSERT INTO segment_healing_log (run_tag, created_at, '
        'input_segments, healed_count, heal_mid_word, heal_mid_sentence, '
        'skipped_unverified, rules_extracted, map_path, '
        'healed_segments_path, healed_rules_path, code_fix, notes) '
        'VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)',
        ('heal_20261019', datetime.datetime.now().isoformat(timespec='seconds'),
         diff['input_segments'], diff['healed_new'], diff['heal_mid_word'],
         diff['heal_mid_sentence'], diff['skipped_unverified'], len(rules),
         'out/segments_healing_map.jsonl', 'out/segments_healed.jsonl',
         'out/segments_healed_rules.jsonl',
         'make_manifest.py split_heading_and_instruction v2: '
         'word-boundary + case-sensitive markerid; legacy='
         'MAKE_MANIFEST_LEGACY_SPLIT=1',
         f'boundary-spanning rules: {len(spanning)} (modal-signaal: {n_norm}); '
         f'vanad id-d sailid, superseded-staatus; rules.sqlite backup: '
         f'rules.sqlite.bak_20261019'))
    con.commit()

    # ── SQL-verifikatsioon ───────────────────────────────────────────────
    ids = {r[0] for r in con.execute('SELECT id FROM rules')}
    problems = []
    for (name,) in con.execute("SELECT name FROM sqlite_master WHERE type='table'"):
        cols = [c[1] for c in con.execute(f'PRAGMA table_info({name})')]
        for fk in ('rule_id', 'rules_id', 'source_rule_id'):
            if fk in cols:
                refs = {r[0] for r in
                        con.execute(f'SELECT DISTINCT {fk} FROM {name}')}
                orph = refs - ids
                if orph and name != 'segment_healing_log':
                    # source_rule_id voib viidata ka vabale reegli-ruumile;
                    # logi, aga kontrolli
                    problems.append((name, fk, len(orph), sorted(orph)[:5]))
    n_rules_sql = con.execute('SELECT COUNT(*) FROM rules').fetchone()[0]
    log_row = con.execute(
        'SELECT run_tag, healed_count, rules_extracted FROM '
        'segment_healing_log ORDER BY id DESC LIMIT 1').fetchone()
    print(f'SQL rules-ridu: {n_rules_sql} (oodatud 1 — sintteetiline demo)')
    print(f'segment_healing_log viimane kirje: {log_row}')
    print(f'orphaned-viited: {problems if problems else "PUUDUVAD"}')

    # duplikaat-kontroll: rules-tabel ei tohi sisaldada superseded-segmentide
    # reegleid — rules-is pole segment_id veergu ja on 1 sintteetiline rida
    assert n_rules_sql == 1, 'rules-tabelis on ootamatuid ridu!'
    ok = not problems and log_row is not None
    print('VERIFIKATSIOON:', 'OK' if ok else 'PROBLEEMID')

    out = {
        'healed_rules_total': len(rules),
        'boundary_spanning_rules': len(spanning),
        'boundary_spanning_with_modal': n_norm,
        'rules_within_old_text': no_span,
        'sql_rules_rows': n_rules_sql,
        'sql_orphan_problems': problems,
        'healing_log_row': log_row,
        'spanning_samples': [
            {'segment_id': r['segment_id'], 'old': r['old_segment_ids'],
             'source_sentence': (r['source_sentence'] or '')[:160],
             'rule_text': (r['rule_text'] or '')[:160]}
            for r in spanning[:15]],
    }
    op = os.path.join(BASE, 'out', 'segments_healed_postcheck.json')
    json.dump(out, open(op, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    print(f'KIRJUTATUD {op}')


if __name__ == '__main__':
    sys.exit(main())
