#!/usr/bin/env python3
"""
Merge passB outputs into a clean master table.
- Robustly parses varied markdown rows from passB_output.jsonl
- Joins with original source text from batch_input_passA.jsonl
- Writes both CSV (quoted, newline-safe) and Markdown.
"""
import argparse
import csv
import json
import re
from pathlib import Path
from typing import Dict, List, Optional, Tuple

# pandas is used only for optional XLSX export
try:
    import pandas as pd  # type: ignore
except ImportError:  # pragma: no cover - optional dependency
    pd = None

# ---------------------------------------------------------------------------
# Patterns
# ---------------------------------------------------------------------------
SEGMENT_ID_RE = re.compile(r"DOC\d{4}_\d{2}:P\d{6}")
SEGMENT_HASH_RE = re.compile(r"sha1:[0-9a-f]{40}")
TEXT_PATTERN = re.compile(r"TEXT=<<<(.*?)>>>", re.DOTALL)
# v2 (1a): mitu reeglit lahtris eraldatakse <br>-iga; varuvariant lause-piir + IF
BR_SPLIT_RE = re.compile(r"<br\s*/?>", re.IGNORECASE)
IF_BOUNDARY_RE = re.compile(r"(?<=[.;])\s+(?=IF\b)")
# reegel võib lõppeda (ALSO: SEGMENT_ID[, SEGMENT_ID]) markeriga (mitme lõigu reegel)
ALSO_RE = re.compile(r"\(\s*ALSO:\s*([^)]+)\)\s*\.?\s*$", re.IGNORECASE)
INVALID_XML_RE = re.compile(r"[^\u0009\u000a\u000d\u0020-\ud7ff\ue000-\ufffd]")


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def extract_text_blobs(body_input: List[dict], sep: str = "\n") -> str:
    """Extract TEXT=<<< >>> blocks from the original prompt content."""
    texts = TEXT_PATTERN.findall(str(body_input))
    return sep.join(t.strip() for t in texts)


def load_original_texts(batch_input_path: Path) -> Dict[str, str]:
    """
    Map custom_id base (strip trailing _A/_B) -> original full text.
    We read the batch_input_passA.jsonl once for speed.
    """
    out: Dict[str, str] = {}
    with batch_input_path.open("r", encoding="utf-8") as f:
        for line in f:
            if not line.strip():
                continue
            obj = json.loads(line)
            cid = obj.get("custom_id")
            if not cid:
                continue
            base = cid.rsplit("_", 1)[0]
            text = extract_text_blobs(obj.get("body", {}).get("input", []))
            out[base] = text
    return out


def split_rules_cell(cell: str) -> List[str]:
    """v2 (1a): lahter võib sisaldada mitut reeglit — eralda <br>-iga (leping)
    või lause-piir+IF varuvariandiga. Tagasta puhtad reegli-stringid."""
    out: List[str] = []
    for part in BR_SPLIT_RE.split(cell):
        for q in IF_BOUNDARY_RE.split(part):
            q = q.strip(" `|").strip()
            if q and q.upper() != "NULL" and q.upper().startswith("IF "):
                out.append(q)
    return out


def extract_also_ids(rule: str) -> Tuple[str, List[str]]:
    """Eemalda reegli lõpust (ALSO: SEGMENT_ID[, ...]) marker ja tagasta
    (puhas_reegel, lisasegmentide_id_loend). Primaarne segment = rea segment."""
    m = ALSO_RE.search(rule)
    if not m:
        return rule, []
    ids = [s.strip() for s in m.group(1).split(",")
           if SEGMENT_ID_RE.fullmatch(s.strip())]
    return ALSO_RE.sub("", rule).strip(), ids


def find_segment_and_rule(line: str) -> Optional[Tuple[str, str]]:
    """
    Parse one markdown row (varied formats) and return (segment_id, rule_text).
    - Handles backticks, KEY=VALUE rows, and pipe tables.
    - If rule is 'NULL' or missing, returns empty string for rule_text.
    """
    # Quick skip for QC rows
    if "QC_CHUNK" in line:
        return None

    seg_match = SEGMENT_ID_RE.search(line)
    if not seg_match:
        return None
    segment_id = seg_match.group(0)

    # Split into cells by '|' respecting markdown
    cells = [c.strip(" `") for c in line.strip().strip("|").split("|")]
    # Prefer cells that start with IF
    rule = ""
    for cell in reversed(cells):
        if cell.upper().startswith("IF "):
            rule = cell
            break
    if not rule:
        # fallback: substring from first IF
        m = re.search(r"(IF\b.*)", line)
        if m:
            rule = m.group(1).strip(" `")
    if rule == "NULL":
        rule = ""
    return segment_id, rule


