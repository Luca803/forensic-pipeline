"""Entrypoint CLI ``tir-tes-api`` per avviare la REST API FastAPI via Uvicorn."""
from __future__ import annotations

import argparse
import os

from .server import create_app


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(prog="tir-tes-api", description="Server REST API forense tir-tes")
    ap.add_argument("--host", default=os.environ.get("TIR_TES_API_HOST", "127.0.0.1"))
    ap.add_argument("--port", type=int, default=int(os.environ.get("TIR_TES_API_PORT", "8000")))
    ap.add_argument(
        "--cases-root",
        default=os.environ.get("TIR_TES_CASES_ROOT")
        or os.path.join(os.path.expanduser("~"), "casi-forensi"),
    )
    ap.add_argument(
        "--allowed-input-roots",
        default=os.environ.get("TIR_TES_ALLOWED_INPUT_ROOTS"),
        help=f"Radici input consentite separate da '{os.pathsep}'",
    )
    ap.add_argument(
        "--allow-unauthenticated",
        action="store_true",
        help="Consente richieste senza API key (solo sviluppo locale)",
    )
    args = ap.parse_args(argv)

    in_roots = None
    if args.allowed_input_roots:
        in_roots = [p for p in args.allowed_input_roots.split(os.pathsep) if p.strip()]

    app = create_app(
        cases_root=args.cases_root,
        allowed_input_roots=in_roots,
        allow_unauthenticated=bool(args.allow_unauthenticated),
    )

    import uvicorn

    uvicorn.run(app, host=args.host, port=args.port)


if __name__ == "__main__":
    main()
