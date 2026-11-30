import tkinter as tk
from tkinter import scrolledtext, messagebox, filedialog
import matplotlib.pyplot as plt
import plotly.graph_objects as go
import networkx as nx
from flask import Flask, request, jsonify
import threading
import json
import spacy
import nltk
import requests
from nltk.tokenize import sent_tokenize
import subprocess
from pyswip import Prolog
from functools import partial

# Initialize Flask app
app = Flask(__name__)

# Download NLTK required data
nltk.download('punkt')

# Load spaCy English language model
try:
    nlp = spacy.load("en_core_web_sm")
except OSError:
    print("English language model not found, please install 'en_core_web_sm'")
    raise

# List of conjunctions to split complex sentences
CONJUNCTIONS = ["and", "but", "however", "although", "because", "since", "though", "while", "so", "or", "then"]

# OpenAI API settings

OPENAI_API_KEY = "XXXXXXX API KEY"
OPENAI_API_URL = "https://api.openai.com/v1/chat/completions"

# Temporal and Modal logic keywords
TEMPORAL_KEYWORDS = {"in": "AT", "since": "SINCE", "from": "FROM", "to": "TO", "always": "G", "eventually": "F", "next": "X", "until": "U"}
MODAL_KEYWORDS = {"must": "□", "may": "◊", "should": "□", "can": "◊"}
NEGATION_KEYWORDS = ["not", "never", "doesn't", "isn't", "won't", "can't"]
PREPOSITIONAL_KEYWORDS = {"from": "FROM", "to": "TO", "for": "FOR", "of": "OF"}


# --------------------------
# Prologi koodi puhastamise funktsioon

import re

def clean_prolog_code(prolog_code):
    """
    Eemaldab kommentaariread, liidab kõik read üheks ja jagab sellejärel sisendi eraldi klauslitena.
    Kasutab regexi, et jagada teksti punkti järgi, mis on kas reavahetuse või lõpu järel.
    """
    # Eemalda kommentaariread
    lines = [line for line in prolog_code.splitlines() if not line.strip().startswith('%')]
    code = " ".join(lines)
    # Kui punkti järel ei ole tühikut ja kohe tuleb sõna, lisa tühik
    code = re.sub(r'\.(\w)', r'. \1', code)
    # Jagame klausliteks: otsime punkti ja järgnevate tühikute/märgi kombinatsiooni järgi
    clauses = re.split(r'\.\s+', code)
    # Puhasta ja tagasta ainult mitte-tühjad klauslid
    cleaned_clauses = [clause.strip() for clause in clauses if clause.strip()]
    return cleaned_clauses

# Funktsioon, et eraldada ainult λ-Prolog osa kogu tekstist
def extract_lambda_prolog_code(full_text):
    marker = "λ-Prolog Representation:"
    if marker in full_text:
        return full_text.split(marker, 1)[1].strip()
    else:
        return full_text.strip()
# --------------------------

# Function to visualize logic graph using Plotly
def visualize_logic():
    simple_text = output_text.get("1.0", tk.END).strip()
    # Kui kogu tekst sisaldab nii lihtsustatud teksti kui ka λ-Prolog osa,
    # eralda ainult loogika osa.
    logic_text = extract_lambda_prolog_code(simple_text)
    if not logic_text:
        output_text.delete("1.0", tk.END)
        output_text.insert(tk.END, "Please simplify your text first.")
        return
    logic_statements = logic_text.split("\n")
    G = nx.DiGraph()

    for statement in logic_statements:
        parts = statement.split("(")
        if len(parts) > 1:
            predicate = parts[0].strip()
            # Eemalda sulud ja jaota argumendid
            arguments = parts[1].replace(")", "").split(",")
            if len(arguments) >= 2:
                G.add_edge(arguments[0].strip(), arguments[1].strip(), label=predicate)
            for i in range(2, len(arguments)):
                G.add_edge(predicate, arguments[i].strip(), label="modifier")

    pos = nx.spring_layout(G, seed=42)
    edge_x, edge_y = [], []

    for edge in G.edges():
        x0, y0 = pos[edge[0]]
        x1, y1 = pos[edge[1]]
        edge_x.extend([x0, x1, None])
        edge_y.extend([y0, y1, None])

    edge_trace = go.Scatter(
        x=edge_x, y=edge_y,
        line=dict(width=1, color='gray'),
        hoverinfo='none',
        mode='lines'
    )

    node_x, node_y, node_labels = [], [], []
    for node in G.nodes():
        x, y = pos[node]
        node_x.append(x)
        node_y.append(y)
        node_labels.append(node)

    node_trace = go.Scatter(
        x=node_x, y=node_y,
        mode='markers+text',
        marker=dict(size=10, color='blue'),
        text=node_labels,
        textposition='top center',
        hoverinfo='text'
    )

    fig = go.Figure(data=[edge_trace, node_trace])
    fig.update_layout(showlegend=False, hovermode='closest',
                      title='Logical Ontology Graph',
                      margin=dict(b=20, l=20, r=20, t=40))
    fig.show()


