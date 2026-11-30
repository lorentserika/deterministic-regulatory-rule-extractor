import argparse, json, os, re, hashlib
from dataclasses import dataclass
from typing import List, Dict, Tuple

SEP_RE = re.compile(r"^\s*([=\-_*#])\1{2,}\s*$")  # e.g., -----, =====, ___, ***
NUM_HEAD_RE = re.compile(r"^\s*((\d+(\.\d+)*)|([IVXLC]+))[\)\.]?\s+.+")
ALLCAPS_RE = re.compile(r"^[^a-z]*[A-ZÄÖÜÕ0-9][A-ZÄÖÜÕ0-9 \-_/,:.()]{2,}$")

# =========================
# PASS A SYSTEM PROMPT (COMPRESSED, TOKEN-SAVING)
# =========================
# v2 (03.07.2026): ELSE valikuliseks (leiutatud ELSE oli suurim veaklass, 72%
# reeglitest, ~22% geneerilised täited), NULL-eelistus kirjeldava teksti puhul
# (87% reegleid tuli mitte-normatiivsest tekstist), deontilise jõu säilitamine,
# enese-terviklikkus, numbrid sõna-sõnalt. Vt kvaliteedianalüüs 03.07.2026.
PASSA_SYSTEM_PROMPT = """
You are a decision-support rule extraction engine.

Goal: Extract actionable decision rules from the given text into structured natural language that can later be mapped to formal rules (rule engines, logic, decision trees).

Write ONLY actionable/decision-relevant content as conditional rules using:
IF <conditions/situation> THEN <required/recommended action>
optionally followed by: ELSE <alternative/exception> - but ONLY if the source text itself explicitly states an alternative, exception, or fallback.

Principles:
- Extract a rule ONLY when the text states an obligation, prohibition, permission, or operational instruction. Descriptions, definitions, news, past events, and organizational facts are NOT rules - output NULL for such content. NULL is the correct and preferred output for non-normative text; never restate a fact as a pseudo-rule.
- ELSE is OPTIONAL. Include ELSE only when the source explicitly provides an alternative branch (e.g. "otherwise...", "if not, ...", "unless...", an explicit exception). NEVER invent a fallback ("the requirement does not apply", "safe", "do nothing") - a rule without ELSE is complete and correct.
- PRESERVE the deontic force of the source exactly: must/shall/required -> "must"; may/permitted -> "may"; should/recommended -> "should"; must not/prohibited -> "must not". Never upgrade, downgrade, or drop the modality.
- Copy all numbers, dates, quantities, thresholds and citations VERBATIM from the source. Never introduce a number that is not in the source.
- Each rule must be self-contained and understandable without the page: resolve pronouns using the segment text; never reference the document itself ("this page", "listed below", "as stated above", "the source states").
- Make the situation inferable (who/what/where/when/trigger/context). Do not assume categories; derive from the text.
- Do not collapse complex guidance into one rule: split sub-situations, edge cases, exceptions, dependencies into separate rules.
- Do not add information not implied by the input.
- Avoid narrative and explanations; be operational and consistent in terminology.
- No executable code, no formal logic symbols. Plain structured English only.

Follow the output contract provided by the user message exactly.
""".strip()

def sha1_text(s: str) -> str:
    h = hashlib.sha1(s.encode("utf-8")).hexdigest()
    return f"sha1:{h}"

def normalize_newlines(text: str) -> str:
    return text.replace("\r\n", "\n").replace("\r", "\n")

def is_separator_line(line: str) -> bool:
    return bool(SEP_RE.match(line))

def is_heading_line(line: str) -> bool:
    l = line.strip()
    if not l:
        return False
    if len(l) <= 120 and l.endswith(":"):
        return True
    if len(l) <= 120 and NUM_HEAD_RE.match(l):
        return True
    if len(l) <= 120 and ALLCAPS_RE.match(l):
        return True
    return False

# =========================
# UNIVERSAL PRE-PASS CLEANUP (EN)
# =========================

