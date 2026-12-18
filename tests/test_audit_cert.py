import json
from pathlib import Path
import subprocess
import sys

import pytest


EXAMPLE = Path(__file__).parents[1] / "examples" / "audit_cert_tiny.json"
FIXTURE = json.loads(EXAMPLE.read_text(encoding="ascii"))


def run(path):
    return subprocess.run(
        [sys.executable, "-m", "xcheck", "audit-cert", str(path)],
        cwd=EXAMPLE.parents[1], capture_output=True, text=True,
    )


def test_reported_exact_with_receipt_cannot_promote():
    p = run(EXAMPLE)
    assert p.returncode == 0 and not p.stderr
    data = json.loads(p.stdout)
    assert data["status"] == "UPPER" and data["upper_bound"] == 2
    assert data["exact"] is False and not data["lower_proof_checked"]
    assert data["lower_bound"] is None
    assert (data["rank_x"], data["rank_z"], data["k"]) == (1, 1, 2)
    assert run(EXAMPLE).stdout == p.stdout


@pytest.mark.parametrize("change", [
    {"side": "X", "support": [0]},  # valid singleton, changed weight below
    {"side": "Z", "support": [2]},
    {"side": "X", "support": [2, 3], "hx": ["1100", "1100"]},
])
def test_valid_physical_witness(tmp_path, change):
    path = tmp_path / "input.json"
    body = {**FIXTURE, **change, "weight": len(change["support"])}
    path.write_text(json.dumps(body), encoding="ascii")
    p = run(path)
    assert p.returncode == 0, p.stderr
    assert json.loads(p.stdout)["upper_bound"] == body["weight"]


@pytest.mark.parametrize("change, phrase", [
    ({"n": True}, "n must"),
    ({"support": [False, 1]}, "unique"),
    ({"support": [0, 0]}, "unique"),
    ({"support": [0, 4]}, "unique"),
    ({"support": [0.0, 1]}, "unique"),
    ({"support": [0], "weight": 1}, "syndrome"),
    ({"weight": True}, "weight must"),
    ({"weight": 3}, "physical support weight"),
    ({"support": [2, 3]}, "row span"),
    ({"side": "X"}, "row span"),
    ({"hz": ["1000"]}, "do not commute"),
    ({"hz": [["0", "0", "1", "1"]]}, "binary strings"),
    ({"hx": ["110"]}, "binary strings"),
    ({"reported_exact": 1}, "must be boolean"),
    ({"receipt_sha256": "pass"}, "lowercase hexadecimal"),
    ({"lower_bound": 2}, "fields"),
])
def test_invalid_never_emits_bound(tmp_path, change, phrase):
    path = tmp_path / "input.json"
    path.write_text(json.dumps({**FIXTURE, **change}), encoding="ascii")
    p = run(path)
    assert p.returncode == 2 and not p.stdout
    error = json.loads(p.stderr)
    assert error["status"] == "INVALID" and phrase in error["reason"]


@pytest.mark.parametrize("raw", [
    b'{"n":4,"n":5}',
    b'{"n":NaN}',
    b'\xff',
])
def test_strict_ascii_json(tmp_path, raw):
    path = tmp_path / "input.json"
    path.write_bytes(raw)
    p = run(path)
    assert p.returncode == 2 and not p.stdout
    assert json.loads(p.stderr)["status"] == "INVALID"


@pytest.mark.parametrize("side, mask, swap, accepted, reason", [
    ("X", 7, False, True, None),
    ("Z", 585, False, True, None),
    ("X", 63, False, False, "stabilizer"),
    ("Z", 3, False, False, "stabilizer"),
    ("X", 7, True, False, "syndrome"),
    ("Z", 585, True, False, "syndrome"),
])
def test_asymmetric_css(tmp_path, side, mask, swap, accepted, reason):
    hx = [format(m, "012b") for m in [63, 504, 4032]]
    hz = [format(m, "012b") for m in [3, 6, 24, 48, 192, 384, 1536, 3072]]
    if swap:
        hx, hz = hz, hx
    support = [i for i, bit in enumerate(format(mask, "012b")) if bit == "1"]
    path = tmp_path / "asymmetric.json"
    body = dict(
        n=12, hx=hx, hz=hz, side=side, support=support, weight=len(support),
        reported_exact=True, receipt_sha256="0" * 64,
    )
    path.write_text(json.dumps(body), encoding="ascii")
    p = run(path)
    if accepted:
        assert p.returncode == 0 and not p.stderr
        data = json.loads(p.stdout)
        assert (data["rank_x"], data["rank_z"], data["k"]) == (3, 8, 1)
        assert (data["side"], data["status"], data["upper_bound"]) == (
            side, "UPPER", len(support),
        )
        assert data["lower_bound"] is None
        assert not data["exact"] and not data["lower_proof_checked"]
    else:
        assert p.returncode == 2 and not p.stdout
        assert reason in json.loads(p.stderr)["reason"]
