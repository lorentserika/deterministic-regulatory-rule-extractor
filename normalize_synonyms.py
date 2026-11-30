#!/usr/bin/env python3
"""
Normalize predicate names - convert synonyms to single standard form.
Combines format normalization (camelCase -> snake_case) with
semantic synonym detection (WordNet Wu-Palmer similarity).
Optimized for large files (>10MB).
"""

from pathlib import Path
from collections import defaultdict, deque
import re
import itertools

import nltk
from nltk.corpus import wordnet as wn

# Ensure WordNet data is available
nltk.download('wordnet', quiet=True)
nltk.download('omw-1.4', quiet=True)

INPUT = Path('prolog_out/rules_v2.pl')
OUTPUT = Path('prolog_out/rules_v2_synonyms_normalized.pl')

# ── Semantic similarity functions (from define_synonyms.py) ──────────────

STOP_WORDS = {
    'is', 'are', 'be', 'may', 'not', 'can', 'the', 'a', 'of', 'and', 'or',
    'if', 'to', 'in', 'for', 'by', 'on', 'with', 'has', 'have', 'must',
    'should', 'could', 'will', 'shall', 'does', 'do', 'was', 'were', 'been',
}

_synset_cache = {}
def get_synsets(word: str):
    if word not in _synset_cache:
        _synset_cache[word] = wn.synsets(word)
    return _synset_cache[word]

_wup_cache = {}
def word_wup_similarity(w1: str, w2: str) -> float:
    """Best Wu-Palmer similarity between two words across all synset pairs."""
    if w1 == w2:
        return 1.0
    key = (min(w1, w2), max(w1, w2))
    if key not in _wup_cache:
        synsets1 = get_synsets(w1)
        synsets2 = get_synsets(w2)
        best = 0.0
        for s1, s2 in itertools.product(synsets1, synsets2):
            sim = s1.wup_similarity(s2)
            if sim is not None and sim > best:
                best = sim
        _wup_cache[key] = best
    return _wup_cache[key]

def get_content_words(pred: str) -> list:
    """Split predicate into content words (no stop words)."""
    return [w for w in pred.split('_') if w and w not in STOP_WORDS]

def predicate_similarity(pred1: str, pred2: str) -> float:
    """Greedy-matching Wu-Palmer similarity between two predicates."""
    words1 = get_content_words(pred1)
    words2 = get_content_words(pred2)
    if not words1 or not words2:
        return 0.0

    pairs = []
    for i, w1 in enumerate(words1):
        for j, w2 in enumerate(words2):
            pairs.append((word_wup_similarity(w1, w2), i, j))
    pairs.sort(reverse=True)

    used1 = set()
    used2 = set()
    matched_scores = []
    for sim, i, j in pairs:
        if i not in used1 and j not in used2:
            matched_scores.append(sim)
            used1.add(i)
            used2.add(j)

    n = max(len(words1), len(words2))
    return sum(matched_scores) / n

def words_match(w1: str, w2: str, word_synonyms: dict) -> bool:
    """Check if two words are the same or direct WordNet synonyms."""
    if w1 == w2:
        return True
    return w2 in word_synonyms.get(w1, set())

# ── Main logic ───────────────────────────────────────────────────────────

print(f"[norm] Reading {INPUT}...")
content = INPUT.read_text(encoding='utf-8')
lines = content.split('\n')
print(f"[norm] File has {len(lines)} lines")

# Extract predicates from clause heads
predicate_pattern = r'^([a-z_][a-z0-9_]*)\s*[\(\.]'
head_predicates = set()

print(f"[norm] Extracting predicates...")
for i, line in enumerate(lines):
    if i % 50000 == 0 and i > 0:
        print(f"[norm]   Processed {i} lines...")
    match = re.match(predicate_pattern, line.lstrip())
    if match:
        head_predicates.add(match.group(1))

print(f"[norm] Found {len(head_predicates)} unique predicate names")

# ── Step 1: Format normalization (camelCase -> snake_case) ───────────────

def normalize_to_snake_case(name: str) -> str:
    """Convert camelCase or other formats to snake_case."""
    s1 = re.sub('(.)([A-Z][a-z]+)', r'\1_\2', name)
    s2 = re.sub('([a-z0-9])([A-Z])', r'\1_\2', s1)
    return s2.lower()

print(f"[norm] Building format synonym groups...")
norm_groups = defaultdict(list)
for pred in head_predicates:
    norm = normalize_to_snake_case(pred)
    norm_groups[norm].append(pred)

