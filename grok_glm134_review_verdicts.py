# -*- coding: utf-8 -*-
"""Minu (Claude) läbivaatus 134 reeglist, kus AINULT Grok ja/või GLM märkis hallucinated_content,
aga meie seosekontroll ei lipustanud (hulk (G∪L)−Sonnet68). Väljund: JSON + XLSX + leht kaskaad-Excelisse."""
import json
import re

IDS = json.load(open("out_verify/_grok_glm_new_ids.json", encoding="utf-8"))

# Paki parsimine: muster, issues, Erika, reegel
pack = open("out_verify/_grok_glm_pack.txt", encoding="utf-8").read()
blocks = re.split(r"={100}\n", pack)
META = {}
for b in blocks:
    m = re.search(r"### \d+/134  (\S+)   muster: (\S+)", b)
    if not m:
        continue
    rid, muster = m.group(1), m.group(2)
    gi = re.search(r"GROK_ISSUES: (.+)", b)
    li = re.search(r"GLM_ISSUES: (.+)", b)
    er = re.search(r"ERIKA: (.+)", b)
    rl = re.search(r"LLM_RULE: (.+)", b)
    META[rid] = {
        "muster": muster,
        "grok_issues": gi.group(1).strip() if gi else "",
        "glm_issues": li.group(1).strip() if li else "",
        "erika": er.group(1).strip() if er else "",
        "rule": rl.group(1).strip() if rl else "",
    }

