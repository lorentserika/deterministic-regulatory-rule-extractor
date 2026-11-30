# -*- coding: utf-8 -*-
"""Valge (mitte-kollase) teksti kärpimine publikatsioonis (28.09.2026).
Eesmark 17 lk -> 15 lk. Kollased run-id ja oMath-objekt (l6ik 71) jaavad puutumata.
Kontroll: koik numbrid, viited [n] ja snake_case terminid peavad uues tekstis sailima.
Varundus: ..._backup_20260928_compress.docx
"""
import re
import sys
sys.stdout.reconfigure(encoding="utf-8")
from docx import Document
from docx.oxml.ns import qn

PATH = r"C:\Users\User\OneDrive\Documents\teadustoo_2024_2025\Hiina konverents\LLM_Cascade_ACM_deterministlik_lisa.docx"

# --- terved valged lõigud: idx -> (ankur algusest, uus tekst) ---
REPLACE = {
3: ("Transforming free-form",
 "Transforming free-form regulatory text into rules for decision-support systems requires linguistic flexibility, source traceability, and semantic precision. A single large language model (LLM) call can produce syntactically convincing IF–THEN–ELSE output containing conditions, alternative branches, regulated actors, or modalities unsupported by the source. This paper describes a multi-model cascade developed to process 3,125 web pages from a crawl of the U.S. Environmental Protection Agency (EPA). The results support using the cascade to produce auditable rule candidates, but not to automate normative decisions without human review."),
7: ("A decision-support system",
 "A decision-support system cannot rely on an answer merely sounding plausible. If the output affects the granting of a permit, the imposition of an obligation, the initiation of an inspection, or another operational action, it must be possible to show which part of the source text supports every condition, action, and normative force. Regulatory documents do not provide this structure directly: the same norm may appear through a modal verb, an imperative, a conditional clause, an exception, or the interaction of several sentences."),
8: ("Controlled natural languages",
 "Controlled natural languages reduce this problem by restricting the input language: in Attempto Controlled English, text written in a prescribed grammar is converted automatically into a discourse representation structure and then first-order logic [3, 5]. Ambiguity is resolved before parsing. The EPA website, however, was written for people, not a formal parser, and mixes normative content with descriptions, news, navigation elements, and contact forms."),
9: ("Large language models",
 "Large language models offer a different possibility: instead of constraining the author, the model reads free-form text and normalizes it into a restricted rule format. This capability has practical value, but a generative model may produce content unsupported by the source. For a decision rule, hallucination need not be a fabricated fact: strengthening a permission into an obligation, linking two independent statements by a causal IF–THEN, or filling a missing ELSE branch with plausible default behavior suffices [4]."),
10: ("Iterative refinement is",
 "Iterative refinement is often used to reduce this risk. Self-Refine improves initial outputs through model-generated feedback and repeated refinement [6]; Chain-of-Verification separates the draft, verification questions, and final answer, reducing hallucinations [2]; cascades distribute work between less expensive and more capable models [1]. These findings do not imply that every added model improves the output or that a model's self-confirmation constitutes independent evidence."),
11: ("This study treats",
 "This study treats the cascade not as a demonstration of a single model's capability but as a quality-control system. The analysis focuses on three issues: which errors can be reduced by changing the prompt contract, what deterministic validation gates and role separation add, and how much substantive uncertainty remains after several repair stages."),
14: ("The input is web text",
 "The input is web text with regulatory or operational content; the output is an English-language rule candidate of the form IF <condition> THEN <action> [ELSE <alternative or exception>], the ELSE branch being optional. It is called a rule candidate because an IF–THEN structure does not establish the correctness, completeness, or legal validity of the norm; it is not a formal-logic formula, and this paper does not address inference-engine semantics."),
20: ("Although a deterministic",
 "A deterministic rule extractor was developed in parallel research; its results are not compared with those of the LLM cascade here. The deterministic component is discussed only where it forms part of the cascade's control mechanism: the pre-filter decides whether an LLM candidate proceeds to the repairer, and the post-filter checks a limited set of machine-verifiable properties of the repaired rule."),
23: ("Attempto Controlled",
 "Attempto Controlled English (ACE) and other controlled natural languages link a restricted grammar to an unambiguous formal interpretation [3, 5], demonstrating that automatic formalization is achievable once the input language has been normalized. The present task starts from the opposite situation: the text already exists and cannot be rewritten by its author in a controlled language."),
24: ("For normative sentences",
 "For normative sentences, the action alone is insufficient; the agent and deontic force must also be identified. Sancheti et al. [7] show that in legal language obligation, permission, and prohibition constitute a distinct agent-specific deontic modality detection task. Here, deontic force is one component checked by the cascade, while a rule candidate additionally contains a condition–action relation and may include an exception."),
26: ("Self-Refine uses",
 "Self-Refine uses the same model as generator, critic, and repairer — simple, but critique and repair may share the same blind spot [6]. Chain-of-Verification separates verification into checking questions, reducing anchoring on the initial answer [2]. The present cascade separates roles further: an OpenAI model generates and normalizes, an NVIDIA model verifies and repairs, deterministic gates check closed properties, and models from xAI, Anthropic, and Z.ai/Cloudflare provide parallel final assessments."),
27: ("FrugalGPT treats",
 "FrugalGPT treats a cascade primarily as quality–cost optimization [1]; the principal aim here is risk allocation: a less expensive model performs large-scale extraction, bounded errors are checked deterministically, and semantically harder cases are routed to a second model. Cost efficiency matters, but the pilot model selection prioritized parsability and conservative repair behavior."),
31: ("LLM-as-a-judge",
 "LLM-as-a-judge evaluates large output collections more cheaply than complete human annotation, but a judge can be sensitive to position, wording, length, and self-preference [9], and even three-model agreement may reflect a shared rubric or common linguistic blind spots. The assessments from Grok 4.20, Claude Sonnet 4.6, and GLM-5.3-Flash are therefore treated as parallel automated screening mechanisms."),
33: ("The text comprised",
 "The text comprised 3,125 EPA web pages — not a curated collection of legal sentences but real web material in which regulatory requirements and operational instructions appear alongside background descriptions, news, menus, contact forms, table fragments, and links. This makes the task more difficult but reflects building a rule base from existing documents rather than from a specially annotated corpus."),
34: ("Preprocessing divided",
 "Preprocessing divided page text into segments, removed navigation- and header-dominated segments, and created overlapping processing chunks; each segment received an identifier and a hash. The Pass A output retained the segment identifier, hash, and a short excerpt, and during merging each rule was linked back to its source segment by identifier. The full segment was always recoverable, though the segment text carried to later stages was truncated at Excel's 32,767-character cell limit for very long segments. This provenance link is the basis of cascade auditability."),
35: ("Overlapping chunks",
 "Overlapping chunks reduced the risk of cutting a rule at a chunk boundary but produced repeated candidates; after merging the Pass B output, 568 exact segment–rule duplicates were removed."),
36: ("The current text collection",
 "The collection also contains non-English and partially translated pages, although English was the main target language of the prompts and deterministic lexicons."),
38: ("The cascade was designed",
 "The cascade was designed so that no model performed all roles simultaneously and inexpensive bulk processing was separated from stricter checks; the underlying principle is not that the next stage automatically makes the previous stage's output correct. Each stage applies a different contract and creates a separate artifact, so one can determine where a candidate originated, why it was allowed to proceed, and whether it was changed. Figure 1 presents the stages and role allocation, and Table 1 summarizes them."),
44: ("Role separation",
 "Role separation: the generator, repairer, and external auditors perform different roles and originate from different model families and service environments."),
50: ("Pass A used",
 "Pass A used gpt-5-mini. Its task was to identify an obligation, prohibition, permission, or operational instruction in the text and express it in a restricted natural-language rule format — not formal-logic formulas, but a human-readable rule that could be compared with the source segment and formalized later."),
58: ("Importantly, Pass A",
 "Importantly, Pass A was not a conventional summarization task: a summary may condense semantic content, whereas changing a single modality in a rule may alter the meaning of a decision. The prompt therefore treated modality, numbers, quotations, and the ELSE branch as invariants to be preserved, not stylistic preferences."),
60: ("Pass B also used",
 "Pass B also used gpt-5-mini, but in a different role: its input was not the original page text as a new open-ended task but the table produced by Pass A, which had to be normalized and checked. One table row had to be preserved per source segment; rules had to be in IF–THEN form, multiple rules separated, and exact duplicates removed."),
63: ("The pre-filter compared",
 "The pre-filter compared each rule with its own source segment: hard errors prevented the candidate from being sent to Nemotron; soft errors retained the candidate but added a risk flag. The filter used regular expressions and a closed deontic lexicon and generated no new text. Table 2 summarizes the checks."),
65: ("The filter is not",
 "The filter is not a semantic prover: a rule may use only words and numbers present in the source while combining them into an incorrect condition–action relation. Its strength is narrower — for the listed error classes, its decision is repeatable and model-independent."),
67: ("Nemotron received",
 "Nemotron received the source segment and the Pass B rule, assessed structural and semantic support, produced a fixed_rule field where necessary, and re-evaluated its repair. The required response was a JSON object with a fixed set of fields — an output contract stated in the prompt, not an API-level response_format or JSON Schema constraint: responses were parsed by a separate parser, and all 245 technical failures were JSON parsing failures, 225 of them containing no JSON object at all. The prompt required an optional ELSE branch, preservation of modality and numbers, a self-contained rule, and NULL for a source with no repairable norm."),
68: ("Separating the repairer",
 "Separating the repairer from the generator reduced direct self-anchoring: Nemotron received only the source and candidate, not Pass A's internal reasoning. It nevertheless saw the rule and source simultaneously, so the candidate could direct its attention. Moreover, verify_structure_ok, verify_semantic_ok, and the reverify fields all came from the same model; they are treated as diagnostics rather than independent quality evidence."),
70: ("The delivered cascade output",
 "The delivered cascade output was audited in parallel by Grok 4.20 non-reasoning (grok-4.20-0309-non-reasoning), Claude Sonnet 4.6 (claude-sonnet-4-6), and Z.ai GLM-5.3-Flash (@cf/zai-org/glm-5.3-flash); none participated in rule generation or Nemotron repair. All three received exactly the same SOURCE text, evaluated rule, and rubric, which checked structure, source support, deontic force, condition and action placement, the basis of any ELSE branch, document noise, and whether the source was normative at all."),
73: ("The cascade's prompt suite",
 "The cascade's prompt suite was designed around source grounding: the task was not to produce as many fluent rules as possible but to return only candidates whose condition, action, regulated actor, modality, numbers, and optional alternative branch could be verified against the source. The prompt acts as an operational policy: it determines when the model should answer, which output is acceptable, and when NULL must be used."),
75: ("The constraints make",
 "The constraints make some quality requirements machine-checkable: numbers copied verbatim can be compared with the source, an optional source-grounded ELSE branch can be checked, and a fixed structure makes the response parsable. The actual correctness of modality, regulated actor, and condition–action relation remains a semantic problem. The prompt is therefore not the sole quality safeguard but one layer combined with deterministic gates and cross-model checks. Table 3 summarizes the main risks and corresponding controls."),
78: ("Among the 41,864",
 "Among the 41,864 candidates, the pre-filter flagged 52 unsupported ELSE branches (0.12%), 433 numbers absent from the source (1.03%), 355 meta-references (0.85%), and 3,184 source segments without a normative signal (7.61%). These are validation-gate flags, not estimates of prompt accuracy or the actual error rate; a candidate could receive several flags, and a semantically incorrect rule could pass every closed check."),
81: ("This workflow can",
 "This workflow can correct specific, measurable failures: a JSON parsing error, an inserted number absent from the source, an unsupported ELSE branch, or a technically failed request. In a semantic error, all words used by the rule may occur in the source while their roles are linked incorrectly; a general 'check carefully' instruction does not resolve this. The next refinement cycle must therefore add new evidence or a new metric — component-level human annotation, a calibrated abstention threshold, or an independent source-coverage check. The present analysis is not a controlled prompt ablation and does not isolate the causal effect of individual wording changes."),
87: ("The pre-filter rejected",
 "The pre-filter rejected 3,972 candidates. The most frequent hard reason was the absence of a normative or operational signal in the source segment (3,184 cases), followed by a number absent from the source (433), a meta-reference (355), an unsupported ELSE (52), and a missing IF–THEN structure (50); features could overlap. The soft force_mismatch flag occurred 6,859 times in the full population and nested_structure 1,327 times; neither flag alone removed a candidate."),
88: ("The no_signal_in_segment",
 "The no_signal_in_segment check is a broad lexical gate, not a human judgment of normativity: it may correctly remove a news item or web form while missing an implicit or out-of-lexicon norm. The 3,972 rejections describe cascade behavior, not an established false-negative/true-negative distribution."),
90: ("Among 37,647",
 "Among 37,647 successfully completed responses, Nemotron assessed the original rule as structurally deficient in 547 cases (1.5%) and semantically problematic in 10,051 (26.7%). The fixed_rule field differed from the original rule in 8,503 cases (22.6%). The model's self-check assessed the final rule as semantically acceptable in 34,479 cases (91.6%) and structurally acceptable in 34,539 (91.7%); these are the model's own assessments, not a final accuracy measure."),
91: ("The deterministic post-filter",
 "The deterministic post-filter flagged 53 final rules that failed at least one hard check: 29 meta-references, 13 structural errors, six unsupported ELSE branches, and five numbers absent from the source. The post-filter was diagnostic rather than an output gate — these 53 rules remained in the delivered population, and five entered the 1,809-row audit sample — so even a tightly instructed repairer may introduce or preserve errors prohibited by the prompt. Abstention behavior is more important still: the prompt allowed NULL for non-normative or irreparable input and the model did use it — in 5,995 of the 37,647 completed responses (15.9%) fixed_rule was empty or NULL, 3,155 of them with semantic_ok = false and 2,840 with semantic_ok = true — but post-processing substituted the original rule for every one. The abstention signal was thus produced by the model but not preserved by the pipeline."),
93: ("In the weighted evaluation",
 "In the weighted evaluation of delivered output, Grok 4.20 labeled 35.7% of rules not_ok, Sonnet 4.6 30.3%, and GLM-5.3-Flash 18.0%; rows rejected by the pre-filter are in neither the numerator nor the denominator. Error features are multi-label and do not sum to a judge's not_ok rate. GLM's lower rate does not establish greater accuracy — it applied the same rubric more permissively. Table 5 presents the error-feature distribution."),
95: ("Within strata",
 "Within strata, not_ok rates for Grok, Sonnet, and GLM and full three-model agreement were, respectively: clean — 27.5%, 21.5%, 10.2%, 70.7%; nemotron_flagged — 55.6%, 51.4%, 36.2%, 65.0%; nemotron_changed — 43.2%, 40.5%, 28.4%, 73.0%. The substantially higher flag rates in strata Nemotron had flagged demonstrate the need for stratification, not the correctness of any auditor."),
96: ("The delivered sample",
 "The delivered sample included 219 rows whose source segments were truncated by Excel's character limit. On untruncated rows, not_ok shares for Grok, Sonnet, and GLM were 36.5%, 30.3%, and 17.9%; on truncated rows 30.1%, 30.1%, and 18.7%. The same truncation applied at the repair stage, which read segment text from the same spreadsheet: 4,249 of the 37,647 processed rows (11.3%) reached Nemotron with a truncated source segment."),
97: ("In the raw three-judge",
 "In the raw three-judge distribution, all models returned OK for 1,007 rows and not_ok for 246 rows; 556 rows lacked full agreement. Grok was the sole not_ok judge on 200 rows, Sonnet on 109, and GLM on 22; the sole OK judge on 25, 32, and 168 rows, respectively. The particularly large GLM-only-OK group shows that the third model was systematically more permissive under the same rubric, rather than a neutral resolver of earlier disagreements. Table 6 presents the decision patterns."),
99: ("After generalization",
 "After generalization with sampling group weights, all three judges returned OK for 55.7% and not_ok for 13.6% of the delivered population (full weighted agreement 69.3%); pairwise agreement was 79.8% Grok–Sonnet, 77.1% Grok–GLM, and 81.7% Sonnet–GLM. At least one judge flagged 44.3% and at least two 26.0%; neither is a bound or point estimate of the actual error rate — correlated errors and the shared rubric preclude treating majority vote as a human gold standard."),
105: ("Prompts can reduce",
 "Prompts can reduce errors arising from a clearly defined output contract: making ELSE optional and source-grounded, requiring NULL for non-normative input, copying numbers verbatim, and prohibiting meta-references clarify the desired behavior and make some violations deterministically detectable. These are justified, inexpensive improvements."),
106: ("The effect of a prompt",
 "The effect of a prompt must not be conflated with substantive model accuracy: a strict format contract may improve parsability while the condition, agent, or modality remains wrong. In the present cascade, the deterministic post-filter flagged only 53 hard contract violations, which were retained rather than removed, whereas the parallel automated audit flagged a much larger share of output as substantively problematic. Structural and semantic correctness are distinct dimensions."),
108: ("Using models from different",
 "Using models from different service providers reduces the risk that the same model-specific tendency recurs at every stage, but it does not create statistical independence. Grok, Sonnet, and GLM used the same rubric; weighted pairwise agreement ranged from 77.1% to 81.7% and full three-model agreement was 69.3%; GLM labeled only 18.0% of the output not_ok, compared with 30.3% for Sonnet and 35.7% for Grok. More importantly, agreement does not reveal how many shared decisions were correct: all models may prefer a fluent rule to abstention or share the attention pattern induced by the same prompt."),
109: ("A cascade improves",
 "A cascade improves quality only when the next stage uses a signal the previous stage lacked. A deterministic number check is such a signal; a second or third LLM adds a model-family perspective, but repeating the same rubric may preserve shared blind spots. GLM flagged non-normative sources and unsupported content less often than Grok and modality problems less often than Sonnet, while flagging duplicated conditions slightly more. Human adjudication of disagreements is therefore more informative than majority vote or averaging."),
111: ("A repair stage may",
 "A repair stage may remove an error, but may also make it more fluent: after rewriting, an ambiguous rule may be grammatically perfect while its relation to the source is weaker — error laundering: the next stage reduces visible surface uncertainty and increases user confidence without strengthening the semantic basis. Retaining intermediate artifacts allows comparing original and repaired rules and is an important part of cascade safety."),
115: ("Reliability is not",
 "Reliability is not a single percentage. Rule-base quality comprises at least the precision of rule existence, coverage of all norms, component correctness, preservation of modality, source traceability, and the ability to abstain on uncertain cases. A low error rate on one dimension does not compensate for high risk on another: a 100% parsable output may be more dangerous for decision support than a partially empty one if the parsable rules contain obligations with no textual basis."),
116: ("The current results",
 "The current results support using the cascade to discover and prioritize rule candidates and prepare them for human review — reducing manual expert effort, collecting potential norms, and preserving their provenance. They do not support inserting the cascade's final output into a system that makes normative decisions affecting people or organizations without human review. The NIST AI Risk Management Framework emphasizes that risk management, roles, documentation, and human–AI oversight must be tied to the use context [8]."),
135: ("Grok's human calibration",
 "Grok's human calibration showed low sensitivity and specificity; full Sonnet and GLM runs under the same rubric remain uncalibrated against human judgment. Model, prompt, inference parameters, and service environment may affect both the overall rate and the error-feature distribution."),
140: ("The 1,809 evaluated",
 "The 1,809 evaluated rules originated from 982 unique source segments, so the observations are not fully independent. A stratum-wise cluster bootstrap over segments gives design effects of 1.10–1.22, widening the 95% interval of the weighted not_ok rates by roughly 5–10% (for the strictest judge, from ±2.1 to ±2.4 percentage points), while the differences between the judges are an order of magnitude larger. Shares for small strata and rare error features remain correspondingly imprecise."),
142: ("The multi-model cascade",
 "The multi-model cascade transformed free-form EPA web text into a large-scale, traceable collection of rule candidates. Pass A extracted candidates, Pass B normalized their form, deterministic gates checked bounded error classes involving numbers, meta-references, structure, and alternative branches, and a second model family was used as the repairer so that generation and repair would not share a single model's blind spot; this choice was not tested against a same-family repairer. Prompt and validation refinement was tied to specific artifacts and measurable error flags."),
144: ("For decision support, the cascade",
 "For decision support, the cascade's current value lies in auditable candidate generation. The auditor-disagreement table directs human review to cases where model choice changes the outcome, but even unanimously OK rows require random-sample human checking. The scientific lesson is not that more models make an answer correct, but that every validation layer must add new evidence and its own error must be measured."),
}

