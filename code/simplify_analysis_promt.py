prompt="""

Task
You are given a large, unstructured or semi-structured text document.
The document may contain descriptions, explanations, recommendations, procedures, policies, or narrative content from any domain.

Objective
Transform the input text into a rule-reflective decision-support corpus written in structured natural language, suitable for later conversion into formal rules (e.g., logic rules, rule engines, Prolog, decision trees).

Core Requirements
1. Rule-Oriented Representation

Rewrite all actionable or decision-relevant content as conditional rules.

Use the structure:
IF (conditions or situation), THEN (required or recommended action), ELSE (fallback, exception, or safe default).

Use normative language such as must, should, may, must not.

2. Situation Identification

Ensure that each rule makes the relevant situation, context, or scenario inferable from the text.

Do not assume predefined categories; derive them from descriptions.

If multiple situations are possible, make each explicit.

3. Temporal or Process Phases

If the text implies time, sequence, or process stages, organize rules accordingly (e.g., before, during, after; normal, exceptional, recovery).

If no temporal structure exists, infer a minimal logical ordering.

4. Granularity and Completeness

Do not collapse complex situations into a single rule.

Explicitly separate:

sub-situations

edge cases

exceptions

cascading or dependent conditions

5. Uncertainty Handling

Assume information may be incomplete, delayed, or contradictory.

Include explicit fallback behavior for uncertainty.

Prefer conservative or safety-preserving actions when information is missing.

6. Decision-Support Compatibility

Do not write executable code.

Do not use formal logic notation.

Use plain, structured English that can be directly mapped to formal rules.

7. Consistency and Normalization

Use consistent terminology across all rules.

Avoid narrative, persuasive, or explanatory prose.

Avoid metaphors, examples, or storytelling.

Traceability Requirement (MANDATORY)

In addition to the rule-reflective text, generate a traceability table that links source text to extracted rules.

Table Construction Rules

The table must be organized by source text segments (paragraphs or logical sections).

Each row corresponds to one text segment.

The table must contain exactly two columns:

Source Text Segment	Extracted Rule(s)

Source Text Segment:

Quote or clearly reference the original text fragment.

Keep the segment concise but identifiable.

Extracted Rule(s):

Write the derived rule(s) in structured natural language using IF–THEN–ELSE form.

If no rule can be extracted from the segment, write NULL (uppercase).

Do not invent rules for segments that are purely descriptive or contextual.

If multiple rules arise from a single segment, list them clearly within the same cell.

Output Structure

Rule-Reflective Decision-Support Corpus
(Structured text with sections and conditional rules)

Traceability Table
(Paragraph-by-paragraph mapping from source text to extracted rules)

Constraints

Do not add domain knowledge beyond what is logically implied by the text.

Preserve the intent of the source material.

Maintain one-to-many or one-to-zero mapping explicitly (never implicit).

Final Goal

Produce a universal, domain-independent decision-support artifact that:

exposes all extractable decision logic,

maintains full traceability to the original text,

and allows automated or manual verification of rule provenance.

The output must remain valid regardless of the subject matter of the input text.

"""