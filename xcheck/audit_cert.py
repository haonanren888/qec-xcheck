"""Check a physical CSS upper-bound witness, not a distance proof."""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path


def _unique_object(pairs):
    out = {}
    for key, value in pairs:
        if key in out:
            raise ValueError("duplicate JSON key")
        out[key] = value
    return out


def _not_json(token):
    raise ValueError(f"invalid JSON constant: {token}")


def _basis(rows: list[int]) -> list[int]:
    pivots: dict[int, int] = {}
    for row in rows:
        while row:
            bit = row.bit_length()
            if bit not in pivots:
                pivots[bit] = row
                break
            row ^= pivots[bit]
    return list(pivots.values())


def _matrix(rows, n: int, name: str) -> list[int]:
    if type(rows) is not list or any(
        type(row) is not str or len(row) != n or set(row) - {"0", "1"}
        for row in rows
    ):
        raise ValueError(f"{name} must be an array of binary strings of length n")
    return [int(row, 2) for row in rows]


def audit(raw: bytes) -> dict:
    data = json.loads(
        raw.decode("ascii"), object_pairs_hook=_unique_object, parse_constant=_not_json
    )
    required = {"n", "hx", "hz", "side", "support", "weight"}
    if type(data) is not dict or not required <= data.keys() or (
        data.keys() - required - {"reported_exact", "receipt_sha256"}
    ):
        raise ValueError("invalid certificate fields")
    n, side, support, weight = (data[k] for k in ("n", "side", "support", "weight"))
    if type(n) is not int or n < 1 or n > 4096:
        raise ValueError("n must be an integer in [1, 4096]")
    if type(side) is not str or side not in ("X", "Z"):
        raise ValueError("side must be X or Z")
    if type(weight) is not int or weight < 1:
        raise ValueError("weight must be a positive integer")
    if type(support) is not list or any(
        type(i) is not int or not 0 <= i < n for i in support
    ) or len(set(support)) != len(support):
        raise ValueError("support must contain unique zero-based physical indices")
    if "reported_exact" in data and type(data["reported_exact"]) is not bool:
        raise ValueError("reported_exact must be boolean")
    if "receipt_sha256" in data:
        digest = data["receipt_sha256"]
        if type(digest) is not str or len(digest) != 64 or set(digest) - set("0123456789abcdef"):
            raise ValueError("receipt_sha256 must be lowercase hexadecimal SHA-256")
    hx, hz = (_matrix(data[name], n, name) for name in ("hx", "hz"))
    basis_x, basis_z = _basis(hx), _basis(hz)
    if any((x & z).bit_count() % 2 for x in basis_x for z in basis_z):
        raise ValueError("CSS check matrices do not commute")
    own, opposite = (basis_x, basis_z) if side == "X" else (basis_z, basis_x)
    rank_x, rank_z = len(basis_x), len(basis_z)
    witness = sum(1 << (n - 1 - i) for i in support)
    actual_weight = witness.bit_count()
    if actual_weight != weight:
        raise ValueError("reported weight does not equal physical support weight")
    if any((witness & row).bit_count() % 2 for row in opposite):
        raise ValueError("nonzero opposite-check syndrome")
    if len(_basis(own + [witness])) != len(own) + 1:
        raise ValueError("witness belongs to the same-side stabilizer row span")
    return {
        "status": "UPPER",
        "input_sha256": hashlib.sha256(raw).hexdigest(),
        "side": side, "n": n, "rank_x": rank_x, "rank_z": rank_z,
        "k": n - rank_x - rank_z,
        "upper_bound": actual_weight,
        "lower_bound": None,
        "exact": False,
        "lower_proof_checked": False,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="qec-xcheck audit-cert", description=__doc__
    )
    parser.add_argument("input", type=Path, help="ASCII JSON CSS witness")
    args = parser.parse_args(argv)
    try:
        with args.input.open("rb") as stream:
            raw = stream.read(1_000_001)
        if len(raw) > 1_000_000:
            raise ValueError("input exceeds 1000000 bytes")
        result = audit(raw)
    except (OSError, ValueError, RecursionError) as exc:
        print(json.dumps({"status": "INVALID", "reason": str(exc)}), file=sys.stderr)
        return 2
    print(json.dumps(result, sort_keys=True))
    return 0
