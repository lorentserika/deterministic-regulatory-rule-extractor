"""Hinda LLM-kaskaadi reegleid DETERMINISTLIKU kontrollijaga ja ehita ülevaatustabel.

Miks: artikli retsensent märkis, et inimetalon puudub ja väljundit hindavad
ainult LLM-id. Deterministlik riskimoodul on kolmest kohtunikust
metodoloogiliselt sõltumatu - ta ei jaga nendega mudelit ega rubriiki.

MIDA SEE EI TEE: ei sobita kaskaadi reegleid deterministliku haru reeglitega.
Selleks on vaja ID-ühilduvuskihti (Codexi ettepanek) ja see on eraldi töö. Siin
kasutatakse ainult kaskaadi enda andmeid: tema reegel, tema lähtelõik.

PEAMINE REEGEL: MITTE UHTEGI OMAKIRJUTATUD KONTROLLI. Iga hinnang tuleb kas
riskimoodulist (`assess_rule_risk`) voi ekstraktori enda varavast
(`_explicit_action_is_normative`). Varem olid siin kasitsi regexid arvude,
eituse ja agendi jaoks - need dubleerisid mooduli lippe halvemal kujul ja
tootsid KOIK selle too mootmisvead (kohataide "not", kuu nimi "May" modaalina,
tervikstringi agendivordlus). Kalibreerimata mooduli korval seisev kalibreeritud
moodul on artikli jaoks halvim variant: retsensent kusib kohe, kumb valideeriti.

MITTE UHTEGI OMA LIIGITUST. Varasem versioon jagas mooduli lipud ise "ausateks"
ja "ebaausateks" (FLAG_CLASS) ning liigitas mitte-direktiivsed ridade tuupidesse.
See liigitus otsustas, MIDA INIMENE ULDSE NAEB: "ebaausad" laksid karantiini,
liigitamata lipud kadusid vaikimisi (1 357 rida, sh 843x action_hallucinated ja
877x entity_preservation_risk) ja segmendikontroll kaivitus ainult "ausatel".
Alus oli minu arutlus, mitte mootmine. Nuud kantakse mooduli valjund tabelisse
NII NAGU TA ON ja liigitamise otsustab inimene.

KOLM DISAINIOTSUST:

1. Mooduli OMA D0-D4. `_deterministic_acceptance` annab iga mootme kohta
   staatuse ja tuupidena tema enda lipud (`_METHOD_CRITERIA_MATRIX`). Veerud
   D0..D4 + `D*_toendid` on tema valjund, mitte minu tolgendus.

2. Meetodi nimi valitakse reegli TEGELIKU vormi jargi, sest moodul valib selle
   jargi kriteeriumimaatriksi: modaaliga -> `deontic_modal`, paljas imperatiiv
   -> `operational_signal` (viimane jatab D1-st valja `agent_hallucinated`,
   sest imperatiivi implitsiitne `you` ei ole valjamoeldud sisu).

3. Granulaarsus: sama moodul, KAKS ULATUST. Toenduslause valitakse leksikaalse
   sarnasuse jargi ja on seetottu kallutatud. Kui lause ulatuses tuli lipp,
   kutsutakse `assess_rule_risk` uuesti KOGU SEGMENDI vastu:
       lipp jaab -> `lipud_MOLEMAS`;  lipp kaob -> `lipud_ainult_lauses`
   Teine on sobitaja artefakt, mitte kaskaadi viga. See eristus on EMPIIRILINE
   ega vaja minu hinnangut. Segmendi parse maksab 0,90 s/rida vs lause 0,03 s.

Sisend : out_verify/llm_cascade_grok420nr_vs_sonnet46_vs_glm53flash_evidence_bold.xlsx
Valjund: out_verify/cascade_deterministic_review.xlsx
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

import pandas as pd

SNAPSHOT = Path("analysis/precision_v2/baseline/pre_stage0_source/source_snapshot")
IN_XLSX = Path("out_verify/llm_cascade_grok420nr_vs_sonnet46_vs_glm53flash_evidence_bold.xlsx")
OUT_XLSX = Path("out_verify/cascade_deterministic_review.xlsx")
USABLE_MATCH = {"strong_auto_match", "medium_auto_match"}

# NB: geneerilise normikandja ekvivalentsiklass (you/anyone/any person) EI OLE
# siin. Ta oli - omakirjutatud agendikontrollina - aga see dubleeris mooduli
# `agent_hallucinated` lippu ja oli tegelikult ettepaneku 2.8 valideerimata
# prototuup. Selle koht on EKSTRAKTORIS, mitte selles ulevaatusskriptis:
# vt documentation/ettepanek_kanooniline_normikandja.md

_IF_THEN = re.compile(r"^\s*IF\s+(.*?)\s+THEN\s+(.*)$", re.IGNORECASE | re.DOTALL)
_ELSE = re.compile(r"\s+ELSE\s+(.*)$", re.IGNORECASE | re.DOTALL)
_WS = re.compile(r"\s+")
# bold_cascade_evidence_spans kirjutab sobituseta ridadele KOHATAITE, mitte
# lahteteksti. Ilma selle kontrollita loeti kohatait allikaks ja selles olev
# sona "not" andis 89 vaara eituslippu 234-st.
_PLACEHOLDER = re.compile(
    r"weak lexical candidate|no automatic lexical match|inspect the full source", re.I)


def norm(text) -> str:
    return _WS.sub(" ", str(text or "")).strip().casefold()


def parse_llm_rule(rule: str, modal_patterns):
    """Lahuta kanooniline `IF .. THEN <agent> <modal> <action>` komponentideks."""
    text = str(rule or "").strip()
    if not text:
        return None, "tühi reegel"
    condition, then_part = "", text
    match = _IF_THEN.match(text)
    if match:
        condition, then_part = match.group(1).strip(), match.group(2).strip()
    else_action = ""
    els = _ELSE.search(then_part)
    if els:
        else_action, then_part = els.group(1).strip(), then_part[: els.start()].strip()
    for pattern, modal_type in modal_patterns:
        found = re.search(rf"\b{re.escape(pattern)}\b", then_part, re.IGNORECASE)
        if not found:
            continue
        agent = then_part[: found.start()].strip(" ,;")
        action = then_part[found.end():].strip(" ,;.")
        if not action:
            return None, "tegevus tühi pärast modaali"
        return {
            "agent": {"text": agent, "annotation": []},
            "condition": {"text": condition, "annotation": []},
            "action": {"text": action, "annotation": []},
            "else_action": {"text": else_action, "annotation": []},
            "modal": {"text": pattern, "annotation": []},
            "modal_type": modal_type,
            "rule_type": "normative",
            "condition_keyword": "if" if condition else "",
        }, "ok"
    # Modaalita reegel EI ole automaatselt vigane. Eksplitsiitne if-then ei nõua
    # modaali - ta nõuab, et TEGEVUS ISE oleks normatiivne (paljas imperatiiv on
    # normatiivne, `will occur` ei ole). Otsustaja on ekstraktori enda värav
    # `_explicit_action_is_normative`, mitte modaali olemasolu.
    if not then_part:
        return None, "THEN-osa tühi"
    if not _explicit_action_is_normative(then_part, None):
        return None, "tegevus ei läbinud direktiivsuse väravat"
    # Imperatiiv: subjekt on implitsiitne, kogu THEN-osa on tegevus. modal_type
    # jääb tühjaks -> riskimoodul märgib D4 ausalt `unresolved`, mitte väljamõeldud
    # deontilise jõu.
    return {
        "agent": {"text": "", "annotation": []},
        "condition": {"text": condition, "annotation": []},
        "action": {"text": then_part.strip(" ,;."), "annotation": []},
        "else_action": {"text": else_action, "annotation": []},
        "modal": {"text": "", "annotation": []},
        "modal_type": "",
        "rule_type": "normative",
        "condition_keyword": "if" if condition else "",
    }, "ok (imperatiiv, modaalita)"


def _kirjuta_kriteeriumid(rec: dict, risk: dict, sufiks: str) -> None:
    """Kanna mooduli VALJUND tabelisse nii nagu ta on. Midagi ei tolgendata,
    ei liigitata ega jaeta valja - iga veerg on mooduli enda vali.

    Struktuur tuleb `_deterministic_acceptance` funktsioonist:
        comparison.deterministic_acceptance.status
        comparison.deterministic_acceptance.criteria.D0_rule_existence.status
                                                    ...D1_source_grounding.evidence
    """
    comparison = (risk.get("comparison") or {})
    acceptance = (comparison.get("deterministic_acceptance") or {})
    rec["koondstaatus" + sufiks] = acceptance.get("status") or ""
    for võti, väärtus in (acceptance.get("criteria") or {}).items():
        # voti on mooduli oma nimi, nt "D1_source_grounding"
        lühi = võti.split("_")[0]                       # D0..D4
        rec[f"{lühi}{sufiks}"] = (väärtus or {}).get("status") or ""
        tõendid = (väärtus or {}).get("evidence") or []
        rec[f"{lühi}_tõendid{sufiks}"] = "; ".join(str(x) for x in tõendid)
    rec["kõik_lipud" + sufiks] = "; ".join(sorted(risk.get("flags") or []))


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--out", type=Path, default=OUT_XLSX)
    args = ap.parse_args()

    # Impordi AINULT snapshotist - elavaid mooduleid ei puututa.
    sys.path.insert(0, str(SNAPSHOT.resolve()))
    import spacy
    from deontic_lexicon import MODALS
    from deterministic_rule_risk import assess_rule_risk
    from structured_semantics import enrich_deontic
    import deterministic_rule_risk as drr
    assert str(SNAPSHOT.resolve()) in drr.__file__ or "source_snapshot" in drr.__file__, \
        f"moodul ei tulnud snapshotist: {drr.__file__}"
    print(f"[review] moodul: {drr.__file__}", flush=True)

    modal_patterns = sorted(((k, v) for k, v in MODALS.items() if v),
                            key=lambda kv: len(kv[0]), reverse=True)
    print("[review] laen en_core_web_trf ...", flush=True)
    nlp = spacy.load("en_core_web_trf")

    # Normatiivse tegevuse värav tuleb ekstraktorist endast (M2 definitsioon):
    # eksplitsiitne if-then EI nõua modaali, vaid normatiivset tegevust.
    # Funktsioon kasutab rule_extractor'i moodulitasandi `nlp`-d - see tuleb
    # ette anda, muidu ta kukub imperatiivi kontrollis.
    global _explicit_action_is_normative
    import rule_extractor as rx
    assert "source_snapshot" in rx.__file__, f"ei tulnud snapshotist: {rx.__file__}"
    rx.nlp = nlp
    _explicit_action_is_normative = rx._explicit_action_is_normative

    def annotation(text: str):
        doc = nlp(str(text or ""))
        groups = []
        for sent in doc.sents:
            groups.append({"sentence": sent.text, "tokens": [{
                "text": t.text, "lemma": t.lemma_, "pos": t.pos_, "tag": t.tag_,
                "dep": t.dep_, "head": t.head.i - sent.start, "ent_type": t.ent_type_,
            } for t in sent]})
        return groups

    df = pd.read_excel(IN_XLSX, engine="openpyxl")
    if args.limit:
        df = df.head(args.limit)
    print(f"[review] ridu: {len(df)}", flush=True)

    out = []
    for n, row in enumerate(df.itertuples(), 1):
        if n % 100 == 0:
            print(f"[review] {n}/{len(df)} ...", flush=True)
        rule = str(getattr(row, "judged_text", "") or "")
        segment_raw = str(getattr(row, "segment_text", "") or "")
        evidence_raw = str(getattr(row, "evidence_text_auto", "") or "")
        segment, evidence = norm(segment_raw), norm(evidence_raw)
        if _PLACEHOLDER.search(evidence_raw):
            evidence_raw, evidence = "", ""   # kohatait ei ole lahtetekst
        match_q = str(getattr(row, "evidence_match_auto", "") or "")
        deontic, parse_note = parse_llm_rule(rule, modal_patterns)

        rec = {
            "rule_id": getattr(row, "rule_id", None),
            "stratum": getattr(row, "stratum", None),
            "evidence_match": match_q,
            "parsimise_seis": parse_note,
            "evidence_sentence": evidence_raw,
            "llm_rule": rule,
            "grok": getattr(row, "grok420nr_verdict", None),
            "sonnet": getattr(row, "sonnet46_verdict", None),
            "glm": getattr(row, "glm53flash_verdict", None),
            "judges_not_ok": getattr(row, "not_ok_votes", None),
        }

        rec["allikas_ülevaatuseks"] = evidence_raw or (segment_raw[:400] + " …")

        # --- KOIK hinnangud tulevad riskimoodulist. Omakirjutatud kontrolle EI OLE.
        # Varem olid siin kasitsi regexid arvude, eituse ja agendi jaoks - need
        # dubleerisid mooduli lippe (number_missing, negation_missing,
        # agent_hallucinated) halvemal kujul ja tootsid koik selle too vead.
        # Meetodi nimi valitakse reegli TEGELIKU vormi jargi, sest moodul valib
        # selle jargi oma D0-D4 kriteeriumimaatriksi (_METHOD_CRITERIA_MATRIX).
        # `operational_signal` jatab D1-st valja `agent_hallucinated`, sest
        # imperatiivi implitsiitne `you` ei ole valjamoeldud sisu.
        method = ("deontic_modal" if deontic and deontic["modal"]["text"]
                  else "operational_signal")

        if deontic and match_q in USABLE_MATCH and len(evidence) > 20:
            try:
                groups = annotation(evidence_raw)
                enriched = enrich_deontic(deontic, groups, evidence_raw)
                risk = assess_rule_risk(evidence_raw, rule, enriched, groups, method)
                _kirjuta_kriteeriumid(rec, risk, "")

                # TEINE ULATUS: sama moodul, sama kutse, allikaks kogu segment.
                # Toenduslause valitakse leksikaalse sarnasuse jargi; kui lipp
                # kaob segmendi vastu, oli info loigus olemas ja sobitaja valis
                # vale lause. Segmendi parse maksab 0,9 s/rida vs lause 0,03 s.
                lause_lipud = set(risk.get("flags") or [])
                if lause_lipud:
                    seg_groups = annotation(segment_raw)
                    seg_enriched = enrich_deontic(deontic, seg_groups, segment_raw)
                    seg_risk = assess_rule_risk(segment_raw, rule, seg_enriched,
                                                seg_groups, method)
                    _kirjuta_kriteeriumid(rec, seg_risk, "_segment")
                    seg_lipud = set(seg_risk.get("flags") or [])
                    rec["lipud_MÕLEMAS"] = "; ".join(sorted(lause_lipud & seg_lipud))
                    rec["lipud_ainult_lauses"] = "; ".join(sorted(lause_lipud - seg_lipud))
            except Exception as exc:
                rec["koondstaatus"] = f"VIGA: {type(exc).__name__}: {str(exc)[:120]}"
        else:
            rec["koondstaatus"] = ("hindamata: nõrk tõendussobitus" if deontic
                                   else "hindamata: " + parse_note)

        for col in ("inim_D1", "inim_D2", "inim_D3", "inim_D4", "inim_kokkuvõte"):
            rec[col] = ""
        rec["inim_märkus"] = ""
        out.append(rec)

    result = pd.DataFrame(out)

    # Kui varasemas failis on inimhinnanguid juba sisestatud, KANNA NEED ÜLE.
    # Ilma selleta kirjutaks uus jooks käsitsi tehtud töö üle.
    INIM = ["inim_D1", "inim_D2", "inim_D3", "inim_D4", "inim_kokkuvõte", "inim_märkus"]
    if args.out.exists():
        try:
            vana = pd.read_excel(args.out, engine="openpyxl")
            if "rule_id" in vana.columns:
                olemas = [c for c in INIM if c in vana.columns]
                täidetud = int(vana[olemas].fillna("").astype(str)
                               .apply(lambda s: s.str.strip() != "").any(axis=1).sum())
                if täidetud:
                    kaart = vana.set_index("rule_id")[olemas]
                    for col in olemas:
                        result[col] = (result["rule_id"].map(kaart[col])
                                       .fillna(result[col]))
                    print(f"[review] säilitasin {täidetud} rida inimhinnanguid", flush=True)
        except Exception as exc:            # vana fail katki voi lahti - ara kaota uut tood
            print(f"[review] HOIATUS: vana faili ei saanud lugeda ({exc}); "
                  f"inimhinnanguid ei kantud üle", flush=True)

    args.out.parent.mkdir(parents=True, exist_ok=True)
    result.to_excel(args.out, index=False, engine="openpyxl")
    _add_dropdowns(args.out, len(result))

    print(f"\n[review] -> {args.out}  ({len(result)} rida)")
    print("\nparsimise_seis:", dict(result["parsimise_seis"].value_counts()))
    for d in ("D0", "D1", "D2", "D3", "D4"):
        if d in result.columns:
            print(f"{d}:", dict(result[d].fillna("").value_counts().head(5)))
    if "lipud_MÕLEMAS" in result.columns:
        m = (result["lipud_MÕLEMAS"].fillna("") != "").sum()
        l = (result["lipud_ainult_lauses"].fillna("") != "").sum()
        print(f"lipud MÕLEMAS ulatuses: {int(m)} rida; ainult lauses: {int(l)} rida")


def _add_dropdowns(path: Path, rows: int) -> None:
    from openpyxl import load_workbook
    from openpyxl.worksheet.datavalidation import DataValidation
    from openpyxl.utils import get_column_letter

    book = load_workbook(path)
    sheet = book.active
    headers = {cell.value: cell.column for cell in sheet[1]}
    comp = DataValidation(type="list", formula1='"OK,NOT_OK,NA"', allow_blank=True)
    summ = DataValidation(type="list", formula1='"OK,NOT_OK,UNCERTAIN"', allow_blank=True)
    sheet.add_data_validation(comp)
    sheet.add_data_validation(summ)
    for name in ("inim_D1", "inim_D2", "inim_D3", "inim_D4"):
        if name in headers:
            letter = get_column_letter(headers[name])
            comp.add(f"{letter}2:{letter}{rows + 1}")
    if "inim_kokkuvõte" in headers:
        letter = get_column_letter(headers["inim_kokkuvõte"])
        summ.add(f"{letter}2:{letter}{rows + 1}")
    sheet.freeze_panes = "A2"
    for name, width in (("evidence_sentence", 65), ("llm_rule", 65),
                        ("inim_märkus", 28),
                        ("lipud_MÕLEMAS", 34), ("lipud_ainult_lauses", 34),
                        ("kõik_lipud", 40), ("parsimise_seis", 26)):
        if name in headers:
            sheet.column_dimensions[get_column_letter(headers[name])].width = width
    book.save(path)


if __name__ == "__main__":
    main()