# --- segatud lõigud: (idx, run_j) -> uus tekst; idx 113: run 1-2 kustutatakse ---
RUN_REPLACE = {
(12, 0): "The contribution is empirical and methodological. First, the paper documents a cascade built for a large EPA website: its prompt contracts, model selection, and intermediate artifacts. Second, it explains the separation of the extractor, normalizer, deterministic validation gates, semantic repairer, and three auditors from different model families and service environments. Third, it distinguishes technical reliability, structural compliance, model self-assessment, inter-auditor agreement, and content evaluation; of these, an earlier single-judge run on a different task was compared with human annotation",
(12, 2): " This distinction is essential if the output is to feed decision support.",
(61, 0): "Pass B had to remove a generic or unsupported ELSE branch rather than invent a new alternative, preserve deontic force, numbers, and references, and return NULL when a rule could not be justified. Using the same model for both passes reduced format-transition costs but created no independent semantic check; the subsequent stages therefore used different mechanisms.",
(101, 0): "Table 7 presents characteristic residual errors and their mechanisms; the examples come from the evaluated sample and reflect the auditors' decisions, without independent adjudication",
(143, 0): "The added cascade layers did not provide a semantic guarantee. Prompts and deterministic gates close specific, machine-checkable error classes, and several judges measure disagreement and judge sensitivity; the judges, however, only flagged possible errors in the delivered output without removing them, ",
(113, 0): "For decision support, always answering is not necessarily a virtue: if the source contains no norm or cannot be reconstructed reliably, the correct output is 'I do not know' or 'human review required.' Nemotron did return an empty or NULL fixed_rule in 5,995 of 37,647 completed responses, but post-processing replaced every one with the original rule — no abstention reached the delivered output. Permitting NULL is therefore not sufficient on its own: without a downstream path that preserves and routes the signal, it is silently lost; abstention requires a calibrated threshold, external validation, or systematic routing, not only verbal permission",
}
RUN_DELETE = {(113, 1), (113, 2)}

