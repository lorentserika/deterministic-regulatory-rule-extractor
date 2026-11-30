"""Deterministic judge-evidence checks over the 1,809-row audit sample.

Four machine-verifiable checks, each validated against gold before use:
  D_dup_cond   duplicated condition: condition text reused inside the action
  D_swap       condition/action swap: source has preposed purpose clause
               ("To X, SUBJ does Y") but rule uses X as IF-condition and Y as action
  D_negation   negation-token count mismatch between rule and source segment
  D_detail     numbers / citations / emails / urls in rule absent verbatim from segment

Output: out_verify/deterministic_judge_evidence_20260924.xlsx
  - Reeglid_1809 with D_* columns
  - Kinnitus_hindajatele: per-judge flag vs deterministic evidence crosstabs
  - Valideerimine: check results on gold sets
"""
from pathlib import Path
import re
import pandas as pd

ROOT = Path('out_verify')
STOP = set('a an the if then else and or of to in for on with by from is are be it this that you your must shall should may can will would not no'.split())
NEG_RE = re.compile(r'\b(?:not|no|never|without|nor|neither|cannot|n\'t)\b', re.I)
# Source-side prohibition can be expressed without negation tokens ("prohibits",
# "avoid", "banned"); count those as negation equivalents on the source side.
PROHIB_RE = re.compile(r'\b(?:not|no|never|without|nor|neither|cannot|n\'t|prohibit\w*|forbid\w*|forbidden|avoid\w*|illegal|unlawful|ban(?:ned|s)?)\b', re.I)
NUM_RE = re.compile(r'\d[\d,]*(?:\.\d+)?%?')
CITE_RE = re.compile(r'\b\d+\s*C\.?F\.?R\.?\b[\d().a-z]*|§+\s*[\d.]+|\b\d+\s*U\.?S\.?C\.?\b[\d().a-z]*|[\w.+-]+@[\w-]+\.[\w.]+|https?://\S+', re.I)

def stem(w):
    for suf in ('ies', 'es', 's'):
        if len(w) > 4 and w.endswith(suf):
            return w[:-len(suf)] + ('y' if suf == 'ies' else '')
    for suf in ('ing', 'ed'):
        if len(w) > 5 and w.endswith(suf):
            return w[:-len(suf)]
    return w

def cwords(s):
    return {stem(w) for w in re.findall(r'[a-z0-9]+', str(s).lower()) if w not in STOP and len(stem(w)) > 2}

def split_rule(rule):
    r = re.sub(r'\s+', ' ', str(rule)).strip()
    m = re.split(r'\bTHEN\b', r, flags=re.I)
    cond = re.sub(r'^IF\s+', '', m[0], flags=re.I).strip(' ,') if len(m) > 1 else ''
    rest = m[1] if len(m) > 1 else r
    em = re.split(r'\bELSE\b', rest, flags=re.I)
    return cond, em[0].strip(' ,'), (em[1].strip(' ,') if len(em) > 1 else '')

