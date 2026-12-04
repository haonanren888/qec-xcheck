"""Exact DEM rates on small circuits with independently calculable answers."""

import json
import re
import sys
from fractions import Fraction

import numpy as np
import pytest
import stim

from xcheck import distance, regression
from xcheck.__main__ import main


def independent_bits(probabilities):
    """Each detector reports its own bit flip. The first bit is logical L0."""
    count = len(probabilities)
    lines = [f"X_ERROR({p}) {i}" for i, p in enumerate(probabilities)]
    lines.append("M " + " ".join(map(str, range(count))))
    lines.extend(f"DETECTOR rec[-{count - i}]" for i in range(count))
    lines.append(f"OBSERVABLE_INCLUDE(0) rec[-{count}]")
    return "\n".join(lines) + "\n"


def first_bit(dem):
    return lambda rows: rows[:, :1]


def miss_all_active(dem):
    return lambda rows: rows[:, :1] ^ rows.all(axis=1, keepdims=True)


def miss_empty(dem):
    return lambda rows: rows[:, :1] ^ ~rows.any(axis=1, keepdims=True)


def miss_weights_two_and_three(dem):
    def decode(rows):
        weight = rows.sum(axis=1, keepdims=True)
        return rows[:, :1] ^ ((weight == 2) | (weight == 3))

    return decode


def zeros(dem):
    return lambda rows: np.zeros((len(rows), dem.num_observables), dtype=np.uint8)


def nonbinary_on_pair(dem):
    return lambda rows: np.where(rows.all(axis=1, keepdims=True), 2, rows[:, :1])


def wrong_shape_on_empty(dem):
    def decode(rows):
        if (~rows.any(axis=1)).any():
            return rows[:, 0]
        return rows[:, :1]

    return decode


def decoder_name(factory):
    return f"custom:exact_dem_test_decoders:{factory.__name__}"


@pytest.fixture
def circuit(tmp_path, monkeypatch):
    monkeypatch.setitem(sys.modules, "exact_dem_test_decoders", sys.modules[__name__])
    monkeypatch.setenv("MPLCONFIGDIR", str(tmp_path))
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path))
    path = tmp_path / "bits.stim"
    path.write_text(independent_bits([0.25, 0.25]))
    return path


def cli(circuit, factory, *args):
    return main(["regression", "--circuit", str(circuit), "--decoder",
                 decoder_name(factory), *map(str, args)])


def test_snapshot_keeps_exact_product_of_stim_floats(circuit):
    circuit.write_text(independent_bits([0.1, 0.2]))
    # Only the double fault fails. Rounding the product in binary64 loses bits.
    expected = Fraction.from_float(0.1) * Fraction.from_float(0.2)
    args = (circuit, decoder_name(miss_all_active))
    single, texts = regression.snapshot(*args)
    exact, exact_texts = regression.snapshot(*args, exact_dem_rate=True)
    assert "exact_dem_rate" not in single
    assert exact["missed"] == [] and exact["singles_tested"] == 2
    rate = exact.pop("exact_dem_rate")
    assert rate == {"numerator": expected.numerator, "denominator": expected.denominator}
    assert all(type(n) is int for n in rate.values())
    assert exact == single and exact_texts == texts


@pytest.mark.parametrize("decoder,missed,expected", [
    (lambda rows: rows, [False, True], Fraction(1, 8)),
    (lambda rows: np.column_stack((rows.any(axis=1), rows[:, 0])),
     [True, True], Fraction(11, 32)),
])
def test_correlated_components_and_colliding_syndromes(decoder, missed, expected):
    # A has net D1 L1, B has D1 L0 L1. A+B has no detection and flips L0.
    # The first decoder misses whenever B fires. The second misses A or B,
    # including A alone where both logical predictions are wrong.
    dem = stim.DetectorErrorModel("""
        error(0.25) D0 L0 L1 ^ D0 D1 L0
        error(0.125) D1 L0 L1
    """)
    mask, rate = regression._exact_dem_result(dem, distance.extract_faults(dem), decoder)
    assert list(mask) == missed
    assert isinstance(rate, Fraction) and rate == expected


@pytest.mark.parametrize("p", [0, 1])
def test_endpoint_mass_and_single_miss_with_no_detectors(p):
    # The decoder sees the same empty syndrome on both branches.
    dem = stim.DetectorErrorModel(f"error({p}) L0")
    mask, rate = regression._exact_dem_result(dem, distance.extract_faults(dem), zeros(dem))
    assert list(mask) == [True]
    assert isinstance(rate, Fraction) and rate == Fraction(p)


def test_cli_save_with_no_detectors(circuit, tmp_path):
    circuit.write_text("X_ERROR(0.25) 0\nM 0\nOBSERVABLE_INCLUDE(0) rec[-1]\n")
    base = tmp_path / "rate.json"
    assert cli(circuit, zeros, "--exact-dem-rate", "--save-baseline", base) == 0
    saved = json.loads(base.read_bytes())
    assert saved["missed"] == [0]
    assert saved["exact_dem_rate"] == {"numerator": 1, "denominator": 4}