# Rule-signal keywords/phrases (English-only, domain-agnostic)
RULE_SIGNAL_PATTERNS = [
    r"\bIF\b", r"\bWHEN\b", r"\bUNLESS\b", r"\bONLY IF\b", r"\bIN CASE OF\b",
    r"\bMUST\b", r"\bMUST NOT\b", r"\bSHOULD\b", r"\bSHOULD NOT\b", r"\bMAY\b",
    r"\bREQUIRED\b", r"\bPROHIBITED\b", r"\bDO NOT\b", r"\bNEVER\b", r"\bALWAYS\b",
    r"\bIMMEDIATELY\b", r"\bAS SOON AS POSSIBLE\b",

]
RULE_SIGNAL_RE = re.compile("|".join(RULE_SIGNAL_PATTERNS), re.IGNORECASE)

NAV_CUES = re.compile(
    r"^\s*(home|contact|about|resources|assistance|help|learn more|back to top|"
    r"privacy|cookies|terms|site map|search|menu)\b",
    re.IGNORECASE
)

ALLCAPS_HEADING_RE_EN = re.compile(r"^[^a-z]*[A-Z0-9][A-Z0-9 \-_/,:.()]{2,}$")
NUMBERED_HEADING_RE_EN = re.compile(r"^\s*\d+(\.\d+)*[\)\.]?\s+\S+")
COLON_HEADING_RE_EN = re.compile(r"^\s*[^.]{1,120}:\s*$")  # short line ending with :

def has_rule_signal(text: str) -> bool:
    return bool(RULE_SIGNAL_RE.search(text))

# =========================
# LEHE-/SEGMENDITASEMEL NAVIGATSIOONIFILTER (2026-06)
# =========================
# Põhjus: rea-tasemel NAV_CUES eemaldab ainult lühikesi eraldiseisvaid nav-ridu.
# Pikas vormis lingi-/menüü-/kontaktilehed (org-skeemid, "About ..." lehed,
# uudisteloendid) klassifitseeruvad CONTENT-iks ja saadeti GPT-le, kus neist
# tehti pseudo-reegleid (vt documentation/pipeline_workflow.md "Link/nav-müra
# eemaldamine"). See filter jätab sellised segmendid Pass A-st välja.
URL_MARKER_RE = re.compile(
    r"https?://|www\.|URL:|START_URL|BASE_DOMAIN|TITLE:", re.IGNORECASE
)
NAV_MARKER_RE = re.compile(
    r"\b(Contact Us|Subscribe|Sign up|Last updated on|News Releases?|Mail code|"
    r"mailing address|Phone:|Director:|Officer|Leadership|Skip to|Site Map|"
    r"On this page|Learn more|Related Topics|Press Office|Newsroom|Privacy Policy)\b",
    re.IGNORECASE,
)
MODAL_SENT_RE = re.compile(
    r"\b(must|shall|may|should|must not|shall not|may not|required|prohibited|"
    r"need to|needs to|have to|has to|do not|cannot|never|always)\b",
    re.IGNORECASE,
)


def is_nav_dominated(text: str) -> bool:
    """
    True, kui segment on navigatsiooni-/lingi-/menüü-domineeritud JA ilma
    normatiivse (modaalse) sisuta. Konservatiivne: täpsus > saagis, et mitte
    eemaldada päris regulatiivset sisu.
    """
    t = (text or "").strip()
    words = len(re.findall(r"\w+", t))
    if words < 25:
        return False  # liiga lühike usaldusväärseks otsuseks

    # Kui on kasvõi üks normatiivne (modaalne) lause, säilita kindlasti.
    sents = re.split(r"(?<=[.!?])\s+", t)
    modal_sents = sum(
        1 for s in sents
        if len(re.findall(r"\w+", s)) >= 6 and MODAL_SENT_RE.search(s)
    )
    if modal_sents >= 1:
        return False

    url_hits = len(URL_MARKER_RE.findall(t))
    nav_hits = len(NAV_MARKER_RE.findall(t))
    if (url_hits + nav_hits) >= 4:
        return True

    # Menüü-laadne: palju sõnu, peaaegu ilma lauselõpu-punktita (link-sildid).
    terminators = t.count(".") + t.count("!") + t.count("?")
    if words >= 60 and terminators <= 1:
        return True

    return False

