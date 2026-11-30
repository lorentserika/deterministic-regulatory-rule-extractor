"""Conservative NetworkX event/argument graph pilot on the frozen 40-row sample.

This never edits human judgements. Graph matches are review aids, not gold labels.
"""
from collections import Counter
from functools import lru_cache
from pathlib import Path
import json
import re

import networkx as nx
from networkx.algorithms.isomorphism import DiGraphMatcher
import pandas as pd
import spacy
from nltk.corpus import wordnet as wn
from retrieve_flagged_source_passages_20260924 import retrieve

ROOT = Path(__file__).resolve().parent / "out_verify"
INPUT = ROOT / "source_support_human_sample_40_20260924.xlsx"
OUTPUT = ROOT / "source_support_graph_pilot_40_20260924.xlsx"
NLP = spacy.load("en_core_web_sm", disable=["ner"])
SEGMENTS = Path(__file__).resolve().parent / "out_v1/segments.jsonl"
NEG = re.compile(r"\b(?:not|no|never|without|cannot|can't|mustn't|shouldn't)\b", re.I)
NUM = re.compile(r"\b\d+(?:,\d{3})*(?:\.\d+)?\b")
GENERIC = {"you", "your", "one", "someone", "person", "people", "it", "they"}


def split_rule(rule):
    m = re.match(r"^\s*IF\s+(.*?)\s+THEN\s+(.*)$", str(rule), re.I | re.S)
    if not m:
        return {"condition": "", "action": str(rule), "else": ""}
    actions = re.split(r"\s+ELSE\s+", m.group(2), maxsplit=1, flags=re.I)
    return {"condition": m.group(1).strip(), "action": actions[0].strip(),
            "else": actions[1].strip() if len(actions) > 1 else ""}


def event_tokens(doc):
    return [t for t in doc if t.pos_ == "VERB" and t.dep_ in
            {"ROOT", "conj", "advcl", "ccomp", "xcomp", "relcl", "acl", "pcomp"}]


def event_graph(token):
    graph = nx.DiGraph()
    graph.add_node("event", kind="event", lemma=token.lemma_.lower())
    args = []
    for child in token.children:
        role = ({"nsubj":"actor", "csubj":"actor", "nsubjpass":"patient",
                 "dobj":"patient", "obj":"patient", "iobj":"recipient",
                 "attr":"patient", "oprd":"patient"}.get(child.dep_))
        if role and child.pos_ in {"NOUN", "PROPN", "PRON", "NUM"}:
            lemma = child.lemma_.lower()
            if lemma in GENERIC:
                continue
            args.append((role, lemma))
    # Include direct prepositional objects only when the preposition expresses
    # a stable relation. All other syntax is left for human/NLI review.
    for prep in (c for c in token.children if c.dep_ == "prep" and c.lemma_.lower() in {"to", "from", "for", "with", "in"}):
        for obj in (c for c in prep.children if c.dep_ == "pobj" and c.pos_ in {"NOUN", "PROPN"}):
            args.append(("prep_" + prep.lemma_.lower(), obj.lemma_.lower()))
    for index, (role, lemma) in enumerate(args):
        node = f"arg{index}"
        graph.add_node(node, kind="entity", lemma=lemma)
        graph.add_edge("event", node, role=role)
    return graph


def exact_node(left, right):
    return left["kind"] == right["kind"] and left["lemma"] == right["lemma"]


@lru_cache(maxsize=10000)
def synonym_lemmas(word, kind):
    pos = wn.VERB if kind == "event" else wn.NOUN
    return frozenset(lemma.name().lower() for syn in wn.synsets(word, pos=pos)
                     for lemma in syn.lemmas() if "_" not in lemma.name())


def wordnet_node(left, right):
    return (left["kind"] == right["kind"] and
            (left["lemma"] == right["lemma"] or
             left["lemma"] in synonym_lemmas(right["lemma"],right["kind"])))


def exact_edge(left, right):
    return left["role"] == right["role"]


def component_matches(rule_text, source_windows, node_match=exact_node):
    if not rule_text.strip():
        return {"status":"not_applicable", "matches":[], "required_events":0}
    rule_events = [(t, event_graph(t)) for t in event_tokens(NLP(rule_text))]
    if not rule_events:
        return {"status":"no_rule_event", "matches":[], "required_events":0}
    source_events = []
    for window in source_windows:
        if not window:
            continue
        doc = NLP(str(window)[:1600])
        source_events.extend((t, event_graph(t), str(window)[:1600]) for t in event_tokens(doc))
    matches = []
    for rule_token, rule_graph in rule_events:
        found = []
        for source_token, source_graph, window in source_events:
            matcher = DiGraphMatcher(source_graph, rule_graph,
                                     node_match=node_match, edge_match=exact_edge)
            if matcher.subgraph_is_monomorphic():
                found.append({"rule_predicate":rule_token.lemma_.lower(),
                              "source_predicate":source_token.lemma_.lower(),
                              "source_sentence":source_token.sent.text.strip()[:700],
                              "mapped_roles":"; ".join(f"{d['role']}:{source_graph.nodes[v]['lemma']}"
                                                      for _,v,d in source_graph.edges(data=True))})
                break
        if found:
            matches.extend(found)
    status = "all_events_matched" if len(matches)==len(rule_events) else "partial_or_no_match"
    return {"status":status, "matches":matches, "required_events":len(rule_events)}


