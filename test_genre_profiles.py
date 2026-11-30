"""Žanri-profiilid (classify_genre + Method 5 GENRE_MANUAL leevendus).
Ad-hoc regressioonitest (mitte pytest) -- jooksuta käsitsi pärast žanri-
loogika muudatusi.
"""
import spacy
import pandas as pd
from rule_extractor import (classify_genre, extract_operational_from_sentence,
                             clean_text, _repair_runons,
                             GENRE_WEB, GENRE_MANUAL)

nlp = spacy.load("en_core_web_trf")

MANUAL_TEXT = (
    "Turn off the main valve before servicing the unit. "
    "Check the pressure gauge daily. "
    "Replace the filter every three months. "
    "Record the maintenance date in the logbook. "
    "Inspect the seals for wear. "
    "Tighten all bolts to specification."
)

WEB_NAV_TEXT = (
    "Learn more about our programs on this page. "
    "Visit our website for additional details. "
    "Contact us for further assistance. "
    "See the following section for guidance. "
    "Read the full report on this webinar page."
)

REGULATORY_TEXT = (
    "The operator must submit a monitoring report every quarter. "
    "A facility may discharge wastewater only after obtaining a permit. "
    "Generators are prohibited from mixing hazardous waste with used oil. "
    "The permittee shall maintain records for five years. "
    "Facilities that exceed the threshold must notify the state agency."
)

SHORT_TEXT = "Turn off the valve. Check the gauge."

print("=== Süntetilised žanri-otsused ===")
cases = [
    ("manual (bare imperatiivid, nav 0, modaal 0)", MANUAL_TEXT, GENRE_MANUAL),
    ("web (nav-tihe)", WEB_NAV_TEXT, GENRE_WEB),
    ("regulatiivne (modaali-tihe)", REGULATORY_TEXT, GENRE_WEB),
    ("liiga lühike (<5 lauset) -> vaikimisi web", SHORT_TEXT, GENRE_WEB),
]
ok = True
for desc, text, expect in cases:
    doc = nlp(text)
    got = classify_genre(doc)
    status = "OK" if got == expect else "FAIL"
    if status == "FAIL":
        ok = False
    print(f"[{status}] {desc}: oodatud={expect}, saadud={got}")

print()
print("=== Method 5 GENRE_MANUAL leevendus ===")
doc = nlp(MANUAL_TEXT)
sents = list(doc.sents)
bare_sent = sents[1]  # "Check the pressure gauge daily."
r_web = extract_operational_from_sentence(bare_sent.text, bare_sent, genre=GENRE_WEB)
r_manual = extract_operational_from_sentence(bare_sent.text, bare_sent, genre=GENRE_MANUAL)
print(f"lause: {bare_sent.text!r}")
print(f"  GENRE_WEB    -> {[r['action'] for r in r_web]} (oodatud: tühi, nav pole trigger)")
print(f"  GENRE_MANUAL -> {[r['action'] for r in r_manual]} (oodatud: 1 reegel)")
if r_web or not r_manual:
    ok = False
    print("  [FAIL]")
else:
    print("  [OK]")

# Nav-värav peab kehtima ka GENRE_MANUAL puhul (turvavõrk ei kao)
nav_doc = nlp(WEB_NAV_TEXT)
nav_sent = list(nav_doc.sents)[0]  # "Learn more about our programs on this page."
r_manual_nav = extract_operational_from_sentence(nav_sent.text, nav_sent, genre=GENRE_MANUAL)
print(f"\nlause (nav, GENRE_MANUAL): {nav_sent.text!r}")
print(f"  -> {[r['action'] for r in r_manual_nav]} (oodatud: tühi, nav-värav kehtib igal žanril)")
if r_manual_nav:
    ok = False
    print("  [FAIL]")
else:
    print("  [OK]")

print()
print("=== Reaalne EPA-korpus: žanri-jaotus (peaks olema peaaegu 100% web) ===")
df = pd.read_excel("out_verify_v1/master_rules_table_claude_verified.xlsx",
                    engine="openpyxl", usecols=["original"])
sample = df["original"].dropna().sample(min(120, len(df)), random_state=7)
dist = {"web": 0, "manual": 0}
manual_snippets = []
for txt in sample:
    try:
        text = clean_text(txt)
        if not text or len(text) < 20:
            continue
        doc = nlp(text[:4000])
        try:
            repaired = _repair_runons(text[:4000], doc)
            if repaired != text[:4000]:
                doc = nlp(repaired)
        except Exception:
            pass
        g = classify_genre(doc)
        if g == "manual":
            manual_snippets.append(text[:200])
        dist[g] += 1
    except Exception as e:
        print("  viga:", e)
print(f"  n={sum(dist.values())}: {dist}")
if manual_snippets:
    print("  'manual' klassifitseeritud lehtede algus (käsitsi kontrolliks):")
    for s in manual_snippets:
        print("   -", s.replace("\n", " ")[:150])
if dist["manual"] / max(sum(dist.values()), 1) > 0.05:
    print("  [WARN] ootamatult palju 'manual' klassifikatsioone EPA korpusel -- kontrolli lävendeid")
    ok = False

print()
print("KOKKUVÕTE:", "KÕIK OK" if ok else "MÕNI TEST EBAÕNNESTUS")
