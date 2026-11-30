import tkinter as tk
from tkinter import scrolledtext, messagebox, filedialog
import re
import json
import threading
import requests
from functools import partial
from pyke import knowledge_engine

# Initialize Pyke engine
engine = knowledge_engine.engine(__file__)

# OpenAI API settings
OPENAI_API_KEY = "REDACTED-OPENAI-API-KEY"
OPENAI_API_URL = "https://api.openai.com/v1/chat/completions"



def extract_ontology_dict():
    """
    Extracts ontology elements dynamically and converts them into Pyke facts & rules.
    """
    prolog_code = output_text.get("1.0", tk.END).strip()

    ontology_dict = {
        "entity": set(),
        "event": set(),
        "action": set(),
        "state": set(),
        "condition": set(),
        "concatenation": set()
    }

    # Extract ontology elements
    for category in ontology_dict.keys():
        matches = re.findall(rf"{category}\((\w+)\)", prolog_code)
        ontology_dict[category].update(matches)

    # Extract concatenations (fire + alarm → fire_alarm)
    concatenations = re.findall(r'concatenation\((\w+),\s*(\w+),\s*(\w+)\)', prolog_code)
    for c1, c2, full in concatenations:
        ontology_dict["concatenation"].add((c1, c2, full))
        ontology_dict["entity"].add(full)  # Ensure full term is in entities

    # Display extracted ontology
    input_text.delete("1.0", tk.END)
    input_text.insert(tk.END, json.dumps(ontology_dict, indent=2))

    return ontology_dict


def generate_pyke_kb():
    """
    Converts extracted ontology into Pyke Knowledge Rules (KB).
    """
    ontology_dict = extract_ontology_dict()

    # Define KB file
    kb_file = "fire_safety.krb"

    with open(kb_file, "w") as f:
        f.write("# Pyke Knowledge Rules\n\n")

        # Write entities
        for entity in ontology_dict["entity"]:
            f.write(f"entity({entity}).\n")

        # Write events
        for event in ontology_dict["event"]:
            f.write(f"event({event}).\n")

        # Write actions
        for action in ontology_dict["action"]:
            f.write(f"action({action}).\n")

        # Write concatenations as rules
        for c1, c2, full in ontology_dict["concatenation"]:
            f.write(f"{full}($X) :- {c1}($X), {c2}($X).\n")

    messagebox.showinfo("Success", "Pyke KB generated successfully!")


def run_pyke_query():
    """
    Runs a query against the Pyke KB.
    """
    query = query_input.get("1.0", tk.END).strip()

    if not query:
        messagebox.showerror("Error", "No query provided.")
        return

    # Load KB and activate it
    engine.reset()
    engine.activate('fire_safety')

    results = []
    try:
        with engine.prove_goal(f"fire_safety.{query}") as gen:
            for vars, plan in gen:
                results.append(str(vars))
    except Exception as e:
        results.append(f"Error executing query: {e}")

    # Display results
    output_text.delete("1.0", tk.END)
    output_text.insert("1.0", "\n".join(results) if results else "No results found.")


def rewrite_with_ontology():
    """
    Uses ChatGPT to rewrite a situation description using ontology terms while keeping semantics unchanged.
    """
    ontology_dict = extract_ontology_dict()
    description = situation_text.get("1.0", tk.END).strip()

    headers = {"Authorization": f"Bearer {OPENAI_API_KEY}", "Content-Type": "application/json"}
    ontology_str = json.dumps(ontology_dict, indent=2)

    prompt = f"""
    You are an expert in logic programming and ontology mapping.
    Rewrite the given situation description **only** using the provided ontology terms while keeping the meaning unchanged.

    **Rules:**
    - Replace words with the closest matching ontology term.
    - If a phrase matches a concatenation rule, replace it accordingly.
    - Ensure that meaning remains unchanged.

    **Ontology Terms:**
    {ontology_str}

    **Original Sentence:**
    "{description}"

    **Rewritten Sentence:**
    """

    payload = {"model": "gpt-4o", "messages": [{"role": "user", "content": prompt}]}
    response = requests.post(OPENAI_API_URL, json=payload, headers=headers)
    response_data = response.json()
    rewritten_text = response_data.get("choices", [{}])[0].get("message", {}).get("content", "")

    situation_text.delete("1.0", tk.END)
    situation_text.insert(tk.END, rewritten_text.strip())


# Tkinter GUI Setup
root = tk.Tk()
root.title("Ontology-Based Query System with Pyke")
root.state("zoomed")

label = tk.Label(root, text="Ontology Data:")
label.pack()

input_text = scrolledtext.ScrolledText(root, height=10, width=100)
input_text.pack(pady=5)

ontology_button = tk.Button(root, text="Extract Ontology", command=extract_ontology_dict)
ontology_button.pack(pady=5)

generate_button = tk.Button(root, text="Generate Pyke KB", command=generate_pyke_kb)
generate_button.pack(pady=5)

query_label = tk.Label(root, text="Enter Pyke Query:")
query_label.pack()

query_input = scrolledtext.ScrolledText(root, height=2, width=70)
query_input.pack(pady=5)

run_button = tk.Button(root, text="Run Pyke Query", command=run_pyke_query)
run_button.pack(pady=5)

output_label = tk.Label(root, text="Output:")
output_label.pack()

output_text = scrolledtext.ScrolledText(root, height=15, width=100)
output_text.pack(pady=5)

situation_label = tk.Label(root, text="Situation Description:")
situation_label.pack()

situation_text = scrolledtext.ScrolledText(root, height=3, width=100)
situation_text.pack(pady=5)

rewrite_button = tk.Button(root, text="Rewrite with Ontology", command=rewrite_with_ontology)
rewrite_button.pack(pady=5)

# Run Tkinter loop
root.mainloop()