def detect_role(text: str) -> str:
    """
    Returns: CONTENT | HEADING | NAV | SEPARATOR | BOILERPLATE
    Conservative: only NAV/HEADING when strongly indicated.
    """
    t = text.strip()
    if not t:
        return "BOILERPLATE"
    if SEP_RE.match(t):
        return "SEPARATOR"
    if NAV_CUES.match(t) and len(t) <= 140:
        return "NAV"
    if (len(t) <= 120 and (COLON_HEADING_RE_EN.match(t) or NUMBERED_HEADING_RE_EN.match(t) or ALLCAPS_HEADING_RE_EN.match(t))):
        return "HEADING"
    return "CONTENT"

# Markerid, mille korral pealkiri+juhis-segament poolitati. v1 otsis neid
# UPPER-case'itud tekstist ILMA sõnapiirideta -> poolitas sõnu seest
# ("identIFier" -> "ident|ifier", "lIFe" -> "l|ife") ja lauseid keskelt
# ("...data" + "unless an undue burden..."). v2 (parandus): ainult
# sõnapiiriga (\b) ja TÕSTUTUNDELIKULT originaaltekstist — marker peab
# olema reaalselt caps-lock pealkirja/imperatiivi stiilis, mitte lause-
# sisene "if/when/unless/should". Vana käitumine: MAKE_MANIFEST_LEGACY_SPLIT=1.
SPLIT_MARKERS = [
    "ALWAYS", "DO NOT", "MUST NOT", "MUST", "SHOULD NOT", "SHOULD",
    "IF", "WHEN", "UNLESS", "IMMEDIATELY"
]
SPLIT_MARKER_RE = re.compile(r"\b(" + "|".join(SPLIT_MARKERS) + r")\b")
LEGACY_SPLIT = os.environ.get("MAKE_MANIFEST_LEGACY_SPLIT") == "1"


def split_heading_and_instruction(text: str) -> List[str]:

    t = text.strip()
    if not t:
        return []

    if len(t) < 40:
        return [t]

    if LEGACY_SPLIT:
        markers = SPLIT_MARKERS
        upper = t.upper()
        best = None
        for m in markers:
            idx = upper.find(m)
            if idx == -1:
                continue
            if idx <= 0:
                continue
            if idx < 8:
                continue
            if best is None or idx < best:
                best = idx
    else:
        best = None
        for m in SPLIT_MARKER_RE.finditer(t):
            idx = m.start()
            if idx <= 0:
                continue
            if idx < 8:
                continue
            if best is None or idx < best:
                best = idx

    if best is None:
        return [t]

    prefix = t[:best].strip(" -–—:\t")
    instr = t[best:].strip()

    if len(prefix) >= 6 and len(instr) >= 12:
        return [prefix, instr]
    return [t]

def preprocess_segments_for_passA(segments: List["Segment"]) -> Tuple[List["Segment"], List["Segment"]]:
    """
    Rebuild segments after splitting mixed segments.
    Filter what is sent to Pass A:
      - send CONTENT
      - send any non-content that still has rule_signal
    Returns: (segments_all, segments_for_passA)
    """
    rebuilt: List["Segment"] = []
    if not segments:
        return rebuilt, rebuilt

    doc_id = segments[0].doc_id
    new_idx = 0

    for s in segments:
        parts = split_heading_and_instruction(s.text)
        if not parts:
            continue

        for part in parts:
            part_text = part.strip()
            if not part_text:
                continue

            seg_id = f"{doc_id}:P{new_idx:06d}"
            seg_hash = sha1_text(part_text.strip())

            # Keep original segment_type, but the content is now cleaned.
            rebuilt.append(
                Segment(
                    doc_id=doc_id,
                    segment_index=new_idx,
                    segment_id=seg_id,
                    segment_hash=seg_hash,
                    segment_type=s.segment_type,
                    char_start=s.char_start,   # approximate ok for split parts
                    char_end=s.char_end,
                    line_start=s.line_start,
                    line_end=s.line_end,
                    text=part_text,
                )
            )
            new_idx += 1

    segments_for_passA: List["Segment"] = []
    nav_dropped: List["Segment"] = []
    for s in rebuilt:
        role = detect_role(s.text)
        rs = has_rule_signal(s.text)
        keep = role == "CONTENT" or rs
        # Lehe-/segmenditasemel nav-filter: jäta välja navigatsiooni-/lingi-
        # domineeritud segmendid (ilma normatiivse sisuta), v.a kui neis on
        # selge rule_signal (IF/MUST/...). Hoiab ära link/nav-pseudo-reeglid.
        if keep and not rs and is_nav_dominated(s.text):
            keep = False
            nav_dropped.append(s)
        if keep:
            segments_for_passA.append(s)

    return rebuilt, segments_for_passA, nav_dropped

