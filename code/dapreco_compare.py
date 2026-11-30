# -*- coding: utf-8 -*-
"""dapreco_compare.py — DAPRECO (Robaldo jt 2020) vs meie ekstraktor:
osavõrdlus GDPR provisioonide tasemel.

DAPRECO KB (ext_corpora/daprecokb/gdpr/rioKB_GDPR.xml, LegalRuleML/reified
I/O-loogika, 966 reeglit) EI OLE span-gold: reeglid on formaalloogika,
viited GDPR provisioonidele lrml:Association + lrml:LegalReference
ankrute kaudu (GDPR:art_X__para_Y__...__point_Z).

Võrdluse disain (kohene, provisiooni-tasemel):
  1. GDPR EN tekst: gdpr-info.eu artikli-lehed (art 1-99), parsitud
     (art, para, point) -> tekst. Vahemällu gdpr_text_cache.json.
  2. DAPRECO: statementsN -> ankur -> (art, para, point); iga
     ConstitutiveStatement kommentaar kannab operaatorit
     (Obligation/Permission/Entailment).
  3. Meie ekstraktor jookseb iga ankru tekstil (kõva pass +
     GENRE_TRIGGERS=1) -> modal_type hulk ankru kohta.
  4. Mõõdud:
     - operaatori/modali jaotuste võrdlus (aggregaat)
     - ankru-taseme kattuvus: DAPRECO Obligation-ankrutel meie
       obligation/prohibition/recommendation hit; Permission-ankrutel
       permission hit; üldine any-rule kattuvus.

Väljund: out/dapreco_compare.json (+ konsoolikokkuvõte).

Kasutus:
  RULE_EXTRACTOR_GPU=1 .venv/Scripts/python.exe -X utf8 dapreco_compare.py
"""
import json
import os
import re
import sys
import time
import urllib.request
from collections import Counter, defaultdict

BASE = os.path.dirname(os.path.abspath(__file__))
KB = os.path.join(BASE, "ext_corpora", "daprecokb", "gdpr",
                  "rioKB_GDPR.xml")
CACHE = os.path.join(BASE, "ext_corpora", "daprecokb",
                     "gdpr_text_cache.json")
sys.path.insert(0, BASE)

os.environ["RULE_EXTRACTOR_INPUT_XLSX"] = "nonexistent.xlsx"
os.environ["RULE_EXTRACTOR_ENABLE_SOFT"] = "0"
os.environ["RULE_EXTRACTOR_GENRE_TRIGGERS"] = "1"

OUT = os.path.join(BASE, "out", "dapreco_compare.json")


# ---------------------------------------------------------------- GDPR tekst

def _strip_tags(html_frag):
    txt = re.sub(r"(?s)<sup>.*?</sup>", " ", html_frag)
    txt = re.sub(r"<[^>]+>", " ", txt)
    import html as _h
    return re.sub(r"\s+", " ", _h.unescape(txt)).strip()


def _clean(txt):
    return re.sub(r"\s+", " ", txt).strip()


def _points(lst):
    """Loendi otsesed <li>-elemendid; liigsed mähis-loendid
    (<ol><ol><ol>…, esineb gdpr-info.eu lehtedel) lahti kerides."""
    while lst is not None:
        lis = lst.find_all("li", recursive=False)
        if lis:
            return lis
        lst = lst.find(["ol", "ul"])
    return []


