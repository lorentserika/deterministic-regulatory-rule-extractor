# -*- coding: utf-8 -*-
"""crest_eval.py — CREST-korpuse (kliinilised ravijuhendid) valideerimine.

Faasid:
  1. XML → paragrahvid (guideline_id, label, norm, klass, tekst).
     Klass: 'annotated' (recommendation-atribuut, norm schemes.xml-ist),
     'negative' (label in NEG_LABELS voi norm='inconclusive'),
     'unannotated' (paragrahv ilma recommendation-atribuudita).
  2. Lause poolitus rx.nlp + process_row iga lause kohta.
  3. Risk: assess_rule_risk + finalize_risk iga reegli kohta.
  4. Metrikad + valjundid out/crest_eval.jsonl ja out/crest_eval_summary.json.

Kasutus:
  RULE_EXTRACTOR_GPU=1 .venv/Scripts/python.exe -X utf8 crest_eval.py [limit]
"""
import json
import os
import re
import sys
import time
import xml.etree.ElementTree as ET
from collections import Counter, defaultdict

os.environ['RULE_EXTRACTOR_ENABLE_SOFT'] = '1'
os.environ['RULE_EXTRACTOR_KEEP_DUPLICATES'] = '1'

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)

XML_DIR = os.path.join(BASE, 'crest', 'crest', 'xml')
SCHEMES = os.path.join(BASE, 'crest', 'crest', 'schemes.xml')
OUT_ROWS = os.environ.get(
    'CREST_EVAL_ROWS', os.path.join(BASE, 'out', 'crest_eval.jsonl'))
OUT_SUMMARY = os.environ.get(
    'CREST_EVAL_SUMMARY', os.path.join(BASE, 'out', 'crest_eval_summary.json'))

NEG_LABELS = {'no recommendation', 'further research needed',
              'insufficient evidence'}
NON_STRUCTURED_METHODS = {'hint_fallback', 'conditional_unresolved'}

ACC_RANK = {'accepted': 0, 'review': 1, 'rejected': 2}
LEVEL_RANK = {'low': 0, 'medium': 1, 'high': 2}

# Meie valjundi tugevus-klassid: modal_type/method → strength bucket.
STRENGTH_MAP = {
    'obligation': 'obligation',
    'prohibition': 'obligation',
    'exemption': 'soft',
    'permission': 'soft',
    'recommendation': 'soft',
}


def load_schemes():
    root = ET.parse(SCHEMES).getroot()
    schemes = {}
    for s in root.iter('scheme'):
        schemes[s.get('id')] = {
            g.get('label'): g.get('norm') for g in s.iter('grade')
        }
    return schemes


def clean_para_text(elem):
    """Liida inline-siltide tekst ilma tühikuid lisamata, normalizeeri ws."""
    text = ''.join(elem.itertext())
    return re.sub(r'\s+', ' ', text).strip()


def extract_paragraphs(schemes):
    paragraphs = []
    for path in sorted(
            f for f in os.listdir(XML_DIR)
            if f.endswith('.xml') and not f.startswith('._')):
        root = ET.parse(os.path.join(XML_DIR, path)).getroot()
        gid = root.get('id')
        label2norm = schemes.get(root.get('scheme'), {})
        for i, p in enumerate(root.iter('p')):
            label = p.get('recommendation')
            text = clean_para_text(p)
            if not text:
                continue
            if label is None:
                para_class = 'unannotated'
                norm = None
            else:
                norm = label2norm.get(label)
                if label in NEG_LABELS or norm == 'inconclusive':
                    para_class = 'negative'
                else:
                    para_class = 'annotated'
            paragraphs.append({
                'guideline_id': gid,
                'para_index': i,
                'label': label,
                'norm': norm,
                'para_class': para_class,
                'text': text,
            })
    return paragraphs


def strength_of(rule):
    method = str(rule.get('method') or '')
    modal_type = str(rule.get('modal_type') or '').casefold()
    if method in {'modalless_obligation', 'operational_signal'}:
        return 'obligation'
    if method == 'soft_modal' or rule.get('soft_modal'):
        return 'soft'
    return STRENGTH_MAP.get(modal_type, 'other')


