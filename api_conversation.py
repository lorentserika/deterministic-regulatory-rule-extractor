import requests
import time
import json

def run_batch_passA(key, url):
    print("openai")
    import requests

    API_KEY = key
    BASE_URL = "https://api.openai.com/v1"

    headers_auth = {"Authorization": f"Bearer {API_KEY}"}

    def upload_batch_file(path: str) -> str:
        with open(path, "rb") as f:
            r = requests.post(
                f"{BASE_URL}/files",
                headers=headers_auth,
                files={"file": (path, f, "application/jsonl")},
                data={"purpose": "batch"}
            )
        r.raise_for_status()
        return r.json()["id"]

    input_file_id = upload_batch_file("out/batch_input_passA.jsonl")
    print("input_file_id =", input_file_id)
    batch_id = create_batch(input_file_id,BASE_URL,headers_auth)
    print("batch_id =", batch_id)

    while True:
        b = get_batch(batch_id,BASE_URL, headers_auth)
        status = b["status"]
        print("status =", status)
        if status in ("completed", "failed", "cancelled", "expired"):
            break
        time.sleep(10)

    print("final status =", b["status"])
    print("output_file_id =", b.get("output_file_id"))
    print("error_file_id  =", b.get("error_file_id"))

    output_file_id = b["output_file_id"]
    download_file(output_file_id, "out/passA_output.jsonl", headers_auth, BASE_URL)
    print("downloaded out/passA_output.jsonl")

    tables = {}  # custom_id -> markdown table string

    with open("out/passA_output.jsonl", "r", encoding="utf-8") as f:
        for line in f:
            obj = json.loads(line)
            custom_id = obj.get("custom_id")
            tables[custom_id] = extract_output_text(obj)

    print("chunks returned =", len(tables))
    print("example (first 500 chars):\n", next(iter(tables.values()))[:500])

def create_batch(input_file_id: str, BASE_URL: str, headers_auth) -> str:
    payload = {
        "input_file_id": input_file_id,
        "endpoint": "/v1/responses",
        "completion_window": "24h",
        "metadata": {"pipeline": "passA", "doc_id": "DOC2026_01"}
    }
    r = requests.post(
        f"{BASE_URL}/batches",
        headers={**headers_auth, "Content-Type": "application/json"},
        json=payload
    )
    r.raise_for_status()
    return r.json()["id"]

def get_batch(batch_id: str, BASE_URL:str, headers_auth) -> dict:
    r = requests.get(f"{BASE_URL}/batches/{batch_id}", headers=headers_auth)
    r.raise_for_status()
    return r.json()

def download_file(file_id: str, out_path: str, headers_auth, BASE_URL):
    r = requests.get(f"{BASE_URL}/files/{file_id}/content", headers=headers_auth)
    r.raise_for_status()
    with open(out_path, "wb") as f:
        f.write(r.content)

def extract_output_text(line_obj: dict) -> str:
    out = []
    response = line_obj.get("response", {})
    for item in response.get("output", []):
        for c in item.get("content", []):
            if c.get("type") == "output_text":
                out.append(c.get("text", ""))
    return "\n".join(out).strip()