def simplify_text():
    sentence = input_text.get("1.0", tk.END).strip()
    if not sentence:
        output_text.delete("1.0", tk.END)
        output_text.insert(tk.END, "Please enter a sentence.")
        return

    # Use ChatGPT to simplify the sentence
    simplified_text = simplify_with_chatgpt(sentence)

    # Verify that the meaning is preserved
    if not verify_meaning(sentence, simplified_text):
        simplified_text = "Error: Simplified text does not match the original meaning."
    else:
        # Convert to logic (λ-Prolog representation)
        #logic_representation = convert_to_lambda_prolog(simplified_text)
        #simplified_text += "\n\nλ-Prolog Representation:\n" + logic_representation
        # Enable running the Prolog query button
        run_button.config(state=tk.NORMAL)

    output_text.delete("1.0", tk.END)
    output_text.insert(tk.END, simplified_text)


def simplify_with_chatgpt(text):
    headers = {
        "Authorization": f"Bearer {OPENAI_API_KEY}",
        "Content-Type": "application/json"
    }
    payload = {
        "model": "gpt-5-mini",
        "messages": [
            {"role": "system",
             "content": "You are an expert in text simplification. Convert the following text into simple sentences while keeping the meaning intact."},
            {"role": "user", "content": f"Simplify this text: {text}"}
        ],
       # "max_tokens": 2000
    }

    response = requests.post(OPENAI_API_URL, json=payload, headers=headers)
    response_data = response.json()
    return response_data.get("choices", [{}])[0].get("message", {}).get("content", "Error in processing GPT response")


def verify_meaning(original, simplified):
    headers = {
        "Authorization": f"Bearer {OPENAI_API_KEY}",
        "Content-Type": "application/json"
    }
    payload = {
        "model": "gpt-5-mini",
        "messages": [
            {"role": "system",
             "content": "You are a semantic analysis expert. Compare the two texts and return 'True' if they have the same meaning, otherwise return 'False'."},
            {"role": "user",
             "content": f"Original text: {original}\nSimplified text: {simplified}\nDo they have the same meaning?"}
        ],
        #"max_tokens": 20000
    }

    response = requests.post(OPENAI_API_URL, json=payload, headers=headers)
    response_data = response.json()
    result = response_data.get("choices", [{}])[0].get("message", {}).get("content", "False")
    return "True" in result

# Function to save Prolog logic
def save_prolog_logic():
    prolog_code = output_text.get("1.0", tk.END).strip()
    file_path = filedialog.asksaveasfilename(defaultextension=".pro", filetypes=[("Prolog Files", "*.pro"), ("All Files", "*.*")])
    if file_path:
        with open(file_path, "w", encoding="utf-8") as f:
            f.write(prolog_code)
        messagebox.showinfo("Success", "Prolog logic saved successfully!")

