"""Guard model-sensitive stages in the extractor precision workflow."""

from __future__ import annotations

import argparse


ASTRA_STAGES = {2, 3, 5}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stage", type=int, required=True, choices=range(0, 8))
    parser.add_argument("--model", required=True, help="Active Codex model ID")
    args = parser.parse_args()

    model = args.model.strip().casefold()
    if args.stage in ASTRA_STAGES and model != "gpt-6-astra":
        parser.error(
            f"Etapp {args.stage} requires GPT-6 Astra. "
            "Switch the active model to gpt-6-astra before continuing."
        )
    print(f"stage={args.stage} model={model} gate=pass")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