def find_segment_and_rules(line: str) -> Optional[Tuple[str, str, List[str]]]:
    """v2 (1a): nagu find_segment_and_rule, aga SÄILITAB seose — tagastab
    (segment_id, segment_hash, [reeglid]). See seos on päritolu-ahela tuum:
    reegel on seotud TEKKIMISE hetkel oma lähtelõiguga, mitte tagantjärele
    embeddingutega rekonstrueeritult."""
    if "QC_CHUNK" in line:
        return None
    seg_match = SEGMENT_ID_RE.search(line)
    if not seg_match:
        return None
    segment_id = seg_match.group(0)
    hash_match = SEGMENT_HASH_RE.search(line)
    seg_hash = hash_match.group(0) if hash_match else ""

    cells = [c.strip(" `") for c in line.strip().strip("|").split("|")]
    rule_cell = ""
    for cell in reversed(cells):
        # reegli-lahter ALGAB IF-iga (1. veerg algab SEGMENT_ID/hash'iga).
        # NB: EI tohi välistada SEGMENT_ID sisalduse järgi — (ALSO: <SEGMENT_ID>)
        # marker on reegli-lahtri SEES (mitme lõigu reegel).
        if cell.strip().upper().startswith("IF "):
            rule_cell = cell.strip()
            break
    if not rule_cell:
        # varuvariant: mitte-tabelrida — võta alates esimesest IF-ist, aga
        # välista 1. veeru hash-osa (et mitte haarata id/hash/excerpt veergu)
        m = re.search(r"(IF\b.*)", line)
        if m:
            cand = m.group(1).strip(" `")
            if not SEGMENT_HASH_RE.search(cand.split("|")[0]):
                rule_cell = cand
    rules = split_rules_cell(rule_cell) if rule_cell else []
    return segment_id, seg_hash, rules


def load_segments(path: Path) -> Dict[str, Dict[str, str]]:
    """Lae segments.jsonl -> {segment_id: {text, hash}}. Deterministlik join:
    lõigu tekst tuleb SIIT (mitte mudeli väljundist) — mudel väljastab ainult
    SEGMENT_ID viite, nii ei saa ta päritolu-veergu rikkuda."""
    out: Dict[str, Dict[str, str]] = {}
    if not path.exists():
        return out
    with path.open("r", encoding="utf-8") as f:
        for line in f:
            if not line.strip():
                continue
            obj = json.loads(line)
            sid = obj.get("segment_id")
            if sid:
                out[sid] = {"text": obj.get("text", ""),
                            "hash": obj.get("segment_hash", "")}
    return out


def normalize_cell(cell: str, strip_invalid_xml: bool = False) -> str:
    """
    Collapse whitespace/newlines; optionally strip characters invalid for XML 1.0.
    """
    text = " ".join(str(cell).replace("\r", " ").replace("\n", " ").split())
    if strip_invalid_xml:
        text = INVALID_XML_RE.sub("", text)
    return text


def parse_pass_output(path: Path) -> Dict[str, Dict[str, List[str]]]:
    """
    Parse a pass (A or B) output jsonl and return mapping:
    base_id -> {"batch_id": ..., "segments": [...], "rules": [...]}
    """
    results: Dict[str, Dict[str, List[str]]] = {}
    with path.open("r", encoding="utf-8") as f:
        for line in f:
            if not line.strip():
                continue
            obj = json.loads(line)
            batch_id = obj.get("id", "").strip()
            custom_id = obj.get("custom_id", "").strip()
            base_id = custom_id.rsplit("_", 1)[0] if custom_id else batch_id

            try:
                text = obj["response"]["body"]["output"][1]["content"][0]["text"]
            except (KeyError, IndexError):
                text = ""
            if not text:
                continue

            segs: List[str] = []
            rules: List[str] = []
            pairs: List[Tuple[str, str, str]] = []   # (segment_id, seg_hash, rule)
            for row in text.splitlines():
                parsed = find_segment_and_rules(row)
                if not parsed:
                    continue
                seg, seg_hash, row_rules = parsed
                if seg not in segs:
                    segs.append(seg)
                for rule in row_rules:
                    if rule not in rules:
                        rules.append(rule)
                    pairs.append((seg, seg_hash, rule))

            # Initialize entry if missing
            entry = results.setdefault(
                base_id,
                {"batch_id": batch_id, "segments": [], "rules": [], "pairs": []},
            )
            entry["batch_id"] = batch_id  # latest (should be same per base)
            entry["segments"].extend(s for s in segs if s not in entry["segments"])
            entry["rules"].extend(r for r in rules if r not in entry["rules"])
            seen_pairs = set((s, r) for s, _, r in entry["pairs"])
            for s, h, r in pairs:
                if (s, r) not in seen_pairs:
                    entry["pairs"].append((s, h, r))
                    seen_pairs.add((s, r))

    return results


