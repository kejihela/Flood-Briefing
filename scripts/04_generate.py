"""Step 4: generate briefings for each scenario.

Examples
  python scripts/04_generate.py --generator template --split all
  python scripts/04_generate.py --generator rag --backend anthropic --split dev
  python scripts/04_generate.py --generator rag --backend anthropic --split test --final
  python scripts/04_generate.py --generator rag --backend ollama --model llama3.1:8b --split dev
  python scripts/04_generate.py --generator rag --backend anthropic --split dev --k 3        # ablation
  python scripts/04_generate.py --generator rag --backend anthropic --split dev --no-flags   # ablation

The held-out test split (June 2026) requires --final: tune prompts and retrieval on dev only.
Output: data/outputs/briefings/<run_tag>.jsonl (resumable; failed scenarios are retried).
"""
import argparse
import sys

import _bootstrap  # noqa: F401
from floodbrief import config
from floodbrief.generation.llm import make_backend
from floodbrief.generation.runner import generate_all

ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
ap.add_argument("--generator", choices=["template", "rag"], required=True)
ap.add_argument("--backend", choices=["anthropic", "ollama", "extractive"], default="anthropic")
ap.add_argument("--model", default=None, help=f"default: {config.DEFAULT_MODEL} (anthropic)")
ap.add_argument("--effort", default="medium", choices=["low", "medium", "high", "xhigh", "max"])
ap.add_argument("--split", choices=["dev", "test", "all"], default="dev")
ap.add_argument("--k", type=int, default=config.RETRIEVAL_TOP_K, help="records retrieved per sub-query")
ap.add_argument("--no-flags", action="store_true", help="ablation: data-quality notices not retrievable")
ap.add_argument("--limit", type=int, default=None, help="only the first N scenarios (smoke test)")
ap.add_argument("--final", action="store_true", help="required to run RAG on the held-out test split")
ap.add_argument("--tag", default=None, help="override the output run tag")
args = ap.parse_args()

if args.generator == "rag" and args.split in ("test", "all") and not args.final:
    sys.exit("Refusing to run RAG on the held-out test split without --final (see proposal section 5).")

backend = None
if args.generator == "rag":
    kw = {"effort": args.effort} if args.backend == "anthropic" else {}
    backend = make_backend(args.backend, args.model, **kw)
path = generate_all(args.generator, args.split, backend, k=args.k, include_flags=not args.no_flags,
                    limit=args.limit, tag=args.tag)
print(f"wrote {path}")
