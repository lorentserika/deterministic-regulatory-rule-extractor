"""Märgista olemasolevas reeglite failis korpuslaiused korduvad reegeltekstid.

Duplikaate EI kustutata — iga esinemiskoht jääb alles. Ridadel, mille
``rule_text`` (normaliseeritult) esineb korpuses rohkem kui korra, lisatakse
``review_comment`` ja ``duplicate_count_corpus`` väljad.

Kasutus:
    python mark_recurring_rules.py [sisend.jsonl] [valjund.jsonl]
"""

import json
import re
import sys
import unicodedata
from collections import Counter, defaultdict

DEFAULT_INPUT = "out/segments_healed_full_rules_iter17_soft.jsonl"
DEFAULT_OUTPUT = "out/segments_healed_full_rules_iter17_soft_marked.jsonl"


def normalize(text):
    text = unicodedata.normalize("NFKC", str(text or ""))
    return re.sub(r"\s+", " ", text).strip().casefold()


def main():
    input_path = sys.argv[1] if len(sys.argv) > 1 else DEFAULT_INPUT
    output_path = sys.argv[2] if len(sys.argv) > 2 else DEFAULT_OUTPUT

    rows = []
    with open(input_path, encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if line:
                rows.append(json.loads(line))

    counts = Counter(normalize(row.get("rule_text")) for row in rows)
    segments = defaultdict(set)
    for row in rows:
        segments[normalize(row.get("rule_text"))].add(row.get("segment_id"))

    recurring_texts = {key for key, count in counts.items() if count > 1 and key}
    marked_rows = 0
    for row in rows:
        key = normalize(row.get("rule_text"))
        if key not in recurring_texts:
            continue
        count = counts[key]
        seg_count = len(segments[key])
        row["review_comment"] = (
            f"korduv reegel — esineb korpuses {count} korda "
            f"({seg_count} erinevas segmendis)"
        )
        row["duplicate_count_corpus"] = count
        row["duplicate_segment_count_corpus"] = seg_count
        marked_rows += 1

    with open(output_path, "w", encoding="utf-8") as handle:
        for row in rows:
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")

    print(f"Sisend: {input_path}")
    print(f"Väljund: {output_path}")
    print(f"Ridu kokku: {len(rows)}")
    print(f"Korduvaid erinevaid reegeltekste: {len(recurring_texts)}")
    print(f"Märgistatud ridu: {marked_rows}")
    print(f"Ühekordsed (puutumata): {len(rows) - marked_rows}")


if __name__ == "__main__":
    main()
