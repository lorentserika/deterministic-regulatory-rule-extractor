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

## Repository layout

| Path | Content |
|---|---|
| `code/` | The exact frozen code of the reported run (433 files, `code/manifest.json` with SHA-256 hashes) |
| `config/` | `requirements.lock.txt`, model inventory (`models.json`), run manifest, and the documented launcher `KIMI_KAIVITUSED.ps1` |
| `results/` | Publication number sets (per-table old → new), validation summaries, filter-scenario analysis |
| `LICENSE` | Apache License 2.0 (code) |
| `LICENSE-CC-BY-4.0.txt` | CC BY 4.0 (documentation and result summaries) |
| `NOTICE` | Attribution and citation request |
| `CITATION.cff` | Machine-readable citation ("Cite this repository" button) |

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

See `results/` for the full per-table number sets and
`results/filter_scenarios.json` for the evaluation-time filter analysis
(e.g. the "accepted AND low risk" formal-use subset defined in the article).

## Reproducing

Runtime: Python 3.12, spaCy 3.8.4 (`en_core_web_trf` + `en_core_web_sm`),
Stanza 1.13.0, NLTK 3.9.1 (WordNet). Deterministic in a fixed software
environment: same input, lexicon, parser models, code, and configuration
always yield the same output. No sampling and no generative model is used
during a run.

`config/KIMI_KAIVITUSED.ps1` documents the exact environment and run stages
(`verify`, `corpus`, `chunks`, `external`, `singhal`). The script first
verifies the frozen source tree and input hashes (`code/manifest.json`),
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