# verdict: K=kaetud, E=ebaselge, H=hallutsioon
V = {
"DOC2026_01:C000028:R0002": ("K", "tegevus verbatim ('You can find data by topic or location, interact with those data in web-based applications'); nav-suunamine, aga sisu allikas (Erika: ok)"),
"DOC2026_01:C000028:R0009": ("K", "'Explore the Pathways Internship Program for current students' ja 'Learn About Student Hiring' verbatim nav-tekstis (Erika: ok)"),
"DOC2026_01:C000029:R0009": ("K", "tegevus verbatim ('reviewing and replying to comments will generally occur during regular business hours Monday through Friday')"),
"DOC2026_01:C000037:R0009": ("K", "kõik elemendid verbatim ('Mexico will immediately seek internal funding to initiate the construction... 10 MGD'); tingimus=tegevuse duplikaat, struktuurnüanss (Erika: ok)"),
"DOC2026_01:C000046:R0007": ("K", "'Create your own table for: a selected geography: ZIP, city, county...' verbatim; 'create it for' on allika imperatiivi normaliseerimine"),
"DOC2026_01:C000059:R0006": ("K", "'EPA can add pollutants that are known or suspected to cause cancer... or to cause adverse environmental effects' verbatim"),
"DOC2026_01:C000063:R0005": ("K", "'Communities should... take action during a smoke event' verbatim"),
"DOC2026_01:C000090:R0002": ("K", "'Order on Consent with EPA which required the removal of... 8,400 gallons of [ammonia]...' — kogused verbatim; käskkirja nõue on kohustus"),
"DOC2026_01:C000122:R0006": ("K", "tegevus verbatim ('EPA's Asthma Web Site provides information for... programs to address indoor and outdoor environments that cause, trigger or exacerbate asthma'); tingimus on eesmärgi parafraseering"),
"DOC2026_01:C000139:R0024": ("K", "'(You can make a homemade screener out of ¼ inch hardware cloth.)' verbatim"),
"DOC2026_01:C000162:R0011": ("K", "'you may choose to test for the presence of lead using an EPA-recognized NLLAP laboratory' + 'Find an EPA-recognized NLLAP laboratory' allikas"),
"DOC2026_01:C000214:R0006": ("E", "Listserv-navilink; tingimus 'wants to receive AgSTAR updates or communications' on väljamõeldud (allikas on puhas menüü)"),
"DOC2026_01:C000228:R0009": ("E", "nav-ressursside loetelu (WLA); tingimus 'needs analytical services' on väljamõeldud päästik"),
"DOC2026_01:C000242:R0007": ("K", "'Learn about the ADR process offered by the ALJD to assist parties in resolving their cases through settlement' verbatim"),
"DOC2026_01:C000255:R0019": ("E", "nav-menüü direktiivide linkidega; 'IF you want...' tingimus on lingi ümber ehitatud (meta-dokument)"),
"DOC2026_01:C000255:R0023": ("E", "nav-link 'Learn the basics of One Health...'; reegel on lingi aktiveerimine, mitte norm (meta-dokument)"),
"DOC2026_01:C000317:R0002": ("K", "'We also operate a hotline that allows anyone to submit information that may lead us to initiate audits, evaluations, inspections, or investigations' verbatim"),
"DOC2026_01:C000344:R0017": ("K", "'Helping states develop state programs under the statutes above and authorizing and approving state programs' verbatim; GLM-i 'invented trigger' on valehäire (Grok nõus)"),
"DOC2026_01:C000391:R0014": ("K", "'Ventilation methods include installing an exhaust fan close to the source of contaminants, increasing outdoor air flows... and opening windows' verbatim"),
"DOC2026_01:C000420:R0045": ("K", "pealkiri 'Create a Clean Room to Protect IAQ During a Wildfire' + sektsioon 'What Can I Do During a Wildfire Smoke Event' — soovitus allikas"),
"DOC2026_01:C000540:R0012": ("K", "'Professional development opportunities to enhance awareness... are a priority and expectation for participation by [EPA employees/managers]' verbatim"),
"DOC2026_01:C000541:R0004": ("K", "'These processes include... multi-level managerial review for plain writing' verbatim (Erika: not ok kvaliteedile, aga sisu allikas)"),
"DOC2026_01:C000546:R0030": ("K", "'The Privacy Act requires that agencies: ... maintain no secret records on individuals' verbatim"),
"DOC2026_01:C000562:R0006": ("K", "'The EPA did not track the use of ten of these waivers across EPA-funded infrastructure projects' verbatim (faktikokkuvõte, mitte norm — sisu allikas)"),
"DOC2026_01:C000598:R0007": ("K", "'EPA conducts a background investigation of every new employee and some jobs require a more extensive background investigation' verbatim (tautoloogiline pakend)"),
"DOC2026_01:C000598:R0053": ("K", "'if the indoor CRT glass pile becomes abandoned... or is released, or poses a threat of release... [owners] may become subject to RCRA, Superfund...' verbatim; kärpimisartefakt (trunc=True)"),
"DOC2026_01:C000606:R0121": ("K", "'You can request an EPA ID in states that have opted into the myRCRAid module' verbatim"),
"DOC2026_01:C000611:R0021": ("K", "ELSE-pool grep-kinnitatud täistekstis: 'If the waste is determined to be non-hazardous, the generator can remove the hazardous waste labels at that point' — kärpimisartefakt (trunc=True)"),
"DOC2026_01:C000620:R0015": ("K", "'Air permits contain provisions requiring sources to comply with applicable pollutant emission limitations. The permits can also require...' verbatim"),
"DOC2026_01:C000664:R0038": ("K", "'Universal waste handlers should contact the appropriate implementing agency to inquire about any additional or more stringent requirements' verbatim"),
"DOC2026_01:C000671:R0004": ("K", "'certain engines can operate for up to 50 hours per year in non-emergency conditions to supply power for our nation's grid... as part of a financial arrangement' verbatim; duplikatsioon struktuurne"),
"DOC2026_01:C000672:R0001": ("K", "sama allikaslause; 50 h/aasta luba ja tingimused verbatim; duplikatsioon struktuurne"),
"DOC2026_01:C000707:R0005": ("K", "'The Safe Drinking Water Act (SDWA) requires EPA to establish and enforce standards that public drinking water systems [must meet]' verbatim; tingimus tautoloogiline"),
"DOC2026_01:C000754:R0003": ("K", "'Consider purchasing composite wood products that are certified as compliant with the California Air Resources Board ATCM...' verbatim; tingimus tegevuse duplikaat"),
"DOC2026_01:C000773:R0001": ("H", "allikas: 'TSCA no longer mandates an informal hearing' — seadus EI NÕUA kuulamist; reegel pöörab eituse EPA-keeluks ('must not mandate an informal hearing') ja omistab kohustuse valele subjektile — eituse inversioon (Erika: not ok)"),
"DOC2026_01:C000775:R0012": ("K", "'This final rule... sets a limit for their concentrations in products an[d articles]' — piirväärtuse nõue allikas"),
"DOC2026_01:C000780:R0008": ("K", "'Once registered and in CDX, select the Chemical Safety and Pesticide Programs (CSPP) section. From this section, you can access the CISS' verbatim"),
"DOC2026_01:C000853:R0016": ("K", "'If you use gift wrap, purchase a type that can be recycled...' + 'Newspaper is an excellent alternative to gift wrap' — mõlemad verbatim; liitmine struktuurnüanss (Erika: not ok)"),
"DOC2026_01:C000882:R0001": ("E", "kontaktlehe aadressiplokk; 'if you mail correspondence... you should send it to' on aadressi ümber ehitatud väljamõeldud juhis (Erika: not ok)"),
"DOC2026_01:C000886:R0018": ("K", "'Consortium number and/or EDSP number(s) and MRIDs can be found in the MRID table' verbatim"),
"DOC2026_01:C000900:R0002": ("K", "'EPA has several topic specific hotlines, we recommend you try these if you know what type of issue you are requesting assistance with' verbatim"),
"DOC2026_01:C000901:R0003": ("K", "'Contact the Program Office or other Federal Agency. Some risk assessment related issues may actually be handled by other parts of the US Government' verbatim"),
"DOC2026_01:C000902:R0008": ("K", "'Members of the team: ... reach agreement on scope and complexity of the assessment' verbatim"),
"DOC2026_01:C000949:R0058": ("K", "'Prior to the electronic import-export reporting compliance date... the exporter should send a PDF copy of the exception report to RC[RANotifications@epa.gov]' verbatim; ELSE järgmisest lausest"),
"DOC2026_01:C000970:R0011": ("K", "'The program will develop procedures to leverage interest and investment in new or existing commercial and community entities to sustain Long-term Stewardship controls' verbatim; Goal 4 elemendid allikas (Erika: kaetud)"),
"DOC2026_01:C000996:R0004": ("K", "grep-kinnitatud: 'When is it Open: New York & New Jersey: Annually from May-December' — reegel piiritleb akna õigesti NY/NJ-le (Puerto Rico on rolling); Groki inversiooni-väide valehäire"),
"DOC2026_01:C001019:R0004": ("K", "'EPA and states with authorized NPDES programs issue NPDES permits w[ith terms not to exceed five years]' — allikas (premise kärbitud, sisu olemas)"),
"DOC2026_01:C001051:R0013": ("K", "'certification and training is required for applicators of restricted use pesticides' verbatim"),
"DOC2026_01:C001064:R0007": ("K", "'Use of this tool is optional but is designed to complement data entry for the FEMP Data Report' verbatim (tautoloogiline)"),
"DOC2026_01:C001077:R0010": ("K", "'Congress called for EPA to issue national limits for toxic air emissions from each category of major sources, and for certain [smaller area sources]' verbatim"),
"DOC2026_01:C001080:R0030": ("K", "'Approved replicable methodologies - a methodology... that can be placed in a permit to avoid the need for a permit revision in [certain changes]' verbatim"),
"DOC2026_01:C001086:R0015": ("K", "'Flood Cleanup Infographic This downloadable and printable PDF resource provides information on how to clean up after a flood and how to prevent indoor air problems' verbatim (Erika: kaetud)"),
"DOC2026_01:C001090:R0012": ("K", "'Dilute products in well-ventilated areas.' verbatim ('be sure to'→'must' on modal_force nüanss)"),
"DOC2026_01:C001106:R0008": ("K", "'Storing manure in anaerobic lagoons to maximize methane production and then capturing the methane to use as an energy substitute for fossil fuels.' verbatim (Erika: kaetud)"),
"DOC2026_01:C001172:R0006": ("K", "'Display it in a place of business, public building or outreach event.' verbatim; tingimus on postri kirjeldusest"),
"DOC2026_01:C001186:R0013": ("K", "'State governments adopt control measures through their legislative process and include them in state implementation plans, which need to be submitted and approved by EPA.' verbatim"),
"DOC2026_01:C001187:R0004": ("K", "'[comments] should be sent to the NAEMS Group (NAEMS@epa.gov)' verbatim; tingimus külgnevast pealkirjast (Draft AP-42 9.4)"),
"DOC2026_01:C001226:R0013": ("K", "'All applicants must have an active SAM.gov and Grants.gov registration in order to apply for a grant under the Inflation Reduction Act.' verbatim"),
"DOC2026_01:C001255:R0007": ("K", "'A request to use the Model Misfueling Mitigation Plan... Have a company official sign the letter' verbatim protseduurisammud"),
"DOC2026_01:C001265:R0006": ("K", "'EPA must separately approve the QA programs and the waste characterization controls for generator sites.' verbatim; tingimus tautoloogiline ümbersõnastus"),
"DOC2026_01:C001269:R0009": ("K", "'be sure to consider where you want to treat your bed bug infestation' verbatim (tautoloogiline; Erika: kaetud)"),
"DOC2026_01:C001273:R0001": ("K", "'Search the library by: Audience Topic Type of Resource Publications of General Interest Publications in Other Languages' verbatim (Erika: kaetud)"),
"DOC2026_01:C001351:R0013": ("K", "'This SMILE structure and two others (MS ready SMILES, and QSAR ready SMILES...) can be downloaded using the batch download' verbatim; kärpimisartefakt (trunc=True)"),
"DOC2026_01:C001355:R0005": ("K", "footer 'Contact Us About CompTox Tools to ask a question, provide feedback, or report a problem' verbatim"),
"DOC2026_01:C001394:R0004": ("K", "'Establishing AEZ distances for ground-based spray applications of 25 feet for medium or larger sprays when sprayed from a height greater than 12 inches...' verbatim"),
"DOC2026_01:C001400:R0011": ("K", "grep-kinnitatud: 'the federal requirements... apply in Indian country, in all territories and in all 50 states, including the ones listed below' — 'including EPA-authorized states' on allika 'including the ones listed below' täpne ekvivalent; Grok luges allika struktuuri valesti"),
"DOC2026_01:C001507:R0001": ("K", "'Before manufacturers can sell pesticides in the United States, EPA [must evaluate]...' + 'EPA's goal is to ensure...' — sisu allikas (Erika: kaetud)"),
"DOC2026_01:C001556:R0003": ("K", "'In selecting products to recognize under the program, EPA looks for: Safer substitutes... Chemicals/biotechnology products that are less toxic...' verbatim"),
"DOC2026_01:C001576:R0015": ("K", "'The Windows version can be run on the Windows 11 operating system.' verbatim; GLM-i 'invented condition' valehäire (Grok nõus)"),
"DOC2026_01:C001577:R0014": ("K", "'please include date, location, description, fee (if any), target audience, and contact information' verbatim; tingimus samast lausest (email Jennifer Barre)"),
"DOC2026_01:C001615:R0027": ("K", "'The approach involves periodic screening of Superfund remedy vulnerabilities, prioritizing the Superfund program's steps to adapt to a changing climate' verbatim (Erika: kaetud)"),
"DOC2026_01:C001626:R0003": ("K", "'Each year, EPA selects new construction projects for funding based on priori[tization of sites that present the greatest risk to human health and the environment]' verbatim"),
"DOC2026_01:C001629:R0017": ("K", "'The calculator presents standardized exposure parameters and equations that should generally be used for calculating radionuclide SDCCs for outside hard surfaces' verbatim"),
"DOC2026_01:C001667:R0001": ("K", "'The RCRA order required Tyco to dredge sediment with arsenic concentrations greater than 50 parts per million (ppm).' verbatim"),
"DOC2026_01:C001683:R0001": ("K", "'a Washington State law to protect Southern Resident Orca Whales restricts boats and kayaks to slow to no-wake speeds (slower than a sp[eed of 7 knots])' verbatim; erandid seaduse kontekstis"),
"DOC2026_01:C001719:R0004": ("E", "allikas: 'For SOME territories and Hawaii, the beaches are listed by island' — reegel jätab 'some' välja ja üldistab kõigile territooriumidele; deskriptiivne lause, mitte juhis"),
"DOC2026_01:C001719:R0015": ("E", "nav-/promo-leht virtuaaltuuridega; 'if you want to' tingimus ja 'use the page' direktiiv on lisatud (tingimus = tegevuse duplikaat)"),
"DOC2026_01:C001729:R0003": ("K", "'The project involved pumping earthen material via hydraulic dredge into shallow open water. The second leg... established a ridge with sloping sides and flanking marsh habitats.' verbatim (Erika: not ok meetodile)"),
"DOC2026_01:C001738:R0001": ("K", "'requested that CBBEP develop a plan for $1.5 million in project funding within one month. CBBEP was able to meet this deadline' verbatim (fakt; Erika: not ok)"),
"DOC2026_01:C001747:R0010": ("K", "'Use community health ambassadors to bring the messages to people personally.' verbatim"),
"DOC2026_01:C001762:R0008": ("K", "'Learn how to use the EnviroAtlas Interactive Map' + 'Interactive Tutorial Story Map... interactive guide to learn about the EnviroAtlas mapping application' — tingimus ja tegevus allikas"),
"DOC2026_01:C001778:R0001": ("K", "'local governments considering on-site generation may face possible technical, financial, and regulatory challenges. To overcome these challenges, local governments can: Assess the availability of local renewable resources...' verbatim"),
"DOC2026_01:C001780:R0004": ("E", "download-link 'Download the ESIST Version 1.2 Excel Tool'; tingimus 'a user wants...' väljamõeldud ja tegevus kordab tingimust (tautoloogiline nav)"),
"DOC2026_01:C001872:R0006": ("K", "'EEI members and BEL partners have pledged to proactively work with school districts to: Facilitate communication...; Provide technical support...; Work together to increase funding and deployment for electric school buses' verbatim"),
"DOC2026_01:C001904:R0003": ("E", "nav-tekst 'See information and tools related to ingestion'; tingimus on tegevuse duplikaat ja 'you need...' väljamõeldud"),
"DOC2026_01:C001924:R0005": ("K", "grep-kinnitatud: 'obligations of the Convention, including... conducting research, identifying areas contaminated with POPs' — otsene kohustuste loetelu; Grok nägi kärbitud segmenti (trunc=True)"),
"DOC2026_01:C001935:R0009": ("K", "'A STEL is measured over a 15-minute period unless noted otherwise' verbatim"),
"DOC2026_01:C002002:R0028": ("K", "'meaningful communication and coordination between EPA and Tribal officials on a government-to-government basis is essential prior [to actions that may affect Tribes]' verbatim"),
"DOC2026_01:C002004:R0009": ("K", "'EPA's enforcement policy... will provide additional clarity on the agency's intent not to pursue certain [parties]' + CERCLA discretion policy viide — sisu allikas"),
"DOC2026_01:C002010:R0007": ("K", "'regions receive a full regional economic profile or a data supplement to update the prior year's full regional economic profile on alternate years' verbatim (Erika: kaetud)"),
"DOC2026_01:C002096:R0002": ("K", "footer 'Contact Us About Hazardous Waste Test Methods... to ask a question, provide feedback, or report a problem' verbatim (Erika: kaetud)"),
"DOC2026_01:C002179:R0012": ("K", "'Includes $50 million per year or 25% of amount appropriated to carry out 104(k), for brownfields with petroleum contamination' verbatim; 'implementing assessment and cleanup' ≈ 'carry out 104(k)'"),
"DOC2026_01:C002221:R0002": ("E", "download-linkide loetelu (3Ts); tingimus 'you need program documents or tools' on väljamõeldud (GLM: 'appears nowhere in SOURCE')"),
"DOC2026_01:C002231:R0006": ("K", "changelog-bullet 'Windows 10 environments officially supported.' verbatim (sama kuju nagu C001576:R0015)"),
"DOC2026_01:C002233:R0005": ("K", "'Superfund Lead-Contaminated Residential Sites Handbook (March 2024) This document should be consulted when using the IEUBK model.' verbatim"),
"DOC2026_01:C002277:R0027": ("K", "'If you are a local government official who wants to develop a lead action plan...' + 'Explore organizations or government agencies that can provide free technical assistance or training in lead safety to your community.' verbatim"),
"DOC2026_01:C002278:R0010": ("K", "'There may also be opportunities to encourage and support entities... in becoming accredited to train and certify c[ontractors]' verbatim; tingimus tautoloogiline"),
"DOC2026_01:C002278:R0028": ("K", "kolm tegevust verbatim ('Add lead technical assistance information and/or links...', 'Add lead safety information to websites and email newsletters.', 'Schedule time to provide lead technical assistance or lead safety Q&A sessions...')"),
"DOC2026_01:C002303:R0021": ("K", "'The Lead-Safe logo must only be used by certified firms in accordance with EPA guidelines.' verbatim"),
"DOC2026_01:C002310:R0007": ("K", "allikas: 'The alert reminds MSW landfill operators... of their obligation to conduct proper monitoring...' + representative landfill gas samples for NMOC analysis and emission calculations — tingimus on allika fraasi ankurdatud"),
"DOC2026_01:C002312:R0014": ("K", "'EPA will actively oversee actions by the Air Force to ensure communities are protected from exposure to PFAS and that will allow Tucson to use its groundwater resources for drinking water.' verbatim"),
"DOC2026_01:C002345:R0052": ("K", "'Requests for certificate replacement are done online using CDX.' verbatim; 'must' lisand on modal_force"),
"DOC2026_01:C002367:R0006": ("K", "'Indoor mold growth can and should be prevented or controlled by controlling moisture indoors.' — sisu allikas ('should be avoided' ≈ 'should be prevented')"),
"DOC2026_01:C002369:R0022": ("E", "tautoloogia: THEN ('use of the biocide may be appropriate') kordab IF-i ('professional judgment indicates use'); allikasfragment on poolik nimekiri ja tegelik juhis (ventilatsioon) väljaspool — kontrollimatu (Erika: not ok)"),
"DOC2026_01:C002372:R0018": ("K", "'Maintaining good IAQ requires a coordinated management approach that provides for building occupant education and establishes some routine inspection and maintenance policies.' verbatim ('requires'≈'must')"),
"DOC2026_01:C002387:R0002": ("K", "'This Standard... defines the minimum req[uirements for QAPPs for all EPA and non-EPA organizations]' — norm on standardi kirjelduse sisuna allikas"),
"DOC2026_01:C002408:R0004": ("K", "'Water system managers need to know when their treatment systems, pumps, valves, tanks, etc. are being compromised, how to stop an attack, and how to recover so that safe and full service can be returned to the community.' verbatim"),
"DOC2026_01:C002526:R0002": ("K", "'EPA vessels navigate to preselected sampling locations' + 'collect data... which includes observations of visible trash and other stress-related conditions' verbatim; narratiivi ümberpakend"),
"DOC2026_01:C002529:R0005": ("K", "'Customizable display colors and scales for individualized datasets... Multiple color bar options.' verbatim; tingimus ('user wants to adjust') on omaduse loomulik aktiveerimine (Grok nõus)"),
"DOC2026_01:C002533:R0001": ("K", "'Ensuring the wellbeing of mangroves and their ecosystems is an important step to removing greenhouse gases' verbatim; eesmärk-vahend inversioon on struktuurne"),
"DOC2026_01:C002535:R0005": ("K", "'The VAMMS data is stored on a portable memory card in the unit. Users can transfer the data to a computer and use EPA's RETIGO data viewer to create a smoke map for the area.' verbatim; passiiv→aktiiv tingimuses on kerge tõlgendus (Erika: not ok)"),
"DOC2026_01:C002542:R0002": ("K", "'methods like minimizing tillage and placing buffers around farmland may be implemented as measures to protect nearby waterbodies.' verbatim; ringline pakend (tingimus≈tegevus), sisu allikas (Erika: not ok)"),
"DOC2026_01:C002545:R0003": ("K", "'Look to each opportunity as a step that you can learn from – even if what you learn is that it is not the step for you.' verbatim"),
"DOC2026_01:C002550:R0004": ("K", "'priority actions that can be taken by the commercial bumble bee rearing industry, including... addre[ssing shipment recording and tracking]' verbatim"),
"DOC2026_01:C002640:R0001": ("K", "'Users may search major federal funding sources that can support activities that protect sources of drinking water' verbatim; 'accesses FITS' on tööriista kontekst"),
"DOC2026_01:C002681:R0008": ("K", "'To save water in your hospital, you can: Develop a water management plan.' verbatim"),
"DOC2026_01:C002715:R0003": ("K", "'Put a rubber band around the can and plastic to keep the plastic wrap tight.' verbatim; tingimus on eelnev protseduurisamm"),
"DOC2026_01:C002717:R0003": ("K", "grep-kinnitatud: footer 'Contact Us About the Urban Waters Partnership to ask a question, provide feedback, or report a problem.' on täistekstis (7 tabamust); GLM-i 'invented agent' valehäire"),
"DOC2026_01:C002758:R0037": ("K", "'In many states, a septic system must be inspected with the transfer of real estate.' verbatim (Erika: not ok sõnastusele)"),
"DOC2026_01:C002764:R0015": ("K", "'Learn what not to put down your kitchen sink (such as fats, oils, or greases)...' verbatim; tingimus on programmi sihtgrupp ('homeowners and users of septic systems')"),
"DOC2026_01:C002791:R0001": ("K", "'Most often, water quality is protected under the CWA by setting limits, through water quality criteria, on the presence and amount of chemical and physical stressors.' verbatim"),
"DOC2026_01:C002795:R0001": ("K", "'If you would like a response, please add your email address.' verbatim"),
"DOC2026_01:C002840:R0001": ("K", "'EPA researchers first extract the particles by shaking a sample of sediment in a salty solution.' verbatim (meetodi narratiiv; Erika: not ok)"),
"DOC2026_01:C002877:R0007": ("K", "'Water ICAT should be considered a first step...' + 'users should supplement with additional, more localized, information' verbatim"),
"DOC2026_01:C002936:R0001": ("K", "'1992 Memorandum of Agreement - establishes procedures for the Corps and EPA to minimize delays and resolve disputes in the issuance of Section 404 permits.' verbatim (Grok nõus)"),
"DOC2026_01:C002951:R0032": ("K", "'EPA established temporary staging areas where hazardous materials collected from the fire burn footprints were consolidated and repackaged in a controlled environment for safe tr[ansportation]' verbatim"),
"DOC2026_01:C002966:R0004": ("K", "'Enhance regulatory compliance and improve water quality by participating in joint trainings and program assessments and refining communications on compliance and enforcement activities.' verbatim (MOU eesmärk)"),
"DOC2026_01:C002996:R0013": ("K", "'some incentives and net metering laws may also require a portion of the digester feedstock to come from manure.' verbatim; 'seeking incentives' on loomulik aktiveerimine"),
"DOC2026_01:C003008:R0007": ("K", "'legislation adopted in 2017 requires the state to reduce methane emissions by 40 percent by 2030.' verbatim; 'is subject to' on kohustuse ümbersõnastus"),
"DOC2026_01:C003012:R0032": ("K", "vormi silt 'Leave this field blank' verbatim (triviaalne/tautoloogiline, aga mitte väljamõeldud — vt Sonnet-68 C003030:R0006)"),
"DOC2026_01:C003041:R0018": ("K", "'At airnow.gov, you can sign up to get AQI emails, download the AirNow app, or install an AQI widget.' verbatim"),
"DOC2026_01:C003045:R0004": ("K", "vormi silt 'Comments * Leave this field blank' verbatim (triviaalne/tautoloogiline)"),
"DOC2026_01:C003056:R0021": ("K", "bullet 'The actual results received.' verbatim probleemi-raporteerimise nimekirjas ('If the issue is a Batch Load problem, then please attach...' kontekst)"),
"DOC2026_01:C003080:R0010": ("E", "allikas seab tingimusteta keelu: 'Residues may not exceed our maximum allowable limits (i.e., tolerances)'; reegel lisab väljamõeldud mõõtmis-tingimuse, mis ahendab keelu ulatust (GLM õigesti; Erika: not ok)"),
}