def main():
    sample = pd.read_excel(INPUT, sheet_name="Hinda_40")
    meta = pd.read_excel(INPUT, sheet_name="Meta_40")
    assert len(sample)==40 and sample.rule_id.is_unique
    needed=set(sample.segmendi_id)
    full_segments={}
    with SEGMENTS.open(encoding="utf-8") as handle:
        for line in handle:
            record=json.loads(line)
            if record["segment_id"] in needed:
                full_segments[record["segment_id"]]=record["text"]
    assert len(full_segments)==len(needed)
    diagnostics = []
    for _,row in sample.iterrows():
        parts = split_rule(row.LLM_reegel)
        windows = [row[f"allika_loik_{i}"] for i in (1,2,3) if pd.notna(row[f"allika_loik_{i}"])]
        for component_text in parts.values():
            if component_text.strip():
                windows.extend(p for p,_ in retrieve(component_text,full_segments[row.segmendi_id],count=2))
        windows=list(dict.fromkeys(str(w) for w in windows if str(w).strip()))
        results = {part:component_matches(text, windows) for part,text in parts.items()}
        wordnet_results = {part:component_matches(text, windows, wordnet_node) for part,text in parts.items()}
        source_text = " ".join(str(w) for w in windows)
        numbers = sorted(set(NUM.findall(str(row.LLM_reegel))))
        missing_numbers = [n for n in numbers if n not in set(NUM.findall(source_text))]
        negation_in_rule = bool(NEG.search(str(row.LLM_reegel)))
        negation_in_evidence = bool(NEG.search(source_text))
        guard = "" if not missing_numbers and (not negation_in_rule or negation_in_evidence) else "critical_token_review"
        action_ok = results["action"]["status"]=="all_events_matched"
        condition_ok = results["condition"]["status"] in {"all_events_matched","not_applicable"}
        else_ok = results["else"]["status"] in {"all_events_matched","not_applicable"}
        # Still only a candidate: a set of matching events does not prove that
        # the source connects them with the same IF/THEN/ELSE implication.
        candidate = action_ok and condition_ok and else_ok and not guard
        wordnet_candidate = (not guard and all(
            r["status"] in {"all_events_matched","not_applicable"}
            for r in wordnet_results.values()))
        item = {"valimi_nr":row.valimi_nr,"rule_id":row.rule_id,"LLM_reegel":row.LLM_reegel,
                "kasutaja_otsus_ainult_valideerimiseks":row.sinu_otsus,
                "graafi_tervik_kandidaat":candidate,
                "wordnet_graafi_kandidaat":wordnet_candidate,
                "allika_tingimus_seos_toestatud":False,
                "otsitud_allikaloike":len(windows),
                "graafi_otsus":"osagraafid_kattuvad_seos_vajab_kontrolli" if candidate else "lahendamata",
                "kriitilised_arvud_puuduvad_loikudes":"; ".join(missing_numbers),
                "eituse_kontroll":guard,
                "allika_loik_1":row.allika_loik_1,"allika_loik_2":row.allika_loik_2,
                "allika_loik_3":row.allika_loik_3}
        for name,result in results.items():
            item[name+"_graafi_staatus"]=result["status"]
            item[name+"_predikaate"]=result["required_events"]
            item[name+"_vastete_arv"]=len(result["matches"])
            item[name+"_vastavad_allikalaused"]=" || ".join(m["source_sentence"] for m in result["matches"])
            item[name+"_rollid"]=" || ".join(m["mapped_roles"] for m in result["matches"])
            item[name+"_wordnet_staatus"]=wordnet_results[name]["status"]
        diagnostics.append(item)
    out=pd.DataFrame(diagnostics).merge(meta[["rule_id","diagnostic_support_candidate","llm_vote_count"]],on="rule_id",validate="one_to_one")
    labels=out.kasutaja_otsus_ainult_valideerimiseks.fillna("märgendamata")
    validation=pd.crosstab([labels,out.graafi_tervik_kandidaat],out.wordnet_graafi_kandidaat).reset_index()
    notes=pd.DataFrame([
        ("Scope","40-row human sample; human entries are read-only and reproduced only for validation."),
        ("Graph","spaCy main verbs and actor/patient/recipient/preposition arguments become directed NetworkX event graphs."),
        ("Source windows","Three whole-rule windows plus two separately retrieved windows for each nonempty IF/THEN/ELSE component, all from canonical full source text."),
        ("Matching","VF2 DiGraphMatcher(source, rule).subgraph_is_monomorphic() with exact lemma, node kind and edge role."),
        ("WordNet variant","A separate weaker candidate allows same-POS WordNet synonyms while retaining graph roles. It is never treated as confirmed support."),
        ("Conservative meaning","Matching component graphs is only evidence that local predicate-argument pieces recur in source; the IF/THEN link is NOT established."),
        ("Verdict","No graph result automatically becomes kaetud or katmata. Failure can be a parser, synonym, retrieval or missing-conditional-structure issue."),
        ("Safety","Only after zero false support suggestions on human-labelled rows should candidates be used to prioritize review, not to replace human gold."),
    ],columns=["teema","selgitus"])
    with pd.ExcelWriter(OUTPUT,engine="openpyxl") as writer:
        out.to_excel(writer,sheet_name="Graafid_40",index=False)
        out.loc[labels.eq("märgendamata")].to_excel(writer,sheet_name="Veel_hindamata_22",index=False)
        validation.to_excel(writer,sheet_name="Valideerimine_18",index=False)
        notes.to_excel(writer,sheet_name="Selgitused",index=False)
        for sheet in writer.book:
            sheet.freeze_panes="D2"
            sheet.auto_filter.ref=sheet.dimensions
    print(OUTPUT)
    print("human",Counter(labels))
    print(validation.to_string(index=False))
    print("unlabelled graph candidates",int((labels.eq("märgendamata")&out.graafi_tervik_kandidaat).sum()))
    print("unlabelled WordNet graph candidates",int((labels.eq("märgendamata")&out.wordnet_graafi_kandidaat).sum()))


if __name__=="__main__":
    main()
