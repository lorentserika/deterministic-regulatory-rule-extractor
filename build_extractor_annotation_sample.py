#!/usr/bin/env python3
"""
Moodustab rule_extractor.py täpsuse/saagise lõplikuks hindamiseks
SÕLTUMATU, PIMEDA lausevalimi (annotaatorid ei näe süsteemi väljundit).

Erinevalt rules.sqlite-st (mis sisaldab ainult reegli andnud lauseid) ja
verify_extractor_with_grok420nr.py eelkontrollist (mis samuti hindab ainult
juba ekstraheeritud ridu), sisaldab see valim ka lauseid, millest ekstraktor
MIDAGI EI leidnud -- ainult nii saab arvutada tõelist SAAGIST (recall), mitte
ainult juba leitud ridade täpsust.

Meetod:
  1. Valitakse juhuslikult K lehte allika-tabelist (rule_extractor.py
     INPUT_XLSX, veerg "original"; row_id = DataFrame indeks, täpselt nagu
     rule_extractor.main() seda kasutab).
  2. Iga lehe jaoks taasesitatakse SAMA eeltöötlus, mida rule_extractor.py
     ise kasutab (clean_text -> nlp -> _fast_repair_and_coref), et lause-
     piirid oleksid täpselt samad, mida ekstraktor tegelikult nägi.
  3. Kõigist saadud lausetest (sama >=15-tähemärgine alammäär, mida
     process_row igas meetodis kasutab) moodustatakse koondvalim, millest
     juhuslikult valitakse N lõplikku lauset.
  4. Väljastatakse KAKS identset, tühjade märgendusveergudega Exceli faili
     (annotaatorA / annotaatorB) -- eraldi failid, et pimedus säiliks ja
     kooskõla (IAA) oleks mõõdetav enne lahkarvamuste lahendamist.

Annotaator täidab iga lause kohta:
  rule_exists      -- kas lausest peaks saama tuletada otsustusreegli (TRUE/FALSE)
  normative_type    -- obligation/permission/prohibition/recommendation/
                        exemption/conditional/constitutive/none
  agent_span        -- normi adressaat, TÄPSE substringina lausest (või tühi)
  condition_span     -- kohaldumistingimus, täpse substringina (või tühi)
  action_span        -- reguleeritud tegevus, täpse substringina (või tühi)
  annotator_notes     -- vaba kommentaar (valikuline)

Väljund:
  out_verify/extractor_annotation_sample_annotatorA.xlsx
  out_verify/extractor_annotation_sample_annotatorB.xlsx
  out_verify/extractor_annotation_sample_manifest.jsonl (provenance, sama
    sisu mis annotaatori failides, aga masinloetaval kujul järgmise sammu
    (score_extractor_annotations.py) jaoks)

Kasutus:
  python build_extractor_annotation_sample.py --pages 60 --n 300
"""
import argparse
import json
import random
from pathlib import Path

import pandas as pd
from openpyxl.worksheet.datavalidation import DataValidation

from rule_extractor import INPUT_XLSX, clean_text, nlp, _fast_repair_and_coref

OUT_DIR = Path("out_verify")
MANIFEST_PATH = OUT_DIR / "extractor_annotation_sample_manifest.jsonl"
ANNOTATOR_FILES = {
    "A": OUT_DIR / "extractor_annotation_sample_annotatorA.xlsx",
    "B": OUT_DIR / "extractor_annotation_sample_annotatorB.xlsx",
}
NORMATIVE_TYPES = [
    "obligation", "permission", "prohibition", "recommendation",
    "exemption", "explicit_conditional", "constitutive", "none",
]
SEED = 20260823


def collect_sentences(df: pd.DataFrame, page_row_ids, min_len: int = 15):
    """Taasesitab rule_extractor.py eeltöötluse valitud lehtedel ja tagastab
    kõik (row_id, sentence_index, sentence_text) kolmikud."""
    out = []
    for row_id in page_row_ids:
        original = df.at[row_id, "original"]
        text = clean_text(original)
        if not text or len(text) < 20:
            continue
        try:
            doc = nlp(text)
            doc = _fast_repair_and_coref(doc)
        except Exception as e:
            print(f"[sample] row {row_id}: parse ebaõnnestus ({e}), jäetakse vahele")
            continue
        for i, sent in enumerate(doc.sents):
            sent_text = sent.text.strip()
            if len(sent_text) < min_len:
                continue
            out.append((int(row_id), i, sent_text))
    return out