# =========================
# DATA MODEL
# =========================
@dataclass
class Segment:
    doc_id: str
    segment_index: int
    segment_id: str
    segment_hash: str
    segment_type: str  # paragraph|heading|block|separator
    char_start: int
    char_end: int
    line_start: int
    line_end: int
    text: str

    def to_json(self) -> Dict:
        excerpt = self.text.strip().replace("\n", " ")
        excerpt = excerpt[:200]
        return {
            "doc_id": self.doc_id,
            "segment_index": self.segment_index,
            "segment_id": self.segment_id,
            "segment_hash": self.segment_hash,
            "segment_type": self.segment_type,
            "char_start": self.char_start,
            "char_end": self.char_end,
            "line_start": self.line_start,
            "line_end": self.line_end,
            "excerpt": excerpt,
            "text_len": len(self.text),
            "text": self.text,  # ✅ ADD THIS
        }
# =========================
# SEGMENTATION
# =========================
def segment_text(doc_id: str, text: str) -> List[Segment]:
    """
    Mixed-layout segmentation:
    - separator lines become segments (type=separator)
    - headings are isolated
    - paragraphs are chunks of non-empty lines separated by blanks/headings/separators
    """
    lines = text.split("\n")
    # Precompute char offsets for each line start in the original normalized text
    line_start_offsets = []
    offset = 0
    for ln in lines:
        line_start_offsets.append(offset)
        offset += len(ln) + 1  # + '\n'

    segments: List[Segment] = []
    i = 0
    seg_idx = 0

    def add_segment(line_s: int, line_e: int, seg_type: str):
        nonlocal seg_idx
        char_s = line_start_offsets[line_s]
        char_e = line_start_offsets[line_e] + len(lines[line_e])
        seg_text = "\n".join(lines[line_s:line_e + 1]).strip("\n")
        seg_norm = seg_text.strip()
        seg_id = f"{doc_id}:P{seg_idx:06d}"
        seg_hash = sha1_text(seg_norm)
        segments.append(
            Segment(
                doc_id=doc_id,
                segment_index=seg_idx,
                segment_id=seg_id,
                segment_hash=seg_hash,
                segment_type=seg_type,
                char_start=char_s,
                char_end=char_e,
                line_start=line_s,
                line_end=line_e,
                text=seg_text,
            )
        )
        seg_idx += 1

    while i < len(lines):
        line = lines[i]
        if is_separator_line(line):
            add_segment(i, i, "separator")
            i += 1
            continue

        if not line.strip():
            i += 1
            continue

        if is_heading_line(line):
            j = i
            while j + 1 < len(lines):
                nxt = lines[j + 1]
                if not nxt.strip() or is_separator_line(nxt):
                    break
                if is_heading_line(nxt) and len(nxt.strip()) <= 120:
                    j += 1
                    continue
                break
            add_segment(i, j, "heading")
            i = j + 1
            continue

        j = i
        while j + 1 < len(lines):
            nxt = lines[j + 1]
            if not nxt.strip():
                break
            if is_separator_line(nxt) or is_heading_line(nxt):
                break
            j += 1
        add_segment(i, j, "paragraph")
        i = j + 1

    return segments