def parse_article_page(raw, art_no):
    """gdpr-info.eu artikli-leht -> {(para, point): tekst}.

    Kolm leheküljeformaadid: <ol>-loendid (nummerdatud paragrahvid,
    pesastatud ol = punktid a,b,c), <sup>N</sup>-numbrid ühes <p>-s,
    vormindamata põhitekst. para=None tähendab paragrahvita teksti;
    (para, None) on kogu paragrahvi tekst (punkte kaasa arvatud)."""
    from bs4 import BeautifulSoup
    out = {}
    # HTML5 implied-end-tag semantika: </li> enne loendi-sulgusmärkendeid
    # kuulub tegelikult nende järele (nt art 28 vigane märgend)
    raw = re.sub(r"</li>((?:\s*</(?:ol|ul)>)+)", r"\1</li>", raw)
    soup = BeautifulSoup(raw, "lxml")
    content = soup.find("div", class_="entry-content")
    if not content:
        return out
    for div in content.find_all(
            "div", class_=lambda c: c and
            ("empfehlung" in c or "feedback" in c)):
        div.decompose()
    lst = content.find(["ol", "ul"])
    if lst is not None:
        for sup in content.find_all("sup"):
            sup.decompose()
        # artikli ülemsed elemendid järjest: loendi(ti) li-elemendid +
        # orb-<li>-elemendid (nt art 28 vigase pesastuse tõttu loendist väljas)
        items = []
        for child in content.children:
            name = getattr(child, "name", None)
            if name in ("ol", "ul"):
                items.extend(_points(child))
            elif name == "li":
                items.append(child)
        for idx, li in enumerate(items, 1):
            nested = li.find(["ol", "ul"])
            if nested is not None:
                pts = [_clean(pli.get_text(" ", strip=True))
                       for pli in _points(nested)]
                for pidx, pt in enumerate([p for p in pts if p], 1):
                    out[(idx, chr(ord("a") + pidx - 1))] = pt
            full = _clean(li.get_text(" ", strip=True))
            if full:
                out[(idx, None)] = full
        if out:
            return out
        out = {}
    # <sup>N</sup>-numbriga paragrahvid (nt art 44) — töötle HTML-stringina
    html_str = str(content)
    sup = re.split(r"<sup[^>]*>(\d+)</sup>", html_str)
    if len(sup) > 2:
        for i in range(1, len(sup) - 1, 2):
            txt = _strip_tags(sup[i + 1])
            if txt:
                out[(int(sup[i]), None)] = txt
        pre = _strip_tags(sup[0])
        if pre:
            out[(None, None)] = pre
        return out
    txt = _clean(content.get_text(" ", strip=True))
    if txt:
        out[(None, None)] = txt
    return out


def fetch_gdpr_text():
    """Tagasta {art_no: {(para, point): tekst}} — vahemälust või scrape."""
    if os.path.exists(CACHE):
        with open(CACHE, encoding="utf-8") as f:
            data = json.load(f)
        return {int(a): {tuple(json.loads(k)): v for k, v in ps.items()}
                for a, ps in data.items()}
    arts = {}
    for art in range(1, 100):
        url = f"https://gdpr-info.eu/art-{art}-gdpr/"
        try:
            req = urllib.request.Request(
                url, headers={"User-Agent": "Mozilla/5.0"})
            raw = urllib.request.urlopen(req, timeout=30).read()
            raw = raw.decode("utf-8", errors="replace")
        except Exception as exc:  # noqa: BLE001
            print(f"  art {art}: FETCH FAIL {type(exc).__name__}",
                  flush=True)
            continue
        arts[art] = parse_article_page(raw, art)
        if art % 10 == 0:
            print(f"  scraped {art}/99", flush=True)
        time.sleep(0.15)
    with open(CACHE, "w", encoding="utf-8") as f:
        json.dump({str(a): {json.dumps(k): v for k, v in ps.items()}
                   for a, ps in arts.items()}, f, ensure_ascii=False)
    return arts


# ------------------------------------------------------------- DAPRECO KB

_ANCHOR_RE = re.compile(
    r"GDPR:art_(\d+)(?:__para_(\d+))?(?:.*?point_([a-z]))?$")