# Function to load Prolog logic
def load_prolog_logic():
    file_path = filedialog.askopenfilename(filetypes=[("Prolog Files", "*.pro"), ("All Files", "*.*")])
    if file_path:
        with open(file_path, "r", encoding="utf-8") as f:
            prolog_code = f.read()
        output_text.delete("1.0", tk.END)
        output_text.insert("1.0", prolog_code)

# Function to convert text to λ-Prolog representation
def convert_to_lambda_prolog(arg):
    if(arg==1):
        text = output_text.get("1.0", tk.END).strip()
    else:
        text = text=situation_text.get("1.0", tk.END).strip()
    headers = {
        "Authorization": f"Bearer {OPENAI_API_KEY}",
        "Content-Type": "application/json"
    }
    prompt =  f"""
You are an expert in logic programming. Convert the following sentence into structured λ-Prolog rules and facts.
Use manual https://protege.stanford.edu/publications/ontology_development/ontology101.pdf
**Rules to follow:**
- **Separate ontology definitions from logical rules.**
- **DO NOT include explanations, only valid λ-Prolog syntax.**
- **Use Prolog rule format, NOT explicit quantifiers (∀, ∃).**
- **All rules must use `:-` for implications instead of `→`.**
- **All predicates must end with a period (`.`).**
- **Ensure every fact and rule follows standard Prolog syntax.**
- **Use negation (`not`) when applicable (e.g., 'no alarm' → `not(alarm_triggered)`).**
- **Concatenate compound terms before using them in rules if there are no negation.**




**Define Ontologies**
- **Each individual word must be declared as an fact before concatenation.**
- **Each compound term must be explicitly concatenated before use in rules.**
- **Use only predefined ontology types listed below.**

**Example: Basic Entities**
fact(fire).
fact(alarm).
fact(exit).
fact(sign).
**Create Compound Entities with concatenate:**

concatenation(fire, alarm, fire_alarm).
concatenation(exit, sign, exit_sign).
concatenation(fire, detected, fire_detected).
concatenation(alarm, triggered, alarm_triggered).
**Define Additional Ontologies:**

% Ontology Types
type(fact).
type(agent).
type(role).
type(resource).
type(location).

% Dynamic Processes
type(event).
type(process).
type(state).
type(condition).

% Decision-Making Rules
type(action).
type(goal).
type(rule).
type(cause_effect).
type(time_period).
**Example fact and Rule Transformation**
Input Sentence:
"In 1940, Estonia became part of the Soviet Union."

Correct λ-Prolog Output

% Ontology
type(fact).
type(event).
type(relation).
fact(estonia).
fact(soviet_union).
event(annexation).
state(part).
relation(occurs, event, time, state).

% Logical Rules
year(1940).
become(estonia, soviet_union, annexation_event) :- year(1940), occurs(annexation_event, 1940).
occurs(annexation_event, 1940).
**Now Transform the Following Sentence:**
Use ontology rules, concatenation, and logical relations as demonstrated.



**Second example fact and Rule Transformation**
% Ontology Types
type(fact).
type(agent).
type(state).
type(condition).
type(action).
type(time).

% Entities and Events
fact(i).
fact(smoke).
fact(alarm).
fact(ringing).
fact(time_threshold).  % Ajatundlikkus

% Concatenation
concatenation(alarm, ringing, alarm_ringing).

% Perception Rules
see(i, smoke) :- perceive(i, smoke).
not(alarm_ringing) :- perceive(i, smoke), not(occur(alarm_ringing)).

% Time-based Condition
time_elapsed(5_minutes) :- perceive(i, smoke), not(alarm_ringing).

% Actions Based on Conditions
action(manual_check) :- see(i, smoke), not(alarm_ringing), time_elapsed(less_than_5_minutes).
action(call_fire_department) :- see(i, smoke), not(alarm_ringing), time_elapsed(more_than_5_minutes).


Sentence to Transform:
{text}
"""

    payload = {
        "model": "gpt-5-mini",
        "messages": [
            {"role": "system", "content": prompt}
        ],
        #"max_tokens": 20000
    }

    response = requests.post(OPENAI_API_URL, json=payload, headers=headers)
    response_data = response.json()
    if(arg==1):
        output_text.delete("1.0", tk.END)
        output_text.insert(tk.END,  response_data.get("choices", [{}])[0].get("message", {}).get("content", "Error in processing GPT response"))
    else:
        output_ontology.delete("1.0", tk.END)
        output_ontology.insert(tk.END, response_data.get("choices", [{}])[0].get("message", {}).get("content", "Error in processing GPT response"))



