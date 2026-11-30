"""Resume diagnostic assessment of the 451 previously unassessed sample rows.

Original audits and frozen modules are never overwritten. Missing modality is
not invented; fallback decomposition is explicitly partial, not a semantic pass.
"""
from __future__ import annotations
import argparse
from copy import deepcopy
from functools import lru_cache
import hashlib
import json
import os
import re
from pathlib import Path
import sys
import tempfile
import traceback

ROOT = Path(__file__).resolve().parent
SNAPSHOT = ROOT / 'analysis/precision_v2/baseline/pre_stage0_source/source_snapshot'
OUT = ROOT / 'out_verify/cascade_unassessed_recheck'


def rendered_rule_payloads(rule_text):
    """Same IF/THEN/ELSE grammar for all keyword cases; all groups exist."""
    value = str(rule_text or '').strip()
    pattern = (r'^\s*IF\s+(?P<condition>.*?)\s+THEN\s+'
               r'(?P<action>.*?)(?:\s+ELSE\s+(?P<else_action>.*))?$')
    # Uppercase canonical delimiters take precedence over prose "then/else".
    match = re.match(pattern, value, re.DOTALL)
    if not match:
        match = re.match(pattern, value, re.IGNORECASE | re.DOTALL)
    if match:
        return {**{key: str(match.group(key) or '').strip()
                   for key in ('condition', 'action', 'else_action')}, 'full': value}
    return {'condition': '', 'action': value, 'else_action': '', 'full': value}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--errors-only', action='store_true')
    ap.add_argument('--limit', type=int, default=0)
    args = ap.parse_args()
    OUT.mkdir(exist_ok=True)
    # No production database can be opened, even by an import side effect.
    sandbox = Path(tempfile.mkdtemp(prefix='cascade_recheck_'))
    os.environ['RULE_EXTRACTOR_SQLITE_PATH'] = str(sandbox / 'sandbox.sqlite')
    from build_cascade_manual_review import read, DET, LLM
    import build_cascade_deterministic_review as old
    sys.path.insert(0, str(SNAPSHOT))
    import spacy
    import torch
    torch.set_num_threads(2)
    import deterministic_rule_risk as risk_module
    import structured_semantics as semantics
    from deontic_lexicon import MODALS
    assert Path(risk_module.__file__).parent == SNAPSHOT
    assert Path(semantics.__file__).parent == SNAPSHOT
    # Narrow, explicit runtime patch: original frozen files remain untouched.
    risk_module._rendered_rule_payloads = rendered_rule_payloads
    # Diagnostic parsing does not use extraction's normative admission gate.
    old._explicit_action_is_normative = lambda *_: False
    patterns = sorted(((k, v) for k, v in MODALS.items() if v), key=lambda p: len(p[0]), reverse=True)
    _, previous = read(DET)
    _, inputs = read(LLM)
    source = {r['rule_id']: r for r in inputs}
    selected = [r for r in previous if r['koondstaatus'] not in {'accepted', 'review', 'rejected'}]
    assert len(selected) == 451
    if args.errors_only:
        selected = [r for r in selected if str(r['koondstaatus']).startswith('VIGA:')]
    if args.limit:
        selected = selected[:args.limit]
    cache = OUT / 'results.jsonl'
    manifest = {str(p.relative_to(ROOT)): hashlib.sha256(p.read_bytes()).hexdigest()
                for p in [Path(__file__), DET, LLM, *sorted(SNAPSHOT.glob('*.py'))]}
    fingerprint = hashlib.sha256(json.dumps(manifest, sort_keys=True).encode()).hexdigest()
    (OUT / 'provenance.json').write_text(json.dumps(manifest, indent=2), encoding='utf8')
    done = {}
    if cache.exists():
        for line in cache.read_text(encoding='utf8').splitlines():
            item = json.loads(line)
            if item['adapter_sha256'] == fingerprint and item['run_status'] != 'error':
                done[item['rule_id']] = item
    print(f'Loading parser; selected={len(selected)}, cached={len(done)}', flush=True)
    nlp = spacy.load('en_core_web_trf')

    @lru_cache(maxsize=8)
    def annotation(text):
        key = hashlib.sha256(('en_core_web_trf:' + str(nlp.meta.get('version')) + ':' + text).encode()).hexdigest()
        cached = OUT / ('annotation_' + key + '.json')
        if cached.exists():
            return json.loads(cached.read_text(encoding='utf8'))
        doc = nlp(text)
        result = [{'sentence': s.text, 'tokens': [
            {'text': t.text, 'lemma': t.lemma_, 'pos': t.pos_, 'tag': t.tag_,
             'dep': t.dep_, 'head': t.head.i-s.start, 'ent_type': t.ent_type_}
            for t in s]} for s in doc.sents]
        cached.write_text(json.dumps(result, ensure_ascii=False), encoding='utf8')
        return result

    for index, prior in enumerate(selected, 1):
        rid = prior['rule_id']
        if rid in done:
            continue
        s = source[rid]
        rule = s['judged_text'] or ''
        assert rule == prior['llm_rule']
        item = {'rule_id': rid, 'adapter_sha256': fingerprint,
                'old_status': prior['koondstaatus'], 'segment_id': s['segment_id'],
                'scope': 'full_audit_segment', 'segment_truncated': s.get('segment_truncated')}
        try:
            deontic, note = old.parse_llm_rule(rule, patterns)
            partial = deontic is None
            if partial:
                # Preserve THEN literally; do not mistake admission failure for
                # absence of a rule, and do not invent an obligation operator.
                match = old._IF_THEN.match(rule)
                condition, action = (match.group(1), match.group(2)) if match else ('', rule)
                els = old._ELSE.search(action)
                otherwise = els.group(1) if els else ''
                if els:
                    action = action[:els.start()]
                deontic = {k: {'text': v.strip(), 'annotation': []} for k, v in
                           [('condition', condition), ('action', action), ('agent', ''),
                            ('else_action', otherwise), ('modal', '')]}
                deontic.update(modal_type='', rule_type='normative', condition_keyword='if' if condition else '')
                note = 'Partial structural IF/THEN decomposition; agent and modality unresolved; normative status not assumed proven.'
            segment = s.get('segment_text') or ''
            if not segment.strip():
                raise ValueError('Missing source segment')
            groups = annotation(segment)
            enriched = semantics.enrich_deontic(deepcopy(deontic), groups, segment)
            method = 'deontic_modal' if not partial else 'operational_signal'
            risk = risk_module.assess_rule_risk(segment, rule, enriched, groups, method)
            item.update(run_status='partial' if partial else 'assessed', adapter_note=note,
                        method=method, components=deontic, risk=risk)
            if partial:
                item['limitations'] = 'D2 and D4 require human review: agent/operator unresolved. Raw D0-D4 and rejection are diagnostics only, not a verified verdict.'
        except Exception:
            item.update(run_status='error', traceback=traceback.format_exc())
        with cache.open('a', encoding='utf8') as stream:
            stream.write(json.dumps(item, ensure_ascii=False) + '\n')
        print(f'{index}/{len(selected)} {rid}: {item["run_status"]}', flush=True)
        if item['run_status'] == 'error':
            print(item['traceback'], flush=True)
    print('DONE', flush=True)


if __name__ == '__main__':
    main()
