# -*- coding: utf-8 -*-
"""Minu (Claude) läbivaatus 68 reeglist, kus AINULT Sonnet märkis hallucinated_content,
aga meie seosekontroll ei lipustanud. Väljund: JSON + XLSX + kokkuvõte."""
import json

IDS = json.load(open("out_verify/_sonnet68_ids.json", encoding="utf-8"))

# verdict: K=kaetud, E=ebaselge, H=hallutsioon
V = {
"DOC2026_01:C000059:R0005": ("K", "allikas: 'prohibit certain uses of HFC in favor of safer alternatives' — keeld ja alternatiiv olemas; Sonneti tegelik probleem on modal_force"),
"DOC2026_01:C000075:R0017": ("K", "'encases mattresses and box springs', 'light color... easier to see', 'eliminate hiding spots' kõik allikas; 'fully' ja tingimus on parafraseeringud"),
"DOC2026_01:C000100:R0010": ("K", "'States may offer loans to community water systems...' on täistekstis (kärpimisartefakt, segment 120k > Exceli 32k)"),
"DOC2026_01:C000101:R0006": ("K", "'the stream must receive a biological rating of Excellent' täistekstis (kärpimisartefakt)"),
"DOC2026_01:C000292:R0004": ("E", "kontaktleht: aadress ja 'Submit a Question about Compliance' olemas, aga postijuhis on tõlgendus (Erika samuti ebaselge)"),
"DOC2026_01:C000354:R0004": ("K", "tegevus verbatim ('gives EPA the authority to control...'); tingimus on skopeeriv tautoloogia"),
"DOC2026_01:C000359:R0005": ("K", "aruandekohustus verbatim; 'and->or' on loogiline üldistus (struktuuriprobleem), sisu on allikas"),
"DOC2026_01:C000377:R0008": ("K", "'parties can produce, import and distribute gasoline from CBOB, RBOB, RFG... without blending oxygenates' verbatim täistekstis (grep-kinnitatud; kärpimisartefakt)"),
"DOC2026_01:C000389:R0014": ("H", "allikas soovitab 3 meetodit ja seab õhupuhastuse VIIMASEKS; reegel esitab õhupuhastuse ainsa soovitusena — sisu moonutatud"),
"DOC2026_01:C000396:R0028": ("K", "tegevus verbatim ('Ensure protection... through continued monitoring, cleanup, inspections'); 'responsible parties' on lisatud subjekt, modal_force eraldi küsimus"),
"DOC2026_01:C000404:R0021": ("K", "tingimus on allika 'to protect kids from dust and peeling paint contaminated with lead - especially in older homes' loomulik ümbersõnastus"),
"DOC2026_01:C000528:R0008": ("K", "täistekst: 'class exception to: ... 3) the compliance and enforcement provisions under 40 CFR 33.105' (grep-kinnitatud); 'waived' vs 'exception' on terminoloogiline nüanss"),
"DOC2026_01:C000577:R0010": ("H", "erandite loetelu osaliselt väljamõeldud/moonutatud (mass-mail erandid pööratud, multimedia-tagasilükkamine vale); kõik hindajad + Erika nõus"),
"DOC2026_01:C000580:R0003": ("K", "NRPP/NRSB kontakt on allikas; kahe esimese sammu väljajätmine on span_boundary, mitte hallutsinatsioon"),
"DOC2026_01:C000599:R0010": ("K", "aastaraporti kohustus ja 3-aasta säilitamine verbatim; CFR-viite ekslik sidumine on attribution-probleem, mitte sisu väljamõeldis"),
"DOC2026_01:C000642:R0015": ("K", "'the QMP must be submitted for review and approval to the EPA official...' verbatim täistekstis (kärpimisartefakt)"),
"DOC2026_01:C000643:R0015": ("K", "'The Agency's Quality Team notifies... six months prior to the sunset date' verbatim täistekstis (grep-kinnitatud); hindajad nägid ainult küsimuse pealkirja"),
"DOC2026_01:C000665:R0048": ("K", "'large quantity handler... accumulating 5,000 kilograms or more' ja Subpart C viide on täistekstis (kärpimisartefakt)"),
"DOC2026_01:C000778:R0029": ("H", "30-aasta piirang kehti aerospace-sõidukitele, mitte mootorsõidukite varuosadele (neil kasutusea lõpp või 2036); PIP (3:1) keemiaulatus puudub"),
"DOC2026_01:C000813:R0014": ("K", "tegevus verbatim ('Use SDWA authority to investigate and address immediate endangerment'); 'suspected or found' on kerge tõlgendus"),
"DOC2026_01:C000839:R0008": ("E", "tegevus verbatim, aga tingimus 'providing cleaning products to users' on väljamõeldud ja subjekt ümber tõlgendatud (Erika: not ok)"),
"DOC2026_01:C000849:R0023": ("K", "tingimus on allika eesmärgilause parafraseering ('so that they won't have to be thrown out and replaced as frequently')"),
"DOC2026_01:C000870:R0009": ("E", "navigeerimislink 'Visit the PEHSU Website'; tingimus 'need more information' on väljamõeldud lisand"),
"DOC2026_01:C000949:R0056": ("K", "allikas: 'As part of the contract requirements described above, the exporter must require...' — tingimusel on ankur allikas (marginaalne, osaliselt pööratud)"),
"DOC2026_01:C000990:R0006": ("K", "aruandekohustus on allikas; 'operates the e-Manifest system' on dokumendikontekst (kogu segment käsitleb e-Manifesti)"),
"DOC2026_01:C001123:R0010": ("K", "'paper label can be printed and affixed to the vehicle window' + 'if you are selling a car or truck' verbatim; download-võimaluse väljajätmine on span"),
"DOC2026_01:C001130:R0008": ("K", "'a bedroom with an attached bathroom... is a good choice because...' — soovitus ja põhjendus allikas"),
"DOC2026_01:C001211:R0001": ("E", "allikas on katkend ('should email press@epa.gov'); tingimus on tautoloogiline, aga kontekst puudub (Erika: not ok)"),
"DOC2026_01:C001277:R0010": ("K", "'Keep clothing off the floor' verbatim; tingimus on sektsiooni kontekst (bed-bug-infested area)"),
"DOC2026_01:C001345:R0022": ("K", "'links... available by clicking on the array of letters adjacent to the CAS registry number' + 'active hyperlink to the relevant data source' — sisu allikas"),
"DOC2026_01:C001360:R0009": ("K", "'Please see the release notes for more information' — tingimus on allika oma sõnade parafraseering"),
"DOC2026_01:C001389:R0003": ("K", "tegevus verbatim; Erika samuti kaetud"),
"DOC2026_01:C001429:R0017": ("K", "tegevus verbatim; tingimus on 'Federal law requires the manufacturer to have a system for collecting' parafraseering"),
"DOC2026_01:C001437:R0001": ("K", "'mandatory phase-out of leaded gasoline' on Protokolli sisuna allikas; osapoole kohustus on loomulik normaliseerimine"),
"DOC2026_01:C001510:R0001": ("K", "'requires state and tribal emergency response commissions to notify... and provide community water systems with...' verbatim (Grok eksis subjekti osas)"),
"DOC2026_01:C001525:R0047": ("K", "'VI DPNR accepts both paper and electronic Tier II report, but electronic files are preferred' verbatim täistekstis (grep-kinnitatud; kärpimisartefakt)"),
"DOC2026_01:C001542:R0006": ("H", "kuupäev 'January 19, 2016' kuulub TSCA section 5 nõuetele, mitte NOA-le (uuendatud 14.08.2017) — vale kuupäeva sidumine"),
"DOC2026_01:C001680:R0011": ("K", "'If you are a boater, manage your sewage wastes properly' + 'Many marinas provide sewage pumpout...' täistekstis (kärpimisartefakt)"),
"DOC2026_01:C001681:R0009": ("K", "'Consider... minimize your use of single-use plastic products and reduce... microplastics in wash water by installing water-filtering devices' verbatim täistekstis"),
"DOC2026_01:C001694:R0001": ("K", "tegevus on 'Trees and native vegetation along shorelines keep the water cool...' parafraseering; 'in your community' allikas"),
"DOC2026_01:C001706:R0009": ("K", "mõlemad tegevused verbatim naaberlausetena ('If you keep livestock, follow manure management practices' + 'Contact your local conservation agency'); 'must' on modal_force probleem"),
"DOC2026_01:C001708:R0003": ("K", "'Dispose of oil and other auto wastes... if you maintain your own car' verbatim täistekstis (grep-kinnitatud)"),
"DOC2026_01:C001712:R0026": ("K", "'Avoid Severe Weather' pealkiri + 'NWS website provides information on any possible severe weather' — sisu allikas"),
"DOC2026_01:C001745:R0044": ("K", "kõik kolm elementi (needs first, listening sessions, adapting) on allikas; sektsioonideülene liitmine on struktuurinüanss"),
"DOC2026_01:C001753:R0003": ("K", "'Contact Us about Smart Growth to ask a question, provide feedback, or report a problem' on täistekstis (lehe footer; kärpimisartefakt)"),
"DOC2026_01:C001826:R0005": ("K", "'Report on the Environment Contact Us... to ask a question...' on täistekstis (lehe footer; kärpimisartefakt)"),
"DOC2026_01:C001837:R0008": ("K", "tegevus verbatim ('Section 23 of FIFRA authorizes EPA to enter into cooperative agreements with tribes...')"),
"DOC2026_01:C001845:R0047": ("K", "'Sealants should never be used on wet duct liner, to cover actively growing mold, or to cover debris' verbatim täistekstis"),
"DOC2026_01:C001849:R0052": ("K", "'Never use gasoline to clean paint brushes' verbatim täistekstis (kärpimisartefakt)"),
"DOC2026_01:C001924:R0017": ("K", "'Parties to register for specific exemptions on a country-by-country basis' + 'subject to review and expire after 5 years, unless extended by COP' verbatim"),
"DOC2026_01:C002002:R0011": ("H", "allikas nõuab kogutavaks: Development Plan, Cleanup Timing jne; 'Renewable Energy Reuse and Protectiveness' on pealkirjad, mitte kogutavad elemendid — tegevus moonutatud"),
"DOC2026_01:C002053:R0042": ("K", "'involve the public in all stages of the TSDF permitting process' allikas; post-closure on üks loetletud etapp (ahenemine = span)"),
"DOC2026_01:C002055:R0004": ("K", "'comply with procurement requirements' allikas (FFCA kontekst); tingimus on kohustuse enda ümbersõnastus"),
"DOC2026_01:C002067:R0007": ("K", "180/270-päeva reegel verbatim; tingimus on 270-päeva erindi loogiline pööre (struktuuriprobleem)"),
"DOC2026_01:C002077:R0015": ("K", "allika tabel: 'Demonstrated Use of Processed Glass... Required' töödeldud CRT-klaasi ekspordile — tegevus peegeldab tabelit (proosa-vabastus on pinges tabeliga; viidete segamine eraldi)"),
"DOC2026_01:C002124:R0013": ("K", "'If your company's products do not meet the specified recycled content guidelines, we are unable to list them' verbatim täistekstis (grep-kinnitatud)"),
"DOC2026_01:C002302:R0010": ("K", "'Comply with EPA Lead-Based Paint Regulations' pealkiri + RRP/pre-1978 kontekst allikas"),
"DOC2026_01:C002324:R0012": ("K", "tegevus verbatim ('Home Depot will provide important information about following lead-safe work practices...'); tingimus on lisatud skopeerimine (Erika: not ok kvaliteedile)"),
"DOC2026_01:C002470:R0003": ("K", "'Register for the webinar: Lead (Pb)...' verbatim; tingimus tautoloogiline"),
"DOC2026_01:C002642:R0010": ("K", "'Click on the cards above to find where you and your community should start' verbatim"),
"DOC2026_01:C002658:R0003": ("K", "'EPA encourages you to submit comments or suggestions during the specification development process' verbatim (ringikirjeldus = struktuur)"),
"DOC2026_01:C002678:R0015": ("K", "'Add leak detection to your daily rounds and engage your staff, visitors, and tenants to report leaks' verbatim"),
"DOC2026_01:C002716:R0012": ("K", "'Ask to have your soil tested to determine the right amount and type of fertilizers you need' verbatim; tingimus naaber-juhisest"),
"DOC2026_01:C002799:R0011": ("H", "üldistus on VALE Alaska Natives kohta (neil kalendriaasta-aruanne Region 10-le 30 päeva jooksul aasta lõpust — grep-kinnitatud); peakategooria kohta verbatim"),
"DOC2026_01:C002863:R0004": ("K", "'Chattanooga launched the RainSmart program that incentivizes rain gardens, rain barrels, and native plantings' allikas"),
"DOC2026_01:C003024:R0004": ("K", "'CEMS are required under some of the EPA regulations for either continual compliance determinations or determination of exceedances' — otsene normaliseerimine"),
"DOC2026_01:C003030:R0006": ("K", "vormi silt 'Leave this field blank' on allikas (triviaalne/tautoloogiline, aga mitte väljamõeldud)"),
"DOC2026_01:C003076:R0012": ("K", "elemendid allikas ('use biogas to... heat and/or electricity', 'upgrade it to produce CNG or LNG', 'Cars and trucks can use CNG and LNG as fuel')"),
}