@app.route('/simplify', methods=['POST'])
def flask_simplify_text():
    data = request.json
    sentence = data.get("sentence")
    simplified_text = simplify_with_chatgpt(sentence)

    if not verify_meaning(sentence, simplified_text):
        simplified_text = "Error: Simplified text does not match the original meaning."

    return jsonify({"result": simplified_text})



# Function to extract logical rules (lines containing ':-')
def extract_prolog_clauses(ontology_text):
      # Extract elements
    """
    Eemaldab kommentaarid ja tühjad read ning jagab kogu sisendi valideeteks Prologi klausliteks.
    Iga klausli lõpus peaks olema punkt, mida assertz() jaoks eemaldame.
    """
    # Eemalda kommentaariread ja tühjad read
    lines = [line.strip() for line in ontology_text.splitlines() if line.strip() and not line.strip().startswith('%')]
    clauses = []
    current_clause = ""
    for line in lines:
        if 'type' not in line:

            current_clause += " " + line
        # Kui reas leidub punkt, tähistab see klausli lõppu
            if '.' in line:
                parts = current_clause.split('.')
                for part in parts[:-1]:
                    clause = part.strip()
                    if clause:
                        clauses.append(clause)
                current_clause = parts[-1].strip()
    if current_clause:
        clauses.append(current_clause)
    print("clauses", clauses)
    return clauses

# Function to load Prolog rules dynamically and run a query



def clean_and_format_query(query):
    """
    Formats query correctly for Prolog execution.
    - Ensures ',' is used for AND.
    - Ensures ';' is used for OR.
    - Adds a terminating '.' if missing.
    - Removes unexpected symbols.
    """
    query = query.strip().replace("?", "").strip()
    query = re.sub(r"\band\b", ",", query, flags=re.IGNORECASE)
    query = re.sub(r"\bor\b", ";", query, flags=re.IGNORECASE)
    query = re.sub(r"[^a-zA-Z0-9_(),\s]", "", query)
    if not query.endswith("."):
        query += "."
    return query



