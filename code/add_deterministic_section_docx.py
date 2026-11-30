from pathlib import Path

from docx import Document
from docx.enum.text import WD_COLOR_INDEX
from docx.oxml import OxmlElement
from docx.text.paragraph import Paragraph


INPUT = Path(r"C:\Users\User\OneDrive\Documents\teadustoo_2024_2025\Hiina konverents\LLM_Cascade_ACM_deterministlik_lisa.docx")
OUTPUT = INPUT


HEADING = "8.6. Deterministlik ekstraktor LLM-kaskaadi täiendava kontrollina"
PARAGRAPHS = [
    "Et muuta reeglite ekstraktsiooni efektiivsemaks, töötatakse käesolevas etapis välja deterministlik reeglite ekstraktor. Kuigi see on veel arendusfaasis, annab see LLM-kaskaadi hindamisel sõltumatu ja korratava kontrollikihi. Selle eesmärk ei ole LLM-kaskaadi asendada, vaid näidata, millised reeglikandidaadid on lähteks olevas tekstis struktuursete ja leksikaalsete tunnuste põhjal tuvastatavad.",
    "Kui deterministlik ekstraktor väidab, et lauses on reegel olemas, on see väide usaldusväärne selles piiratud mõttes, et otsus põhineb ette määratud ja taaskäivitatavatel tingimustel, mitte uue teksti genereerimisel. Ekstraktor sisaldab reeglite analüsaatorit, mis kontrollib deontilist jõudu ja modaalsust (nt must, shall, may, should), normikandjat, tegevuse predikaati, tingimuse ulatust, eitust, arve ja kvantoreid, koordineeritud tegevusi, erandeid ja prioriteete ning IF–THEN–ELSE struktuuri. Samuti tuvastab see modaalita kohustusi, keelde, lubasid, konstitutiivseid suhteid ja operatiivseid imperatiive ning võib ebapiisava tõendi korral reegli väljastamata jätta.",
    "Kogu LLM-andmestiku ja reeglistiku võrdlemisel deterministliku ekstraktori leitud reeglitega leiti esialgses analüüsis 167 reeglikandidaati, mida LLM-kaskaad ei tuvastanud. See tulemus ei tõesta iseenesest deterministliku meetodi täielikku õigsust, kuid näitab, et kaskaadi katvus ja deterministliku ekstraktori katvus ei lange kokku ning nende kombineeritud analüüs võib avastada süsteemi pimealasid.",
]


def add_highlighted_paragraph(body, text: str, bold: bool = False):
    p = OxmlElement("w:p")
    body.addnext(p)
    paragraph = Paragraph(p, body.getparent())
    run = paragraph.add_run(text)
    run.font.highlight_color = WD_COLOR_INDEX.YELLOW
    run.bold = bold
    paragraph.paragraph_format.space_after = 0
    return p


def main():
    doc = Document(str(INPUT))
    target = None
    for table in doc.tables:
        if "8.5%" in table._element.itertext():
            target = table._element
            break
    if target is None:
        raise RuntimeError("Could not locate the table containing 8.5%")

    # Insert in document order after the table. Reverse insertion keeps the
    # requested order because each new paragraph is inserted immediately after
    # the table element.
    nodes = []
    for text, bold in [(HEADING, True)] + [(x, False) for x in PARAGRAPHS]:
        p = OxmlElement("w:p")
        run = OxmlElement("w:r")
        rpr = OxmlElement("w:rPr")
        highlight = OxmlElement("w:highlight")
        highlight.set("{http://schemas.openxmlformats.org/wordprocessingml/2006/main}val", "yellow")
        rpr.append(highlight)
        if bold:
            b = OxmlElement("w:b")
            rpr.append(b)
        run.append(rpr)
        t = OxmlElement("w:t")
        t.text = text
        run.append(t)
        p.append(run)
        nodes.append(p)
    for node in reversed(nodes):
        target.addnext(node)
    doc.save(str(OUTPUT))
    print(f"Updated {OUTPUT}")


if __name__ == "__main__":
    main()
