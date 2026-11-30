promt=f"""
    Task
You are given a large, unstructured or semi-structured text document.
The document may contain descriptions, recommendations, procedures, policies, guidelines, or explanatory content from any domain.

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

Assume information may be:

incomplete

delayed

contradictory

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

Output Format

Use clear, hierarchical section headers.

Group rules by situation, context, or inferred category.

Ensure each rule is self-contained and unambiguous.

The final document must read as a rule manual, not an article.

Constraints

Do not invent content not logically implied by the input text.

Expand implicit decisions into explicit conditional rules when necessary.

Preserve the original intent while maximizing operational clarity.

Final Goal

Produce a universal, domain-agnostic decision-support rule corpus that enables a system to:

infer the active situation from text,

determine applicable conditions and exceptions,

and recommend appropriate actions even under uncertainty.

The output must remain valid regardless of the domain of the input text.   
       
       """