def run_prolog_logic(prolog_code, query):
    """
    Kontrollib, kas fact(X) eksisteerib, otsib concatenation-seoseid ja kontrollib, kas X esineb mõnes loogilises reeglis.
    """
    prolog = Prolog()
    log_msgs = []

    # 💾 **Laeme andmebaasi**
    clauses = extract_prolog_clauses(prolog_code)
    if not clauses:
        return "Error: No valid Prolog clauses found in the provided code."

    # **Sisestame andmebaasi kõik klauslid**
    for clause in clauses:
        cleaned_clause = clause.strip()
        if len(cleaned_clause) > 3:  # Ignore too-short fragments
            if cleaned_clause.endswith("."):
                cleaned_clause = cleaned_clause[:-1].strip()
            try:
                prolog.assertz(cleaned_clause)
            except Exception as e:
                log_msgs.append(f"⚠ Error asserting clause: {cleaned_clause} -> {e}")

    # **Vormindame ja käivitame päringu**
    formatted_query = clean_and_format_query(query)
    log_msgs.append(f"Executing query: {formatted_query}")

    try:
        result = list(prolog.query(formatted_query))
        if result:
            log_msgs.append("✅ Query returned solutions:")
            for sol in result:
                log_msgs.append(str(sol))
        else:
            log_msgs.append("❌ Query returned no solutions.")
    except Exception as e:
        log_msgs.append(f"⚠ Error executing query: {formatted_query} -> {e}")
        return "\n".join(log_msgs)

    # **Kui päringule vastust ei leitud, alustame analüüsi**
    predicate_str = formatted_query.rstrip('.')
    predicates = [p.strip() for p in predicate_str.split(',') if p.strip()]
    log_msgs.append(f"🔍 Extracted predicates from query: {predicates}")

    for pred in predicates:
        log_msgs.append(f"\n--- Checking predicate: {pred} ---")

        # Check for fact existence
        fact_match = re.match(r'fact\((\w+)\)', pred)
        if fact_match:
            fact_name = fact_match.group(1)
            log_msgs.append(f"Checking if fact '{fact_name}' exists...")

            try:
                fact_results = list(prolog.query(f"fact({fact_name})."))
                if fact_results:
                    log_msgs.append(f"✅ fact '{fact_name}' exists in database.")
                else:
                    log_msgs.append(f"❌ fact '{fact_name}' NOT found in database.")
            except Exception as e:
                log_msgs.append(f"⚠ Error checking fact existence: {e}")

            # Check concatenation rules
            concat_results = list(prolog.query("concatenation(X, Y, Z)."))
            for res in concat_results:
                if fact_name in res.values():
                    log_msgs.append(f"✅ Found concatenation: {res}")

            # Check logical rules
            log_msgs.append(f"📝 Checking logical rules containing '{fact_name}'...")
            rule_clauses = [cl for cl in clauses if ':-' in cl]
            found_rules = []
            for rule in rule_clauses:
                if re.search(r'\b' + re.escape(fact_name) + r'\b', rule):
                    found_rules.append(rule)
            if found_rules:
                for rule in found_rules:
                    log_msgs.append(f"✅ Found logical rule: {rule}")
            else:
                log_msgs.append(f"❌ No rules found containing '{fact_name}'.")

    return "\n".join(log_msgs)




# Function to process Prolog output with custom query
def process_prolog():
    full_text = output_text.get("1.0", tk.END).strip()
    #full_text = extract_ontology_elements(full_text)
    prolog_code = extract_lambda_prolog_code(full_text)
    query = query_input.get("1.0", tk.END).strip()
    if prolog_code and query:
        result = run_prolog_logic(prolog_code, query)
        output_text.delete("1.0", tk.END)
        output_text.insert("1.0", result)


# --------------------------
# Uued funktsioonid lihtsustatud teksti salvestamiseks ja laadimiseks
def save_simplified_text():
    text = output_text.get("1.0", tk.END)
    file_path = filedialog.asksaveasfilename(defaultextension=".txt",
                                             filetypes=[("Text files", "*.txt")])
    if file_path:
        with open(file_path, "w", encoding="utf-8") as f:
            f.write(text)


def load_simplified_text():
    file_path = filedialog.askopenfilename(defaultextension=".txt",
                                           filetypes=[("Text files", "*.txt")])
    if file_path:
        with open(file_path, "r", encoding="utf-8") as f:
            text = f.read()
        output_text.delete("1.0", tk.END)
        output_text.insert(tk.END, text)


# --------------------------


def extract_keywords(text):
    ontology_text = output_text.get("1.0", tk.END).strip()

    # Extract entities using regex
    ontology_list = re.findall(r'fact\((.*?)\)', ontology_text)
    print(ontology_list)

    """
    Extracts ontology-based keywords from user input without exposing the ontology list externally.
    """

    keywords = set()

    # Match tokens with known ontology terms
    keywords = {token for token in text if token in ontology_list}

    print(keywords)
    return list(keywords)