def write_csv(rows: List[Tuple[str, str, str, str]], out_path: Path) -> None:
    """Write CSV with strong quoting to avoid column drift in Excel."""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    # Normalize newlines inside cells to spaces to keep one-line cells.
    def clean(cell: str) -> str:
        return normalize_cell(cell)

    try:
        with out_path.open("w", encoding="utf-8", newline="") as f:
            writer = csv.writer(f, quoting=csv.QUOTE_ALL, lineterminator="\n")
            writer.writerow(["batch_id", "original", "DOC_ids", "rules"])
            writer.writerows([[clean(c) for c in row] for row in rows])
    except PermissionError as e:
        raise SystemExit(
            f"Permission denied writing CSV to {out_path}. "
            "Close the file if it's open (e.g., in Excel) or choose a different --out-csv path."
        ) from e


def write_csv_semicolon(rows: List[Tuple[str, str, str, str]], out_path: Path) -> None:
    """Write semicolon-delimited CSV for locales where Excel expects ';'."""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    def clean(cell: str) -> str:
        return normalize_cell(cell)

    try:
        with out_path.open("w", encoding="utf-8", newline="") as f:
            writer = csv.writer(f, delimiter=";", quoting=csv.QUOTE_ALL, lineterminator="\n")
            writer.writerow(["batch_id", "original", "DOC_ids", "rules"])
            writer.writerows([[clean(c) for c in row] for row in rows])
    except PermissionError as e:
        raise SystemExit(
            f"Permission denied writing semicolon CSV to {out_path}. "
            "Close the file if it's open or choose a different --out-csv-semicolon path."
        ) from e


def write_tsv(rows: List[Tuple[str, str, str, str]], out_path: Path) -> None:
    """Optional TSV output for locales where Excel expects ';' or tabs."""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    def clean(cell: str) -> str:
        return normalize_cell(cell)

    try:
        with out_path.open("w", encoding="utf-8", newline="") as f:
            f.write("\t".join(["batch_id", "original", "DOC_ids", "rules"]) + "\n")
            for row in rows:
                f.write("\t".join(clean(c) for c in row) + "\n")
    except PermissionError as e:
        raise SystemExit(
            f"Permission denied writing TSV to {out_path}. "
            "Close the file if it's open or choose a different --out-tsv path."
        ) from e


def write_xlsx(rows: List[Tuple[str, str, str, str]], out_path: Path) -> None:
    """Write XLSX using pandas; fail fast if pandas is not installed."""
    if pd is None:
        raise SystemExit("pandas + openpyxl are required for --out-xlsx. Install them or omit --out-xlsx.")

    out_path.parent.mkdir(parents=True, exist_ok=True)

    EXCEL_CELL_LIMIT = 32767

    def clean(cell: str) -> str:
        text = normalize_cell(cell, strip_invalid_xml=True)
        if len(text) > EXCEL_CELL_LIMIT:
            return text[:EXCEL_CELL_LIMIT - 3] + "..."
        return text

    cleaned_rows = [[clean(c) for c in row] for row in rows]
    headers = ["batch_id", "original", "DOC_ids", "rules"]
    df = pd.DataFrame(cleaned_rows, columns=headers)

    try:
        df.to_excel(out_path, index=False)
    except PermissionError as e:
        raise SystemExit(
            f"Permission denied writing XLSX to {out_path}. "
            "Close the file if it's open or choose a different --out-xlsx path."
        ) from e


