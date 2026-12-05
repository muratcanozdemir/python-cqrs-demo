import os
import signal
import threading
from typing import Any

import pytest

from cqrs_demo import cli, worker
from cqrs_demo.db import Db, Document
from tests.conftest import TEST_URL


@pytest.fixture(autouse=True)
def environment(db: Db, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MONGO_URL", TEST_URL)
    monkeypatch.setenv("MONGO_DB", db.name)


@pytest.mark.parametrize("name", ["api", "baseline"])
def test_serve(name: str, monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[tuple[str, dict[str, Any]]] = []
    monkeypatch.setattr("uvicorn.run", lambda app, **kw: calls.append((app, kw)))
    assert cli.main([name, "--port", "9999"]) == 0
    assert calls == [(cli.APPS[name], {"factory": True, "host": "127.0.0.1", "port": 9999})]


def test_rebuild(db: Db, ticket: Document, capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main(["rebuild"]) == 0
    assert capsys.readouterr().out == "projected=1 removed=0 failed=0\n"
    db.commands.insert_one({"version": 1})
    assert cli.main(["rebuild"]) == 1


def test_worker_stops_on_sigterm(monkeypatch: pytest.MonkeyPatch) -> None:
    def run(_: Db, stop: threading.Event) -> None:
        os.kill(os.getpid(), signal.SIGTERM)
        assert stop.wait(5)

    previous = {s: signal.getsignal(s) for s in (signal.SIGINT, signal.SIGTERM)}
    monkeypatch.setattr(worker, "run", run)
    try:
        assert cli.main(["worker"]) == 0
    finally:
        for signum, handler in previous.items():
            signal.signal(signum, handler)