assert len(V) == 134, len(V)
assert set(V) == set(IDS), set(IDS) ^ set(V)

rows = []
for rid in IDS:
    v, reason = V[rid]
    m = META.get(rid, {})
    rows.append({
        "rule_id": rid,
        "verdict": {"K": "kaetud", "E": "ebaselge", "H": "hallutsioon"}[v],
        "pohjendus": reason,
        "muster": m.get("muster", ""),
        "grok_issues": m.get("grok_issues", ""),
        "glm_issues": m.get("glm_issues", ""),
        "erika": m.get("erika", ""),
        "rule": m.get("rule", ""),
    })

json.dump(rows, open("out_verify/grok_glm134_minu_labivaatus_20260926.json", "w", encoding="utf-8"),
          ensure_ascii=False, indent=1)

from openpyxl import Workbook, load_workbook
from openpyxl.styles import PatternFill

FILL = {"kaetud": PatternFill("solid", fgColor="C6EFCE"),
        "ebaselge": PatternFill("solid", fgColor="FFEB9C"),
        "hallutsioon": PatternFill("solid", fgColor="FFC7CE")}
HDR = ["rule_id", "claude_verdikt", "põhjendus", "muster", "grok_issues", "glm_issues", "erika", "rule"]
order = {"hallutsioon": 0, "ebaselge": 1, "kaetud": 2}
srows = sorted(rows, key=lambda x: (order[x["verdict"]], x["rule_id"]))

