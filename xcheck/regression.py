"""Compare the complete sets of single DEM faults missed by two decoder runs."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import sys
from tempfile import NamedTemporaryFile

from xcheck import distance


def snapshot(path, decoder):
    import stim

    raw = path.read_bytes()
    circuit = stim.Circuit(raw.decode("utf-8"))
    dem = circuit.detector_error_model(decompose_errors=True).flattened()
    if not dem.num_observables or not dem.num_errors:
        raise ValueError("comparison requires at least one observable and one DEM error")
    decode, unavailable = distance.load_decoder(decoder, dem)
    if unavailable:
        raise ValueError(unavailable)
    faults = distance.extract_faults(dem)
    predictions = distance._call_decode(decode, faults["syndromes"], faults["n_observables"])
    mask = distance._mismatch(predictions, faults["observables"])
    return {
        "schema": "xcheck-single-faults-v1",
        "circuit_sha256": hashlib.sha256(raw).hexdigest(),
        "dem_sha256": hashlib.sha256(str(dem).encode()).hexdigest(),
        "singles_tested": len(mask),
        "decoder": decoder,
        "versions": distance._library_versions(decoder),
        "missed": mask.nonzero()[0].tolist(),
    }, faults["texts"]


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
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--save-baseline", type=Path)
    group.add_argument("--baseline", type=Path)
    args = parser.parse_args(argv)
    try:
        if args.save_baseline and args.save_baseline.resolve() == args.circuit.resolve():
            raise ValueError("choose a baseline file distinct from the circuit")
        after, texts = snapshot(args.circuit, args.decoder)
        if args.save_baseline:
            save_baseline(args.save_baseline, after)
            print(f"Baseline saved: {len(after['missed'])}/{after['singles_tested']} single faults missed.")
            return 0
        before = json.loads(args.baseline.read_bytes())
        new, fixed = compare(before, after)
    except Exception as exc:
        print(f"Comparison unavailable: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 2
    print(f"{after['singles_tested']} single DEM faults: {len(new)} newly missed, {len(fixed)} recovered.")
    for label, indices in (("NEW", new), ("RECOVERED", fixed)):
        for index in indices:
            print(f"{label} {index}: {texts[index]}")
    return int(bool(new))
