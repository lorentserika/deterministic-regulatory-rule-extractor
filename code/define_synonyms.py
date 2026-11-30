#!/usr/bin/env python3
"""
SYNONYM DETECTION - PROPER DEFINITION

A synonym is a predicate that refers to THE SAME CONCEPT but is expressed differently.

EXAMPLES OF SYNONYMS:
1. Semantic synonyms (same meaning):
   - "guanica_bay" and "guanica_watershed" (both refer to same geographical area)
   - "implement_restoration" and "conduct_restoration" (same action)
   - "is_required" and "must_be_done" (same obligation)

2. Format synonyms (same concept, different formatting):
   - "flood_control_system" and "floodControlSystem" (same thing, different case)
   - "water_quality_management" and "waterQualityManagement" (same thing, different case)

3. Lexical synonyms (different words, same concept):
   - "call_911" and "contact_emergency_services" (same action, different wording)
   - "chemical_storage" and "chemical_warehouse" (same thing, different words)

DETECTION STRATEGIES:
"""

from pathlib import Path
from collections import defaultdict
import re
import itertools

import nltk
from nltk.corpus import wordnet as wn

# Ensure WordNet data is available
nltk.download('wordnet', quiet=True)
nltk.download('omw-1.4', quiet=True)

INPUT = Path('prolog_out/rules_v2.pl')

print("=" * 70)
print("SYNONYM DETECTION STRATEGY")
print("=" * 70)

print(f"""
1. FORMAT SYNONYMS (Case variations):
   - camelCase vs snake_case: "GuanicaBay" vs "guanica_bay"
   - DETECTION: Normalize all to snake_case, see if they match
   
2. SEMANTIC SYNONYMS (Different words, same concept):
   - "facility" vs "establishment" 
   - "violation" vs "non_compliance"
   - "call" vs "contact"
   - DETECTION: Use word embeddings or lexical databases
   
3. PARTIAL SYNONYMS (Subset relationships):
   - "facility" vs "industrial_facility" 
   - "water" vs "water_quality"
   - DETECTION: Check if one is contained in another as meaningful part
   
4. ABBREVIATION SYNONYMS:
   - "EPA" vs "Environmental_Protection_Agency"
   - "UST" vs "Underground_Storage_Tank"
   - DETECTION: Look for common abbreviation patterns

CURRENT STATUS:
""")

print(f"[check] Reading {INPUT}...")
lines = INPUT.read_text(encoding='utf-8').split('\n')

# Extract clause head predicates only
clause_preds = set()
for line in lines:
    # Match: predicate_name(... :- or predicate_name.
    match = re.match(r'^([a-z_][a-z0-9_]*)\s*[\(\.]', line.lstrip())
    if match:
        clause_preds.add(match.group(1))

print(f"[check] Found {len(clause_preds)} unique clause head predicates")

# Strategy 1: Check for format synonyms
def normalize_to_snake_case(name: str) -> str:
    s1 = re.sub('(.)([A-Z][a-z]+)', r'\1_\2', name)
    s2 = re.sub('([a-z0-9])([A-Z])', r'\1_\2', s1)
    return s2.lower()

# Group by normalized form
norm_groups = defaultdict(list)
for pred in clause_preds:
    norm = normalize_to_snake_case(pred)
    norm_groups[norm].append(pred)

format_synonyms = {k: v for k, v in norm_groups.items() if len(v) > 1}
print(f"\n[check] FORMAT SYNONYMS (case variations):")
print(f"        Found: {len(format_synonyms)} groups")
if format_synonyms:
    for norm, variants in sorted(format_synonyms.items())[:5]:
        print(f"        - {norm}: {variants}")
else:
    print(f"        None found (OK)")

# Strategy 2: Semantic synonyms using WordNet Wu-Palmer similarity
print(f"\n[check] SEMANTIC SYNONYMS (WordNet Wu-Palmer similarity):")

STOP_WORDS = {
    'is', 'are', 'be', 'may', 'not', 'can', 'the', 'a', 'of', 'and', 'or',
    'if', 'to', 'in', 'for', 'by', 'on', 'with', 'has', 'have', 'must',
    'should', 'could', 'will', 'shall', 'does', 'do', 'was', 'were', 'been',
}

# Cache for WordNet synsets per word
_synset_cache = {}
def get_synsets(word: str):
    if word not in _synset_cache:
        _synset_cache[word] = wn.synsets(word)
    return _synset_cache[word]

# Cache for Wu-Palmer similarity between two words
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

    # Compute pairwise similarities
    pairs = []
    for i, w1 in enumerate(words1):
        for j, w2 in enumerate(words2):
            pairs.append((word_wup_similarity(w1, w2), i, j))
    pairs.sort(reverse=True)

    # Greedy matching: pick best pairs without reusing words
    used1 = set()
    used2 = set()
    matched_scores = []
    for sim, i, j in pairs:
        if i not in used1 and j not in used2:
            matched_scores.append(sim)
            used1.add(i)
            used2.add(j)

    # Average over the longer side (unmatched words count as 0)
    n = max(len(words1), len(words2))
    return sum(matched_scores) / n

# Only consider predicates with >= 2 content words (single words are too ambiguous)
pred_content_words = {}
for pred in clause_preds:
    cw = get_content_words(pred)
    if len(cw) >= 2:
        pred_content_words[pred] = cw

