#!/usr/bin/env bash
# Steps 01-05 end to end. RAG on the held-out test split is deliberately NOT run here:
# tune on dev first, then run it once with:  python scripts/04_generate.py --generator rag --split test --final
set -euo pipefail
cd "$(dirname "$0")/.."
BACKEND="${1:-extractive}"   # anthropic | ollama | extractive
python scripts/01_ingest.py
python scripts/02_curate.py
python scripts/03_build_scenarios.py
python scripts/04_generate.py --generator template --split all
python scripts/04_generate.py --generator rag --backend "$BACKEND" --split dev
python scripts/05_evaluate.py