# --- lõik 71: oMath-eelsed run-id ---
P71_NEW = ("A stratified sample was fixed before evaluation. The delivered-output assessment "
 "included 1,809 rows: 1,249 clean (both Nemotron structure and semantics checks positive and "
 "the returned rule identical to the original); 486 with at least one negative Nemotron check, "
 "of which 328 were subsequently changed and 158 left unchanged; and 74 that Nemotron did not "
 "flag but nevertheless rewrote. The 191 sampled det_fail rows stopped by the pre-filter were "
 "excluded from the main audit. Stratum-specific rates were weighted by population sizes "
 "25,986, 10,118, and 1,543, totaling 37,647. The overall estimate is a weighted average of "
 "the stratum-specific estimates ")

# --- tabelid: (table, row, col) -> uus tekst ---
CELL_REPLACE = {
(0, 1, 3): "Source segments and overlapping chunks",
(0, 6, 2): "Validate structure and semantics, repair, and self-check",
(0, 7, 2): "Catch number, ELSE, meta-reference, and structural errors from repair",
(0, 7, 3): "53 final rules failed a hard post-check; flagged, retained",
(0, 8, 2): "Rule-level assessment of the same 1,809-row sample, identical rubric",
(0, 9, 2): "Three-judge consensus, pairwise agreement, disagreement, judge dependence",
(2, 1, 1): "Pass A/B may return NULL; the pre-filter searches for a normative signal",
(2, 1, 2): "Abstention requires calibration; Nemotron returned an empty/NULL fixed_rule in 5,995 responses, but post-processing replaced each with the original rule",
(2, 2, 2): "A lexical check may miss a false alternative built from source words",
(2, 3, 1): "Exact preservation of must/may/should/must not; force_mismatch adds a risk flag",
(2, 6, 1): "Pass B normalization, Nemotron semantic validation, parallel audits (Grok, Sonnet, GLM)",
(6, 1, 1): "Two independent statements were connected as IF the first THEN the second.",
(6, 2, 0): "Exposure can be reduced through a hierarchy of control methods.",
(6, 3, 0): "An EPA vacancy announcement encourages people with different statuses to apply, describing exceptions.",
(6, 3, 1): "The rule generalized this into a requirement that a person must be a U.S. citizen or national to work at EPA.",
}

