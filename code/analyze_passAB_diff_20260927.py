# -*- coding: utf-8 -*-
"""Pass A -> Pass B diff-statistika (27.09.2026).

Võrdleb Pass B sisendtabelit (= Pass A väljund, batch_input_passB.jsonl)
Pass B väljundtabeliga (passB_output.jsonl) segmendi ID kaupa.

Mõõdud segmendi kaupa (multi-label):
  null->null, rule->NULL, NULL->rule, verbatim-unchanged,
  split, merged, dedup, else_removed, else_added, reworded
Väljund: konsool-kokkuvõte + out/passAB_diff_20260927.jsonl + analysis/passAB_diff_20260927.xlsx
"""
import json
import re
import sys
from collections import Counter

sys.stdout.reconfigure(encoding="utf-8")

IN_PATH = "out/batch_input_passB.jsonl"
OUT_PATH = "out/passB_output.jsonl"
JSONL_PATH = "out/passAB_diff_20260927.jsonl"
XLSX_PATH = "analysis/passAB_diff_20260927.xlsx"

SEG_RE = re.compile(r"^(DOC2026_01:P\d+)")


def split_md_row(line):
    """Poolita markdown-rida escape'imata | kohalt; tagasta lahtrid."""
    line = line.strip()
    if line.startswith("|"):
        line = line[1:]
    if line.endswith("|"):
        line = line[:-1]
    cells = re.split(r"(?<!\\)\|", line)
    return [c.replace("\\|", "|").strip() for c in cells]


def parse_table(text):
    """Markdown-tabel -> {segment_id: rule_cell}. QC- ja päiseridad ignoreeritakse.
    Reegli lahter on rea VIIMANE lahter (segment-lahter võib sisaldada
    escape'imata | märke, nt EPA tiitlitel '| US EPA')."""
    rows = {}
    for line in text.splitlines():
        s = line.strip()
        if not s.startswith("|"):
            continue
        if s.startswith("| Source Text Segment") or re.match(r"^\|[\s\-|]+\|$", s):
            continue
        if "[QC_CHUNK]" in s:
            continue
        m = SEG_RE.match(s.lstrip("| "))
        if not m:
            continue
        cells = split_md_row(s)
        rule_cell = cells[-1].strip()
        rows[m.group(1)] = rule_cell
    return rows


def split_rules(cell):
    """Reegliga lahter -> reeglite list (<br> eraldaja); NULL -> []."""
    c = cell.strip()
    if not c or c.upper() == "NULL":
        return []
    parts = re.split(r"<br\s*/?>", c)
    return [p.strip() for p in parts if p.strip()]


norm = lambda s: re.sub(r"\s+", " ", s).strip()
ELSE_RE = re.compile(r"\bELSE\b")


def count_else(rules):
    return sum(len(ELSE_RE.findall(r)) for r in rules)


# --- lae A (B sisend) ja B (B väljund) ---------------------------------------
a_tables = {}   # custom_id -> {seg: cell}
with open(IN_PATH, encoding="utf-8") as fh:
    for line in fh:
        d = json.loads(line)
        cid = d.get("custom_id", "")
        user = d["body"]["input"][1]["content"]
        a_tables[cid] = parse_table(user)

b_tables = {}
missing_out = 0
with open(OUT_PATH, encoding="utf-8") as fh:
    for line in fh:
        d = json.loads(line)
        cid = d.get("custom_id", "")
        body = (d.get("response") or {}).get("body") or {}
        msg = None
        for item in body.get("output") or []:
            if item.get("type") == "message":
                msg = item["content"][0]["text"]
        if msg is None:
            missing_out += 1
            continue
        b_tables[cid] = parse_table(msg)

print(f"B sisend-päringuid: {len(a_tables)}, B väljundeid: {len(b_tables)}, väljundita: {len(a_tables) - len(b_tables)}")

# --- diff segmendi kaupa ------------------------------------------------------
seg_cats = Counter()
else_removed_n = else_added_n = 0
rules_a_total = rules_b_total = 0
segments = 0
skipped_a_only = skipped_b_only = 0
records = []

for cid, a_tab in a_tables.items():
    b_tab = b_tables.get(cid)
    if b_tab is None:
        continue
    for seg, a_cell in a_tab.items():
        segments += 1
        if seg not in b_tab:
            skipped_b_only += 1
            continue
        b_cell = b_tab[seg]
        a_rules, b_rules = split_rules(a_cell), split_rules(b_cell)
        rules_a_total += len(a_rules)
        rules_b_total += len(b_rules)
        ea, eb = count_else(a_rules), count_else(b_rules)
        cats = []
        if not a_rules and not b_rules:
            cats.append("null->null")
        elif a_rules and not b_rules:
            cats.append("rule->NULL")
        elif not a_rules and b_rules:
            cats.append("NULL->rule")
        else:
            na = [norm(r) for r in a_rules]
            nb = [norm(r) for r in b_rules]
            if na == nb:
                cats.append("verbatim-unchanged")
            else:
                if len(b_rules) > len(a_rules):
                    cats.append("split")
                if len(b_rules) < len(a_rules):
                    cats.append("merged-or-removed")
                if len(set(na)) < len(na) and len(nb) < len(na):
                    cats.append("dedup")
                if eb < ea:
                    cats.append("else_removed")
                if eb > ea:
                    cats.append("else_added")
                if len(a_rules) == len(b_rules) and na != nb:
                    cats.append("reworded")
        if eb < ea:
            else_removed_n += ea - eb
        elif eb > ea:
            else_added_n += eb - ea
        for c in cats:
            seg_cats[c] += 1
        records.append({
            "custom_id": cid, "segment_id": seg, "cats": ";".join(cats) or "muu",
            "n_rules_a": len(a_rules), "n_rules_b": len(b_rules),
            "else_a": ea, "else_b": eb,
            "a_cell": a_cell[:4000], "b_cell": b_cell[:4000],
        })

# b-only segmendid (B lisas segmendi?)
for cid, b_tab in b_tables.items():
    a_tab = a_tables.get(cid) or {}
    skipped_a_only += sum(1 for seg in b_tab if seg not in a_tab)

print(f"segmente võrreldud: {len(records)} (kokku A-poolt {segments}); B-only ridu: {skipped_b_only}, A-only ridu: {skipped_a_only}")
print(f"reegleid A: {rules_a_total} -> B: {rules_b_total} (neto {rules_b_total - rules_a_total:+d})")
print(f"ELSE eemaldatud: {else_removed_n}, ELSE lisatud: {else_added_n}")
print()
print("Segmendi-kategooriad (multi-label):")
for cat, n in seg_cats.most_common():
    print(f"  {cat:22s} {n:6d}  ({n / max(1, len(records)):.1%})")

with open(JSONL_PATH, "w", encoding="utf-8") as fh:
    for r in records:
        fh.write(json.dumps(r, ensure_ascii=False) + "\n")
print("\nJSONL ->", JSONL_PATH)

# --- Excel --------------------------------------------------------------------
import openpyxl
wb = openpyxl.Workbook()
ws = wb.active
ws.title = "passAB_diff"
ws.append(["segment_id", "cats", "n_rules_a", "n_rules_b", "else_a", "else_b", "a_cell", "b_cell"])
for r in records:
    ws.append([r["segment_id"], r["cats"], r["n_rules_a"], r["n_rules_b"],
               r["else_a"], r["else_b"], r["a_cell"], r["b_cell"]])
ws.freeze_panes = "A2"
wb.save(XLSX_PATH)
print("XLSX  ->", XLSX_PATH)