def fill_sheet(ws):
    ws.append(HDR)
    for row in srows:
        ws.append([row["rule_id"], row["verdict"], row["pohjendus"], row["muster"],
                   row["grok_issues"], row["glm_issues"], row["erika"], row["rule"]])
        ws.cell(ws.max_row, 2).fill = FILL[row["verdict"]]
    for col, w in zip("ABCDEFGH", (26, 15, 100, 8, 32, 32, 22, 70)):
        ws.column_dimensions[col].width = w

wb = Workbook()
fill_sheet(wb.active)
wb.active.title = "GrokGLM134_labivaatus"
wb.save("out_verify/grok_glm134_minu_labivaatus_20260926.xlsx")

CASC = "out_verify/llm_cascade_grok420nr_vs_sonnet46_vs_glm53flash_evidence_bold.xlsx"
wb2 = load_workbook(CASC)
if "GrokGLM134_labivaatus" in wb2.sheetnames:
    del wb2["GrokGLM134_labivaatus"]
fill_sheet(wb2.create_sheet("GrokGLM134_labivaatus"))
wb2.save(CASC)

from collections import Counter
c = Counter(r["verdict"] for r in rows)
print("Verdiktid (134):", dict(c))
for r in srows:
    if r["verdict"] != "kaetud":
        print(f"  {r['verdict']:12s} {r['rule_id']:28s} muster={r['muster']:2s} erika={r['erika'][:30]}")
