import json
from pathlib import Path
import subprocess
import sys

import pytest

from xcheck.audit_schedule import (
    _build_pivots,
    _build_quotient_balls,
    _canon,
    _str_to_mask,
    builtin_specs,
)


REPO_ROOT = Path(__file__).parents[1]
STEANE_FAIL_EXAMPLE = REPO_ROOT / "examples" / "audit_schedule_steane7_fail.json"


def run_schedule(*args: str):
    return subprocess.run(
        [sys.executable, "-m", "xcheck", "audit-schedule", *args],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
    )


def _replay_history_on_batches(spec: dict, hist: dict) -> tuple[list[list[int]], int]:
    """Independent raw physical simulator for test-side verification."""
    batches = [[_str_to_mask(r) for r in b] for b in spec["batches"]]
    flips_by_gap: dict[int, int] = {}
    read_by_batch: dict[int, int] = {}
    for kind, idx, target in hist["events"]:
        if kind == "read":
            read_by_batch[idx] = read_by_batch.get(idx, 0) ^ (1 << target)
        elif kind == "data":
            flips_by_gap[idx] = flips_by_gap.get(idx, 0) ^ (1 << target)
        else:
            raise AssertionError(f"unexpected event kind: {kind}")

    state = 0
    for q in hist["incoming_flips"]:
        state ^= 1 << q

    observed: list[list[int]] = []
    for b_idx, brow in enumerate(batches):
        state ^= flips_by_gap.get(b_idx, 0)
        rmask_flip = read_by_batch.get(b_idx, 0)
        row_out = []
        for j, cmask in enumerate(brow):
            bit = ((state & cmask).bit_count() & 1) ^ ((rmask_flip >> j) & 1)
            row_out.append(bit)
        observed.append(row_out)
    state ^= flips_by_gap.get(len(batches), 0)
    return observed, state


def test_list_builtins_and_determinism():
    p = run_schedule("--list-builtins")
    assert p.returncode == 0 and not p.stderr
    listing = json.loads(p.stdout)
    assert set(listing) == {
        "builtin:steane7-5batch-pass",
        "builtin:steane7-4batch-fail",
    }
    p1 = run_schedule("builtin:steane7-5batch-pass")
    p2 = run_schedule("builtin:steane7-5batch-pass")
    assert p1.returncode == 0 and p1.stdout == p2.stdout


def test_steane_counterexample_replay():
    preset = "builtin:steane7-4batch-fail"
    data = json.loads(run_schedule(preset).stdout)
    conflict = data["conflict"]
    assert conflict["inclusion_minimal_verified"] is True
    assert len(conflict["leave_one_out"]) == len(conflict["witness_histories"]) == 2

    # Independent physical verification of every witness history and every leave-one-out recovery
    spec = builtin_specs()[preset]
    own_rows = [_str_to_mask(r) for r in (spec["hx"] if spec["side"] == "X" else spec["hz"])]
    own_piv = _build_pivots(own_rows)
    own_sorted = sorted(own_piv, reverse=True)
    balls, _, _ = _build_quotient_balls(spec["n"], spec["budget"], own_piv, own_sorted)

    term_masks = []
    for wh in conflict["witness_histories"]:
        assert wh["input_faults"] + wh["internal_faults"] <= spec["budget"]
        assert len(wh["incoming_flips"]) == wh["input_faults"]
        assert len(wh["events"]) == wh["internal_faults"]
        obs, tmask = _replay_history_on_batches(spec, wh)
        assert obs == data["failing_report"]
        expected_mask = sum(1 << q for q in wh["terminal_support"])
        assert tmask == expected_mask
        term_masks.append(tmask)

    for loo in conflict["leave_one_out"]:
        omit_0 = loo["omitted_history"] - 1
        rec_mask = sum(1 << q for q in loo["recovery_support"])
        for idx, wh in enumerate(conflict["witness_histories"]):
            res_coset = _canon(term_masks[idx] ^ rec_mask, own_piv, own_sorted)
            in_ball = res_coset in balls[wh["internal_faults"]]
            assert in_ball is (idx != omit_0)