assert len(V) == 68, len(V)
rows = []
for r in IDS:
    rid = r["rule_id"]
    v, reason = V[rid]
    rows.append({"rule_id": rid, "verdict": {"K": "kaetud", "E": "ebaselge", "H": "hallutsioon"}[v],
                 "pohjendus": reason, "grok_hc": r["grok_hc"], "glm_hc": r["glm_hc"],
                 "sonnet46_issues": r["sonnet46_issues"]})

json.dump(rows, open("out_verify/sonnet68_minu_labivaatus_20260925.json", "w", encoding="utf-8"),
          ensure_ascii=False, indent=1)

from openpyxl import Workbook
wb = Workbook()
ws = wb.active
ws.title = "Sonnet68_labivaatus"
ws.append(["rule_id", "claude_verdikt", "põhjendus", "grok_hc", "glm_hc", "sonnet46_issues"])
order = {"hallutsioon": 0, "ebaselge": 1, "kaetud": 2}
for row in sorted(rows, key=lambda x: (order[x["verdict"]], x["rule_id"])):
    ws.append([row["rule_id"], row["verdict"], row["pohjendus"], row["grok_hc"], row["glm_hc"], row["sonnet46_issues"]])
for col, w in zip("ABCDEF", (26, 16, 110, 9, 9, 45)):
    ws.column_dimensions[col].width = w
wb.save("out_verify/sonnet68_minu_labivaatus_20260925.xlsx")

from collections import Counter
c = Counter(r["verdict"] for r in rows)
print("Verdiktid:", dict(c))
print("\nHallutsioonid (grok/glm nõus?):")
for r in rows:
    if r["verdict"] == "hallutsioon":
        print(f"  {r['rule_id']}  grok={r['grok_hc']} glm={r['glm_hc']}")
print("\nEbaselged:")
for r in rows:
    if r["verdict"] == "ebaselge":
        print(f"  {r['rule_id']}  grok={r['grok_hc']} glm={r['glm_hc']}")
# kärpimisartefaktide arv kaetud-hulgas
trunc_k = sum(1 for r in rows if r["verdict"] == "kaetud" and "kärpimisartefakt" in r["pohjendus"])
print(f"\nKaetud-hulgast kärpimisartefakte (grep/premise-kinnitatud): {trunc_k}")