# 1️⃣ **Function to Convert Words into Ontology Elements using ChatGPT**
def words_to_ontology(words):
    words = " and ".join(words) if len(words) == 2 else ", ".join(words[:-1]) + ", and " + words[-1]

    print("words=", words)
    """
    Sends a request to ChatGPT to transform words into ontology elements.
    """
    headers = {
        "Authorization": f"Bearer {OPENAI_API_KEY}",
        "Content-Type": "application/json"
    }

    # Prompt to instruct ChatGPT
    prompt = f"""
    You are an expert in logic programming. Convert the following words into structured ontology elements.

    **Rules:**
    - Use valid λ-Prolog syntax.
    - Convert words into next type of ontologies: 
    type(fact).
    type(agent).
    type(role).
    type(resource).
    type(location).
    type(event).
    type(process).
    type(state).
    type(condition).
    type(action).
    type(goal).
    type(rule).
    type(cause_effect).
    type(time_period).
    add all verbs and properties from text as types to this previous list.
    use fact for individuals and other types as predicates.
    use predicates as much as possible for keeping rules semantic.
    for logical rules constructing use predicates, not simple facts.
    - If a word contains negation (e.g., "no alarm"), convert it into `not(...)` form.
    - Ensure all predicates end with a period (`.`).
    - DO NOT include explanations, just return the ontology elements.

    **Words to Convert:**
    {', '.join(words)}

    **Example Output Format:**
    ```
    fact(fire).
    event(smoke_detected).
    not(alarm_triggered).
    action(evacuate_building).
    ```
    """

    payload = {
        "model": "gpt-5-mini",
        "messages": [
            {"role": "system", "content": prompt}
        ],

    }

    response = requests.post(OPENAI_API_URL, json=payload, headers=headers)
    response_data = response.json()

    # Extract ontology elements from the response
    ontology_text = response_data.get("choices", [{}])[0].get("message", {}).get("content", "")
    print("ontology_text=",ontology_text.strip())
    return ontology_text.strip()



def generate_prolog_query(ontology_list):
    valid_predicates = []
    for entry in ontology_list:
        # Leia argumendid sulgude vahel
        start = entry.find("(")
        end = entry.rfind(")")
        if start != -1 and end != -1:
            args = entry[start+1:end].strip()
            # Kontrolli, et argument pole tühi ega ainult koma
            if args and args != ",":
                valid_predicates.append(entry)
    if not valid_predicates:
        return "Error: No valid predicates found."
    return ", ".join(valid_predicates) + "."


# 2️⃣ **Function to Extract Valid Ontology Elements (Excluding `type(...)`)**
def extract_ontology_elements(ontology_text):
    """
    Extracts ontology elements while avoiding type(...) declarations.
    """
    return re.findall(r'\b(?!type\()\w+\([^)]*\)', ontology_text)




def transform_to_prolog_situation():
    text=output_ontology.get("1.0", tk.END).strip()
    """
    Converts extracted keywords into a structured Prolog query while keeping ontology definitions private.
    """
    text = re.findall(r'fact\((.*?)\)', text)
    keywords = extract_keywords(text)

    if not keywords:
        return "Error: No relevant ontology terms found in input."

    # Execute the Steps
    ontology_text = words_to_ontology(keywords)  # Convert words to ontology
    ontology_list = extract_ontology_elements(ontology_text)  # Extract elements
    prolog_query = generate_prolog_query(ontology_list)  # Generate query


    query_input.insert(tk.END, prolog_query)
    return prolog_query




def extract_ontology_dict(variant):
    """
    Extracts ontology elements dynamically from the Prolog knowledge base.
    """
    # Detect all types dynamically from "type(X)." declarations
    if variant == 1:
        prolog_code = output_text.get("1.0", tk.END).strip()
    else:
        prolog_code = output_ontology.get("1.0", tk.END).strip()
    ontology_types = set(re.findall(r"type\((\w+)\)", prolog_code))

    # Initialize dictionary dynamically
    ontology_dict = {otype: set() for otype in ontology_types}
    ontology_dict["concatenation"] = set()  # Explicitly add concatenation

    # Extract ontology terms
    for otype in ontology_types:
        ontology_dict[otype] = set(re.findall(rf"{otype}\((\w+)\)", prolog_code))

    # Extract concatenations
    concatenations = re.findall(r'concatenation\((\w+),\s*(\w+),\s*(\w+)\)', prolog_code)
    for c1, c2, full in concatenations:
        ontology_dict["concatenation"].add((c1, c2, full))
        ontology_dict["fact"].add(full)
    if variant == 1:
        input_text.delete("1.0", tk.END)
        input_text.insert(tk.END, ontology_dict)
    print("ontology_dict", ontology_dict, type(ontology_dict))
    return ontology_dict




