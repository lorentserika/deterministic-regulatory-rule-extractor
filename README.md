# Deterministic Regulatory-Rule Extraction with Auditable Error-Driven Refinement

Code, configuration, and evaluation artifacts for the article
*"Deterministic Regulatory-Rule Extraction with Auditable Error-Driven Refinement"*
(Erika Lorents, University of Tartu; LNCS submission, 2026).

The pipeline turns English regulatory and guidance text into structured rules
and then **verifies every rule deterministically** against the source sentence:
semantic signatures describe modality, condition, action predicate, norm
addressee, arguments, negation, quantities, quantifiers, and scope; each output
carries its source text, structured components, and the evidence behind every
accept/review/reject decision. No generative models are used at extraction or
validation time.

## Repository layout (flat)

| Files | Content |
|---|---|
| `rule_extractor.py`, `deterministic_rule_risk.py`, `negation_scope.py`, `bearer_expression.py`, … (`*.py`, `drivers/`, `out/`, `algorithm_review/`) | The exact frozen code of the reported run — see `manifest.json` (SHA-256 hashes of every file) |
| `requirements.lock.txt`, `models.json`, `manifest.json`, `KIMI_KAIVITUSED.ps1` | Locked dependencies, model inventory, run manifest, documented launcher |
| `publication_numbers.json` / `.csv` | Every reported number, old → new, with source and status (50 entries; tables 1–7, abstract, conclusions) |
| `epa_metrics_fasttrack.json` | EPA corpus metrics: statuses, risk levels, 394-rule human evaluation cross-tabs, coverage audit |
| `external_summary_fasttrack.json` | External corpora (EURO-5K, Maastricht/DataverseNL, Graham et al.): detection, acceptance, per-class agreement |
| `filter_scenarios.json` | Evaluation-time post-hoc filters on accepted rules (e.g. "accepted AND low risk" — the article's formal-use policy) |
| `singhal_summary.json` | Singhal–Breaux test corpus: 242 paragraphs, 302 rules (accepted 97 / review 56 / rejected 149), full re-extraction |
| `LICENSE` | Apache License 2.0 (code) |
| `LICENSE-CC-BY-4.0.txt` | CC BY 4.0 (documentation and result summaries) |
| `NOTICE`, `CITATION.cff`, `SECURITY_REDACTIONS.md` | Attribution & citation request, machine-readable citation, security note |

## Reported run (EPA full corpus)

- 24,150 healed EPA web segments → **39,267 output records**
  (12,303 structured rules; 8,521 unresolved conditional candidates;
  18,443 hint-fallback records that keep uncovered material auditable)
- Validator: risk **5.8**, signature **3.12**, acceptance criteria D0–D4 **1.4**
- Human evaluation: 394 unique rules adjudicated by the author —
  **329 (83.5%) correct**; the accepted subset: **198/209 = 94.7%**
  (acceptance status separates correct from incorrect records,
  Fisher exact p = 8.3·10⁻¹¹)
- External corpora: EURO-5K, Maastricht (DataverseNL), Graham et al.
  (detection and acceptance protocol), plus the Singhal–Breaux test corpus
  for rule-level comparison against a shared gold standard

**Provenance note.** EPA and external-corpus JSON files are computed on the
frozen extraction of 26 Nov 2026 re-validated with the final validator
(fasttrack protocol); detection- and agreement-based figures are exact,
status distributions reflect the final validator. A full re-extraction with
the frozen code is underway to confirm the status-sensitive cells; the
result files will be updated if any figure changes. The Singhal–Breaux
numbers are already from a full re-extraction and are final.

## Reproducing

Runtime: Python 3.12, spaCy 3.8.4 (`en_core_web_trf` + `en_core_web_sm`),
Stanza 1.13.0, NLTK 3.9.1 (WordNet). Deterministic in a fixed software
environment: same input, lexicon, parser models, code, and configuration
always yield the same output. No sampling and no generative model is used
during a run.

`KIMI_KAIVITUSED.ps1` documents the exact environment and run stages
(`verify`, `corpus`, `chunks`, `external`, `singhal`). The script first
verifies the frozen source tree and input hashes (`manifest.json`),
then executes the requested stage.

Third-party evaluation corpora (EURO-5K, DataverseNL, Graham et al.,
Singhal–Breaux) are not redistributed here; obtain them from their original
sources cited in the article.

## Citation

Please cite the article if you use this repository in academic work —
see `CITATION.cff` or the "Cite this repository" button on GitHub.

## License

- **Code:** [Apache License 2.0](LICENSE)
- **Documentation and result summaries:** [CC BY 4.0](LICENSE-CC-BY-4.0.txt)

---

*Eesti keeles:* käesolev repositoorium sisaldab artiklis kirjeldatud
deterministliku reegliekstraktori koodi, konfiguratsiooni ja hindamise
artefakte täpselt raporteeritud jooksu versioonis. Kood on Apache 2.0,
tulemuste kokkuvõtted CC BY 4.0 litsentsi all; akadeemilises töös
kasutamisel palume viidata artiklile (vt `CITATION.cff`).