TOK = re.compile(r"\[[\d, ]+\]|\d[\d,.]*%?|[a-z][a-z0-9]*_[a-z0-9_]+")
def tokens(s):
    return {t.rstrip(".,;:)%") for t in TOK.findall(s)}

def check(old, new, where):
    missing = {t for t in tokens(old) if t not in new and len(t) > 1}
    if missing:
        raise SystemExit(f"TOKENID PUUDU {where}: {sorted(missing)}")

d = Document(PATH)
P = d.paragraphs
saved_words = 0

for idx, (anchor, new) in REPLACE.items():
    p = P[idx]
    old = p.text
    assert old.strip().startswith(anchor), f"[{idx}] ankur ei klapi: {old[:60]!r}"
    check(old, new, f"lõik {idx}")
    assert len(new.split()) < len(old.split()), f"[{idx}] ei ole lühem!"
    saved_words += len(old.split()) - len(new.split())
    p.runs[0].text = new
    for r in p.runs[1:]:
        r._element.getparent().remove(r._element)

for (idx, j), new in RUN_REPLACE.items():
    p = P[idx]
    old = p.runs[j].text
    check(old, new, f"lõik {idx} run {j}")
    saved_words += len(old.split()) - len(new.split())
    p.runs[j].text = new

for (idx, j) in RUN_DELETE:
    r = P[idx].runs[j]
    saved_words += len(r.text.split())
    r._element.getparent().remove(r._element)