def parse_kb():
    """Tagasta [(ankur_key, operaator, (art, para, point))] DAPRECO KB-st."""
    raw = open(KB, encoding="utf-8").read()
    # 1. LegalReference: refersTo -> GDPR ankur
    ref2anchor = dict(re.findall(
        r'<lrml:LegalReference refersTo="([^"]+)" refID="([^"]+)"', raw))
    # 2. Association: statementsN -> gdprRef
    ref2stmt = dict(re.findall(
        r"<lrml:appliesSource keyref=\"#([^\"]+)\"\s*/>\s*"
        r"<lrml:toTarget keyref=\"#(statements\d+)\"", raw))
    # pööra: statementsN -> ref
    stmt2ref = {stmt: ref for ref, stmt in ref2stmt.items()}
    # 3. ConstitutiveStatement plokk: statementsNFormulaK + operaator
    blocks = re.findall(
        r'<lrml:ConstitutiveStatement key="(statements\d+)Formula\d+">\s*'
        r"<!--\s*(\w+):", raw)
    out = []
    unmatched_anchor = 0
    for stmt, op in blocks:
        ref = stmt2ref.get(stmt)
        anchor = ref2anchor.get(ref) if ref else None
        art = para = point = None
        if anchor:
            m = _ANCHOR_RE.match(anchor)
            if m:
                art = int(m.group(1))
                para = int(m.group(2)) if m.group(2) else None
                point = m.group(3)
            else:
                unmatched_anchor += 1
        out.append({"statement": stmt, "operator": op, "anchor": anchor,
                    "art": art, "para": para, "point": point})
    return out, unmatched_anchor


# -------------------------------------------------------------------- main

def main():
    import rule_extractor as rx

    kb, unmatched = parse_kb()
    op_dist = Counter(k["operator"] for k in kb)
    n_stmts = len({k["statement"] for k in kb})
    print(f"DAPRECO: {len(kb)} reeglit, {n_stmts} provisiooni-gruppi, "
          f"operaatorid: {dict(op_dist)}, matmata ankruid: {unmatched}",
          flush=True)

    arts = fetch_gdpr_text()
    print(f"GDPR tekst: {len(arts)} artiklit", flush=True)

    def anchor_text(k):
        ps = arts.get(k["art"])
        if not ps:
            return None
        if (k["para"], k["point"]) in ps:
            return ps[(k["para"], k["point"])]
        if (k["para"], None) in ps:
            return ps[(k["para"], None)]
        if (None, None) in ps:
            return ps[(None, None)]
        return None

    # Meie ekstraktor ankru-tekstide peal (unikaalsetel)
    texts = {}
    for k in kb:
        t = anchor_text(k)
        if t and t not in texts:
            texts[t] = None
    print(f"unikaalseid ankru-tekste: {len(texts)}", flush=True)
    for i, t in enumerate(texts):
        try:
            rules, _ = rx.process_row(t)
        except Exception:
            rules = []
        texts[t] = sorted({r.get("modal_type") or "" for r in rules
                           if r.get("modal_type")})
        if (i + 1) % 100 == 0:
            print(f"  ekstrakt {i+1}/{len(texts)}", flush=True)

    # Võrdlus
    our_modal = Counter()
    anchor_stats = {"total": 0, "text_found": 0, "any_rule": 0}
    op_rows = defaultdict(lambda: {"n": 0, "text": 0, "any": 0,
                                   "match": 0})
    MATCH = {"Obligation": {"obligation", "prohibition", "recommendation"},
             "Permission": {"permission"}}
    for k in kb:
        t = anchor_text(k)
        row = op_rows[k["operator"]]
        row["n"] += 1
        anchor_stats["total"] += 1
        if not t:
            continue
        anchor_stats["text_found"] += 1
        row["text"] += 1
        ours = set(texts[t])
        for mtype in ours:
            our_modal[mtype] += 1
        if ours:
            anchor_stats["any_rule"] += 1
            row["any"] += 1
            if ours & MATCH.get(k["operator"], set()):
                row["match"] += 1

    summary = {
        "dapreco": {
            "rules": len(kb),
            "statement_groups": n_stmts,
            "operator_dist": dict(op_dist),
            "unmatched_anchors": unmatched,
        },
        "gdpr_text": {"articles": len(arts),
                      "unique_anchor_texts": len(texts)},
        "anchors": anchor_stats,
        "our_modal_type_on_anchor_texts": dict(our_modal.most_common()),
        "per_operator": {
            op: {**row,
                 "coverage_any": round(row["any"] / row["text"], 4)
                 if row["text"] else None,
                 "match_rate": round(row["match"] / row["text"], 4)
                 if row["text"] else None}
            for op, row in op_rows.items()},
    }
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(summary, f, ensure_ascii=False, indent=2)
    print(json.dumps(summary, ensure_ascii=False, indent=2), flush=True)
    print("VALMIS ->", OUT, flush=True)


if __name__ == "__main__":
    main()
