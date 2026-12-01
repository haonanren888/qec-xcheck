import json
from pathlib import Path

import pytest

from xcheck import demo, regression

ROOT = Path(__file__).resolve().parents[1]
CIRCUIT = ROOT / "examples" / "rotated_memory_z_d3_r3.stim"


def test_demo_matches_tracked_fixture():
    from importlib.resources import files

    assert files("xcheck").joinpath("data", CIRCUIT.name).read_bytes() == CIRCUIT.read_bytes()


def test_demo_outside_checkout(tmp_path, monkeypatch, capsys):
    pytest.importorskip("pymatching")
    monkeypatch.chdir(tmp_path)
    code = demo.main()
    text = capsys.readouterr().out
    assert "pymatching: " in text and "pymatching-correlated: " in text
    assert "/286" in text
    assert code == (1 if "COUNTEREXAMPLE" in text else 0)


def test_fault_identity_and_baseline_validation():
    a = dict(schema="xcheck-single-faults-v1", circuit_sha256="a", dem_sha256="b",
             singles_tested=15, missed=list(range(10)))
    b = dict(a, missed=list(range(1, 11)))
    assert regression.compare(a, b) == ([10], [0])
    for invalid in (dict(a, dem_sha256="c"), dict(a, missed=[True]), dict(a, missed=[15]),
                    dict(a, missed=[1, 1]), dict(a, missed=None), {}):
        with pytest.raises(ValueError):
            regression.compare(invalid, b)


def test_cli_regression_controls(tmp_path, capsys):
    pytest.importorskip("pymatching")
    base = tmp_path / "baseline.json"
    args = ["--circuit", str(CIRCUIT)]
    assert regression.main(args + ["--save-baseline", str(base)]) == 0
    assert regression.main(args + ["--baseline", str(base)]) == 0
    assert regression.main(args + ["--decoder", "toy-broken", "--baseline", str(base)]) == 1
    assert "NEW " in capsys.readouterr().out
    base.write_text("[]")
    assert regression.main(args + ["--baseline", str(base)]) == 2
    other = tmp_path / "empty.stim"
    other.write_text("H 0")
    assert regression.main(["--circuit", str(other), "--save-baseline", str(base)]) == 2
    assert json.loads(base.read_text()) == []
