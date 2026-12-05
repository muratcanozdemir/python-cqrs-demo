"""Command line: cqrs-demo {api,baseline,worker,rebuild}."""

import argparse
import logging
import signal
import threading
from collections.abc import Sequence

import uvicorn

from cqrs_demo import worker
from cqrs_demo.db import connect, ensure_indexes
from cqrs_demo.rebuild import rebuild

APPS = {"api": "cqrs_demo.api:create_app", "baseline": "cqrs_demo.baseline:create_app"}


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="cqrs-demo", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    for name in APPS:
        server = sub.add_parser(name, help=f"serve the {name} HTTP app")
        server.add_argument("--host", default="127.0.0.1")
        server.add_argument("--port", type=int, default=8000)
    sub.add_parser("worker", help="project events until stopped")
    sub.add_parser("rebuild", help="rebuild the read model from the write model")
    return parser


def _work() -> None:
    stop = threading.Event()
    for signum in (signal.SIGINT, signal.SIGTERM):
        signal.signal(signum, lambda *_: stop.set())
    db = connect()
    try:
        ensure_indexes(db)
        worker.run(db, stop)
    finally:
        db.client.close()


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    if args.command in APPS:
        uvicorn.run(APPS[args.command], factory=True, host=args.host, port=args.port)
    elif args.command == "worker":
        _work()
    else:
        db = connect()
        try:
            result = rebuild(db)
        finally:
            db.client.close()
        print(f"projected={result.projected} removed={result.removed} failed={len(result.failed)}")
        return 1 if result.failed else 0
    return 0
