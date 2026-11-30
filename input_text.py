import tkinter as tk
from tkinter import scrolledtext
from flask import Flask, request, jsonify
import requests
import threading
import json

app = Flask(__name__)


def transform_sentence():
    sentence = input_text.get("1.0", tk.END).strip()
    if not sentence:
        output_text.delete("1.0", tk.END)
        output_text.insert(tk.END, "Palun sisesta lause.")
        return

    # API päring ChatGPT poole
    api_url = "https://api.openai.com/v1/chat/completions"
    API_KEY = "REDACTED-OPENAI-API-KEY"
    headers = {
        "Authorization": f"Bearer {API_KEY}",
        "Content-Type": "application/json"
    }
    payload = {
        "model": "gpt-4o",
        #"prompt": f"Transformeeri järgmine lause predikaatloogika valemiks: {sentence}",
        "messages": [
        {"role": "system", "content": "Sa oled ekspert predikaatloogikas."},
        {"role": "user", "content": f"Võtta see tekst ning kirjuta see lihtlausetega ümber nõnda, et selle tähendus ei muutuks. Seejärel transformeeri iga lause predikaatloogika valemiks. Loo ka json, kus on tabel paaridega indiviid - selle tähendus, predikat - selle tähendus ning  lõppvalem: {sentence}"}
    ],
        "max_tokens": 1000
    }
    response = requests.post(api_url, json=payload, headers=headers)
    response_data = response.json()
    print("API vastus:", response_data)  # Prindib API vastuse
    result = response_data.get("choices", [{}])[0].get("message", {}).get("content", "Viga päringus")

    # Otsime JSON-formaadis tabeli vastuse seest
    try:
        json_start = result.index("```json") + len("```json")
        json_end = result.index("```", json_start)
        extracted_json = result[json_start:json_end].strip()

        # Lisame lõppvalemi JSON-i
        json_data = json.loads(extracted_json)
        json_data["lõppvalem"] = result.split("\n\n")[0].strip()
        extracted_json = json.dumps(json_data, indent=4, ensure_ascii=False)
    except ValueError:
        extracted_json = "JSON andmeid ei leitud."

    output_text.delete("1.0", tk.END)
    output_text.insert(tk.END, result)

    json_output_text.delete("1.0", tk.END)
    json_output_text.insert(tk.END, extracted_json)


@app.route('/transform', methods=['POST'])
def flask_transform_sentence():
    data = request.json
    sentence = data.get("sentence")
    transformed_logic = f"Teisendatud predikaatloogika: {sentence}"
    return jsonify({"result": transformed_logic})


root = tk.Tk()
root.title("Predikaatloogika Transformeerija")
root.geometry("600x500")

label = tk.Label(root, text="Sisesta lause:")
label.pack()

input_text = scrolledtext.ScrolledText(root, height=3, width=70)
input_text.pack()

transform_button = tk.Button(root, text="Transformeeri", command=transform_sentence)
transform_button.pack()

output_label = tk.Label(root, text="Tulemus:")
output_label.pack()

output_text = scrolledtext.ScrolledText(root, height=5, width=70)
output_text.pack()

json_label = tk.Label(root, text="JSON struktuur:")
json_label.pack()

json_output_text = scrolledtext.ScrolledText(root, height=10, width=70)
json_output_text.pack()

flask_thread = threading.Thread(target=app.run, kwargs={'debug': True, 'use_reloader': False})
flask_thread.daemon = True
flask_thread.start()

root.mainloop()
