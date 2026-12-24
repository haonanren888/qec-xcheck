"""Distinguish an unavailable suite from a completed defect check."""

import json
import sys
from types import SimpleNamespace

import pytest

from xcheck.__main__ import main


def test_known_import_error(monkeypatch, capsys):
    monkeypatch.setitem(sys.modules, "xcheck.known.suite", None)
    assert main(["known"]) == 2
    out, err = capsys.readouterr()
    assert not out
    diagnostic = json.loads(err)
    assert diagnostic["status"] == "ERROR"
    assert diagnostic["error_type"] == "ModuleNotFoundError"
    assert diagnostic["module"] == "xcheck.known.suite"
    assert diagnostic["exit_code"] == 2
    assert "cases" not in diagnostic


def test_known_runtime_error(monkeypatch, capsys):
    def broken():
        raise RuntimeError("private detail")

    monkeypatch.setitem(sys.modules, "xcheck.known.suite", SimpleNamespace(run_known=broken))
    assert main(["known"]) == 2
    out, err = capsys.readouterr()
    assert not out and "private detail" not in err
    assert json.loads(err)["error_type"] == "RuntimeError"


@pytest.mark.parametrize("status,code", [("PASS", 0), ("FAIL", 1), ("ERROR", 2)])
def test_known_keeps_row_verdict(monkeypatch, capsys, status, code):
    payload = {"table": "results", "cases": [{"status": status}], "exit_code": code}
    monkeypatch.setitem(sys.modules, "xcheck.known.suite", SimpleNamespace(run_known=lambda: payload))
    assert main(["known"]) == code
    out, err = capsys.readouterr()
    assert not err
    table, report = out.split("\n", 1)
    assert table == payload["table"]
    assert json.loads(report) == payload