@pytest.mark.parametrize("before,after,code,prior,current,delta", [
    # Only the pair is newly wrong. All singles are still correct.
    (first_bit, miss_all_active, 0, 0, 6.25, 6.25),
    # Correcting the empty case outweighs the newly missed first single.
    (miss_empty, zeros, 1, 56.25, 25, -31.25),
])
def test_cli_rate_change_and_single_fault_exit(circuit, tmp_path, capsys,
                                               before, after, code, prior, current, delta):
    base = tmp_path / "rate.json"
    assert cli(circuit, before, "--exact-dem-rate", "--save-baseline", base) == 0
    capsys.readouterr()
    original = base.read_bytes()
    assert cli(circuit, after, "--exact-dem-rate", "--baseline", base) == code
    report = capsys.readouterr().out
    assert "Exact DEM logical error rate" in report
    number = r"\d+(?:\.\d+)?(?:[eE][+-]?\d+)?"
    assert [float(n) for n in re.findall(rf"({number})\s*%", report)] == [prior, current]
    change = re.search(rf"([+-]{number})\s+percentage points", report)
    assert change and float(change[1]) == delta
    assert cli(circuit, after, "--baseline", base) == code
    assert "Exact DEM logical error rate" not in capsys.readouterr().out
    assert base.read_bytes() == original


@pytest.mark.parametrize("value", [
    None, [], {}, {"numerator": 0}, {"denominator": 1},
    {"numerator": True, "denominator": 1}, {"numerator": 0, "denominator": True},
    {"numerator": 0.5, "denominator": 1}, {"numerator": 0, "denominator": "2"},
    {"numerator": 0, "denominator": 0}, {"numerator": 0, "denominator": -1},
    {"numerator": -1, "denominator": 2}, {"numerator": 3, "denominator": 2},
])
def test_invalid_baseline_rate_returns_two_without_rewriting(circuit, tmp_path, value):
    base = tmp_path / "rate.json"
    assert cli(circuit, first_bit, "--exact-dem-rate", "--save-baseline", base) == 0
    saved = json.loads(base.read_bytes())
    saved["exact_dem_rate"] = value
    original = json.dumps(saved).encode()
    base.write_bytes(original)
    assert cli(circuit, first_bit, "--exact-dem-rate", "--baseline", base) == 2
    assert base.read_bytes() == original


def test_unreduced_baseline_is_read_as_a_valid_probability(circuit, tmp_path, capsys):
    base = tmp_path / "rate.json"
    assert cli(circuit, first_bit, "--exact-dem-rate", "--save-baseline", base) == 0
    saved = json.loads(base.read_bytes())
    saved["exact_dem_rate"] = {"numerator": 2, "denominator": 4}
    original = json.dumps(saved).encode()
    base.write_bytes(original)
    capsys.readouterr()
    assert cli(circuit, first_bit, "--exact-dem-rate", "--baseline", base) == 0
    assert re.search(r"-50(?:\.0+)?\s+percentage points", capsys.readouterr().out)
    assert base.read_bytes() == original


def test_legacy_baseline_requires_opt_in_to_check_rate(circuit, tmp_path):
    base = tmp_path / "singles.json"
    assert cli(circuit, first_bit, "--save-baseline", base) == 0
    original = base.read_bytes()
    assert "exact_dem_rate" not in json.loads(original)
    assert cli(circuit, first_bit, "--baseline", base) == 0
    assert cli(circuit, first_bit, "--exact-dem-rate", "--baseline", base) == 2
    assert base.read_bytes() == original


@pytest.mark.parametrize("decoder", [nonbinary_on_pair, wrong_shape_on_empty])
def test_bad_output_beyond_singles_preserves_saved_baseline(circuit, tmp_path, decoder):
    base = tmp_path / "singles.json"
    assert cli(circuit, decoder, "--save-baseline", base) == 0
    original = base.read_bytes()
    assert cli(circuit, decoder, "--exact-dem-rate", "--save-baseline", base) == 2
    assert base.read_bytes() == original


def test_twelve_mechanisms_include_all_active_state(circuit, tmp_path):
    circuit.write_text(independent_bits([0.5] * 12))
    base = tmp_path / "rate.json"
    assert cli(circuit, miss_all_active, "--exact-dem-rate", "--save-baseline", base) == 0
    saved = json.loads(base.read_bytes())
    assert saved["singles_tested"] == 12 and saved["missed"] == []
    assert saved["exact_dem_rate"] == {"numerator": 1, "denominator": 4096}


def test_snapshot_counts_interior_weights(circuit):
    circuit.write_text(independent_bits([0.25] * 4))
    saved, _ = regression.snapshot(circuit, decoder_name(miss_weights_two_and_three),
                                   exact_dem_rate=True)
    # Six pairs at 9/256 each and four triples at 3/256 each.
    assert saved["missed"] == []
    assert saved["exact_dem_rate"] == {"numerator": 33, "denominator": 128}


@pytest.mark.parametrize("count,extra", [
    (13, ""), (12, "DETECTOR\n" * 2048), (12, "OBSERVABLE_INCLUDE(2047) rec[-1]\n"),
], ids=["13-mechanisms", "wide-detectors", "wide-observables"])
def test_exact_budget_rejection_preserves_singles_baseline(circuit, tmp_path, count, extra):
    circuit.write_text(independent_bits([0.25] * count) + extra)
    base = tmp_path / "singles.json"
    assert cli(circuit, zeros, "--save-baseline", base) == 0
    original = base.read_bytes()
    assert json.loads(original)["singles_tested"] == count
    assert cli(circuit, zeros, "--exact-dem-rate", "--save-baseline", base) == 2
    assert base.read_bytes() == original
