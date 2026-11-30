"""Preserve colon-list spans and their explicitly stated coordination."""
from __future__ import annotations

import re


LABEL = re.compile(r"\((?P<label>\d{1,3}|[A-Za-z]|[ivxlcdmIVXLCDM]{2,6})\)")
END = re.compile(r"[.!?](?=\s|$)")
ABBREVIATIONS = {"u.s.c", "u.s", "c.f.r", "sec", "sub", "s", "e.g", "i.e", "etc"}


def sentence_end(text, start):
    for match in END.finditer(text, start):
        word = text[start:match.start()].split()[-1:] or ['']
        if word[0].strip('()').lower() not in ABBREVIATIONS:
            return match.end()
    return len(text)


def label_rank(label):
    if label.isdigit():
        return 0
    if label in {'i', 'v', 'x'} or re.fullmatch(r'[ivxlcdm]{2,}', label):
        return 3
    if label in {'I', 'V', 'X'} or re.fullmatch(r'[IVXLCDM]{2,}', label):
        return 4
    return 1 if label.islower() else 2


def eligible_label(text, match):
    prefix = text[:match.start()]
    stripped = prefix.rstrip()
    return (not stripped or stripped[-1] in ':;.' or '\n' in prefix[len(stripped):]
            or bool(re.search(r'\b(?:and|or)\s*$', stripped, re.I)))


def operator(items, lead):
    connectors = {item.get('connector') for item in items if item.get('connector')}
    if len(connectors) == 1:
        return next(iter(connectors))
    if len(connectors) > 1:
        return 'UNRESOLVED'
    if re.search(r'\b(?:all|each|both)\b', lead, re.I):
        return 'AND'
    if re.search(r'\b(?:one|any one)\s+(?:or more\s+)?of\b', lead, re.I):
        return 'OR'
    return 'UNRESOLVED'


def finish_tree(node):
    children = node.get('items', [])
    if children:
        node['operator'] = operator(children, node['text'])
        for child in children:
            finish_tree(child)


def parse_enumerations(text):
    """Return nonoverlapping source spans, retaining labels and local guards.

    Alphabetic, numeric and Roman labels carry nesting. Ambiguous connective
    scope is marked UNRESOLVED. No implicit Boolean precedence is invented.
    """
    result = []
    consumed = 0
    for colon in re.finditer(r':\s*', text):
        if colon.start() < consumed:
            continue
        start = 0
        for ending in END.finditer(text, 0, colon.start()):
            word = text[:ending.start()].split()[-1:] or ['']
            if word[0].strip('()').lower() not in ABBREVIATIONS:
                start = ending.end()
        while start < colon.start() and text[start].isspace():
            start += 1
        lead = text[start:colon.start()].strip()
        first = LABEL.match(text, colon.end())
        if first is None:
            # Short comma-separated nominal lists retain their object-set role.
            end = sentence_end(text, colon.end())
            body = text[colon.end():end].strip(' .')
            if (',' not in body or not re.search(r'\b(?:and|or)\b', body)
                    or re.search(r'\b(?:if|when|unless|provided|shall|must|may)\b', body, re.I)):
                continue
            chunks = re.split(r'\s*,\s*|\s+\b(and|or)\b\s+', body, flags=re.I)
            parts = [x.strip() for x in chunks if x and x.lower() not in {'and', 'or'}]
            if not 2 <= len(parts) <= 12 or any(len(x.split()) > 8 for x in parts):
                continue
            items = []
            for chunk in chunks:
                if not chunk:
                    continue
                if chunk.lower() in {'and', 'or'}:
                    if items:
                        items[-1]['connector'] = chunk.upper()
                else:
                    items.append({'label': None, 'text': chunk.strip(), 'items': [], 'connector': None})
        else:
            rank = label_rank(first.group('label'))
            candidates = [m for m in LABEL.finditer(text, first.start()) if eligible_label(text, m)]
            labels = []
            end = len(text)
            for match in candidates:
                if label_rank(match.group('label')) < rank:
                    end = match.start()
                    break
                # An item may contain several explanatory sentences before
                # the next sibling label. Their periods do not end the list.
                labels.append(match)
            if not labels:
                continue
            end = min(end, sentence_end(text, labels[-1].end()))
            root = {'text': lead, 'items': []}
            stack = [(rank - 1, root)]
            for i, match in enumerate(labels):
                stop = labels[i + 1].start() if i + 1 < len(labels) else end
                value = text[match.end():stop].strip()
                connector = re.search(r'(?:[;,.]\s*)?\b(and|or)\s*$', value, re.I)
                member_text = value[:connector.start()] if connector else value
                node = {'label': match.group('label'), 'text': member_text.rstrip(' ;,.'),
                        'source_text': value,
                        'connector': connector.group(1).upper() if connector else None, 'items': []}
                level = label_rank(match.group('label'))
                while stack[-1][0] >= level:
                    stack.pop()
                stack[-1][1]['items'].append(node)
                stack.append((level, node))
            items = root['items']
        tree = {'text': lead, 'items': items}
        finish_tree(tree)
        result.append({'start': start, 'end': end, 'source': text[start:end],
                       'lead': lead, 'tree': tree, 'version': 'enumeration-1.0'})
        consumed = end
    return result
