import json
from pathlib import Path
import pandas as pd
import requests

INPUT = Path("out_verify/current_1809_nli_audit_recovered_nli_20260924.xlsx")
OUTPUT = Path("out_verify/current_1809_nli_audit_translated_foreign_20260924.xlsx")
MODEL = "qwen3:8b"
TARGET_IDS = ["DOC2026_01:C000471:R0026", "DOC2026_01:C002250:R0040"]

df = pd.read_excel(INPUT)
mask = df["rule_id"].astype(str).isin(TARGET_IDS)
for i in df.index[mask]:
    source = str(df.at[i, "source_segment"] or "")
    rule = str(df.at[i, "llm_rule"] or "")
    prompt = (
        "Translate the complete SOURCE into English. Do not summarize, omit, or "
        "explain anything. Preserve the original order and paragraph boundaries as "
        "much as possible. Return only the English translation.\n\n"
        f"RULE CONTEXT (do not translate this separately):\n{rule}\n\n"
        f"SOURCE:\n{source}"
    )
    print(f"Translating {df.at[i, 'rule_id']} ({len(source)} chars)...", flush=True)
    resp = requests.post(
        "http://127.0.0.1:11434/api/generate",
        json={"model": MODEL, "prompt": prompt, "stream": False,
              "options": {"temperature": 0, "num_ctx": 32768}},
        timeout=1800,
    )
    resp.raise_for_status()
    text = resp.json().get("response", "").strip()
    df.at[i, "source_segment_translated_en"] = text
    df.at[i, "translation_status"] = "qwen3_8b_full_segment"
    df.at[i, "translation_model"] = MODEL

df.to_excel(OUTPUT, index=False)
print(f"Saved: {OUTPUT}")
