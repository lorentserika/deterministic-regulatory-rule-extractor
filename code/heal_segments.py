# -*- coding: utf-8 -*-
"""heal_segments.py — parandab make_manifest v1 `split_heading_and_instruction`
vea (marker otsiti UPPER-case tekstist ilma sõnapiirieta -> sõna/lause keskelt
poolitused, nt "ident|ifier", "...data|unless...") olemasoleva
out/segments.jsonl peal, ILMA vanu segment_id-sid rikkumata.

Põhimõte (kasutaja direktiiv 2026-10):
  - mitte-katkised segmendid: bait-identne koopia, SAMA id, status='active'
  - katkised paarid (A,B): A ja B jäävad faili status='superseded' +
    superseded_by viit; nende asemel lisatakse ÜHENDATUD originaal-kuju
    UUE id-ga DOC2026_01:H###### (status='active', heals=[A,B])
  - iga ühendus VERIFITSEERITAKSE crawl-algteksti (kogu_tekst.txt) vastu:
    * sõna keskelt: A viimane token + B esimene token ILMA tühikuta esineb
      algtekstis  -> joiner ''
    * lause keskelt: A-saba + ' ' + B-pea esineb algtekstis -> joiner ' '
    * ei verifitseeru -> EI ühendata (logitakse skipped-loendi)

Väljundid:
  out/segments_healed.jsonl      — täiskorpus (active + superseded + healed)
  out/segments_healing_map.jsonl — mapping iga paranduse kohta
  out/segments_healing_diff.json — diff-statistika + bait-identsuse tõestus

Käivitamine: .venv/Scripts/python.exe -X utf8 heal_segments.py
"""
import hashlib
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
IN_SEGMENTS = os.path.join(ROOT, 'out', 'segments.jsonl')
CRAWL = os.path.join(ROOT, 'kogu_tekst.txt')
OUT_HEALED = os.path.join(ROOT, 'out', 'segments_healed.jsonl')
OUT_MAP = os.path.join(ROOT, 'out', 'segments_healing_map.jsonl')
OUT_DIFF = os.path.join(ROOT, 'out', 'segments_healing_diff.json')

TOK_RX = re.compile(r"[a-zA-Z0-9]+(?:['’][a-zA-Z]+)?")


def norm_tokens(text):
    """Alnum-tokenite join — tühikud/kirjavahemärgid ei mõuta võrdlust."""
    return ' '.join(m.group(0).lower() for m in TOK_RX.finditer(text))


def sha1_text(s):
    return 'sha1:' + hashlib.sha1(s.encode('utf-8')).hexdigest()


