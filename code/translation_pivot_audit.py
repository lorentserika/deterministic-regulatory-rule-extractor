"""Translation-pivot audit pilot for semantic alignment.

Uses the local Ollama model only to produce parallel Estonian texts. The
result is a diagnostic bridge, not a correctness verdict. Protected markers
are checked separately so translation cannot silently change modality, negation,
numbers, or condition markers.
"""
from collections import Counter
from datetime import datetime
import json
import re
from pathlib import Path

import requests
from openpyxl import load_workbook
from openpyxl.styles import Alignment, Font, PatternFill

ROOT = Path(__file__).resolve().parent
INPUT = sorted((ROOT / 'out_verify').glob('cascade_deterministic_manual_review_semantic_*.xlsx'))[-1]
MODEL = 'qwen3:8b'
BATCH = 1
MAX_SOURCE = 900
MARKERS = re.compile(r"\b(?:must|shall|may|should|can|could|might|will|would|not|never|unless|only if|if|else|required to)\b|\d+(?:[.,]\d+)?%?", re.I)
WORD = re.compile(r"[a-zA-Zäöüõšž]+", re.I)
SENTENCE = re.compile(r"(?<=[.!?])\s+|\n+")


def marker_classes(text, language='en'):
    value = str(text or '').casefold()
    result = set()
    if language == 'en':
        if re.search(r'\b(must|shall|required to|need to)\b', value): result.add('obligation')
        if re.search(r'\b(may|can)\b', value): result.add('permission')
        if re.search(r'\b(should|recommended)\b', value): result.add('recommendation')
        if re.search(r'\b(not|never|no)\b', value): result.add('negation')
        if re.search(r'\b(if|unless|only if|else)\b', value): result.add('condition')
    else:
        if re.search(r'\b(peab|tuleb|kohustatud|nõutud)\w*\b', value): result.add('obligation')
        if re.search(r'\b(võib|tohib)\w*\b', value): result.add('permission')
        if re.search(r'\b(peaks|soovitatav)\w*\b', value): result.add('recommendation')
        if re.search(r'\b(ei|mitte|ära|pole)\w*\b', value): result.add('negation')
        if re.search(r'\b(kui|välja arvatud|muidu)\b', value): result.add('condition')
    if re.search(r'\d+(?:[.,]\d+)?%?', value): result.add('number')
    return result


def words(text):
    return {x.casefold() for x in WORD.findall(str(text or '')) if len(x) > 2}


def content_words(text):
    return {x.casefold() for x in re.findall(r"[a-zA-Z0-9']+", str(text or ''))
            if len(x) >= 3 and x.casefold() not in {'the','and','for','with','that','this','from','into','are','must','may','should','then','when','will','you'}}


def best_passage(rule, source):
    sentences = [x.strip() for x in SENTENCE.split(str(source or '')) if x.strip()]
    if not sentences:
        return str(source or '')[:MAX_SOURCE]
    rw = content_words(rule)
    scored = sorted(((len(rw & content_words(s)), i) for i, s in enumerate(sentences)), reverse=True)
    _, index = scored[0]
    passage = sentences[index]
    if index and len(rw & content_words(sentences[index-1] + ' ' + passage)) > len(rw & content_words(passage)):
        passage = sentences[index-1] + ' ' + passage
    if index + 1 < len(sentences) and len(rw & content_words(passage + ' ' + sentences[index+1])) > len(rw & content_words(passage)):
        passage += ' ' + sentences[index+1]
    return passage[:MAX_SOURCE]


def ask(items):
    prompt = ('Translate each English SOURCE and RULE into Estonian. Preserve legal meaning exactly, '
              'including modality, negation, numbers, conditions, agents and actions. '
              'Return JSON only: {"items":[{"id":"...","source_et":"...","rule_et":"..."}]}.\n\n')
    for item in items:
        prompt += f"ID: {item['id']}\nSOURCE: {item['source']}\nRULE: {item['rule']}\n\n"
    response = requests.post('http://localhost:11434/api/generate', json={
        'model': MODEL, 'prompt': prompt, 'stream': False, 'format': 'json',
        'options': {'temperature': 0, 'seed': 20260923},
    }, timeout=90)
    response.raise_for_status()
    body = response.json().get('response', '{}')
    data = json.loads(body)
    result = {}
    for index, item in enumerate(data.get('items', [])):
        if not isinstance(item, dict):
            continue
        item_id = item.get('id')
        if not item_id and index < len(items):
            item_id = items[index]['id']
        if item_id:
            item['id'] = str(item_id)
            result[str(item_id)] = item
    return result