format_synonym_groups = {k: v for k, v in norm_groups.items() if len(v) > 1}
print(f"[norm] Found {len(format_synonym_groups)} format synonym groups")

format_replacements = {}
for norm_form, variants in sorted(format_synonym_groups.items()):
    print(f"[norm]   format group '{norm_form}': {variants}")
    for variant in variants:
        if variant != norm_form:
            format_replacements[variant] = norm_form

print(f"[norm] Format replacements: {len(format_replacements)}")

# ── Step 2: Semantic synonym detection (WordNet Wu-Palmer) ───────────────

print(f"\n[norm] Detecting semantic synonyms (WordNet Wu-Palmer)...")

# Work with already format-normalized predicate names
# Apply format normalization to head_predicates first
normalized_predicates = set()
for pred in head_predicates:
    normalized_predicates.add(normalize_to_snake_case(pred))

# Filter to multi-word predicates (>= 2 content words)
pred_content_words = {}
for pred in normalized_predicates:
    cw = get_content_words(pred)
    if len(cw) >= 2:
        pred_content_words[pred] = cw

print(f"[norm]   Multi-word predicates (>= 2 content words): {len(pred_content_words)}")

# Build word -> predicates index
word_to_preds = defaultdict(set)
for pred, cw in pred_content_words.items():
    for w in cw:
        word_to_preds[w].add(pred)

# Build WordNet synonym map for corpus words
word_synonyms = defaultdict(set)
corpus_words = set(word_to_preds.keys())
for word in corpus_words:
    for synset in get_synsets(word):
        for lemma in synset.lemmas():
            lemma_name = lemma.name().lower().replace('_', '')
            if lemma_name != word and lemma_name in corpus_words:
                word_synonyms[word].add(lemma_name)

print(f"[norm]   Words with corpus-present synonyms: {len(word_synonyms)}")

# Group predicates by content word count
preds_by_wordcount = defaultdict(list)
for pred, cw in pred_content_words.items():
    preds_by_wordcount[len(cw)].append(pred)

# Generate candidate pairs with aggressive filtering
candidate_pairs = set()
for n_words, preds in preds_by_wordcount.items():
    if n_words < 2:
        continue
    min_shared = max(n_words - 1, 1)
    preds_sorted = sorted(preds)

    word_index = defaultdict(set)
    for p in preds_sorted:
        for w in pred_content_words[p]:
            word_index[w].add(p)
            for syn in word_synonyms.get(w, set()):
                word_index[syn].add(p)

    for p1 in preds_sorted:
        cw1 = pred_content_words[p1]
        candidate_counts = defaultdict(int)
        for w in cw1:
            for p2 in word_index.get(w, set()):
                if p1 < p2:
                    candidate_counts[p2] += 1
        for p2, count in candidate_counts.items():
            if count >= min_shared:
                candidate_pairs.add((p1, p2))

print(f"[norm]   Candidate pairs after prefiltering: {len(candidate_pairs)}")

# Compute Wu-Palmer similarities
SIM_THRESHOLD = 0.7
semantic_synonym_pairs = {}
for p1, p2 in candidate_pairs:
    sim = predicate_similarity(p1, p2)
    if sim >= SIM_THRESHOLD:
        semantic_synonym_pairs[(p1, p2)] = sim

print(f"[norm]   Semantic synonym pairs found: {len(semantic_synonym_pairs)} (threshold >= {SIM_THRESHOLD})")

# Group into connected components, then verify each member against canonical
semantic_replacements = {}
semantic_components = []

if semantic_synonym_pairs:
    adj = defaultdict(set)
    all_nodes = set()
    for (p1, p2) in semantic_synonym_pairs:
        adj[p1].add(p2)
        adj[p2].add(p1)
        all_nodes.add(p1)
        all_nodes.add(p2)

    visited = set()
    raw_components = []
    for node in sorted(all_nodes):
        if node not in visited:
            component = []
            queue = deque([node])
            while queue:
                n = queue.popleft()
                if n in visited:
                    continue
                visited.add(n)
                component.append(n)
                for neighbor in sorted(adj[n]):
                    if neighbor not in visited:
                        queue.append(neighbor)
            raw_components.append(sorted(component))

    print(f"[norm]   Raw connected components: {len(raw_components)}")

    # Verify: only keep members with direct similarity >= threshold to canonical.
    # This prevents transitive chain explosions (A~B, B~C does NOT imply A~C).
    for comp in raw_components:
        canonical = min(comp, key=lambda p: (len(p), p))
        verified = [canonical]
        for pred in comp:
            if pred == canonical:
                continue
            key = (min(pred, canonical), max(pred, canonical))
            sim = semantic_synonym_pairs.get(key, 0.0)
            if sim == 0.0:
                sim = predicate_similarity(pred, canonical)
            if sim >= SIM_THRESHOLD:
                verified.append(pred)
                semantic_replacements[pred] = canonical
        if len(verified) > 1:
            semantic_components.append(sorted(verified))

    print(f"[norm]   Verified semantic groups: {len(semantic_components)}")
    for comp in semantic_components:
        canonical = min(comp, key=lambda p: (len(p), p))
        others = [p for p in comp if p != canonical]
        print(f"[norm]     '{canonical}' <- {others}")
