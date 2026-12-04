"""Compare the complete sets of single DEM faults missed by two decoder runs."""

import argparse
import hashlib
import json
import os
from decimal import Decimal, localcontext
from fractions import Fraction
from pathlib import Path
import sys
from tempfile import NamedTemporaryFile

from xcheck import distance


def _check_exact_budget(dem):
    if dem.num_errors > 12:
        raise ValueError("exact DEM rate supports at most 12 error mechanisms")
    cells = (1 << dem.num_errors) * (dem.num_detectors + dem.num_observables)
    if cells > 4_000_000:
        raise ValueError("exact DEM rate exceeds 4,000,000 detector and observable cells")


def _exact_dem_result(dem, faults, decode):
    """Evaluate one decision per syndrome, including the all-clear syndrome."""
    import numpy as np

    _check_exact_budget(dem)
    n = dem.num_errors
    states = 1 << n
    syndromes = np.zeros((states, dem.num_detectors), dtype=np.uint8)
    observables = np.zeros((states, dem.num_observables), dtype=np.uint8)
    masses = [1]
    denominator = 1
    errors = (op for op in dem.flattened() if op.type == "error")
    for index, op in enumerate(errors):
        half = 1 << index
        syndromes[half:2 * half] = syndromes[:half] ^ faults["syndromes"][index]
        observables[half:2 * half] = observables[:half] ^ faults["observables"][index]
        numerator, scale = op.args_copy()[0].as_integer_ratio()
        if not 0 <= numerator <= scale:
            raise ValueError("invalid DEM probability")
        masses = ([m * (scale - numerator) for m in masses]
                  + [m * numerator for m in masses])
        denominator *= scale

    # Packed keys also handle zero-detector models and wide, sparse syndromes.
    classes = {}
    representatives = []
    inverse = []
    for i, row in enumerate(np.packbits(syndromes, axis=1)):
        key = row.tobytes()
        if key not in classes:
            classes[key] = len(representatives)
            representatives.append(i)
        inverse.append(classes[key])
    predictions = distance._call_decode(decode, syndromes[representatives], dem.num_observables)
    missed = distance._mismatch(predictions[inverse], observables)
    failed_mass = sum(masses[i] for i in missed.nonzero()[0])
    return missed[[1 << i for i in range(n)]], Fraction(failed_mass, denominator)


def _percent(rate, signed=False):
    with localcontext() as ctx:
        ctx.prec = 10
        value = (Decimal(100 * rate.numerator) / Decimal(rate.denominator)).normalize()
    style = "e" if value and value.adjusted() < -6 else "f"
    return format(value, ("+" if signed else "") + style)


def _saved_rate(snapshot):
    value = snapshot.get("exact_dem_rate")
    if not isinstance(value, dict):
        raise ValueError("baseline lacks an exact DEM rate; save it with --exact-dem-rate")
    num, den = value.get("numerator"), value.get("denominator")
    if type(num) is not int or type(den) is not int or den <= 0 or not 0 <= num <= den:
        raise ValueError("invalid exact DEM rate in baseline")
    return Fraction(num, den)


def snapshot(path, decoder, exact_dem_rate=False):
    import stim

    raw = path.read_bytes()
    circuit = stim.Circuit(raw.decode("utf-8"))
    dem = circuit.detector_error_model(decompose_errors=True)
    if exact_dem_rate:
        _check_exact_budget(dem)
    dem = dem.flattened()
    if not dem.num_observables or not dem.num_errors:
        raise ValueError("comparison requires at least one observable and one DEM error")
    decode, unavailable = distance.load_decoder(decoder, dem)
    if unavailable:
        raise ValueError(unavailable)
    faults = distance.extract_faults(dem)
    if exact_dem_rate:
        mask, rate = _exact_dem_result(dem, faults, decode)
    else:
        predictions = distance._call_decode(decode, faults["syndromes"], faults["n_observables"])
        mask = distance._mismatch(predictions, faults["observables"])
    result = {
        "schema": "xcheck-single-faults-v1",
        "circuit_sha256": hashlib.sha256(raw).hexdigest(),
        "dem_sha256": hashlib.sha256(str(dem).encode()).hexdigest(),
        "singles_tested": len(mask),
        "decoder": decoder,
        "versions": distance._library_versions(decoder),
        "missed": mask.nonzero()[0].tolist(),
    }
    if exact_dem_rate:
        result["exact_dem_rate"] = {"numerator": rate.numerator, "denominator": rate.denominator}
    return result, faults["texts"]


def compare(before, after):
    if not isinstance(before, dict):
        raise ValueError("baseline must be a snapshot object")
    if type(before.get("singles_tested")) is not int:
        raise ValueError("invalid baseline fault count")
    for key in ("schema", "circuit_sha256", "dem_sha256", "singles_tested"):
        if before.get(key) != after[key]:
            raise ValueError(f"baseline mismatch: {key}")
    missed = before.get("missed")
    if not isinstance(missed, list) or any(
        type(i) is not int or not 0 <= i < after["singles_tested"] for i in missed
    ) or len(missed) != len(set(missed)):
        raise ValueError("invalid missed fault indices in baseline")
    prior, current = set(missed), set(after["missed"])
    return sorted(current - prior), sorted(prior - current)


def save_baseline(path, result):
    tmp = None
    try:
        with NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as handle:
            tmp = Path(handle.name)
            json.dump(result, handle, indent=2)
            handle.write("\n")
        os.replace(tmp, path)
    finally:
        if tmp is not None:
            tmp.unlink(missing_ok=True)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--circuit", type=Path, required=True)
    parser.add_argument("--decoder", default="pymatching")
    parser.add_argument("--exact-dem-rate", action="store_true",
                        help="also enumerate the model-weighted logical error rate (up to 12 DEM errors)")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--save-baseline", type=Path)
    group.add_argument("--baseline", type=Path)
    args = parser.parse_args(argv)
    try:
        if args.save_baseline and args.save_baseline.resolve() == args.circuit.resolve():
            raise ValueError("choose a baseline file distinct from the circuit")
        after, texts = snapshot(args.circuit, args.decoder, exact_dem_rate=args.exact_dem_rate)
        if args.save_baseline:
            save_baseline(args.save_baseline, after)
            print(f"Baseline saved: {len(after['missed'])}/{after['singles_tested']} single faults missed.")
            if args.exact_dem_rate:
                print(f"Exact DEM logical error rate: {_percent(_saved_rate(after))}%")
            return 0
        before = json.loads(args.baseline.read_bytes())
        new, fixed = compare(before, after)
        if args.exact_dem_rate:
            prior_rate, current_rate = _saved_rate(before), _saved_rate(after)
    except Exception as exc:
        print(f"Comparison unavailable: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 2
    print(f"{after['singles_tested']} single DEM faults: {len(new)} newly missed, {len(fixed)} recovered.")
    for label, indices in (("NEW", new), ("RECOVERED", fixed)):
        for index in indices:
            print(f"{label} {index}: {texts[index]}")
    if args.exact_dem_rate:
        change = current_rate - prior_rate
        print(f"Exact DEM logical error rate: {_percent(prior_rate)}% -> "
              f"{_percent(current_rate)}% ({_percent(change, signed=True)} percentage points)")
    return int(bool(new))
