# Results

All numbers are produced by the frozen code in `code/` (validator 5.8,
signature 3.12, acceptance criteria D0–D4 1.4) and map one-to-one to the
tables and in-text figures of the article.

| File | Content |
|---|---|
| `publication_numbers.json` / `.csv` | Every reported number, old → new, with source and status (50 entries; tables 1–7, abstract, conclusions) |
| `epa_metrics_fasttrack.json` | EPA corpus metrics: statuses, risk levels, 394-rule human evaluation cross-tabs, coverage audit, sentence lengths |
| `external_summary_fasttrack.json` | External corpora (EURO-5K, Maastricht/DataverseNL, Graham et al.): detection, acceptance, per-class agreement |
| `filter_scenarios.json` | Evaluation-time post-hoc filters on accepted rules (e.g. "accepted AND low risk" — the article's formal-use policy) and their effect on positive/negative hit rates |
| `singhal_summary.json` | Singhal–Breaux test corpus: 242 paragraphs, 302 rules (accepted 97 / review 56 / rejected 149), full re-extraction |

**Provenance note.** EPA and external-corpus files are computed on the
frozen extraction of 26 Nov 2026 re-validated with the final validator
(fasttrack protocol); detection- and agreement-based figures are exact,
status distributions reflect the final validator. A full re-extraction with
the frozen code is underway to confirm the status-sensitive cells; this
directory will be updated if any figure changes. The Singhal–Breaux numbers
are already from a full re-extraction and are final.
