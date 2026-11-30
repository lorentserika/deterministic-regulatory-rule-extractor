# -*- coding: utf-8 -*-
"""Retsensendi C3 + C5 lisad publikatsiooni (28.09.2026), koik kollasena.
C3: abstentioni disaini pohjendus + kvantifitseeritud moju (l6igu 111 l6ppu).
C5: uus Head2 'LLM-based legal and regulatory rule extraction' + 4 viidet [10]-[13].
Varundus: ..._backup_20260928_abst_related.docx
"""
import sys
sys.stdout.reconfigure(encoding="utf-8")
from docx import Document
from docx.enum.text import WD_COLOR_INDEX

PATH = r"C:\Users\User\OneDrive\Documents\teadustoo_2024_2025\Hiina konverents\LLM_Cascade_ACM_deterministlik_lisa.docx"
Y = WD_COLOR_INDEX.YELLOW

ABST_ADD = (" The override was a deliberate fail-safe choice: deletion is irreversible and would "
            "have silently removed the restored rules that the audits later judged acceptable "
            "(55.2% majority-ok), whereas restoration keeps every candidate visible to downstream "
            "audits and human review. Its cost is now measurable: among the 286 restored rules "
            "present in the audit sample, not_ok rates were about double those of the remaining "
            "sample (majority 44.8% versus 22.7%; unanimous 34.6% versus 9.7%), so suppressing "
            "the signal delivered an estimated 2,700 likely-deficient rules into the output. "
            "Preserving the abstention signal as a review-priority flag would keep the same "
            "recall while concentrating human attention where the model itself indicated uncertainty.")

RW_HEAD = "LLM-based legal and regulatory rule extraction"
RW_TEXT = ("Recent work applies LLMs directly to regulatory and legal rule extraction. "
           "De Jure [10] normalizes raw regulatory documents, decomposes them into rule units, "
           "and applies LLM-as-a-judge scoring over 19 criteria with bounded iterative repair — "
           "an architecture close to the present cascade, though without deterministic gates or "
           "cross-provider auditing. Horner et al. [11] formalize legal texts into Defeasible "
           "Deontic Logic with a two-stage pipeline and a dedicated refinement step. Controlled "
           "evaluations also show clear limits: contemporary LLMs underperform domain-pretrained "
           "encoders on fine-grained legal argument extraction [12], and systematic benchmarks "
           "of normative reasoning find valid-pattern adherence alongside notable inconsistencies "
           "and human-like biases [13]. These results motivate the present design, in which LLM "
           "extraction is bounded by deterministic checks, a second-family repairer, and parallel audits.")

REFS = [
    # 08.10.2026: autorite jarjekord parandatud -- arXiv 2604.02276 jargi on esimene autor
    # Keerat Guliani, mitte Deepkamal Gill. Juba jooksutatud valjundid parandas
    # fix_dejure_authors_kask_20261008.py; see string on siin oige, et viga ei tuleks tagasi,
    # kui skripti uuesti kasutada.
    "Keerat Guliani, Deepkamal Gill, David Landsman, Nima Eshraghi, Krishna Kumar, and Lovedeep Gondara. 2026. De Jure: Iterative LLM Self-Refinement for Structured Extraction of Regulatory Rules. arXiv:2604.02276 [cs.CL]. https://arxiv.org/abs/2604.02276",
    "Elias Horner, Cristinel Mateis, Guido Governatori, and Agata Ciabattoni. 2025. Toward Robust Legal Text Formalization into Defeasible Deontic Logic using LLMs. arXiv:2506.08899 [cs.CL]. https://arxiv.org/abs/2506.08899",
    "Lena Held and Ivan Habernal. 2025. Contemporary LLMs struggle with extracting formal legal arguments. In Proceedings of the Natural Legal Language Processing Workshop 2025, 292–303. Association for Computational Linguistics.",
    "Kentaro Ozeki, Risako Ando, Takanobu Morishita, Hirohiko Abe, Koji Mineshima, and Mitsuhiro Okada. 2025. Normative Reasoning in Large Language Models: A Comparative Benchmark from Logical and Modal Perspectives. In Proceedings of the 8th BlackboxNLP Workshop, 276–294. Association for Computational Linguistics. https://doi.org/10.18653/v1/2025.blackboxnlp-1.17",
]

d = Document(PATH)
P = d.paragraphs

# --- C3: abstention l6ppu ---
p111 = next(p for p in P if p.text.strip().startswith("For decision support, always answering"))
assert p111.text.strip().endswith("not only verbal permission."), p111.text[-80:]
r = p111.add_run(ABST_ADD)
r.font.highlight_color = Y
print("C3: abstention-lisa lisatud (l6ik algab 'For decision support...')")

# --- C5: uus alajaotus enne 'LLM as a judge' ---
p_judge = next(p for p in P if p.text.strip() == "LLM as a judge")
h = p_judge.insert_paragraph_before(style="Head2")
h.add_run(RW_HEAD).font.highlight_color = Y
c = p_judge.insert_paragraph_before(style="PostHeadPara")
c.add_run(RW_TEXT).font.highlight_color = Y
print("C5: uus alajaotus + lõik lisatud enne 'LLM as a judge'")

# --- C5: viited [10]-[13] REFERENCES-i l6ppu ---
last = P[-1]
assert "Zheng" in last.text or "Judging LLM-as-a-Judge" in last.text, last.text[:80]
for ref in REFS:
    np = d.add_paragraph(style="Bib_entry")
    np.add_run(ref).font.highlight_color = Y
print("C5: 4 viidet lisatud")

d.save(PATH)
print("Salvestatud:", PATH)

# --- verifikatsioon ---
d2 = Document(PATH)
yellow_runs = sum(1 for p in d2.paragraphs for r in p.runs
                  if r.font.highlight_color == Y)
print("kollaseid run-e kokku:", yellow_runs)
for i, p in enumerate(d2.paragraphs):
    if p.text.strip() == RW_HEAD:
        print("uus pealkiri kohal", i, "| jargmine:", d2.paragraphs[i+1].text[:70])
print("vimased 4 l6iku:")
for p in d2.paragraphs[-4:]:
    print("  -", p.text[:80])
