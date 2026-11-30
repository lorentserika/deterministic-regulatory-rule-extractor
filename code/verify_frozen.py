"""Verify the frozen source before stage 6; no corpus processing."""
import hashlib
import json
from pathlib import Path
import sys

def digest(path):
    h=hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda:f.read(1048576),b""): h.update(block)
    return h.hexdigest()

def verify(inputs=False):
    frozen=Path(__file__).resolve().parent
    manifest=json.loads((frozen.parent/"manifest.json").read_text(encoding="utf-8"))
    for relative, expected in manifest["frozen_sha256"].items():
        assert digest(frozen/relative)==expected, "Frozen code changed: "+relative
    if inputs:
        root=Path(manifest["workspace"])
        for relative, expected in manifest["input_sha256"].items():
            assert digest(root/relative)==expected, "Input changed: "+relative
    print("Frozen source verified" + ("; inputs verified" if inputs else ""),flush=True)

if __name__=="__main__": verify("--inputs" in sys.argv)