def rewrite_with_ontology():
    ontology_dict = input_text.get("1.0", tk.END).strip()
    description=situation_text.get("1.0", tk.END).strip()
    """
    Uses ChatGPT to rewrite a situation description using ontology terms while keeping the semantics unchanged.
    """
    headers = {
        "Authorization": f"Bearer {OPENAI_API_KEY}",
        "Content-Type": "application/json"
    }

    # Convert ontology dictionary to a readable format
    ontology_str = json.dumps(ontology_dict, indent=2)

    # ChatGPT Prompt
    prompt = f"""
    You are an expert in logic programming and ontology mapping.
    Your task is to rewrite the given situation description **only** using the provided ontology terms while keeping the meaning unchanged.

    **Rules:**
    - Replace words in the text with the closest matching ontology term, use synonyms if necessary.
    - Use ontology terms **exactly as they are written**.
    - If a phrase contains a concatenation rule (e.g., "fire alarm" → "fire_alarm"), replace it accordingly.
    - If a phrase semanticaly allow to detect additional concatenation in the provided ontology terms (e.g., "i see smoke" → "smoke_detected") replace it accordingly.
    - Replace us much as possible with appropriate concatenation, check types, meaning etc
    

    **Ontology Terms:**
    {ontology_str}

    **Original Sentence:**
    "{description}"

    **Rewritten Sentence (with ontology terms):**
    """

    payload = {
        "model": "gpt-5-mini",
        "messages": [{"role": "user", "content": prompt}]
    }

    response = requests.post(OPENAI_API_URL, json=payload, headers=headers)
    response_data = response.json()

    # Extract rewritten text from ChatGPT response
    rewritten_text = response_data.get("choices", [{}])[0].get("message", {}).get("content", "")
    situation_text.delete("1.0", tk.END)
    situation_text.insert(tk.END, rewritten_text.strip())


def create_prolog_query():
    #ontology_dict = situation_text.get("1.0", tk.END).strip()

    ontology_text=extract_ontology_dict(2)



    #ontology_dict = json.loads(ontology_str)
    print("type", type(ontology_text))
    print("sisu", ontology_text)

    """
    Converts extracted ontology elements into a structured Prolog query for pyswip.

    Parameters:
    ontology_dict (dict): A dictionary containing ontology elements like entities, events, conditions, etc.

    Returns:
    str: A formatted Prolog query string.
    """

    query_parts = []

    # Handle different ontology elements
    for category, elements in ontology_text.items():
        if elements:
            for element in elements:
                query_parts.append(f"{category}({element})")

    # Construct the final query
    if not query_parts:
        return "Error: No valid predicates found."

    prolog_query = ", ".join(query_parts) + "."
    query_input.insert(tk.END, prolog_query)

def save_prolog_logic_to_lambda():
    print("Konverteerin")
    prolog_formulas_dict = output_text.get("1.0", tk.END).strip()

    """
    Uses ChatGPT to rewrite a situation description using ontology terms while keeping the semantics unchanged.
    """
    headers = {
        "Authorization": f"Bearer {OPENAI_API_KEY}",
        "Content-Type": "application/json"
    }

    # Convert ontology dictionary to a readable format
    prolog_formulas_dict_str = json.dumps(prolog_formulas_dict, indent=2)

    # ChatGPT Prompt
    prompt = f"""
        You are an expert in logic programming and ontology mapping.
        Your task is to rewrite the given situation description **only** using the provided ontology terms while keeping the meaning unchanged.

        **Rules:**
        convert hese prolog formulas to lambda prolog formulas {prolog_formulas_dict}
        """

    payload = {
        "model": "gpt-5-mini",
        "messages": [{"role": "user", "content": prompt}]
    }

    response = requests.post(OPENAI_API_URL, json=payload, headers=headers)
    response_data = response.json()

    # Extract rewritten text from ChatGPT response
    rewritten_text = response_data.get("choices", [{}])[0].get("message", {}).get("content", "")
    output_text.delete("1.0", tk.END)
    output_text.insert(tk.END, rewritten_text.strip())