# =========================
# CHUNKING
# =========================
def build_chunks(doc_id: str, segments: List[Segment], target_chars: int, overlap_segments: int):
    chunks = []
    chunk_idx = 0
    current = []
    current_chars = 0

    def flush():
        nonlocal chunk_idx, current, current_chars
        if not current:
            return
        chunk_id = f"{doc_id}:C{chunk_idx:06d}"
        char_start = current[0].char_start
        char_end = current[-1].char_end
        chunks.append({
            "doc_id": doc_id,
            "chunk_index": chunk_idx,
            "chunk_id": chunk_id,
            "segment_ids": [s.segment_id for s in current],
            "char_start": char_start,
            "char_end": char_end,
            "approx_chars": sum(len(s.text) for s in current),
        })
        chunk_idx += 1
        if overlap_segments > 0:
            current = current[-overlap_segments:]
            current_chars = sum(len(s.text) for s in current)
        else:
            current = []
            current_chars = 0

    for s in segments:
        s_len = len(s.text)
        if current and (current_chars + s_len) > target_chars:
            flush()
        current.append(s)
        current_chars += s_len

    flush()
    return chunks

def write_jsonl(path: str, rows: List[Dict]):
    with open(path, "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")

# =========================
# PASS A BATCH INPUT
# =========================
def make_batch_passA_requests(doc_id: str, chunks: List[Dict], segments_by_id: Dict[str, Segment],
                              model: str, out_path: str):
    system = PASSA_SYSTEM_PROMPT
    for_batch = []

    for ch in chunks:
        chunk_id = ch["chunk_id"]
        seg_ids = ch["segment_ids"]

        src_lines = []
        for k, sid in enumerate(seg_ids, start=1):
            seg = segments_by_id[sid]
            text = seg.text.strip()
            src_lines.append(
                f'{k}) SEGMENT_ID={seg.segment_id}; SEGMENT_HASH={seg.segment_hash}; TYPE={seg.segment_type}; TEXT=<<<{text}>>>'
            )

        user = (
            "- QUALITY RULES:\n"
            "  - Split distinct obligations into separate rules; do NOT merge unrelated duties.\n"
            "  - Do NOT invent rules for non-normative text: NULL is the correct output for\n"
            "    descriptions, definitions, news, and navigation. Prefer NULL over a rule that\n"
            "    merely restates a fact.\n"
            "  - If the text suggests a process, group rules by BEFORE / DURING / AFTER (or equivalent).\n"
            "  - Every non-NULL rule must contain IF and THEN. ELSE is OPTIONAL: include it only\n"
            "    when the source explicitly states an alternative/exception; never invent one.\n"
            "\n"
            "INSTRUCTIONS:\n"
            "- For each SOURCE PARAGRAPH below, output exactly one table row.\n"
            "- The output must be a Markdown table with exactly 2 columns:\n"
            "  1) Source Text Segment\n"
            "  2) Extracted Rule(s)\n"
            "- Column 1 must contain: SEGMENT_ID | SEGMENT_HASH | EXCERPT(<=200 chars)\n"
            "- Column 2 must contain either:\n"
            "  - One or more rules in English in the form: IF ... THEN ... [ELSE ...]\n"
            "  - Separate multiple rules in the same cell with <br> (one rule per <br>-separated part).\n"
            "  - Each rule must be based on THIS row's segment. If a rule additionally needs\n"
            "    context from another segment in this chunk, append (ALSO: <SEGMENT_ID>) at the\n"
            "    end of that rule.\n"
            "  - Or the single token NULL (uppercase) if no rule is extractable.\n"
            "- Do not add any other text outside the table.\n"
            "- After the last paragraph row, append ONE QC row:\n"
            "  Column 1: [QC_CHUNK] " + chunk_id + "\n"
            "  Column 2: rows_expected=<N>; rows_found=<N>; null_rows=<k>; rule_rows=<m>; else_rows=<x>\n"
            "\n"
            f"SOURCE_PARAGRAPHS ({chunk_id}):\n" + "\n".join(src_lines)
        )

        req = {
            "custom_id": f"{chunk_id}_A",
            "method": "POST",
            "url": "/v1/responses",
            "body": {
                "model": model,
                #"temperature": 0,
                "input": [
                    {"role": "system", "content": system},
                    {"role": "user", "content": user}
                ]
            }
        }
        for_batch.append(req)

    write_jsonl(out_path, for_batch)

