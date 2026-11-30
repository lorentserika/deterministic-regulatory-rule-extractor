"""M3 'NP is required' fix: modal-hedge värav + span-text detokeniseerimine.
Ad-hoc regressioonitest (mitte pytest) — jooksuta käsitsi pärast igat M3 muudatust.
"""
import spacy
from rule_extractor import extract_modalless_from_sentence

nlp = spacy.load("en_core_web_trf")


def run(sent_text):
    doc = nlp(sent_text)
    rules = extract_modalless_from_sentence(sent_text, doc[:])
    return rules


CASES = [
    # (kirjeldus, lause, oodatav: True=peab reegli andma, False=peab vahele jätma)
    ("modal-hedge 'may require' -> EI TOHI enam anda vale kategoorilist reeglit",
     "Not all utilities identified using this screening tool may require assistance.",
     False),
    ("modal-hedge 'may otherwise require' (advmod vahel)",
     "Specific components of this Supplemental Guidance may otherwise require modification in individual settings.",
     False),
    ("sagedus-hedge 'often require'",
     "Permitting and funding agencies often require such monitoring.",
     False),
    ("EHTNE kategooriline 'Regulations require X' -> PEAB endiselt reegli andma",
     "Regulations require this approach for containers, tanks, and waste piles.",
     True),
    ("EHTNE kategooriline lihtne 'require NP'",
     "The agency requires a completed application.",
     True),
    ("infinitiivi loendimarker 'to:' ei tohi jääda tegevuse algusse",
     "Summary requires EPA to: Establish numerical limits.",
     True),
    ("can ... require väljendab pädevust, mitte kohustust",
     "Under section 4, EPA can by rule require testing after making findings.",
     False),
    ("program mandates kirjeldab programmi, mitte otsest adressaadinormi",
     "The Canadian Shellfish Sanitation Program mandates a partnership in which Fisheries and Oceans Canada opens and closes shellfish areas.",
     False),
    ("abstraktne protsessi vajalikkus ei ole norm",
     "The permitting process for a hazardous waste management facility requires a significant amount of time and effort.",
     False),
    ("abstraktse programmi edu vajalikkus ei ole norm",
     "The long-term success of a source water protection program requires the coordination and participation of the local community.",
     False),
    ("plaani rakendamise vajalikkus ei ole norm",
     "Implementation of the Plan will require an active, committed and diverse partnership of organizations.",
     False),
    ("muutuste kapitalivajadus ei ole norm",
     "These changes require significant capital investment.",
     False),
    ("vormi nõutud väljad ei ole adressaadinorm",
     "Tier II forms require basic facility identification information and employee contact information.",
     False),
    ("aruande sisuline vajadus ei ole adressaadinorm",
     "The annual report requires extensive scientific data for its assessment.",
     False),
    ("aruande require-that ei ole embedded norm",
     "The report requires that operators submit the report.",
     False),
    ("tulemuse require-that ei ole embedded norm",
     "The results require that operators investigate the spill.",
     False),
    ("regulatiivne allikas require-that säilib",
     "The regulation requires that facilities maintain records.",
     True),
    ("subjektita veebipealkiri ei kehtesta kohustust",
     "Requires information about the institution that will sponsor the applicant.",
     False),
    ("gerund-subjekt väljendab praktilist vajalikkust, mitte normi",
     "Determining ecological relevance requires professional judgment.",
     False),
    ("bioloogiline vajadus ei ole norm",
     "Tropical bed bugs (Cimex hemipterus) require a higher average temperature.",
     False),
]

print("=== Modaali-leevenduse värav ===")
ok = True
for desc, sent, expect_rule in CASES:
    rules = run(sent)
    got_rule = len(rules) > 0
    status = "OK" if got_rule == expect_rule else "FAIL"
    if status == "FAIL":
        ok = False
    print(f"[{status}] {desc}")
    print(f"       lause: {sent}")
    print(f"       oodatud reegel: {expect_rule}, saadud: {got_rule} -> {[r['action'] for r in rules]}")
    print()

for sent in (
    "The agency requires a completed application.",
    "The regulation requires the replacement of lead pipes.",
):
    rules = run(sent)
    if not rules or rules[0]["agent"]:
        print(f"[FAIL] nõude allikas ei tohi saada normikandjaks: {sent} -> {rules}")
        ok = False
    else:
        print(f"[OK] nõude allikas eristatud normikandjast: {sent}")

ccomp_rules = run("The regulation requires that facilities maintain records.")
if not ccomp_rules or ccomp_rules[0]["agent"].lower() != "facilities":
    print(f"[FAIL] embedded normikandja kadus: {ccomp_rules}")
    ok = False
else:
    print("[OK] embedded normikandja säilib: facilities")

since_rules = run(
    "Since that 2005 assessment, EPA standards have required further reductions."
)
if not since_rules or since_rules[0]["condition"] is not None:
    print(f"[FAIL] verbita since-fraas ei ole tingimus: {since_rules}")
    ok = False
else:
    print("[OK] verbita since-fraas ei muutu IF-tingimuseks")

print("=== Span-text detokeniseerimine ===")
SPACING_CASES = [
    "The agency requires a permit for containers, tanks, waste piles, and incinerators.",
    "The facility requires the farm's compliance plan.",
]
PASSIVE_CASES = [
    (
        "Post-Closure Care Post-closure care is required for land disposal units that leave waste in place upon closure (i.e., landfills, land treatment units, surface impoundments, or any other hazardous waste management unit that cannot achieve the clean closure standards).",
        "Post-closure care is required for land disposal units",
        "obligation",
    ),
    (
        "In certain cases, health-effects testing is required for a product to maintain its registration or before a new product can be registered.",
        "Health-effects testing is required for a product to maintain its registration or before a new product can be registered",
        "obligation",
    ),
    (
        "A paper copy is not required.",
        "A paper copy is not required",
        "exemption",
    ),
    (
        "Air pollution permits are required for businesses that build new pollution sources.",
        "Air pollution permits are required",
        "obligation",
    ),
    (
        "Federal law does not require persons who inspect asbestos materials to be trained.",
        "__NO_RULE__",
        "none",
    ),
    (
        "Web applications are required to use the components that make up the common look and feel.",
        "use the components that make up the common look and feel",
        "obligation",
    ),
]
for sent, expected_action, expected_type in PASSIVE_CASES:
    rules = run(sent)
    if expected_action == "__NO_RULE__":
        if rules:
            print(f"  [FAIL] eitatud require ei ole kohustus: {sent} -> {rules}")
            ok = False
        else:
            print(f"  [OK] eitatud require filtreeritud: {sent}")
        continue
    matched = any(
        expected_action.lower() in r["action"].lower()
        and r["modal_type"] == expected_type
        and ("Web applications" not in sent
             or r["agent"].lower() == "web applications")
        for r in rules
    )
    if not matched:
        print(f"  [FAIL] passiivne required: {sent} -> {rules}")
        ok = False
    else:
        print(f"  [OK] passiivne required: {sent}")
for sent in SPACING_CASES:
    rules = run(sent)
    for r in rules:
        print(f"  action: {r['action']!r}")
        bad = " ," in r["action"] or " ." in r["action"] or " 's" in r["action"]
        if bad:
            print("  [FAIL] detokeniseerimis-praht avastatud")
            ok = False
        else:
            print("  [OK] tühikustus korras")

print()
print("KOKKUVÕTE:", "KÕIK OK" if ok else "MÕNI TEST EBAÕNNESTUS")