# Tkinter GUI seadistamine
root = tk.Tk()
root.title("Sentence Simplifier & Logic Converter")
root.state("zoomed")

label = tk.Label(root, text="Enter a complex text:")
label.pack()

input_text = scrolledtext.ScrolledText(root, height=10, width=100)
input_text.pack(pady=5)

transform_button = tk.Button(root, text="Simplify", command=simplify_text)
transform_button.pack(pady=5)

#visualize_button = tk.Button(root, text="Visualize Ontology", command=visualize_logic)
#visualize_button.pack(pady=5)

query_label = tk.Label(root, text="Enter Prolog Query:")
query_label.pack()

query_input = scrolledtext.ScrolledText(root, height=2, width=70)
query_input.pack(pady=5)

run_button = tk.Button(root, text="Run λ-Prolog Query", command=process_prolog)
run_button.pack(pady=5)

output_label = tk.Label(root, text="Output:")
output_label.pack()

output_text = scrolledtext.ScrolledText(root, height=15, width=100)
output_text.pack(pady=5)

# Nupud lihtsustatud teksti salvestamiseks ja laadimiseks
button_frame = tk.Frame(root)
button_frame.pack(pady=5)

save_button = tk.Button(button_frame, text="Save Simplified Text", command=save_simplified_text)
save_button.grid(row=0, column=0, padx=5)

load_button = tk.Button(button_frame, text="Load Simplified Text", command=load_simplified_text)
load_button.grid(row=0, column=1, padx=5)

generate_button = tk.Button(button_frame, text="Generate formulas", command=partial(convert_to_lambda_prolog, 1))
generate_button.grid(row=0, column=2, padx=5)

save_button = tk.Button(button_frame, text="Save λ-Prolog Logic", command=save_prolog_logic)
save_button.grid(row=0, column=3, padx=5)

dict_button = tk.Button(button_frame, text="Create Dictionary", command=partial(extract_ontology_dict,1))
dict_button.grid(row=1, column=0, padx=5)

load_button = tk.Button(button_frame, text="Load λ-Prolog Logic", command=load_prolog_logic)
load_button.grid(row=0, column=4, padx=5)
label = tk.Label(root, text="Enter situation description text:")
label.pack()
situation_text = scrolledtext.ScrolledText(root, height=3, width=100)
situation_text.pack(pady=5)

lambda_from_prolog_button = tk.Button(button_frame, text="Convert Prolog to λ-Prolog Logic", command=save_prolog_logic_to_lambda)
lambda_from_prolog_button.grid(row=0, column=5, padx=5)

button_frame2 = tk.Frame(root)
button_frame2.pack(pady=5)
to_ontology_button = tk.Button(button_frame2, text="Rewrite situation using ontology dict", command=rewrite_with_ontology)
to_ontology_button.grid(row=0, column=0, padx=5)
to_ontology_button = tk.Button(button_frame2, text="Convert situation to ontology", command=partial(convert_to_lambda_prolog, 2))
to_ontology_button.grid(row=0, column=1, padx=5)
to_ontology_button = tk.Button(button_frame2, text="Convert ontology of situation to λ-Prolog query", command=create_prolog_query)
to_ontology_button.grid(row=0, column=2, padx=5)

label = tk.Label(root, text="Ontology of situation:")
label.pack()
output_ontology = scrolledtext.ScrolledText(root, height=3, width=100)
output_ontology.pack(pady=5)
# Käivita Flask eraldi niidil
flask_thread = threading.Thread(target=lambda: app.run(host='127.0.0.1', port=5000, debug=False, use_reloader=False))
flask_thread.daemon = True
flask_thread.start()

root.mainloop()