def build_long_rows(merged: Dict[str, Dict[str, List[str]]],
                    segments: Dict[str, Dict[str, str]]) -> List[Dict[str, str]]:
    """v2 (1a): ÜKS REEGEL = ÜKS RIDA + deterministlik lähtelõigu join.
    Kolmetasandiline päritolu: chunk (leht) -> segment -> reegel.
    Mitu reeglit samast lõigust = lõik kordub ridadel; mitme lõigu reegel =
    segment_ids loend, primaarne esimesena (KINNITATUD disainiotsused 03.07)."""
    rows: List[Dict[str, str]] = []
    for base_id in sorted(merged.keys()):
        entry = merged[base_id]
        n = 0
        for seg_id, seg_hash, raw_rule in entry.get("pairs", []):
            rule, also_ids = extract_also_ids(raw_rule)
            n += 1
            seg_ids = [seg_id] + [i for i in also_ids if i != seg_id]
            texts, hash_ok = [], ""
            for k, sid in enumerate(seg_ids):
                info = segments.get(sid)
                if info:
                    texts.append(info["text"].strip())
                    if k == 0:  # hash-kontroll primaarsel segmendil
                        hash_ok = ("" if not seg_hash
                                   else str(info.get("hash", "") == seg_hash))
            rows.append({
                "rule_id": f"{base_id}:R{n:04d}",
                "chunk_id": base_id,
                "batch_id": entry.get("batch_id", base_id),
                "segment_id": seg_id,
                "segment_ids": ";".join(seg_ids),
                "segment_hash_ok": hash_ok,
                "segment_text": "\n\n".join(t for t in texts if t),
                "rule": rule,
            })
    return rows


def write_long_rules(rows: List[Dict[str, str]], out_xlsx: Path) -> None:
    """Kirjuta reegli-tasemel pikk tabel (xlsx + csv kõrvale)."""
    out_xlsx.parent.mkdir(parents=True, exist_ok=True)
    cols = ["rule_id", "chunk_id", "batch_id", "segment_id", "segment_ids",
            "segment_hash_ok", "segment_text", "rule"]
    out_csv = out_xlsx.with_suffix(".csv")
    with out_csv.open("w", encoding="utf-8", newline="") as f:
        writer = csv.writer(f, quoting=csv.QUOTE_ALL, lineterminator="\n")
        writer.writerow(cols)
        for r in rows:
            writer.writerow([normalize_cell(r[c]) for c in cols])
    if pd is None:
        print(f"[warn] pandas puudub — kirjutasin ainult {out_csv}")
        return
    EXCEL_CELL_LIMIT = 32767

    def clean(cell: str) -> str:
        text = normalize_cell(cell, strip_invalid_xml=True)
        return text[:EXCEL_CELL_LIMIT - 3] + "..." if len(text) > EXCEL_CELL_LIMIT else text

    df = pd.DataFrame([[clean(r[c]) for c in cols] for r in rows], columns=cols)
    try:
        df.to_excel(out_xlsx, index=False)
    except PermissionError as e:
        raise SystemExit(
            f"Permission denied writing XLSX to {out_xlsx}. Close the file if open."
        ) from e


def md_escape(cell: str) -> str:
    return cell.replace("|", "\\|").replace("\n", " ").strip()


def write_md(rows: List[Tuple[str, str, str, str]], out_path: Path) -> None:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    def clean(cell: str) -> str:
        return normalize_cell(cell)

    try:
        with out_path.open("w", encoding="utf-8") as f:
            f.write("| batch_id | Original Text | DOC_ids | Rules |\n")
            f.write("|---|---|---|---|\n")
            for batch_id, original, segs, rules in rows:
                f.write(
                    f"| {md_escape(clean(batch_id))} | {md_escape(clean(original))} | "
                    f"{md_escape(clean(segs))} | {md_escape(clean(rules))} |\n"
                )
    except PermissionError as e:
        raise SystemExit(
            f"Permission denied writing MD to {out_path}. "
            "Close the file if it's open or choose a different --out-md path."
        ) from e


