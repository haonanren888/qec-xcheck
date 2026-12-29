# We modified this file for qec-xcheck 0.9.0rc1 to dispatch audit-change.
"""python -m xcheck <check> [options] [input]

Checks:
  known                         known-defect regression table and JSON
  stim-cirq-roundtrip           a Stim circuit file
  cirq-classical-control        a Cirq JSON file, or builtin:8525
  qasm3-roundtrip               an OpenQASM 3 file
  audit-change                  compare paired acceptance decisions and detect conflicts
  audit-plan                    replay a finite measurement / recovery audit
  audit-cert                    physical CSS upper-bound witness check
  audit-schedule                multi-fault Helly schedule joint-recovery check
  distance                      DEM-fault counterexample check (own exit codes)
  paired-shots                  paired decoder comparison
  explain-shot                  inspect and replay one retained shot

cirq-classical-control accepts --oracle. Each of the nested, unrolled,
and JSON simulations is then compared with the independent reference,
not only with the other paths.

Exit status for known, stim-cirq-roundtrip, cirq-classical-control, and
qasm3-roundtrip is 0 when the invariants hold, 1 when they do not, and 2
on a usage or runtime error. For `known`, ERROR takes precedence over FAIL.

`distance` exits 0 for EXHAUSTIVE_NONE, 1 for COUNTEREXAMPLE, 2 on a
usage error or DECODER_OUTPUT_INVALID, 3 for SAMPLED_NONE, and 4 for
UNAVAILABLE or TIMEOUT. A counterexample already found stays exit 1 when
a later weight is not enumerated or when `--timeout` fires. `--help` exits 0.
"""

from __future__ import annotations

import json
import sys

from xcheck.env import ensure_cache_env

_CHECKS = (
    "stim-cirq-roundtrip",
    "cirq-classical-control",
    "qasm3-roundtrip",
)


_USAGE = (
    "usage: python -m xcheck known\n"
    "       python -m xcheck demo\n"
    "       python -m xcheck regression --help\n"
    "       python -m xcheck paired-shots --help\n"
    "       python -m xcheck explain-shot --help\n"
    "       python -m xcheck audit-change reference.csv candidate.csv [--help]\n"
    "       python -m xcheck audit-plan --help\n"
    "       python -m xcheck audit-cert <ascii-json>\n"
    "       python -m xcheck audit-schedule [--html <report.html>] <ascii-json-or-builtin>\n"
    "       python -m xcheck cirq-classical-control [--oracle] <json-or-builtin:8525>\n"
    "       python -m xcheck <stim-cirq-roundtrip|qasm3-roundtrip> <input>\n"
    "       python -m xcheck distance --circuit <stim file> "
    "[--decoder pymatching|pymatching-correlated|tesseract|toy-broken|custom:module:function] "
    "[--max-weight 1|2] [--sample-pairs N] [--max-pairs N] [--timeout SEC] [--json]"
)


def _usage(file=None) -> None:
    print(_USAGE, file=sys.stderr if file is None else file)


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if args and args[0] == "audit-change":
        from xcheck.audit_change import main as change_main

        return change_main(args[1:])
    ensure_cache_env()
    if args[:1] in (["--help"], ["-h"]):
        _usage(sys.stdout)
        return 0
    if args == ["demo"]:
        from xcheck.demo import main as demo_main

        return demo_main()
    if args and args[0] == "regression":
        from xcheck.regression import main as regression_main

        return regression_main(args[1:])
    if args and args[0] == "paired-shots":
        from xcheck.paired_shots import main as paired_main

        return paired_main(args[1:])
    if args and args[0] == "explain-shot":
        from xcheck.explain_shot import main as explain_main
        return explain_main(args[1:])
    if args and args[0] == "audit-plan":
        from xcheck.audit_plan import main as plan_main

        return plan_main(args[1:])
    if args and args[0] == "audit-cert":
        from xcheck.audit_cert import main as audit_main

        return audit_main(args[1:])
    if args and args[0] == "audit-schedule":
        from xcheck.audit_schedule import main as schedule_main

        return schedule_main(args[1:])
    if args and args[0] == "distance":
        from xcheck.distance import main as distance_main

        return distance_main(args[1:])
    if args == ["known"]:
        try:
            from xcheck.known.suite import run_known

            payload = run_known()
        except Exception as exc:
            diagnostic = {
                "check": "known",
                "status": "ERROR",
                "exit_code": 2,
                "error_type": type(exc).__name__,
                "reason": "Could not load or run the known suite.",
            }
            if isinstance(exc, ModuleNotFoundError):
                diagnostic["module"] = exc.name
                diagnostic["reason"] = "Missing module. Check the installed extras."
            print(json.dumps(diagnostic), file=sys.stderr)
            return 2
        print(payload["table"])
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return int(payload["exit_code"])
    use_oracle = False
    if "--oracle" in args:
        use_oracle = True
        args = [item for item in args if item != "--oracle"]
    if len(args) != 2 or args[0] not in _CHECKS:
        _usage()
        return 2
    if use_oracle and args[0] != "cirq-classical-control":
        _usage()
        return 2
    name, path = args
    try:
        if name == "stim-cirq-roundtrip":
            from xcheck.stim_cirq import check_file

            result = check_file(path)
        elif name == "cirq-classical-control":
            from xcheck.cirq_control import check_circuit, check_file

            if path == "builtin:8525":
                from xcheck.known.circuits import circuit_8525

                result = check_circuit(circuit_8525(), path, use_oracle=use_oracle)
            else:
                result = check_file(path, use_oracle=use_oracle)
        else:
            from xcheck.qasm3_rt import check_file

            result = check_file(path)
    except Exception as exc:
        print(f"{type(exc).__name__}: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(result, ensure_ascii=False, indent=2))
    if result["status"] == "pass":
        return 0
    if result["status"] == "mismatch":
        return 1
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