def check_dup_cond(rule):
    cond, action, _ = split_rule(rule)
    if not cond or not action:
        return (False, False), ''
    cw, aw = cwords(cond), cwords(action)
    if len(cw) < 2:
        return (False, False), ''
    jac = len(cw & aw) / len(cw | aw) if cw | aw else 0
    contain = len(cw & aw) / len(cw)
    cond_norm = re.sub(r'[^a-z0-9 ]', '', cond.lower())
    act_norm = re.sub(r'[^a-z0-9 ]', '', action.lower())
    sub = cond_norm.strip() and cond_norm.strip() in act_norm and len(cw) >= 3
    # verb-core duplication: condition's inflected verb(s) recur in the action and
    # an ordered content-word span of >=3 is shared (catches "packages and removes
    # waste ... THEN packages and removes waste ...", excludes shared entity names)
    AUX = {'is', 'are', 'was', 'were', 'be', 'been', 'has', 'have', 'had', 'do', 'does', 'did'}
    cond_toks = [w for w in re.findall(r'[a-z0-9]+', cond.lower()) if w not in STOP]
    act_stems = {stem(w) for w in re.findall(r'[a-z0-9]+', action.lower())}
    cond_verbs = {stem(w) for w in cond_toks
                  if w not in AUX and len(w) > 4 and re.search(r'(s|ing|ed)$', w)}
    cond_seq = [stem(w) for w in cond_toks]
    act_seq = [stem(w) for w in re.findall(r'[a-z0-9]+', action.lower()) if w not in STOP]
    lcs = [[0] * (len(act_seq) + 1) for _ in range(len(cond_seq) + 1)]
    for i in range(len(cond_seq)):
        for j in range(len(act_seq)):
            lcs[i + 1][j + 1] = lcs[i][j] + 1 if cond_seq[i] == act_seq[j] else max(lcs[i][j + 1], lcs[i + 1][j])
    lcs_len = lcs[-1][-1]
    verb_dup = len(cond_verbs & act_stems) >= 2 and lcs_len >= 3
    strict = bool(sub or (jac >= 0.5 and contain >= 0.75))
    loose = bool(strict or verb_dup or contain >= 0.75 or jac >= 0.5)
    return (strict, loose), f'jaccard={jac:.2f} contain={contain:.2f} lcs={lcs_len} verb_dup={verb_dup}'

PURPOSE_RE = re.compile(r'(?:^|(?<=[.;]\s))(?:To|In order to)\s+(\w[^.;]{2,120}?)[\s,]+((?:EPA|the agency|the [A-Za-z]+|we|they|states|facilities|recipients|owners|operators|you)\b[^.]{5,300}\.)', re.I)

def check_swap(rule, segment):
    cond, action, _ = split_rule(rule)
    if not cond or not action:
        return False, ''
    cw, aw = cwords(cond), cwords(action)
    if not cw or not aw:
        return False, ''
    for m in PURPOSE_RE.finditer(str(segment)):
        pw, mw = cwords(m.group(1)), cwords(m.group(2))
        if not pw or not mw:
            continue
        # rule condition absorbs the purpose clause, action matches main clause
        if len(cw & pw) / max(len(pw), 1) >= 0.6 and len(aw & mw) / max(len(aw), 1) >= 0.4:
            return True, f'purpose="{m.group(1)[:60]}"'
    return False, ''

def check_negation(rule, segment):
    rn = len(NEG_RE.findall(str(rule)))
    sn = len(PROHIB_RE.findall(str(segment)))
    if rn > sn:
        return True, f'rule_neg={rn} > segment_neg_or_prohib={sn}'
    return False, f'rule_neg={rn} seg_neg={sn}'

def norm_tokens(text):
    return re.sub(r'\s+', '', str(text)).lower().replace('\u00a0', '')

def check_detail(rule, segment):
    seg = norm_tokens(segment)
    missing = []
    for tok in NUM_RE.findall(str(rule)) + CITE_RE.findall(str(rule)):
        t = norm_tokens(tok).rstrip('%.,')
        if len(t) < 1 or t in {'1', '2', '3'}:  # bare tiny ints too noisy in lists
            continue
        if t not in seg:
            missing.append(tok)
    return bool(missing), '; '.join(missing[:5])

def load_full_segments():
    """Full untruncated segment text; the Excel audit files truncate at 32,767 chars."""
    import json
    segs = {}
    with open('out_v1/segments.jsonl', encoding='utf-8') as f:
        for line in f:
            r = json.loads(line)
            segs[r['segment_id']] = r['text']
    return segs

