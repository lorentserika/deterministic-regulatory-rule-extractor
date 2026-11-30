# Security redactions

Before the initial public deposit, one hard-coded OpenAI API key
(`sk-proj-…`, development-time leftover) was found in two files and
replaced with the placeholder `REDACTED-OPENAI-API-KEY`:

- `code/input_text.py` (line 20)
- `code/lihtsustaja2.py` (line 14)

These two files therefore differ from the byte-identical frozen archive
whose SHA-256 hashes are listed in `code/manifest.json` (the manifest
records the original hashes of the un-redacted files). All other files
match the manifest. The key must be treated as compromised and revoked.