# lõik 71: asenda oMath-eelsed run-id, jäta valem ja järeltekst
p71 = P[71]
assert "stratified sample" in p71.text
pre_runs = []
for child in p71._p.iterchildren():
    if child.tag == qn("m:oMath"):
        break
    if child.tag == qn("w:r"):
        pre_runs.append(child)
old71 = "".join("".join(t.text or "" for t in r.findall(qn("w:t"))) for r in pre_runs)
check(old71, P71_NEW, "lõik 71 (pre-math)")
saved_words += len(old71.split()) - len(P71_NEW.split())
first = pre_runs[0]
ts = first.findall(qn("w:t"))
ts[0].text = P71_NEW
for t in ts[1:]:
    t.text = ""
for r in pre_runs[1:]:
    r.getparent().remove(r)

for (ti, ri, ci), new in CELL_REPLACE.items():
    cell = d.tables[ti].rows[ri].cells[ci]
    old = cell.text
    check(old, new, f"T{ti}R{ri}C{ci}")
    assert len(new.split()) <= len(old.split()), f"T{ti}R{ri}C{ci} ei ole lühem"
    saved_words += len(old.split()) - len(new.split())
    p = cell.paragraphs[0]
    p.runs[0].text = new
    for r in p.runs[1:]:
        r._element.getparent().remove(r._element)

d.save(PATH)
print(f"Salvestatud. Kokku kärbitud sõnu: ~{saved_words}")

# verifikatsioon
d2 = Document(PATH)
from docx.enum.text import WD_COLOR_INDEX
y = sum(1 for p in d2.paragraphs for r in p.runs if r.font.highlight_color == WD_COLOR_INDEX.YELLOW)
print("kollaseid run-e alles:", y)
xml = d2.element.xml
print("oMath alles:", "oMath" in xml)
print("lõik 71 tekst:", d2.paragraphs[71].text[:160])
