import traceback
import gc
import torch
from sentence_transformers import SentenceTransformer

print("CUDA available:", torch.cuda.is_available())
device = "cuda" if torch.cuda.is_available() else "cpu"
print("Device:", device)
try:
    print("Loading model...")
    model = SentenceTransformer("BAAI/bge-large-en-v1.5", device=device)
    print("Model loaded. dim:", model.get_sentence_embedding_dimension())
except Exception as e:
    print("Model load failed:", type(e).__name__, e)
    traceback.print_exc()
    raise SystemExit(1)

sentences = ["This is a test sentence."]*256

for bs in [128,96,64,32]:
    gc.collect()
    if device=="cuda":
        try:
            torch.cuda.empty_cache()
        except Exception:
            pass
    print(f"\nTesting batch_size={bs} ...")
    try:
        emb = model.encode(sentences, batch_size=bs, show_progress_bar=False, convert_to_tensor=True)
        print("Success, embeddings shape:", emb.shape)
        del emb
    except Exception as e:
        print("Failed with", type(e).__name__, e)
        traceback.print_exc()
    finally:
        gc.collect()
        if device=="cuda":
            try:
                torch.cuda.empty_cache()
            except Exception:
                pass

print("Done")
