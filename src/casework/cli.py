"""Command line: python -m casework.cli <seed-demo | verify-seed | seed-eval | eval | serve>."""
from __future__ import annotations

import argparse
import json
import sys

from .config import get_settings
from .store.db import make_engine


def cmd_seed_demo(args) -> int:
    from .store.seed import seed_demo

    st = get_settings()
    engine = make_engine(st.database_url)
    out = seed_demo(engine, st.database_url, st.credentials_file)
    print(json.dumps(out, indent=2))
    print(f"demo credentials written to {st.credentials_file} (git-ignored)")
    return 0


def cmd_verify_seed(args) -> int:
    from .store.verify_seed import verify_seed

    problems = verify_seed(make_engine(args.database_url or get_settings().database_url))
    if args.labels:
        from .evaluation.generator import verify_labels

        problems += verify_labels()
    if problems:
        print("seed verification FAILED:")
        for p in problems:
            print(" -", p)
        return 1
    print("seed verification ok")
    return 0


def cmd_serve(args) -> int:
    import uvicorn

    uvicorn.run("casework.api.app:app_factory", factory=True, host=args.host, port=args.port, reload=False)
    return 0


def cmd_seed_eval(args) -> int:
    from .evaluation.generator import write_dataset

    print(json.dumps(write_dataset(), indent=2))
    return 0


def cmd_eval(args) -> int:
    from .evaluation.runner import main_eval

    return main_eval(args)


def main(argv: list[str] | None = None) -> int:
    from .config import load_dotenv

    load_dotenv()  # .env (git-ignored) supplies keys and settings; real environment variables take precedence
    p = argparse.ArgumentParser(prog="casework")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("seed-demo").set_defaults(fn=cmd_seed_demo)
    v = sub.add_parser("verify-seed")
    v.add_argument("--database-url")
    v.add_argument("--labels", action="store_true", help="also verify eval labels")
    v.set_defaults(fn=cmd_verify_seed)
    sv = sub.add_parser("serve")
    sv.add_argument("--host", default="127.0.0.1")
    sv.add_argument("--port", type=int, default=8000)
    sv.set_defaults(fn=cmd_serve)
    sub.add_parser("seed-eval").set_defaults(fn=cmd_seed_eval)
    e = sub.add_parser("eval")
    e.add_argument("--variant", default="multi", choices=["rules", "single", "multi", "multi_no_skeptic", "all"])
    e.add_argument("--split", default="dev", choices=["dev", "heldout", "all"])
    e.add_argument("--provider", default="fake", choices=["fake", "anthropic", "groq"])
    e.add_argument("--run-id")
    e.add_argument("--max-cases", type=int, help="stratified subset (round-robin over templates) for small quotas")
    e.add_argument("--resume", action="store_true", help="continue a stopped run (same --run-id): done pairs are skipped")
    e.add_argument("--seed", type=int, help="run-order seed for live providers (default: derived from the run id)")
    e.set_defaults(fn=cmd_eval)
    args = p.parse_args(argv)
    return args.fn(args)


if __name__ == "__main__":
    sys.exit(main())
