"""Serve the KYC check as an A2A agent on this machine.

Usage: serve_kyc.py --set DIR [--host HOST] [--port PORT]

Reads DIR/company_register.json and DIR/sanctions_list.csv; nothing else reads them. Point the
assistant at it with KYC_URL. TRACING=langfuse adds the check to the trace of the question.
"""

import argparse
from functools import partial
from pathlib import Path

import uvicorn

from agri_credit.agents.tracing import kyc_observer_from_env
from agri_credit.kyc.check import check_applicant, load_register, load_sanctions
from agri_credit.kyc.service import create_app


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--set", type=Path, required=True, dest="set_folder")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8001)
    args = parser.parse_args(argv)
    check = partial(
        check_applicant,
        register=load_register(args.set_folder),
        sanctions=load_sanctions(args.set_folder),
    )
    app = create_app(check, f"http://{args.host}:{args.port}/", kyc_observer_from_env())
    uvicorn.run(app, host=args.host, port=args.port)


if __name__ == "__main__":
    main()