# ---------------------------------------------------------------------------
# MAIN
# ---------------------------------------------------------------------------
def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--passA-output", required=True, help="passA_output.jsonl (unused, kept for interface compatibility)")
    ap.add_argument("--passB-output", required=True, help="passB_output.jsonl")
    ap.add_argument("--out-md", required=True, help="Output markdown file")
    ap.add_argument("--out-csv", required=True, help="Output CSV file")
    ap.add_argument("--out-tsv", help="Optional TSV output file")
    ap.add_argument("--out-csv-semicolon", help="Optional semicolon-delimited CSV (for EU Excel)")
    ap.add_argument("--out-xlsx", help="Optional Excel XLSX output file")
    ap.add_argument("--batch-input", default="out/batch_input_passA.jsonl", help="Path to batch_input_passA.jsonl")
    ap.add_argument("--segments", default="out/segments.jsonl",
                    help="segments.jsonl deterministlikuks lõigu-joiniks (v2/1a)")
    ap.add_argument("--out-rules-xlsx", default="out/master_rules_long.xlsx",
                    help="Reegli-tasemel pikk tabel: 1 reegel/rida + lähtelõik (v2/1a)")
    args = ap.parse_args()

    passb_path = Path(args.passB_output)
    passa_path = Path(args.passA_output)
    batch_input_path = Path(args.batch_input)

    if not passb_path.exists():
        raise FileNotFoundError(passb_path)
    if not passa_path.exists():
        raise FileNotFoundError(passa_path)
    if not batch_input_path.exists():
        raise FileNotFoundError(batch_input_path)

    original_texts = load_original_texts(batch_input_path)
    parsed_b = parse_pass_output(passb_path)
    parsed_a = parse_pass_output(passa_path)

    # merge A and B: prefer B when available; otherwise use A
    all_keys = set(parsed_a) | set(parsed_b)
    merged: Dict[str, Dict[str, List[str]]] = {}
    for k in all_keys:
        if k in parsed_b:
            merged[k] = parsed_b[k]
            # if B has empty rules/segments but A has them, fill from A
            if k in parsed_a:
                if not merged[k]["segments"]:
                    merged[k]["segments"] = parsed_a[k]["segments"]
                if not merged[k]["rules"]:
                    merged[k]["rules"] = parsed_a[k]["rules"]
                if not merged[k].get("pairs"):
                    merged[k]["pairs"] = parsed_a[k].get("pairs", [])
        else:
            merged[k] = parsed_a[k]

    rows: List[Tuple[str, str, str, str]] = []
    for base_id in sorted(merged.keys()):
        entry = merged[base_id]
        # Prefer passA batch_id if present (easier to cross-reference original request)
        if base_id in parsed_a:
            batch_id = parsed_a[base_id].get("batch_id", entry.get("batch_id", base_id))
        else:
            batch_id = entry.get("batch_id", base_id)
        original = original_texts.get(base_id, "")
        segs_str = "\n".join(entry.get("segments", []))
        rules_str = "\n".join(entry.get("rules", []))
        rows.append((batch_id, original, segs_str, rules_str))

    write_csv(rows, Path(args.out_csv))
    write_md(rows, Path(args.out_md))

    # v2 (1a): reegli-tasemel pikk tabel — üks reegel/rida + deterministlik
    # lähtelõigu join segments.jsonl-ist (SEGMENT_HASH kontrolliga).
    if args.out_rules_xlsx:
        segments = load_segments(Path(args.segments))
        long_rows = build_long_rows(merged, segments)
        write_long_rules(long_rows, Path(args.out_rules_xlsx))
        miss = sum(1 for r in long_rows if not r["segment_text"])
        print(f"[ok] Wrote {len(long_rows)} rule-level rows to {args.out_rules_xlsx}"
              f" (segment_text puudub: {miss})")
    if args.out_tsv:
        write_tsv(rows, Path(args.out_tsv))
    if args.out_csv_semicolon:
        write_csv_semicolon(rows, Path(args.out_csv_semicolon))
    if args.out_xlsx:
        write_xlsx(rows, Path(args.out_xlsx))
    print(f"[ok] Wrote {len(rows)} rows to {args.out_csv} and {args.out_md}"
          f"{' and ' + args.out_tsv if args.out_tsv else ''}"
          f"{' and ' + args.out_csv_semicolon if args.out_csv_semicolon else ''}"
          f"{' and ' + args.out_xlsx if args.out_xlsx else ''}")


if __name__ == "__main__":
    main()
