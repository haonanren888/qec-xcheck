"""Run the published single-fault example from an installed wheel."""

from importlib.resources import as_file, files

from xcheck.distance import check_path


def main() -> int:
    circuit = files("xcheck").joinpath("data", "rotated_memory_z_d3_r3.stim")
    codes = []
    with as_file(circuit) as path:
        for decoder in ("pymatching", "pymatching-correlated"):
            result = check_path(str(path), decoder, max_weight=1)
            code = result["exit_code"]
            codes.append(code)
            if code not in (0, 1):
                print(f"{decoder}: {result['status']} ({result['message']})")
                return code
            print(f"{decoder}: {result['single_failures']}/{result['singles_tested']} "
                  f"single DEM faults missed ({result['status']})")
            for example in result["counterexamples"][:1]:
                print(f"  First counterexample: fault {example['index']}, {example['dem']}")
    if 1 in codes:
        print("Exit 1: a decoder counterexample was found on this circuit.")
        return 1
    print("Exit 0: neither decoder missed an enumerated single fault on this circuit.")
    return 0