def test_full_schedule_pass_and_fail_cases():
    p_st5 = run_schedule("builtin:steane7-5batch-pass")
    assert p_st5.returncode == 0 and not p_st5.stderr
    d_st5 = json.loads(p_st5.stdout)
    assert d_st5["status"] == "EXACT_FT_PASS"
    assert d_st5["full_schedule_checked"] is True
    assert d_st5["reachable_reports"] == 18

    for arg in ("builtin:steane7-4batch-fail", str(STEANE_FAIL_EXAMPLE)):
        p_fail = run_schedule(arg)
        assert p_fail.returncode == 1 and not p_fail.stderr
        d_fail = json.loads(p_fail.stdout)
        assert d_fail["status"] == "HELLY_CONFLICT"
        assert d_fail["full_schedule_checked"] is True
        assert d_fail["conflict"]["helly_core_size"] == 2
        assert d_fail["conflict"]["pairwise_blind_spot"] is False


def test_single_target_report_recoverable_exits_3_never_0(tmp_path):
    # 1. Small raw_physical single-report recoverable check
    spec_small = dict(builtin_specs()["builtin:steane7-4batch-fail"])
    # Even on an unsafe 4-batch Steane schedule, a specific single report can be recoverable,
    # proving why single-report pass MUST exit 3 (TARGET_REPORT_RECOVERABLE) rather than 0!
    spec_small["target_report"] = [[1], [0], [0], [0]]
    p_small = tmp_path / "single_small.json"
    p_small.write_text(json.dumps(spec_small), encoding="ascii")
    res_small = run_schedule(str(p_small))
    assert res_small.returncode == 3 and not res_small.stderr
    d_small = json.loads(res_small.stdout)
    assert d_small["status"] == "TARGET_REPORT_RECOVERABLE"
    assert d_small["full_schedule_checked"] is False
    assert d_small["enumeration_mode"] == "raw_physical"

    # Repeated full checks force the quotient DP on an ordinary test fixture.
    spec_large = dict(builtin_specs()["builtin:steane7-5batch-pass"])
    spec_large.update(budget=2, batches=[spec_large["hz"]] * 80,
                      target_report=[[0, 0, 0]] * 80)
    p_large = tmp_path / "single_large.json"
    p_large.write_text(json.dumps(spec_large), encoding="ascii")
    res_large = run_schedule(str(p_large))
    assert res_large.returncode == 3 and not res_large.stderr
    d_large = json.loads(res_large.stdout)
    assert d_large["status"] == "TARGET_REPORT_RECOVERABLE"
    assert d_large["full_schedule_checked"] is False
    assert d_large["enumeration_mode"] == "quotient_dp"
    assert d_large["resolution"]["recovery_support"] == []


def test_z_side_asymmetric_schedule(tmp_path):
    z_spec = dict(builtin_specs()["builtin:steane7-5batch-pass"])
    z_spec.update(side="Z", hz=z_spec["hz"][:2])
    path_ok = tmp_path / "z_ok.json"
    path_ok.write_text(json.dumps(z_spec), encoding="ascii")
    p_ok = run_schedule(str(path_ok))
    assert p_ok.returncode == 0 and not p_ok.stderr
    assert json.loads(p_ok.stdout)["status"] == "EXACT_FT_PASS"

    bad_spec = {**z_spec, "batches": [["1000000"]]}
    path_bad = tmp_path / "z_bad.json"
    path_bad.write_text(json.dumps(bad_spec), encoding="ascii")
    p_bad = run_schedule(str(path_bad))
    assert p_bad.returncode == 2 and not p_bad.stdout
    assert "opposite-side stabilizer span" in json.loads(p_bad.stderr)["reason"]


def test_html_report_csp_and_refuse_overwrite(tmp_path):
    html_path = tmp_path / "conflict_report.html"
    p1 = run_schedule("builtin:steane7-4batch-fail", "--html", str(html_path))
    assert p1.returncode == 1 and not p1.stderr
    html_text = html_path.read_text(encoding="utf-8")
    assert "default-src 'none'" in html_text
    assert "HELLY_CONFLICT" in html_text
    assert "history-scroll" in html_text

    # Re-running onto an existing --html path must fail closed (exit 2) without touching file
    p2 = run_schedule("builtin:steane7-4batch-fail", "--html", str(html_path))
    assert p2.returncode == 2 and not p2.stdout
    assert "refusing to overwrite" in json.loads(p2.stderr)["reason"]
    assert html_path.read_text(encoding="utf-8") == html_text


