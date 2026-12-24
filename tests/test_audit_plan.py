from pathlib import Path
import json
import subprocess
import sys

import pytest

from xcheck.audit_plan import evaluate, run


PLANS = Path(__file__).parents[1] / "examples" / "plans"


def sample(name):
    return json.loads((PLANS / (name + ".json")).read_text())


def test_pair():
    r = evaluate(sample("rep3-r1"))
    assert r["status"] == "FAIL"
    assert len(r["histories"]) == 6
    assert len(r["conflicts"]) == 2
    a, b = (r["histories"][i] for i in r["conflicts"][0])
    assert a["observed"] == b["observed"] and a["recovery"] != b["recovery"]


def test_equivalent_recoveries():
    p = sample("rep3-r1")
    p.update(checks=["110"], schedule=[0, 0], x_generators=["110", "001"])
    assert evaluate(p)["status"] == "PASS"
    p["x_generators"].pop()
    assert evaluate(p)["status"] == "FAIL"


@pytest.mark.parametrize("field,val", [
    ("checks", ["000"]), ("checks", ["10", "001"]), ("schema", 1),
    ("model", "data-only"), ("schedule", [0, True]), ("schedule", [0]),
    ("schedule", [0, 1, -1]), ("x_generators", ["100"]), ("extra", True),
])
def test_gap(field, val):
    p = sample("rep3-r2")
    p[field] = val
    assert evaluate(p)["status"] == "UNKNOWN"


def test_incomplete():
    p = sample("rep3-r2")
    assert evaluate(p, timeout=0)["status"] == "UNKNOWN"
    for k in p:
        assert evaluate({i: v for i, v in p.items() if i != k})["status"] == "UNKNOWN"


@pytest.mark.parametrize("edit", ["deleted", "label", "model", "skip", "status", "bool"])
def test_negative_replay(tmp_path, edit):
    src = PLANS / "rep3-r2.json"
    r = run(src)
    assert r["status"] == "PASS"
    if edit == "deleted":
        r["histories"].pop()
    elif edit == "label":
        r["histories"][1]["event"] = "other"
    elif edit == "model":
        r["input"]["model"] = "other"
    elif edit == "skip":
        r["input"]["schedule"].pop()
    elif edit == "status":
        r["status"] = "FAIL"
    else:
        r["input"]["schedule"][0] = False
    path = tmp_path / "tampered.json"
    path.write_text(json.dumps(r))
    assert run(src, verify=path)["status"] == "UNKNOWN"


@pytest.mark.parametrize("name,code,status", [
    ("rep3-r1", 1, "FAIL"), ("steane7-r2", 0, "PASS"), ("incomplete", 2, "UNKNOWN"),
])
def test_cli(tmp_path, name, code, status):
    cmd = [sys.executable, "-m", "xcheck", "audit-plan", str(PLANS / (name + ".json"))]
    p = subprocess.run(cmd + ["--out", str(tmp_path)], capture_output=True, text=True)
    assert p.returncode == code
    data = json.loads(p.stdout)
    assert data["status"] == status
    assert json.loads((tmp_path / "report.json").read_text()) == data
    assert "application/json" in (tmp_path / "audit.html").read_text()
    q = subprocess.run(cmd + ["--verify", str(tmp_path / "report.json")], capture_output=True)
    assert q.returncode == code and json.loads(q.stdout) == data


def test_bad_input(tmp_path):
    f = tmp_path / "x"
    for raw in (b'{"schedule": [], "schedule": [0]}', b'{"x": NaN}', b"[]", b"\xff"):
        f.write_bytes(raw)
        assert run(f)["status"] == "UNKNOWN"
    assert run(tmp_path / "absent")["status"] == "UNKNOWN"


def test_supplied_table():
    assert evaluate(sample("map-valid"))["status"] == "PASS"
    result = evaluate(sample("map-wrong"))
    assert result["status"] == "FAIL" and result["conflicts"] == []
    assert [h["event"] for h in result["histories"] if not h["valid"]] == ["X[0]"]
    assert evaluate(sample("map-partial"))["status"] == "UNKNOWN"
    plan = sample("map-valid")
    plan["recovery"]["1110"] = "100"
    assert evaluate(plan)["status"] == "UNKNOWN"


def test_supplied_equivalent():
    plan = sample("steane7-r2")
    result = evaluate(plan)
    g = int(plan["x_generators"][0], 2)
    plan["recovery"] = {h["observed"]: format(g ^ int(h["data"], 2), "07b")
                        for h in result["histories"]}
    assert evaluate(plan)["status"] == "PASS"


def test_existing_output_is_untouched(tmp_path):
    f = tmp_path / "report.json"
    f.write_text("original")
    cmd = [sys.executable, "-m", "xcheck", "audit-plan",
           str(PLANS / "rep3-r2.json"), "--out", str(tmp_path)]
    p = subprocess.run(cmd, capture_output=True)
    assert p.returncode == 2 and json.loads(p.stdout)["status"] == "UNKNOWN"
    assert f.read_text() == "original"
