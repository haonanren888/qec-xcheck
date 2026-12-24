"""Finite, X-only syndrome schedule audit. All bit strings use site 0 on the left."""
from __future__ import annotations

import argparse
from hashlib import sha256
import json
import math
from pathlib import Path
import sys
from time import monotonic

from xcheck import __version__

MODEL = "single-pre-x-or-readout/1"
SCHEMA = "xcheck.plan/1"
EXIT = {"PASS": 0, "FAIL": 1, "UNKNOWN": 2}
FIELDS = {"schema", "model", "checks", "x_generators", "schedule"}


def canonical(value):
    return json.dumps(value, ensure_ascii=True, sort_keys=True, separators=(",", ":"),
                      allow_nan=False)


def _unique(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("Duplicate JSON key")
    return obj


def _invalid_number(_):
    raise ValueError("Expected integers")


def _read(path, limit):
    with Path(path).open("rb") as f:
        raw = f.read(limit + 1)
    if len(raw) > limit:
        raise ValueError("File exceeds size limit")
    return json.loads(raw.decode("utf-8"), object_pairs_hook=_unique,
                      parse_float=_invalid_number, parse_constant=_invalid_number)


def _validate(p):
    if type(p) is not dict or (set(p) - {"recovery"}) != FIELDS or p["schema"] != SCHEMA:
        raise ValueError("Missing, extra or unsupported plan fields")
    if p["model"] != MODEL:
        raise ValueError("Unsupported fault model")
    rows, generators, steps = p["checks"], p["x_generators"], p["schedule"]
    if not (type(rows) is list and 1 <= len(rows) <= 64 and type(rows[0]) is str
            and type(generators) is list and len(generators) <= 64):
        raise ValueError("Invalid check or generator list")
    n = len(rows[0])
    if not 1 <= n <= 64 or any(
        type(r) is not str or len(r) != n or set(r) - set("01") or "1" not in r
        for r in rows + generators
    ):
        raise ValueError("Expected nonzero binary rows of the same width, 1 to 64")
    if (type(steps) is not list or not 1 <= len(steps) <= 128
            or any(type(i) is not int for i in steps) or set(steps) != set(range(len(rows)))):
        raise ValueError("Every declared check must be scheduled, using valid indices")
    if any((int(g, 2) & int(h, 2)).bit_count() % 2 for g in generators for h in rows):
        raise ValueError("An X generator changes a declared parity")
    if "recovery" in p:
        table = p["recovery"]
        if type(table) is not dict or any(
            type(k) is not str or len(k) != len(steps) or set(k) - set("01")
            or type(v) is not str or len(v) != n or set(v) - set("01")
            for k, v in table.items()
        ):
            raise ValueError("Invalid recovery table or bit width")
    return n


def _basis(generators):
    pivots = {}
    for row in generators:
        v = int(row, 2)
        while v:
            i = v.bit_length()
            if i not in pivots:
                pivots[i] = v
                break
            v ^= pivots[i]
    return [pivots[i] for i in sorted(pivots, reverse=True)]


def _report(status, reason, plan=None, histories=None, conflicts=None):
    return {"schema": "xcheck.audit/1", "engine": __version__, "status": status,
            "reason": reason, "input": plan,
            "input_sha256": sha256(canonical(plan).encode()).hexdigest() if plan else None,
            "histories": histories or [], "conflicts": conflicts or []}


def evaluate(plan, timeout=5.0):
    """One canonical correction per coset. Distinct cosets are disjoint."""
    start = monotonic()
    try:
        n = _validate(plan)
    except ValueError as exc:
        return _report("UNKNOWN", str(exc))
    if not math.isfinite(timeout) or timeout <= 0:
        return _report("UNKNOWN", "No finite positive time budget", plan)
    steps = plan["schedule"]
    checks = [int(plan["checks"][i], 2) for i in steps]
    basis = _basis(plan["x_generators"])
    def representative(mask):
        for vector in basis:
            mask = min(mask, mask ^ vector)
        return format(mask, f"0{n}b")

    histories, conflicts, seen = [], [], {}
    table = plan.get("recovery")
    for i in range(1 + n + len(steps)):
        data = (1 << (n - i)) if 1 <= i <= n else 0
        read = i - n - 1 if i > n else None
        event = f"X[{i-1}]" if data else ("clean" if read is None else f"read[{read}]")
        ideal = [(h & data).bit_count() % 2 for h in checks]
        observed = "".join(str(b ^ (t == read)) for t, b in enumerate(ideal))
        bits = representative(data)
        histories.append(dict(event=event, data=format(data, f"0{n}b"),
                              ideal="".join(map(str, ideal)), observed=observed,
                              read=read, recovery=bits))
        if table is not None:
            if observed not in table:
                return _report("UNKNOWN", "Recovery missing for a reachable record", plan)
            chosen = table[observed]
            histories[-1].update(proposed=chosen, valid=representative(int(chosen, 2)) == bits)
        j = seen.setdefault(observed, i)
        if bits != histories[j]["recovery"]:
            conflicts.append([j, i])
        if monotonic() - start >= timeout:
            return _report("UNKNOWN", "Enumeration timed out", plan)
    if table is not None and set(table) != set(seen):
        return _report("UNKNOWN", "Recovery domain differs from reachable records", plan)
    if conflicts:
        return _report("FAIL", "Same record, disjoint recovery sets", plan, histories, conflicts)
    if table is not None:
        if any(not h["valid"] for h in histories):
            return _report("FAIL", "Supplied recovery fails on a reachable history", plan, histories)
        return _report("PASS", "Supplied recovery works on every history", plan, histories)
    return _report("PASS", "All reachable records admit a common recovery", plan, histories)


def run(source, verify=None, timeout=5.0):
    try:
        report = evaluate(_read(source, 65536), timeout)
        if verify is not None and canonical(_read(verify, 1048576)) != canonical(report):
            return _report("UNKNOWN", "Replay does not match this input and engine", report["input"])
        return report
    except (OSError, ValueError, RecursionError):
        return _report("UNKNOWN", "Unreadable, invalid or oversized input or evidence")


def main(argv=None):
    parser = argparse.ArgumentParser(prog="qec-xcheck audit-plan",
                                     description="Audit one finite X / readout model.")
    parser.add_argument("plan", type=Path)
    parser.add_argument("--verify", type=Path, help="compare to a previously exported report")
    parser.add_argument("--out", type=Path, help="new or empty output directory")
    parser.add_argument("--timeout", type=float, default=5.0, help="enumeration seconds")
    args = parser.parse_args(argv)
    report = run(args.plan, args.verify, args.timeout)
    payload = json.dumps(report, sort_keys=True, indent=2)
    if args.out:
        from xcheck.plan_page import render
        try:
            args.out.mkdir(parents=True, exist_ok=True)
            if any(args.out.iterdir()):
                raise FileExistsError("choose an empty output directory")
            for filename, content in [("audit.html", render(report)), ("report.json", payload + "\n")]:
                with (args.out / filename).open("x", encoding="utf-8") as f:
                    f.write(content)
        except OSError as exc:
            print(f"Cannot write evidence: {exc}", file=sys.stderr)
            print(canonical(_report("UNKNOWN", "Evidence export failed")))
            return 2
    print(payload)
    return EXIT[report["status"]]