@pytest.mark.parametrize(
    "change, phrase",
    [
        ({"n": True}, "n must"),
        ({"n": 0}, "n must"),
        ({"n": 257}, "n must"),
        ({"budget": False}, "budget must"),
        ({"budget": 0}, "budget must"),
        ({"budget": 7}, "budget must"),
        ({"side": "Y"}, "side must"),
        ({"label": 123}, "label must"),
        ({"hx": ["111100"]}, "binary strings"),
        ({"hz": ["1111002"]}, "binary strings"),
        ({"hz": ["1000000"]}, "do not commute"),
        ({"batches": []}, "non-empty"),
        ({"batches": [["0000000"]]}, "non-zero"),
        ({"batches": [["1000000"]]}, "opposite-side stabilizer span"),
        ({"target_report": [[0], [0]]}, "match batches length"),
        ({"target_report": [[0, 1], [0], [0], [0]]}, "matching batch size"),
        ({"target_report": [[True], [0], [0], [0]]}, "0/1 array"),
        ({"target_report": [[2], [0], [0], [0]]}, "0/1 array"),
        ({"exact": True}, "invalid schedule fields"),
    ],
)
def test_invalid_inputs_fail_closed(tmp_path, change, phrase):
    base = json.loads(STEANE_FAIL_EXAMPLE.read_text(encoding="ascii"))
    path = tmp_path / "bad.json"
    path.write_text(json.dumps({**base, **change}), encoding="ascii")
    p = run_schedule(str(path))
    assert p.returncode == 2 and not p.stdout
    err = json.loads(p.stderr)
    assert err["status"] == "INVALID" and phrase in err["reason"]


def test_unreachable_target_report_and_cli_edge_errors(tmp_path):
    # Strictly unreachable report on Steane [A,B,C,A] under budget=1: [[1],[0],[1],[0]]
    # Batch 0 (A) == 1 with budget 1 forces either a read flip on batch 0 (leaving 0 budget for batch 2 == 1)
    # or an input flip in supp(A) (which would also keep batch 3 (A) == 1 unless a 2nd fault occurs!).
    base = json.loads(STEANE_FAIL_EXAMPLE.read_text(encoding="ascii"))
    base["target_report"] = [[1], [0], [1], [0]]
    p_unreach = tmp_path / "unreachable.json"
    p_unreach.write_text(json.dumps(base), encoding="ascii")
    res = run_schedule(str(p_unreach))
    assert res.returncode == 2 and not res.stdout
    assert "unreachable" in json.loads(res.stderr)["reason"]

    # Unknown builtin, missing input, non-positive --max-states, and strict ASCII JSON checks
    assert run_schedule("builtin:nonexistent").returncode == 2
    assert run_schedule().returncode == 2
    assert run_schedule("builtin:steane7-5batch-pass", "--max-states", "0").returncode == 2
    limited = run_schedule("builtin:steane7-5batch-pass", "--max-states", "1")
    assert limited.returncode == 2 and not limited.stdout
    assert json.loads(limited.stderr)["status"] == "UNKNOWN"

    for raw in (b'{"n":7,"n":7}', b'{"n":NaN}', b"\xff"):
        raw_p = tmp_path / "raw_bad.json"
        raw_p.write_bytes(raw)
        pr = run_schedule(str(raw_p))
        assert pr.returncode == 2 and not pr.stdout
        assert json.loads(pr.stderr)["status"] == "INVALID"


def test_class_limit_is_unknown(monkeypatch, capsys):
    from xcheck import audit_schedule
    monkeypatch.setattr(audit_schedule, "MAX_CLASSES", 1)
    assert audit_schedule.main(["builtin:steane7-5batch-pass"]) == 2
    out = capsys.readouterr()
    assert not out.out and json.loads(out.err)["status"] == "UNKNOWN"