def main():
    book = load_workbook(INPUT)
    ws = book['Ülevaatus_1809']
    h = {c.value: c.column for c in ws[1]}
    names = ['translation_source_et', 'translation_rule_et', 'translation_word_overlap',
             'translation_marker_preservation', 'translation_status', 'translation_note']
    start = ws.max_column + 1
    for i, name in enumerate(names, start):
        ws.cell(1, i, name); ws.cell(1, i)._style = ws.cell(1, 1)._style
    rows = []
    for row in range(2, ws.max_row + 1):
        rule = str(ws.cell(row, h['llm_rule']).value or '')
        source = str(ws.cell(row, h['lähtesegment']).value or ws.cell(row, h['lähtelause_automaatne']).value or '')
        source = best_passage(rule, source)
        if not rule or not source: continue
        # deterministic sample: prioritize high semantic-audit rows, then stable ID order
        priority = str(ws.cell(row, h.get('semantic_audit_priority', 0)).value or '') if h.get('semantic_audit_priority') else ''
        rows.append((0 if priority == 'high' else 1, str(ws.cell(row, h['rule_id']).value), row, source[:MAX_SOURCE], rule[:1800]))
    rows.sort(key=lambda x: (x[0], x[1]))
    limit = min(20, len(rows))
    selected = rows[:limit]
    cache = ROOT / 'out_verify/translation_pivot_cache_v2.jsonl'
    done = {}
    if cache.exists():
        for line in cache.read_text(encoding='utf8').splitlines():
            x = json.loads(line); done[x['id']] = x
    pending = [x for x in selected if x[1] not in done or done[x[1]].get('error') or not done[x[1]].get('source_et')]
    print(f'Input={INPUT.name}; selected={limit}; cached={len(done)}; pending={len(pending)}')
    for offset in range(0, len(pending), BATCH):
        batch = pending[offset:offset+BATCH]
        try:
            result = ask([{'id': x[1], 'source': x[3], 'rule': x[4]} for x in batch])
        except Exception as exc:
            print(f'batch failed: {type(exc).__name__}: {exc}', flush=True)
            result = {}
        with cache.open('a', encoding='utf8') as stream:
            for item in batch:
                value = result.get(item[1])
                if not value:
                    value = {'id': item[1], 'error': 'model omitted item'}
                value.update(source_en=item[3], rule_en=item[4])
                stream.write(json.dumps(value, ensure_ascii=False) + '\n')
                done[item[1]] = value
        print(f'completed {min(offset+BATCH,len(pending))}/{len(pending)}', flush=True)
    stats = Counter()
    for _, rid, row, source, rule in selected:
        x = done.get(rid, {'error': 'missing cache'})
        source_et, rule_et = x.get('source_et',''), x.get('rule_et','')
        overlap = (len(words(source_et) & words(rule_et)) / max(1, len(words(rule_et)))) if source_et and rule_et else 0
        missing_markers = sorted(marker_classes(source) - marker_classes(source_et, 'et'))
        missing_rule_markers = sorted(marker_classes(rule) - marker_classes(rule_et, 'et'))
        markers = '; '.join(['source_missing:'+','.join(missing_markers) if missing_markers else '',
                              'rule_missing:'+','.join(missing_rule_markers) if missing_rule_markers else '']).strip('; ')
        status = 'translation_error' if x.get('error') else ('review' if markers else ('high_overlap' if overlap >= .45 else 'low_overlap'))
        note = 'Translation is a semantic bridge only; inspect modality, negation, numbers and roles manually.'
        values = [source_et, rule_et, round(overlap, 3), 'preserved' if not markers else 'changed', status, markers + ('; ' if markers else '') + note]
        for i, value in enumerate(values, start):
            ws.cell(row, i, value).alignment = Alignment(wrap_text=True, vertical='top')
        stats[status] += 1
    for c in ws[1]:
        c.font = Font(bold=True, color='FFFFFF'); c.fill = PatternFill('solid', fgColor='305496')
    ws.auto_filter.ref = ws.dimensions; ws.freeze_panes = 'E2'
    for i in range(start, start+len(names)): ws.column_dimensions[ws.cell(1,i).column_letter].width = 50
    out = INPUT.with_name('cascade_deterministic_manual_review_translation_pilot_' + datetime.now().strftime('%Y%m%d_%H%M%S') + '.xlsx')
    book.save(out)
    print(out); print(dict(stats)); print('cache',cache)


if __name__ == '__main__': main()