def build_workbook(rows, path: Path):
    df = pd.DataFrame(rows, columns=["item_id", "row_id", "sentence_index", "sentence_text"])
    for col in ["rule_exists", "normative_type", "agent_span", "condition_span",
                "action_span", "annotator_notes"]:
        df[col] = ""
    df.to_excel(path, index=False, engine="openpyxl")

    from openpyxl import load_workbook
    wb = load_workbook(path)
    ws = wb.active
    n = len(rows) + 1  # +1 header

    dv_bool = DataValidation(type="list", formula1='"TRUE,FALSE"', allow_blank=True)
    dv_bool.add(f"E2:E{n}")  # rule_exists
    ws.add_data_validation(dv_bool)

    type_list = ",".join(NORMATIVE_TYPES)
    dv_type = DataValidation(type="list", formula1=f'"{type_list}"', allow_blank=True)
    dv_type.add(f"F2:F{n}")  # normative_type
    ws.add_data_validation(dv_type)

    ws.freeze_panes = "A2"
    for col_letter, width in [("A", 14), ("B", 8), ("C", 10), ("D", 70),
                               ("E", 12), ("F", 16), ("G", 26), ("H", 26),
                               ("I", 26), ("J", 30)]:
        ws.column_dimensions[col_letter].width = width
    wb.save(path)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--pages", type=int, default=60,
                     help="mitu lähtelehte juhuslikult valida (vaikimisi 60)")
    ap.add_argument("--n", type=int, default=300,
                     help="lõpliku lausevalimi suurus (vaikimisi 300)")
    ap.add_argument("--seed", type=int, default=SEED)
    args = ap.parse_args()

    print(f"[sample] Loading {INPUT_XLSX}...")
    df = pd.read_excel(INPUT_XLSX, engine="openpyxl")
    rng = random.Random(args.seed)
    all_row_ids = list(df.index)
    page_row_ids = rng.sample(all_row_ids, min(args.pages, len(all_row_ids)))
    print(f"[sample] valiti {len(page_row_ids)} lehte, taasesitan eeltöötluse...")

    sentences = collect_sentences(df, page_row_ids)
    print(f"[sample] kogutud {len(sentences)} kõlbulikku lauset "
          f"({len(page_row_ids)} lehelt)")
    if len(sentences) < args.n:
        print(f"[sample] HOIATUS: kogutud lausete arv ({len(sentences)}) on "
              f"väiksem kui soovitud valim ({args.n}) -- kasutan kõiki. "
              f"Suurenda --pages, kui vajad rohkem.")

    picked = rng.sample(sentences, min(args.n, len(sentences)))
    rng.shuffle(picked)

    rows = []
    manifest = []
    for row_id, sent_idx, sent_text in picked:
        item_id = f"{row_id}_{sent_idx}"
        rows.append((item_id, row_id, sent_idx, sent_text))
        manifest.append({"item_id": item_id, "row_id": row_id,
                          "sentence_index": sent_idx, "sentence_text": sent_text})

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    with MANIFEST_PATH.open("w", encoding="utf-8") as f:
        for m in manifest:
            f.write(json.dumps(m, ensure_ascii=False) + "\n")
    print(f"[sample] manifest: {MANIFEST_PATH} ({len(manifest)} rida)")

    for label, path in ANNOTATOR_FILES.items():
        build_workbook(rows, path)
        print(f"[sample] annotaator {label}: {path}")

    print("[sample] Valmis. Annotaatorid täidavad failid SÕLTUMATULT (ei "
          "vaheta neid enne, kui mõlemad on lõpetanud), ilma süsteemi "
          "väljundit nägemata. Järgmine samm: score_extractor_annotations.py")


if __name__ == "__main__":
    main()