def main():
    limit = int(sys.argv[1]) if len(sys.argv) > 1 else 0
    schemes = load_schemes()
    paragraphs = extract_paragraphs(schemes)
    print(f'paragrahve: {len(paragraphs)} '
          f'(annotated {sum(1 for p in paragraphs if p["para_class"] == "annotated")}, '
          f'negative {sum(1 for p in paragraphs if p["para_class"] == "negative")}, '
          f'unannotated {sum(1 for p in paragraphs if p["para_class"] == "unannotated")})',
          flush=True)

    import rule_extractor as rx
    from deterministic_rule_risk import assess_rule_risk, finalize_risk

    t0 = time.time()
    n_sent = 0
    with open(OUT_ROWS, 'w', encoding='utf-8') as out:
        for p in paragraphs:
            try:
                doc = rx.nlp(p['text'])
                sentences = [s.text.strip() for s in doc.sents
                             if s.text.strip()]
            except Exception:  # noqa: BLE001
                sentences = [p['text']]
            for sent_idx, sent in enumerate(sentences):
                n_sent += 1
                rec = {
                    'guideline_id': p['guideline_id'],
                    'para_index': p['para_index'],
                    'sent_index': sent_idx,
                    'label': p['label'],
                    'norm': p['norm'],
                    'para_class': p['para_class'],
                    'sentence': sent,
                }
                if limit and n_sent > limit:
                    break
                if len(sent) < 20:
                    rec['n_rules'] = 0
                    rec['structured'] = False
                    rec['skipped_short'] = True
                    out.write(json.dumps(rec, ensure_ascii=False) + '\n')
                    continue
                try:
                    rules, _ = rx.process_row(sent)
                except Exception as exc:  # noqa: BLE001
                    rec['error'] = f'{type(exc).__name__}: {exc}'
                    rules = []
                rule_recs = []
                best = None
                best_key = (9, 9)
                for cand in rules:
                    method = cand.get('method') or ''
                    structured = method not in NON_STRUCTURED_METHODS
                    rr = {
                        'method': method,
                        'modal_type': cand.get('modal_type') or '',
                        'rule_class': cand.get('rule_class') or '',
                        'rule_text': cand.get('rule_text') or '',
                        'structured': structured,
                        'strength': strength_of(cand),
                    }
                    if structured:
                        try:
                            risk = assess_rule_risk(
                                cand.get('source_sentence') or '',
                                cand.get('rule_text') or '',
                                rx._build_deontic(cand),
                                cand.get('annotation'), method)
                            m = risk.get('metrics') or {}
                            rr['acceptance'] = m.get(
                                'deterministic_acceptance_status') or ''
                            rr['risk_level'] = finalize_risk(
                                risk.get('flags') or [], m)['risk_level']
                            rr['flags'] = sorted(
                                f for f in (risk.get('flags') or [])
                                if not f.startswith(
                                    'deterministic_acceptance'))
                        except Exception as exc:  # noqa: BLE001
                            rr['risk_error'] = type(exc).__name__
                        key = (ACC_RANK.get(rr.get('acceptance'), 3),
                               LEVEL_RANK.get(rr.get('risk_level'), 3))
                        if key < best_key:
                            best_key = key
                            best = rr
                    rule_recs.append(rr)
                rec['n_rules'] = len(rules)
                rec['structured'] = bool(
                    best is not None or any(
                        r['structured'] for r in rule_recs))
                if best is not None:
                    rec['best'] = best
                elif rule_recs:
                    rec['best_unstructured_method'] = rule_recs[0]['method']
                out.write(json.dumps(rec, ensure_ascii=False) + '\n')
            if limit and n_sent > limit:
                break
            if n_sent and n_sent % 1000 < 20:
                el = time.time() - t0
                print(f'{n_sent} lauset, {el/60:.1f} min', flush=True)
    print(f'valmis: {n_sent} lauset, {(time.time()-t0)/60:.1f} min',
          flush=True)


if __name__ == '__main__':
    main()