def main():
    d = pd.read_excel(ROOT / 'current_1809_nli_audit_translated_foreign_nli_final_20260924.xlsx')
    print('rows:', len(d))
    full_segs = load_full_segments()
    print('full segments:', len(full_segs))

    res = []
    for _, r in d.iterrows():
        rule = r.llm_rule
        seg = full_segs.get(r.segment_id) or r.source_segment
        (dup_s, dup_l), dup_ev = check_dup_cond(rule)
        swap, swap_ev = check_swap(rule, seg)
        neg, neg_ev = check_negation(rule, seg)
        det, det_ev = check_detail(rule, seg)
        res.append({'rule_id': r.rule_id, 'D_dup_cond': dup_s, 'D_dup_cond_loose': dup_l, 'D_dup_cond_ev': dup_ev,
                    'D_swap': swap, 'D_swap_ev': swap_ev,
                    'D_negation_added': neg, 'D_negation_ev': neg_ev,
                    'D_detail_missing': det, 'D_detail_ev': det_ev})
    out = pd.DataFrame(res)
    d = d.merge(out, on='rule_id', validate='1:1')
    print(d[['D_dup_cond', 'D_dup_cond_loose', 'D_swap', 'D_negation_added', 'D_detail_missing']].sum())

    # ---- validation on gold structure labels ----
    g = pd.read_csv('gold/copilot_23_structure_labels.csv')
    gv = d.merge(g, on='rule_id', how='inner')
    print('\n=== validation on 23 structure-gold rows ===')
    val = gv[['rule_id', 'structure_verdict', 'D_dup_cond', 'D_dup_cond_loose', 'D_swap', 'D_negation_added', 'D_detail_missing']]
    print(val.to_string())

    # ---- judge flag confirmation ----
    j = pd.read_excel(ROOT / 'source_support_llm_nli_comparison_20260924.xlsx', sheet_name='Reeglid_1809')
    jcols = [c for c in j.columns if c.endswith('_issues') or c.endswith('_verdict') or c == 'rule_id']
    d = d.merge(j[jcols], on='rule_id', how='left', validate='1:1')

    summary = []
    for judge in ['grok420nr', 'sonnet46', 'glm53flash']:
        iss = d[judge + '_issues'].fillna('')
        for feat, dcol, rel in [('duplicated_condition', 'D_dup_cond', 'same construct (strict: verbatim/long-span only)'),
                                ('duplicated_condition', 'D_dup_cond_loose', 'same construct (loose: verb-core+LCS candidate)'),
                                ('condition_action_swap', 'D_swap', 'same construct (preposed purpose only)'),
                                ('hallucinated_content', 'D_detail_missing', 'narrow subclass: numbers/citations only')]:
            flagged = iss.str.contains(feat, case=False)
            conf = (flagged & d[dcol]).sum()
            summary.append({'judge': judge, 'feature': feat, 'flagged': int(flagged.sum()),
                            'deterministically_confirmed': int(conf),
                            'share_confirmed': round(conf / max(flagged.sum(), 1), 3), 'relation': rel})
    # independent signals (not judge-feature aligned)
    for dcol in ['D_dup_cond_loose', 'D_negation_added', 'D_detail_missing']:
        summary.append({'judge': '(independent signal)', 'feature': dcol, 'flagged': int(d[dcol].sum()),
                        'deterministically_confirmed': '', 'share_confirmed': '', 'relation': 'no judge equivalent'})
    summ = pd.DataFrame(summary)
    print('\n=== judge flags vs deterministic evidence ===')
    print(summ.to_string())

    with pd.ExcelWriter(ROOT / 'deterministic_judge_evidence_20260924.xlsx') as w:
        keep = ['rule_id', 'segment_id', 'llm_rule', 'nli_status', 'D_dup_cond', 'D_dup_cond_loose', 'D_dup_cond_ev',
                'D_swap', 'D_swap_ev', 'D_negation_added', 'D_negation_ev', 'D_detail_missing', 'D_detail_ev',
                'grok420nr_verdict', 'grok420nr_issues', 'sonnet46_verdict', 'sonnet46_issues',
                'glm53flash_verdict', 'glm53flash_issues']
        d[keep].to_excel(w, sheet_name='Reeglid_1809', index=False)
        summ.to_excel(w, sheet_name='Kinnitus_hindajatele', index=False)
        val.to_excel(w, sheet_name='Valideerimine_23', index=False)
    print('\nsaved', ROOT / 'deterministic_judge_evidence_20260924.xlsx')

if __name__ == '__main__':
    main()