else:
    print(f"[norm]   No semantic synonyms found with Wu-Palmer >= {SIM_THRESHOLD}")

print(f"[norm]   Semantic replacements: {len(semantic_replacements)}")

# ── Step 3: Merge replacement maps ───────────────────────────────────────

print(f"\n[norm] Merging replacement maps...")

# Check for conflicts: a predicate targeted by both format and semantic replacement
conflicts = set(format_replacements.keys()) & set(semantic_replacements.keys())
if conflicts:
    print(f"[norm]   ⚠️  {len(conflicts)} conflicts found (format takes priority):")
    for c in sorted(conflicts):
        print(f"[norm]     '{c}': format->'{format_replacements[c]}' vs semantic->'{semantic_replacements[c]}'")
    # Format replacements take priority - remove from semantic
    for c in conflicts:
        del semantic_replacements[c]

all_replacements = {}
all_replacements.update(format_replacements)
all_replacements.update(semantic_replacements)

print(f"[norm]   Total replacements: {len(all_replacements)} "
      f"(format: {len(format_replacements)}, semantic: {len(semantic_replacements)})")

# ── Step 4: Apply replacements ───────────────────────────────────────────

print(f"\n[norm] Applying replacements...")

# Log semantic replacements specifically
for old_name, new_name in sorted(semantic_replacements.items()):
    key = (min(old_name, new_name), max(old_name, new_name))
    sim = semantic_synonym_pairs.get(key, 0.0)
    if sim == 0.0:
        sim = predicate_similarity(old_name, new_name)
    print(f"[norm]   semantic replacement: {old_name} -> {new_name} (Wu-Palmer: {sim:.3f})")

# Compile a single alternation regex for O(lines) replacement instead of O(lines * replacements)
if all_replacements:
    # Sort by length descending so longer patterns match first
    sorted_old = sorted(all_replacements.keys(), key=len, reverse=True)
    pattern = re.compile(r'\b(' + '|'.join(re.escape(k) for k in sorted_old) + r')\b')
    def replacer(match):
        return all_replacements[match.group(0)]
else:
    pattern = None

normalized_lines = []
for i, line in enumerate(lines):
    if i % 50000 == 0 and i > 0:
        print(f"[norm]   Replaced in {i} lines...")

    if pattern:
        modified_line = pattern.sub(replacer, line)
    else:
        modified_line = line

    normalized_lines.append(modified_line)

normalized_content = '\n'.join(normalized_lines)

# ── Step 5: Save and test ────────────────────────────────────────────────

OUTPUT.write_text(normalized_content, encoding='utf-8')
print(f"\n[norm] Saved to {OUTPUT}")

# Test with SWI-Prolog
import subprocess
print(f"[norm] Testing with SWI-Prolog...")
cmd = f'swipl -q -l "{OUTPUT.as_posix()}" -g "halt."'
proc = subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=60)

if proc.returncode == 0:
    print(f"[norm] SWI-Prolog loaded successfully (RC=0)")
else:
    print(f"[norm] ⚠️  SWI-Prolog returned RC={proc.returncode}")

# Count predicates after normalization
post_predicates = set()
for line in normalized_lines:
    match = re.match(predicate_pattern, line.lstrip())
    if match:
        post_predicates.add(match.group(1))

print(f"\n[norm] Summary:")
print(f"      Unique predicates before: {len(head_predicates)}")
print(f"      Format synonym groups:    {len(format_synonym_groups)}")
print(f"      Format replacements:      {len(format_replacements)}")
print(f"      Semantic synonym groups:  {len(semantic_components)}")
print(f"      Semantic replacements:    {len(semantic_replacements)}")
print(f"      Total replacements:       {len(all_replacements)}")
print(f"      Unique predicates after:  {len(post_predicates)}")