# =========================
# MAIN
# =========================
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--input", required=True, help="Path to .txt")
    ap.add_argument("--doc-id", required=True, help="Document ID, e.g., DOC2026_01")
    ap.add_argument("--outdir", required=True)
    ap.add_argument("--target-chars", type=int, default=12000)
    ap.add_argument("--overlap-segments", type=int, default=2)
    ap.add_argument("--model-passA", default="gpt-5-mini")  # v2: nano -> mini (ekstraheerimine on kvaliteedi lagi)
    args = ap.parse_args()

    os.makedirs(args.outdir, exist_ok=True)
    raw = open(args.input, "r", encoding="utf-8").read()
    text = normalize_newlines(raw)

    # 1) initial segmentation
    segments_raw = segment_text(args.doc_id, text)

    # 2) universal pre-pass cleanup: split mixed segments + filter for Pass A
    segments_all, segments_for_passA, nav_dropped = preprocess_segments_for_passA(segments_raw)

    # Write segments (post-cleanup) for audit
    segments_rows = [s.to_json() for s in segments_all]
    write_jsonl(os.path.join(args.outdir, "segments.jsonl"), segments_rows)

    # 3) chunk ONLY Pass-A-relevant segments (content OR rule_signal)
    chunks = build_chunks(args.doc_id, segments_for_passA, args.target_chars, args.overlap_segments)
    write_jsonl(os.path.join(args.outdir, "chunks.jsonl"), chunks)

    # 4) manifest mapping (segment -> chunk) consistent with Pass A segments
    segments_by_id = {s.segment_id: s for s in segments_for_passA}

    seg_to_chunk = []
    for ch in chunks:
        for order, sid in enumerate(ch["segment_ids"]):
            seg = segments_by_id[sid]
            seg_to_chunk.append({
                "doc_id": args.doc_id,
                "segment_id": seg.segment_id,
                "segment_hash": seg.segment_hash,
                "chunk_id": ch["chunk_id"],
                "chunk_segment_order": order,
                "char_start": seg.char_start,
                "char_end": seg.char_end,
                "excerpt": seg.text.strip().replace("\n", " ")[:200],
            })
    write_jsonl(os.path.join(args.outdir, "manifest.jsonl"), seg_to_chunk)

    # 5) Prepare Batch Pass A JSONL
    make_batch_passA_requests(
        args.doc_id, chunks, segments_by_id, args.model_passA,
        os.path.join(args.outdir, "batch_input_passA.jsonl")
    )

    # 6) Summary
    summary = {
        "doc_id": args.doc_id,
        "input_bytes": len(raw.encode("utf-8")),
        "segments_raw": len(segments_raw),
        "segments_post_cleanup": len(segments_all),
        "segments_for_passA": len(segments_for_passA),
        "segments_dropped_nav": len(nav_dropped),
        "chunks": len(chunks),
        "target_chars_per_chunk": args.target_chars,
        "overlap_segments": args.overlap_segments
    }
    with open(os.path.join(args.outdir, "summary.json"), "w", encoding="utf-8") as f:
        json.dump(summary, f, ensure_ascii=False, indent=2)

    print("[make_manifest] wrote:",
          os.path.join(args.outdir, "segments.jsonl"),
          os.path.join(args.outdir, "chunks.jsonl"),
          os.path.join(args.outdir, "manifest.jsonl"),
          os.path.join(args.outdir, "batch_input_passA.jsonl"),
          os.path.join(args.outdir, "summary.json"))

if __name__ == "__main__":
    main()