def main():
    old_rows = []
    with open(IN_SEGMENTS, encoding='utf-8') as f:
        for line in f:
            old_rows.append(json.loads(line))
    print(f'vanad segmendid: {len(old_rows)}', flush=True)

    crawl = open(CRAWL, encoding='utf-8').read()
    crawl_ws = re.sub(r'\s+', ' ', crawl)
    print('crawl algtekst loetud; tokeniseerin...', flush=True)
    crawl_norm = norm_tokens(crawl)
    print(f'crawl norm-pikkus: {len(crawl_norm)}', flush=True)

    # ── kandidaat-paarid + verifikatsioon algteksti vastu ────────────────
    heals = []          # (idx_a, idx_b, joiner, heal_type)
    skipped = []        # (sid_a, sid_b, pohjus)
    used = set()
    for i in range(1, len(old_rows)):
        if (i - 1) in used or i in used:
            continue
        A, B = old_rows[i - 1], old_rows[i]
        if A['doc_id'] != B['doc_id']:
            continue
        pt, ct = A['text'].strip(), B['text'].strip()
        if not pt or not ct:
            continue
        c0 = ct[0]
        starts_lower = c0.islower() or (
            not c0.isalpha() and len(ct) > 1 and ct[1].islower())
        if not starts_lower:
            continue
        # verifikatsioon 1: sõna keskelt — piir-KONTEKST (saba+pea ilma
        # tühikuta) peab esinema algtekstis; pelk token+token test andis
        # false-positivi ("as"+"if" -> "asif" leidub mujal tekstis)
        joiner = None
        pa = re.sub(r'\s+', ' ', pt)[-25:]
        pb = re.sub(r'\s+', ' ', ct)[:25]
        if (pa + pb) in crawl_ws:
            joiner = ''
        # verifikatsioon 2: lause keskelt (saba + tühik + pea algtekstis)
        if joiner is None and (pa + ' ' + pb) in crawl_ws:
            joiner = ' '
        if joiner is None:
            skipped.append({'a': A['segment_id'], 'b': B['segment_id'],
                            'a_tail': pt[-50:], 'b_head': ct[:50],
                            'reason': 'not_verified_in_crawl'})
            continue
        heals.append({'ia': i - 1, 'ib': i, 'joiner': joiner,
                      'type': 'mid_word' if joiner == '' else 'mid_sentence'})
        used.add(i - 1)
        used.add(i)
        if len(heals) % 500 == 0:
            print(f'  ... {len(heals)} parandust (rida {i})', flush=True)

    n_mw = sum(1 for h in heals if h['type'] == 'mid_word')
    print(f'parandus-paare: {len(heals)} (sõna keskelt {n_mw}, '
          f'lause keskelt {len(heals) - n_mw}); skip: {len(skipped)}',
          flush=True)

    # ── healed-korpuse ehitus ────────────────────────────────────────────
    heal_by_idx = {}
    for h in heals:
        heal_by_idx[h['ia']] = h
        heal_by_idx[h['ib']] = h

    new_rows = []
    mapping = []
    h_count = 0
    full_norm_fail = []
    i = 0
    while i < len(old_rows):
        row = dict(old_rows[i])
        h = heal_by_idx.get(i)
        if h is None:
            row['status'] = 'active'
            new_rows.append(row)
            i += 1
            continue
        if i == h['ia']:
            A, B = old_rows[h['ia']], old_rows[h['ib']]
            joined = A['text'].strip() + h['joiner'] + B['text'].strip()
            hid = f"{A['doc_id']}:H{h_count:06d}"
            h_count += 1
            # täisteksti token-taseme tõestus algteksti vastu
            if norm_tokens(joined) not in crawl_norm:
                full_norm_fail.append(hid)
            ra = dict(A)
            ra['status'] = 'superseded'
            ra['superseded_by'] = [hid]
            new_rows.append(ra)
            rb = dict(B)
            rb['status'] = 'superseded'
            rb['superseded_by'] = [hid]
            new_rows.append(rb)
            healed = {
                'doc_id': A['doc_id'],
                'segment_index': A['segment_index'],
                'segment_id': hid,
                'segment_hash': sha1_text(joined.strip()),
                'segment_type': A.get('segment_type', 'paragraph'),
                'char_start': A.get('char_start'),
                'char_end': B.get('char_end'),
                'line_start': A.get('line_start'),
                'line_end': B.get('line_end'),
                'excerpt': joined.strip().replace('\n', ' ')[:200],
                'text_len': len(joined),
                'text': joined,
                'status': 'active',
                'heals': [A['segment_id'], B['segment_id']],
                'heal_type': h['type'],
                'inserted_after': B['segment_id'],
            }
            new_rows.append(healed)
            mapping.append({
                'old_ids': [A['segment_id'], B['segment_id']],
                'new_id': hid,
                'heal_type': h['type'],
                'joiner': h['joiner'],
                'old_hashes': [A['segment_hash'], B['segment_hash']],
                'new_hash': healed['segment_hash'],
                'verified_against': os.path.basename(CRAWL),
            })
            i += 2
        else:
            # h['ib'] ilma ia-ta ei tohi juhtuda (used-tagab), aga kaitse
            row['status'] = 'active'
            new_rows.append(row)
            i += 1

    # ── diff + bait-identsuse tõestus ────────────────────────────────────
    old_by_id = {r['segment_id']: r for r in old_rows}
    n_unchanged = n_changed = n_new = 0
    byte_fail = []
    for r in new_rows:
        sid = r['segment_id']
        if sid.startswith(f"{r['doc_id']}:H"):
            n_new += 1
            continue
        o = old_by_id.get(sid)
        if r.get('status') == 'active':
            n_unchanged += 1
            if o is None or o['text'].encode('utf-8') != r['text'].encode('utf-8'):
                byte_fail.append(sid)
        else:
            n_changed += 1

    diff = {
        'input_segments': len(old_rows),
        'output_rows': len(new_rows),
        'unchanged_active': n_unchanged,
        'superseded_old': n_changed,
        'healed_new': n_new,
        'heal_mid_word': n_mw,
        'heal_mid_sentence': len(heals) - n_mw,
        'skipped_unverified': len(skipped),
        'byte_identity_failures': byte_fail,
        'full_text_token_verify_failures': full_norm_fail,
        'old_ids_preserved': all(
            sid in old_by_id for r in new_rows
            for sid in [r['segment_id']] if ':H' not in r['segment_id']),
        'all_old_ids_present': all(
            sid in {r['segment_id'] for r in new_rows} for sid in old_by_id),
    }
    print(json.dumps({k: v for k, v in diff.items()
                      if not isinstance(v, list)}, ensure_ascii=False, indent=1))
    print(f'byte_identity_failures: {len(byte_fail)} | '
          f'token_verify_failures: {len(full_norm_fail)}', flush=True)

    with open(OUT_HEALED, 'w', encoding='utf-8') as f:
        for r in new_rows:
            f.write(json.dumps(r, ensure_ascii=False) + '\n')
    with open(OUT_MAP, 'w', encoding='utf-8') as f:
        for m in mapping:
            f.write(json.dumps(m, ensure_ascii=False) + '\n')
    diff['skipped_detail'] = skipped
    with open(OUT_DIFF, 'w', encoding='utf-8') as f:
        json.dump(diff, f, ensure_ascii=False, indent=1)
    print(f'KIRJUTATUD {OUT_HEALED}\nKIRJUTATUD {OUT_MAP}\n'
          f'KIRJUTATUD {OUT_DIFF}')


if __name__ == '__main__':
    sys.exit(main())
