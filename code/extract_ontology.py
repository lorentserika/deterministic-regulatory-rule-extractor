#!/usr/bin/env python3
"""
Automatic ontology / predicate dictionary extraction
from grounded_rules.jsonl
"""

import json
from collections import defaultdict, Counter
from pathlib import Path
import csv

INPUT_JSONL = "grounded_rules.jsonl"

OUT_JSON = Path("ontology.json")
OUT_MD = Path("ontology.md")
OUT_STATS = Path("predicate_stats.csv")

# -------------------------
# Helpers
# -------------------------

def collect_predicates():
    preds = defaultdict(lambda: {
        "arity": None,
        "arguments": Counter(),
        "usage_count": 0,
        "examples": set()
    })

    with open(INPUT_JSONL, encoding="utf-8") as f:
        for line in f:
            r = json.loads(line)
            if "error" in r:
                continue

            all_preds = r.get("if", []) + [r.get("then")]
            if r.get("else"):
                all_preds.append(r["else"])

            for p in all_preds:
                name = p["predicate"]
                args = p.get("args", [])

                entry = preds[name]
                entry["arity"] = len(args)
                entry["usage_count"] += 1

                for i, a in enumerate(args):
                    entry["arguments"][f"arg{i+1}"] += 1

                if len(entry["examples"]) < 5:
                    entry["examples"].add(
                        f"{name}({', '.join(args)})"
                    )

    return preds

# -------------------------
# Writers
# -------------------------

def write_json(preds):
    out = []
    for name, info in sorted(preds.items()):
        out.append({
            "predicate": name,
            "arity": info["arity"],
            "arguments": list(info["arguments"].keys()),
            "usage_count": info["usage_count"],
            "examples": sorted(info["examples"])
        })

    with OUT_JSON.open("w", encoding="utf-8") as f:
        json.dump(out, f, indent=2, ensure_ascii=False)

def write_markdown(preds):
    with OUT_MD.open("w", encoding="utf-8") as f:
        f.write("# Predicate Ontology\n\n")
        for name, info in sorted(preds.items()):
            f.write(f"## `{name}/{info['arity']}`\n\n")
            f.write(f"- **Usage count:** {info['usage_count']}\n")
            f.write("- **Arguments:**\n")
            for arg in info["arguments"]:
                f.write(f"  - `{arg}`\n")
            f.write("- **Examples:**\n")
            for ex in sorted(info["examples"]):
                f.write(f"  - `{ex}`\n")
            f.write("\n")

def write_stats(preds):
    with OUT_STATS.open("w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow([
            "predicate",
            "arity",
            "usage_count",
            "arguments"
        ])
        for name, info in sorted(preds.items()):
            writer.writerow([
                name,
                info["arity"],
                info["usage_count"],
                ";".join(info["arguments"].keys())
            ])

# -------------------------
# MAIN
# -------------------------

def main():
    preds = collect_predicates()
    write_json(preds)
    write_markdown(preds)
    write_stats(preds)
    print(f"✔ Ontology extracted: {len(preds)} predicates")

if __name__ == "__main__":
    main()
