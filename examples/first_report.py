# /// script
# requires-python = "==3.12.*"
# dependencies = [
#   "qec-xcheck[distance] @ https://github.com/haonanren888/qec-xcheck/releases/download/v0.5.0/qec_xcheck-0.5.0-py3-none-any.whl#sha256=ab99ce8c6b76cf2d990ba47cbb6cebab1a0638a6b0acadb94d935331b89e36b7",
#   "stim==1.16.0", "pymatching==2.4.0", "numpy==2.2.6",
# ]
# ///
"""Generate a local JSON comparison using the published qec-xcheck wheel."""

import argparse
import hashlib
import json
import sys
from pathlib import Path
from tempfile import NamedTemporaryFile, TemporaryDirectory
from urllib.request import urlopen

from xcheck import regression


EXAMPLES = "https://raw.githubusercontent.com/haonanren888/qec-xcheck/69faffe47c94bc0d0dd0946f117ef294ca9b4182/examples"
FIXTURES = {
    "asymmetric_repetition_d5.stim": "7b33497b24099fae600e1f0b206a031f22a263e1de82b9498bd4f3916cf34c6a",
    "equal_weight.py": "d41a9f5f9d365c3ec42d3aa908793750072e78db6eaeaecee63aa796e76631be",
}


def fetch_example(directory):
    for name, expected in FIXTURES.items():
        with urlopen(f"{EXAMPLES}/{name}", timeout=30) as response:
            data = response.read()
        if hashlib.sha256(data).hexdigest() != expected:
            raise ValueError(f"Released example failed verification: {name}")
        (directory / name).write_bytes(data)
    return directory / "asymmetric_repetition_d5.stim"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("circuit", nargs="?", type=Path, help="your local noisy Stim circuit")
    args = parser.parse_args()
    demo = args.circuit is None
    with TemporaryDirectory() as tmp:
        circuit = fetch_example(Path(tmp)) if demo else args.circuit
        if demo:
            sys.path.insert(0, tmp)
        old = "custom:equal_weight:make" if demo else "pymatching"
        new = "pymatching" if demo else "pymatching-correlated"
        baseline, _ = regression.snapshot(circuit, old, exact_dem_rate=demo)
        candidate, instructions = regression.snapshot(circuit, new, exact_dem_rate=demo)
    added, recovered = regression.compare(baseline, candidate)
    print(f"{candidate['singles_tested']} single DEM faults: {len(added)} newly missed, {len(recovered)} recovered.")
    changes = {}
    for label, indices in (("newly_missed", added), ("recovered", recovered)):
        changes[label] = [{"index": i, "instruction": instructions[i]} for i in indices]
        for i in indices:
            print(f"{label} {i}: {instructions[i]}")
    if demo:
        rates = [s["exact_dem_rate"] for s in (baseline, candidate)]
        print("Exact DEM logical error rate: " + " -> ".join(
            f"{100 * r['numerator'] / r['denominator']:.10g}%" for r in rates))
    report = {"circuit": circuit.name, "baseline": baseline, "candidate": candidate, **changes}
    with NamedTemporaryFile("w", dir=Path.cwd(), prefix="qec-report-", suffix=".json", delete=False) as out:
        json.dump(report, out, indent=2)
        out.write("\n")
    print(f"Report: {out.name}")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, RuntimeError) as exc:
        sys.exit(f"Could not generate report: {exc}")