print(f"        Multi-word predicates (>= 2 content words): {len(pred_content_words)}")

# Build word -> predicates index for prefiltering
word_to_preds = defaultdict(set)
for pred, cw in pred_content_words.items():
    for w in cw:
        word_to_preds[w].add(pred)

# Build direct WordNet synonym mapping: word -> set of synonym words present in corpus
word_synonyms = defaultdict(set)
corpus_words = set(word_to_preds.keys())
for word in corpus_words:
    for synset in get_synsets(word):
        for lemma in synset.lemmas():
            lemma_name = lemma.name().lower().replace('_', '')
            if lemma_name != word and lemma_name in corpus_words:
                word_synonyms[word].add(lemma_name)

print(f"        Words with corpus-present synonyms: {len(word_synonyms)}")

# Group predicates by their content word count for efficient pairing
preds_by_wordcount = defaultdict(list)
for pred, cw in pred_content_words.items():
    preds_by_wordcount[len(cw)].append(pred)

# Generate candidate pairs with aggressive filtering:
# Two predicates are candidates only if they have the same number of content words
# AND share >= (n-1) words (exact or via WordNet synonym), where n = content word count.
# This ensures only near-identical predicates with 1 word substitution are considered.
candidate_pairs = set()

def words_match(w1: str, w2: str) -> bool:
    """Check if two words are the same or direct WordNet synonyms."""
    if w1 == w2:
        return True
    return w2 in word_synonyms.get(w1, set())

for n_words, preds in preds_by_wordcount.items():
    if n_words < 2:
        continue
    min_shared = max(n_words - 1, 1)  # At least n-1 words must match
    preds_sorted = sorted(preds)
    # For efficiency, index by each word
    word_index = defaultdict(set)
    for p in preds_sorted:
        for w in pred_content_words[p]:
            word_index[w].add(p)
            # Also index by synonyms
            for syn in word_synonyms.get(w, set()):
                word_index[syn].add(p)

    for i, p1 in enumerate(preds_sorted):
        cw1 = pred_content_words[p1]
        # Find candidates: predicates that share words (exact or synonym)
        candidate_counts = defaultdict(int)
        for w in cw1:
            for p2 in word_index.get(w, set()):
                if p1 < p2:
                    candidate_counts[p2] += 1
        for p2, count in candidate_counts.items():
            if count >= min_shared:
                candidate_pairs.add((p1, p2))

print(f"        Candidate pairs after prefiltering: {len(candidate_pairs)}")

# Compute similarities for candidate pairs
SIM_THRESHOLD = 0.7
semantic_synonyms = {}
for p1, p2 in candidate_pairs:
    sim = predicate_similarity(p1, p2)
    if sim >= SIM_THRESHOLD:
        semantic_synonyms[(p1, p2)] = sim

print(f"        Found: {len(semantic_synonyms)} semantic synonym pairs (threshold >= {SIM_THRESHOLD})")

if semantic_synonyms:
    # Group into connected components
    from collections import deque
    adj = defaultdict(set)
    all_nodes = set()
    for (p1, p2) in semantic_synonyms:
        adj[p1].add(p2)
        adj[p2].add(p1)
        all_nodes.add(p1)
        all_nodes.add(p2)

    visited = set()
    components = []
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
            components.append(sorted(component))

    print(f"        Grouped into {len(components)} connected components:\n")
    for i, comp in enumerate(components, 1):
        print(f"        Component {i}: {comp}")
        # Show pairwise scores within this component
        for a, b in itertools.combinations(comp, 2):
            key = (min(a, b), max(a, b))
            if key in semantic_synonyms:
                print(f"          {a} <-> {b}  (Wu-Palmer: {semantic_synonyms[key]:.3f})")
        print()
else:
    print(f"        None found with Wu-Palmer >= {SIM_THRESHOLD}")

# Strategy 3: Check for abbreviations
print(f"\n[check] ABBREVIATION SYNONYMS:")
abbreviations = {
    'epa': ['environmental', 'protection', 'agency'],
    'ust': ['underground', 'storage', 'tank'],
    'gui': ['graphical', 'user', 'interface'],
}

abbr_found = []
for abbr, full_words in abbreviations.items():
    for pred in clause_preds:
        if abbr in pred.lower():
            # Check if full form exists
            for word in full_words:
                if word in pred.lower():
                    abbr_found.append((abbr, pred))
                    break

if abbr_found:
    print(f"        Found: {len(abbr_found)} potential abbreviation matches")
    for abbr, pred in abbr_found[:5]:
        print(f"        - {abbr} in {pred}")
else:
    print(f"        None found")

print("\n" + "=" * 70)
print("CONCLUSION:")
print("=" * 70)
n_format = len(format_synonyms)
n_semantic = len(semantic_synonyms)
n_abbr = len(abbr_found)

print(f"""
Your rules_v2.pl file:
  Format synonyms found:       {n_format}
  Semantic synonym pairs found: {n_semantic}
  Abbreviation matches found:   {n_abbr}
""")
if n_format == 0 and n_semantic == 0 and n_abbr == 0:
    print("=> File is ALREADY in canonical form! No synonym unification needed.")
else:
    print("=> Review the synonym groups above for potential unification.")
print()
