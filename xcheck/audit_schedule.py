"""Audit CSS syndrome measurement schedules for multi-fault Helly conflicts.

Given a CSS code (hx, hz), a target error side ("X" or "Z"), a fault budget t,
and a batched stabilizer measurement schedule, checks whether every reachable
syndrome report (or a specified target_report) admits a single joint recovery R
such that every compatible fault history (I + D + E <= t) leaves residual
stabilizer-reduced weight at most its internal fault count (D + E).

When joint recovery fails, extracts an inclusion-minimal conflict core of fault
histories, tests all pairwise intersections to expose pairwise false-passes
(Helly order >= 3), and verifies every leave-one-out subset has a valid joint
recovery.
"""

from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import hashlib
from itertools import combinations
import json
from math import comb
from pathlib import Path
import sys


from xcheck import __version__


MAX_INPUT_BYTES = 1_000_000
MAX_QUBITS = 256
MAX_BUDGET = 6
DEFAULT_MAX_STATES = 200_000
EXACT_MIN_COMB_LIMIT = 250_000
MAX_CLASSES = 500_000


class ResourceLimit(ValueError):
    """A valid audit problem that exceeded configured state/class limits."""


def _unique_object(pairs):
    out = {}
    for key, value in pairs:
        if key in out:
            raise ValueError(f"duplicate JSON key: {key}")
        out[key] = value
    return out


def _not_json(token):
    raise ValueError(f"invalid JSON constant: {token}")


def _str_to_mask(row: str) -> int:
    # Coordinate 0 is leftmost character row[0], matching audit_cert.py.
    return sum(1 << i for i, ch in enumerate(row) if ch == "1")


def _mask_to_support(mask: int, n: int) -> list[int]:
    return [i for i in range(n) if (mask >> i) & 1]


def _lsb_mask_to_str(lsb_mask: int, n: int) -> str:
    return "".join("1" if (lsb_mask >> i) & 1 else "0" for i in range(n))


def _parse_matrix(rows, n: int, name: str) -> list[int]:
    if (
        type(rows) is not list
        or not rows
        or any(
            type(row) is not str or len(row) != n or set(row) - {"0", "1"}
            for row in rows
        )
    ):
        raise ValueError(f"{name} must be a non-empty array of binary strings of length n")
    return [_str_to_mask(row) for row in rows]


def _build_pivots(rows: list[int]) -> dict[int, int]:
    pivots: dict[int, int] = {}
    for row in rows:
        x = row
        for piv in sorted(pivots, reverse=True):
            if (x >> piv) & 1:
                x ^= pivots[piv]
        if x:
            new_piv = x.bit_length() - 1
            # Reduce existing pivot rows by new_piv for canonical RREF-like form.
            for piv in list(pivots):
                if (pivots[piv] >> new_piv) & 1:
                    pivots[piv] ^= x
            pivots[new_piv] = x
    return pivots


def _canon(mask: int, pivots: dict[int, int], sorted_pivs: list[int]) -> int:
    x = mask
    for piv in sorted_pivs:
        if (x >> piv) & 1:
            x ^= pivots[piv]
    return x


def _in_span(mask: int, pivots: dict[int, int], sorted_pivs: list[int]) -> bool:
    return _canon(mask, pivots, sorted_pivs) == 0


def builtin_specs() -> dict[str, dict]:
    """Return built-in reproducible schedule audit specifications."""
    # [[7,1,3]] Steane color code: 5-batch [A,B,C,A,B] PASS vs 4-batch [A,B,C,A] FAIL
    steane_a = _lsb_mask_to_str(15, 7)
    steane_b = _lsb_mask_to_str(53, 7)
    steane_c = _lsb_mask_to_str(108, 7)
    steane_h = [steane_a, steane_b, steane_c]

    return {
        "builtin:steane7-5batch-pass": {
            "label": "[[7,1,3]] Steane color code 5-batch [A,B,C,A,B] full schedule",
            "n": 7,
            "hx": steane_h,
            "hz": steane_h,
            "side": "X",
            "budget": 1,
            "batches": [[steane_a], [steane_b], [steane_c], [steane_a], [steane_b]],
        },
        "builtin:steane7-4batch-fail": {
            "label": "[[7,1,3]] Steane color code insufficient 4-batch [A,B,C,A] full schedule",
            "n": 7,
            "hx": steane_h,
            "hz": steane_h,
            "side": "X",
            "budget": 1,
            "batches": [[steane_a], [steane_b], [steane_c], [steane_a]],
        },
    }


def _validate_spec(data: dict) -> dict:
    required = {"n", "hx", "hz", "side", "budget", "batches"}
    optional = {"target_report", "label"}
    if type(data) is not dict or not required <= data.keys() or (data.keys() - required - optional):
        raise ValueError("invalid schedule fields")
    n = data["n"]
    side = data["side"]
    budget = data["budget"]
    if type(n) is not int or not (1 <= n <= MAX_QUBITS):
        raise ValueError(f"n must be an integer in [1, {MAX_QUBITS}]")
    if type(side) is not str or side not in ("X", "Z"):
        raise ValueError("side must be X or Z")
    if type(budget) is not int or not (1 <= budget <= MAX_BUDGET):
        raise ValueError(f"budget must be an integer in [1, {MAX_BUDGET}]")
    if "label" in data and (type(data["label"]) is not str or len(data["label"]) > 200):
        raise ValueError("label must be a string of at most 200 characters")

    hx = _parse_matrix(data["hx"], n, "hx")
    hz = _parse_matrix(data["hz"], n, "hz")
    piv_x = _build_pivots(hx)
    piv_z = _build_pivots(hz)
    if any((rx & rz).bit_count() & 1 for rx in piv_x.values() for rz in piv_z.values()):
        raise ValueError("CSS check matrices do not commute")

    batches_raw = data["batches"]
    if type(batches_raw) is not list or not batches_raw or len(batches_raw) > 128:
        raise ValueError("batches must be a non-empty array of at most 128 batches")

    own_piv, opp_piv = (piv_x, piv_z) if side == "X" else (piv_z, piv_x)
    own_sorted = sorted(own_piv, reverse=True)
    opp_sorted = sorted(opp_piv, reverse=True)

    batches: list[list[int]] = []
    for b_idx, batch in enumerate(batches_raw):
        rows = _parse_matrix(batch, n, f"batches[{b_idx}]")
        if len(rows) > 128:
            raise ValueError(f"batches[{b_idx}] exceeds 128 checks")
        for r_idx, rmask in enumerate(rows):
            if rmask == 0:
                raise ValueError(f"batches[{b_idx}][{r_idx}] must be non-zero")
            if not _in_span(rmask, opp_piv, opp_sorted):
                raise ValueError(
                    f"batches[{b_idx}][{r_idx}] is outside opposite-side stabilizer span"
                )
        batches.append(rows)

    target_report = None
    if "target_report" in data:
        tr = data["target_report"]
        if type(tr) is not list or len(tr) != len(batches):
            raise ValueError("target_report must match batches length")
        parsed_tr: list[int] = []
        for b_idx, (brow, trow) in enumerate(zip(batches, tr)):
            if type(trow) is not list or len(trow) != len(brow) or any(
                type(v) is not int or v not in (0, 1) for v in trow
            ):
                raise ValueError(f"target_report[{b_idx}] must be a 0/1 array matching batch size")
            ymask = sum(v << j for j, v in enumerate(trow))
            parsed_tr.append(ymask)
        target_report = tuple(parsed_tr)

    return {
        "n": n,
        "side": side,
        "budget": budget,
        "label": data.get("label"),
        "rank_x": len(piv_x),
        "rank_z": len(piv_z),
        "k": n - len(piv_x) - len(piv_z),
        "own_piv": own_piv,
        "own_sorted": own_sorted,
        "batches": batches,
        "target_report": target_report,
    }


def _build_quotient_balls(
    n: int, budget: int, own_piv: dict[int, int], own_sorted: list[int]
) -> tuple[list[frozenset[int]], dict[int, int], dict[int, int]]:
    """Build exact quotient balls B_S(0, r) for r = 0..budget via BFS over single-qubit cosets."""
    single_cosets = [_canon(1 << q, own_piv, own_sorted) for q in range(n)]
    min_wt: dict[int, int] = {0: 0}
    rep_mask: dict[int, int] = {0: 0}
    # Layer entries: (coset, pmask, last_q)
    layer: list[tuple[int, int, int]] = [(0, 0, -1)]
    for w in range(1, budget + 1):
        nxt_layer: list[tuple[int, int, int]] = []
        for c0, pm0, last_q in layer:
            for q in range(last_q + 1, n):
                vc = c0 ^ single_cosets[q]
                if vc not in min_wt:
                    if len(min_wt) >= MAX_CLASSES:
                        raise ResourceLimit(f"quotient ball exceeds {MAX_CLASSES} classes")
                    pm1 = pm0 | (1 << q)
                    min_wt[vc] = w
                    rep_mask[vc] = pm1
                    if w < budget:
                        nxt_layer.append((vc, pm1, q))
        layer = nxt_layer
    balls: list[frozenset[int]] = []
    for r in range(budget + 1):
        balls.append(frozenset(c for c, w in min_wt.items() if w <= r))
    return balls, min_wt, rep_mask


def _report_tuple_to_lists(report: tuple[int, ...], batches: list[list[int]]) -> list[list[int]]:
    out = []
    for y, brow in zip(report, batches):
        out.append([(y >> j) & 1 for j in range(len(brow))])
    return out


def _enumerate_histories_for_report(
    n: int,
    budget: int,
    batches: list[list[int]],
    wanted: tuple[int, ...],
    own_piv: dict[int, int],
    own_sorted: list[int],
) -> tuple[str, int, list[dict]]:
    """Deterministically reconstruct feasible physical histories for `wanted`.

    Returns (enumeration_mode, tested_count, histories).
    When direct raw physical multiset enumeration is <= 250,000 candidates, uses
    `raw_physical` mode.
    Otherwise uses exact `quotient_dp` step-by-step reachability over (coset, b_used, f_internal).
    """
    num_batches = len(batches)
    total_meas = sum(len(b) for b in batches)
    num_internal_events = (num_batches + 1) * n + total_meas
    direct_cost = sum(
        comb(n, inp_w) * comb(num_internal_events + int_w - 1, int_w)
        for int_w in range(budget + 1)
        for inp_w in range(budget + 1 - int_w)
    )

    if direct_cost <= 250_000:
        from itertools import combinations_with_replacement

        events = [("data", gap, q) for gap in range(num_batches + 1) for q in range(n)]
        events += [
            ("read", b_idx, j)
            for b_idx, brow in enumerate(batches)
            for j in range(len(brow))
        ]
        histories = []
        tested = 0
        for int_w in range(budget + 1):
            for inp_w in range(budget + 1 - int_w):
                for inp in combinations(range(n), inp_w):
                    inp_mask = 0
                    for q in inp:
                        inp_mask |= 1 << q
                    for ev in combinations_with_replacement(events, int_w):
                        tested += 1
                        flips_by_gap: dict[int, int] = {}
                        read_by_batch: dict[int, int] = {}
                        for item in ev:
                            if item[0] == "read":
                                read_by_batch[item[1]] = read_by_batch.get(item[1], 0) ^ (
                                    1 << item[2]
                                )
                            else:
                                flips_by_gap[item[1]] = flips_by_gap.get(item[1], 0) ^ (
                                    1 << item[2]
                                )
                        state = inp_mask
                        ok = True
                        for b_idx, brow in enumerate(batches):
                            state ^= flips_by_gap.get(b_idx, 0)
                            y = read_by_batch.get(b_idx, 0)
                            for j, rmask in enumerate(brow):
                                if (state & rmask).bit_count() & 1:
                                    y ^= 1 << j
                            if y != wanted[b_idx]:
                                ok = False
                                break
                        if not ok:
                            continue
                        state ^= flips_by_gap.get(num_batches, 0)
                        histories.append(
                            {
                                "incoming": list(inp),
                                "events": [list(e) for e in ev],
                                "terminal_mask": state,
                                "coset": _canon(state, own_piv, own_sorted),
                                "input_faults": inp_w,
                                "internal_faults": int_w,
                            }
                        )
        return "raw_physical", tested, histories

    # Larger instances: exact step-by-step quotient DP over Pareto-pruned (coset, b_used, f_internal)
    single_cosets = [_canon(1 << q, own_piv, own_sorted) for q in range(n)]

    def _matches_batch_syndrome(coset_val: int, brow: list[int], target_y: int) -> bool:
        for j, rmask in enumerate(brow):
            if (((coset_val & rmask).bit_count() & 1) != ((target_y >> j) & 1)):
                return False
        return True

    def _pareto_prune_dp(
        dp_map: dict[tuple[int, int, int], tuple[tuple[int, ...], tuple[tuple, ...], int]]
    ) -> dict[tuple[int, int, int], tuple[tuple[int, ...], tuple[tuple, ...], int]]:
        by_c: dict[int, list[tuple[int, int]]] = defaultdict(list)
        for c, b, f in dp_map:
            by_c[c].append((b, f))
        out: dict[tuple[int, int, int], tuple[tuple[int, ...], tuple[tuple, ...], int]] = {}
        for c, pts in by_c.items():
            pts.sort()
            min_f = 999
            for b, f in pts:
                if f < min_f:
                    min_f = f
                    out[(c, b, f)] = dp_map[(c, b, f)]
        return out

    cur_dp: dict[tuple[int, int, int], tuple[tuple[int, ...], tuple[tuple, ...], int]] = {
        (0, 0, 0): ((), (), 0)
    }
    layers0: list[list[tuple[int, int, int]]] = [[] for _ in range(budget + 1)]
    layers0[0].append((0, 0, 0))
    brow0, wy0 = batches[0], wanted[0]
    tested = 1
    for b0 in range(budget):
        nb = b0 + 1
        must_match_b0 = nb == budget
        for key0 in layers0[b0]:
            inp0, ev0, st0 = cur_dp[key0]
            c0 = key0[0]
            start_q = (inp0[-1] + 1) if inp0 else 0
            for q in range(start_q, n):
                tested += 1
                vc = c0 ^ single_cosets[q]
                if must_match_b0 and not _matches_batch_syndrome(vc, brow0, wy0):
                    continue
                k1 = (vc, nb, 0)
                if k1 not in cur_dp:
                    cur_dp[k1] = (inp0 + (q,), ev0, st0 ^ (1 << q))
                    if nb < budget:
                        layers0[nb].append(k1)

    for b_idx, brow in enumerate(batches):
        w_y = wanted[b_idx]
        if b_idx > 0:
            nxt_gap: dict[
                tuple[int, int, int], tuple[tuple[int, ...], tuple[tuple, ...], int, int]
            ] = {}
            gap_layers: list[list[tuple[int, int, int]]] = [[] for _ in range(budget + 1)]
            for key, (inp0, ev0, st0) in cur_dp.items():
                nxt_gap[key] = (inp0, ev0, st0, -1)
                if key[1] < budget:
                    gap_layers[key[1]].append(key)
            for b0 in range(budget):
                nb = b0 + 1
                must_match = nb == budget
                for c0, _, f0 in gap_layers[b0]:
                    inp0, ev0, st0, last_q = nxt_gap[(c0, b0, f0)]
                    nf = f0 + 1
                    for q in range(last_q + 1, n):
                        tested += 1
                        vc = c0 ^ single_cosets[q]
                        if must_match and not _matches_batch_syndrome(vc, brow, w_y):
                            continue
                        k1 = (vc, nb, nf)
                        if k1 not in nxt_gap:
                            nxt_gap[k1] = (
                                inp0,
                                ev0 + (("data", b_idx, q),),
                                st0 ^ (1 << q),
                                q,
                            )
                            if nb < budget:
                                gap_layers[nb].append(k1)
            cur_dp = _pareto_prune_dp({k: (v[0], v[1], v[2]) for k, v in nxt_gap.items()})

        after_read: dict[tuple[int, int, int], tuple[tuple[int, ...], tuple[tuple, ...], int]] = {}
        for (c0, b0, f0), (inp0, ev0, st0) in cur_dp.items():
            tested += 1
            actual_y = 0
            for j, rmask in enumerate(brow):
                if (c0 & rmask).bit_count() & 1:
                    actual_y |= 1 << j
            diff = actual_y ^ w_y
            dr = diff.bit_count()
            if b0 + dr <= budget:
                add_r = tuple(("read", b_idx, j) for j in range(len(brow)) if (diff >> j) & 1)
                k2 = (c0, b0 + dr, f0 + dr)
                if k2 not in after_read:
                    after_read[k2] = (inp0, ev0 + add_r, st0)
        cur_dp = _pareto_prune_dp(after_read)

    histories = []
    for (c, b_tot, f_int), (inp_l, ev_l, st_m) in sorted(cur_dp.items()):
        histories.append(
            {
                "incoming": list(inp_l),
                "events": [list(e) for e in ev_l],
                "terminal_mask": st_m,
                "coset": c,
                "input_faults": b_tot - f_int,
                "internal_faults": f_int,
            }
        )
    return "quotient_dp", tested, histories


def _intersect_history_balls(
    hists: list[dict], balls: list[frozenset[int]]
) -> tuple[dict, set[int]]:
    """Intersect quotient balls B_S(h['coset'], h['internal_faults']) anchored at smallest radius."""
    anchor = min(hists, key=lambda h: h["internal_faults"])
    c0, f0 = anchor["coset"], anchor["internal_faults"]
    cand = {c0 ^ r for r in balls[f0]}
    for h in hists:
        if h is anchor:
            continue
        ch, fh = h["coset"], h["internal_faults"]
        bf = balls[fh]
        cand = {x for x in cand if (x ^ ch) in bf}
        if not cand:
            break
    return anchor, cand


def _analyze_conflict_for_histories(
    n: int,
    histories: list[dict],
    balls: list[frozenset[int]],
    rep_mask: dict[int, int],
    own_piv: dict[int, int],
    own_sorted: list[int],
) -> dict:
    """Given all histories producing one report, either verify joint recovery or extract
    an independently verified minimal Helly conflict core."""
    if not histories:
        raise ValueError("target_report is unreachable within the stated fault budget")

    # Fast memory-safe path when max quotient ball size exceeds 4,096 (avoids giant frozenset copies):
    if len(balls[-1]) > 4096:
        min_by_c: dict[int, dict] = {}
        for h in histories:
            c = h["coset"]
            if c not in min_by_c or h["internal_faults"] < min_by_c[c]["internal_faults"]:
                min_by_c[c] = h
        rep_history_for_set = list(min_by_c.values())
        anchor_h0, full_meet = _intersect_history_balls(rep_history_for_set, balls)
        if full_meet:
            c0, z0 = anchor_h0["coset"], anchor_h0["terminal_mask"]
            best_coset = min(
                full_meet,
                key=lambda c: ((z0 ^ rep_mask[c ^ c0]).bit_count(), z0 ^ rep_mask[c ^ c0]),
            )
            rec_phys = z0 ^ rep_mask[best_coset ^ c0]
            for h in rep_history_for_set:
                diff_c = _canon(h["terminal_mask"] ^ rec_phys, own_piv, own_sorted)
                if diff_c not in balls[h["internal_faults"]]:
                    raise RuntimeError("internal consistency check failed on joint recovery")
            return {
                "recoverable": True,
                "matching_histories": len(histories),
                "distinct_constraint_balls": len(rep_history_for_set),
                "valid_recovery_cosets": len(full_meet),
                "recovery_support": _mask_to_support(rec_phys, n),
            }
        # Greedy + leave-one-out inclusion-minimal core using implicit ball membership
        ordered = sorted(rep_history_for_set, key=lambda h: h["internal_faults"])
        cur = {ordered[0]["coset"] ^ r for r in balls[ordered[0]["internal_faults"]]}
        core_hists = [ordered[0]]
        for h in ordered[1:]:
            bf = balls[h["internal_faults"]]
            ch = h["coset"]
            nxt = {x for x in cur if (x ^ ch) in bf}
            if len(nxt) < len(cur):
                core_hists.append(h)
                cur = nxt
                if not cur:
                    break
        for pos in range(len(core_hists) - 1, -1, -1):
            trial = core_hists[:pos] + core_hists[pos + 1 :]
            if trial and not _intersect_history_balls(trial, balls)[1]:
                core_hists = trial
        m_sets = len(rep_history_for_set)
        minimum_size_exact = len(core_hists) == 2
        order_stats: dict[str, dict] = {}
        k_core = len(core_hists)
        total_pairs = k_core * (k_core - 1) // 2
        compat_pairs = sum(
            1
            for a, b in combinations(range(k_core), 2)
            if bool(_intersect_history_balls([core_hists[a], core_hists[b]], balls)[1])
        )
    else:
        unique_sets: dict[frozenset[int], int] = {}
        rep_history_for_set = []
        set_index_per_hist: list[int] = []
        for h in histories:
            allowed = frozenset(h["coset"] ^ r for r in balls[h["internal_faults"]])
            if allowed not in unique_sets:
                unique_sets[allowed] = len(unique_sets)
                rep_history_for_set.append(h)
            set_index_per_hist.append(unique_sets[allowed])

        sets_list = list(unique_sets.keys())
        mult = Counter(set_index_per_hist)

        full_meet = set(sets_list[0])
        for s in sets_list[1:]:
            full_meet &= s
            if not full_meet:
                break

        if full_meet:
            h0 = rep_history_for_set[0]
            c0 = h0["coset"]
            z0 = h0["terminal_mask"]
            best_coset = min(
                full_meet,
                key=lambda c: ((z0 ^ rep_mask[c ^ c0]).bit_count(), z0 ^ rep_mask[c ^ c0]),
            )
            rec_phys = z0 ^ rep_mask[best_coset ^ c0]
            for h in rep_history_for_set:
                diff_c = _canon(h["terminal_mask"] ^ rec_phys, own_piv, own_sorted)
                if diff_c not in balls[h["internal_faults"]]:
                    raise RuntimeError("internal consistency check failed on joint recovery")
            return {
                "recoverable": True,
                "matching_histories": len(histories),
                "distinct_constraint_balls": len(sets_list),
                "valid_recovery_cosets": len(full_meet),
                "recovery_support": _mask_to_support(rec_phys, n),
            }

        m_sets = len(sets_list)
        chosen_indices: list[int] | None = None
        minimum_size_exact = False
        order_stats = {}

        for k in range(2, m_sets + 1):
            n_comb = comb(m_sets, k)
            if n_comb > EXACT_MIN_COMB_LIMIT:
                break
            empty_cnt = 0
            raw_empty = 0
            first_hit = None
            for sub in combinations(range(m_sets), k):
                meet = sets_list[sub[0]].intersection(*(sets_list[j] for j in sub[1:]))
                if not meet:
                    empty_cnt += 1
                    p = 1
                    for j in sub:
                        p *= mult[j]
                    raw_empty += p
                    if first_hit is None:
                        first_hit = list(sub)
            order_stats[str(k)] = {
                "distinct_ball_subsets": n_comb,
                "empty_intersections": empty_cnt,
                "physical_history_subsets": comb(len(histories), k),
                "physical_empty_intersections": raw_empty,
            }
            if first_hit is not None:
                chosen_indices = first_hit
                minimum_size_exact = True
                break

        if chosen_indices is None:
            order = sorted(range(m_sets), key=lambda idx: len(sets_list[idx]))
            cur_s = set(sets_list[order[0]])
            core = [order[0]]
            for idx in order[1:]:
                nxt_s = cur_s & sets_list[idx]
                if len(nxt_s) < len(cur_s):
                    core.append(idx)
                    cur_s = nxt_s
                    if not cur_s:
                        break
            assert not cur_s
            for pos in range(len(core) - 1, -1, -1):
                trial = core[:pos] + core[pos + 1 :]
                if trial and not sets_list[trial[0]].intersection(*(sets_list[j] for j in trial[1:])):
                    core = trial
            chosen_indices = core
            minimum_size_exact = len(core) == 2

        core_hists = [rep_history_for_set[idx] for idx in chosen_indices]
        core_balls = [sets_list[idx] for idx in chosen_indices]
        k_core = len(core_hists)
        total_pairs = k_core * (k_core - 1) // 2
        compat_pairs = sum(
            1 for a, b in combinations(range(k_core), 2) if bool(core_balls[a] & core_balls[b])
        )

    # 2. Leave-one-out physical recovery verification (proves strict inclusion minimality!)
    leave_one_out = []
    for omit_i in range(k_core):
        kept_hists = [core_hists[i] for i in range(k_core) if i != omit_i]
        hk0, opts = _intersect_history_balls(kept_hists, balls)
        if not opts:
            raise RuntimeError("conflict core failed inclusion-minimality check")
        ck0, zk0 = hk0["coset"], hk0["terminal_mask"]
        best_c = min(
            opts,
            key=lambda c: ((zk0 ^ rep_mask[c ^ ck0]).bit_count(), zk0 ^ rep_mask[c ^ ck0]),
        )
        rec_phys = zk0 ^ rep_mask[best_c ^ ck0]
        residual_weights = []
        for i, h in enumerate(core_hists):
            diff_c = _canon(h["terminal_mask"] ^ rec_phys, own_piv, own_sorted)
            # Determine exact stabilizer-reduced weight of diff_c if <= budget, else > internal_faults
            in_ball = diff_c in balls[h["internal_faults"]]
            if (i != omit_i and not in_ball) or (i == omit_i and in_ball):
                raise RuntimeError("leave-one-out physical recovery verification failed")
            # Find exact reduced weight if in balls[-1], else None (strictly > budget)
            exact_rw = next(
                (r for r in range(len(balls)) if diff_c in balls[r]),
                None,
            )
            residual_weights.append(exact_rw)
        leave_one_out.append(
            {
                "omitted_history": omit_i + 1,
                "recovery_support": _mask_to_support(rec_phys, n),
                "valid_coset_options": len(opts),
                "residual_reduced_weights": residual_weights,
            }
        )

    # 3. Anchor-ball exhaustive rejection check (independent physical verification of impossibility!)
    anchor_idx = min(range(k_core), key=lambda i: (core_hists[i]["internal_faults"], i))
    anchor_h = core_hists[anchor_idx]
    anchor_r = anchor_h["internal_faults"]
    anchor_rejections = []
    for offset_c in sorted(balls[anchor_r]):
        cand_phys = anchor_h["terminal_mask"] ^ rep_mask[offset_c]
        rej_by = None
        for j, h in enumerate(core_hists):
            diff_c = _canon(h["terminal_mask"] ^ cand_phys, own_piv, own_sorted)
            if diff_c not in balls[h["internal_faults"]]:
                rej_by = j + 1
                break
        if rej_by is None:
            raise RuntimeError("anchor-ball physical rejection check found an unexpected recovery")
        anchor_rejections.append(
            {
                "candidate_support": _mask_to_support(cand_phys, n),
                "rejected_by_history": rej_by,
            }
        )

    formatted_witness = []
    for idx, h in enumerate(core_hists, 1):
        formatted_witness.append(
            {
                "id": idx,
                "incoming_flips": h["incoming"],
                "events": h["events"],
                "terminal_support": _mask_to_support(h["terminal_mask"], n),
                "input_faults": h["input_faults"],
                "internal_faults": h["internal_faults"],
            }
        )

    return {
        "recoverable": False,
        "matching_histories": len(histories),
        "distinct_constraint_balls": m_sets,
        "helly_core_size": k_core,
        "minimum_size_exact": minimum_size_exact,
        "inclusion_minimal_verified": True,
        "pairwise_compatible_pairs": compat_pairs,
        "pairwise_total_pairs": total_pairs,
        "pairwise_blind_spot": (k_core >= 3 and compat_pairs == total_pairs),
        "order_statistics": order_stats,
        "witness_histories": formatted_witness,
        "leave_one_out": leave_one_out,
        "anchor_history_id": anchor_idx + 1,
        "anchor_candidates_checked": len(anchor_rejections),
    }


def _full_schedule_audit(
    spec: dict,
    balls: list[frozenset[int]],
    max_states: int,
) -> tuple[int, tuple[int, ...] | None]:
    """Exhaustively traverse all reachable syndrome reports across batches 0..B-1.

    Returns (reachable_reports_count, first_failing_report_or_None).
    """
    n = spec["n"]
    budget = spec["budget"]
    batches = spec["batches"]
    own_piv = spec["own_piv"]
    own_sorted = spec["own_sorted"]

    single_cosets = [_canon(1 << q, own_piv, own_sorted) for q in range(n)]

    def expand_data(belief: tuple[tuple[int, int, int], ...], internal: bool):
        best: dict[tuple[int, int], int] = {}
        by_b: list[list[tuple[int, int]]] = [[] for _ in range(budget + 1)]
        for c, b, f in belief:
            if b < best.get((c, f), 999):
                best[(c, f)] = b
                by_b[b].append((c, f))
        for b in range(budget):
            for c, f in by_b[b]:
                if best.get((c, f), 999) < b:
                    continue
                nb = b + 1
                nf = f + (1 if internal else 0)
                for sc in single_cosets:
                    vc = c ^ sc
                    if nb < best.get((vc, nf), 999):
                        best[(vc, nf)] = nb
                        by_b[nb].append((vc, nf))
        # Dominance pruning: for identical coset c, (b1, f1) dominates (b2, f2) iff b1<=b2 and f1<=f2
        by_c: dict[int, list[tuple[int, int]]] = defaultdict(list)
        for (c, f), b in best.items():
            by_c[c].append((b, f))
        out = []
        for c in sorted(by_c):
            pts = sorted(by_c[c])
            min_f = 999
            for b, f in pts:
                if f < min_f:
                    min_f = f
                    out.append((c, b, f))
        return tuple(out)

    def has_common_rec(belief: tuple[tuple[int, int, int], ...]) -> bool:
        c0, _, f0 = belief[0]
        cand = {c0 ^ r for r in balls[f0]}
        for c, _, f in belief[1:]:
            bf = balls[f]
            cand = {x for x in cand if (x ^ c) in bf}
            if not cand:
                return False
        return True

    # BFS over batches tracking one canonical report prefix per distinct belief state,
    # while counting total reachable report leaves!
    # State map: belief -> (example_report_prefix, multiplicity_of_reports)
    cur_states: dict[tuple[tuple[int, int, int], ...], tuple[tuple[int, ...], int]] = {
        ((0, 0, 0),): ((), 1)
    }

    for b_idx, brow in enumerate(batches):
        m_b = len(brow)
        if m_b > 14:
            raise ValueError(
                f"batch {b_idx} has {m_b} checks (> 14); supply target_report for single-report audit"
            )
        nxt_states: dict[tuple[tuple[int, int, int], ...], tuple[tuple[int, ...], int]] = {}
        for bel, (rep_pref, count_rep) in cur_states.items():
            exp_bel = expand_data(bel, internal=(b_idx > 0))
            by_y: dict[int, list[tuple[int, int, int]]] = defaultdict(list)
            for c, b, f in exp_bel:
                # Note: opposite-side checks commute with own stabilizers, so c (canonical coset rep)
                # has identical check syndrome to every element in its coset!
                y0 = 0
                for j, rmask in enumerate(brow):
                    if (c & rmask).bit_count() & 1:
                        y0 |= 1 << j
                rem = budget - b
                # Enumerate all readout flips of weight dr <= rem on m_b bits
                for dr in range(min(rem, m_b) + 1):
                    for flip_bits in combinations(range(m_b), dr):
                        y = y0
                        for jb in flip_bits:
                            y ^= 1 << jb
                        by_y[y].append((c, b + dr, f + dr))

            for y in sorted(by_y):
                by_c: dict[int, list[tuple[int, int]]] = defaultdict(list)
                for c, b, f in by_y[y]:
                    by_c[c].append((b, f))
                pruned = []
                for c in sorted(by_c):
                    min_f = 999
                    for b, f in sorted(by_c[c]):
                        if f < min_f:
                            min_f = f
                            pruned.append((c, b, f))
                b_next = tuple(pruned)
                new_rep = rep_pref + (y,)
                if b_idx == len(batches) - 1 and not has_common_rec(b_next):
                    # Found failing report deterministically! Still compute count? Return immediately!
                    return sum(v[1] for v in nxt_states.values()) + 1, new_rep
                if b_next in nxt_states:
                    ex_r, old_cnt = nxt_states[b_next]
                    nxt_states[b_next] = (min(ex_r, new_rep), old_cnt + count_rep)
                else:
                    nxt_states[b_next] = (new_rep, count_rep)
                if len(nxt_states) > max_states:
                    raise ResourceLimit(
                        f"belief state count exceeded max_states={max_states}; raise --max-states or specify target_report"
                    )
        cur_states = nxt_states

    total_reports = sum(cnt for _, cnt in cur_states.values())
    return total_reports, None


def render_schedule_html(result: dict) -> str:
    """Render a self-contained, CSP-locked offline HTML report for a schedule audit."""
    payload_json = json.dumps(result, ensure_ascii=False, separators=(",", ":")).replace(
        "</", "<\\/"
    )
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'">
<title>qec-xcheck · Helly Schedule Audit</title>
<style>
*{{box-sizing:border-box}}
body{{margin:0 auto;padding:28px 4%;max-width:1080px;font:15px/1.6 -apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif;color:#142830;background:#f6f7f4}}
header{{display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;border-bottom:1px solid #c5d1ce;padding-bottom:10px;color:#415e64;font-size:13px}}
h1{{font-size:clamp(24px,3.4vw,34px);margin:18px 0 6px}}
.badge{{display:inline-block;padding:4px 11px;border-radius:5px;font-weight:700;font-size:13px}}
.pass{{background:#d9efe6;color:#0e5a3f;border:1px solid #8ac7ae}}
.fail{{background:#fce3da;color:#932f14;border:1px solid #e4a38d}}
.card{{background:#fff;border:1px solid #d8e0dd;border-radius:8px;padding:16px 20px;margin:16px 0}}
.grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(180px,1fr));gap:12px;margin:12px 0}}
.metric{{background:#f0f4f2;padding:10px 14px;border-radius:6px}}
.metric small{{display:block;color:#4d676c;font-size:12px}}
.metric b{{font-size:20px}}
.history-scroll{{max-width:100%;overflow-x:auto}}
table{{width:100%;border-collapse:collapse;font-size:14px;margin-top:8px}}
th,td{{text-align:left;padding:8px 10px;border-bottom:1px solid #e6ecea;vertical-align:top}}
th{{background:#f2f5f4;color:#334e54}}
button{{font:inherit;padding:6px 12px;border-radius:5px;border:1px solid #6b8581;background:#fff;color:#142830;cursor:pointer;margin:0 6px 6px 0}}
button.active{{background:#173740;color:#fff;border-color:#173740}}
code{{font-family:ui-monospace,SFMono-Regular,Menlo,monospace;background:#eef2f0;padding:2px 5px;border-radius:4px;font-size:13px}}
footer{{margin-top:24px;padding-top:12px;border-top:1px solid #c5d1ce;color:#51686d;font-size:12px}}
</style>
</head>
<body>
<header><b>qec-xcheck v{__version__} · Multi-Fault Helly Schedule Auditor</b><span id="sha"></span></header>
<h1 id="title"></h1>
<div id="verdict"></div>
<div class="grid" id="metrics"></div>
<div id="conflict-view"></div>
<footer>Offline deterministic audit report · CSP default-src 'none' · Stabilizer quotient &amp; physical anchor-ball cross-verified.</footer>
<script>
const D = {payload_json};
const el = id => document.getElementById(id);
el("sha").textContent = "SHA-256: " + (D.input_sha256 ? D.input_sha256.slice(0, 16) + "…" : "builtin");
el("title").textContent = D.label || ("CSS [[" + D.n + ", " + D.k + "]] " + D.side + "-error schedule audit");
const isConflict = D.status === "HELLY_CONFLICT";
el("verdict").innerHTML = '<span class="badge ' + (isConflict ? 'fail' : 'pass') + '">' + D.status + '</span> ' +
  (isConflict
    ? (D.conflict.pairwise_blind_spot
        ? 'Pairwise checks FALSE-PASS (' + D.conflict.pairwise_compatible_pairs + '/' + D.conflict.pairwise_total_pairs + ' pairs compatible), yet ' + D.conflict.helly_core_size + '-way joint recovery is EMPTY.'
        : 'Minimal ' + D.conflict.helly_core_size + '-history conflict core prevents joint fault-tolerant recovery.')
    : 'All ' + (D.reachable_reports ?? 1) + ' checked report(s) admit a verified joint recovery within budget t=' + D.budget + '.');

const mItems = [
  ["Physical Qubits / Logical k", D.n + " / " + D.k],
  ["Target Side / Fault Budget t", D.side + " / " + D.budget],
  ["Batches / Total Checks", D.num_batches + " / " + D.total_measurements],
  [isConflict ? "Minimal Helly Core Order" : "Full Schedule Checked",
   isConflict ? (D.conflict.helly_core_size + (D.conflict.minimum_size_exact ? " (exact min)" : " (minimal)")) : String(D.full_schedule_checked)]
];
el("metrics").innerHTML = mItems.map(([k, v]) => '<div class="metric"><small>' + k + '</small><b>' + v + '</b></div>').join("");

if (isConflict) {{
  const C = D.conflict;
  let html = '<div class="card"><h2>Minimal Conflict Core (' + C.helly_core_size + ' Fault Histories Sharing One Report)</h2>';
  html += '<p>Observed batch report: <code>' + JSON.stringify(D.failing_report) + '</code> · Matching feasible histories: <b>' + C.matching_histories + '</b> (' + C.distinct_constraint_balls + ' distinct quotient recovery balls).</p>';
  html += '<div class="history-scroll" role="region" aria-label="Fault histories" tabindex="0"><table><thead><tr><th>#</th><th>Input Flips (I)</th><th>Internal Events (D, E)</th><th>Terminal Support</th><th>Allowed Radius</th></tr></thead><tbody>';
  for (const h of C.witness_histories) {{
    const evTxt = h.events.length ? h.events.map(e => e[0] === "read" ? ("read(b" + e[1] + ",m" + e[2] + ")") : ("flip(gap" + e[1] + ",q" + e[2] + ")")).join(", ") : "none";
    html += '<tr><td><b>H' + h.id + '</b></td><td><code>[' + h.incoming_flips.join(",") + ']</code> (I=' + h.input_faults + ')</td><td><code>' + evTxt + '</code></td><td><code>[' + h.terminal_support.join(",") + ']</code></td><td>&le; ' + h.internal_faults + '</td></tr>';
  }}
  html += '</tbody></table></div></div>';
  html += '<div class="card"><h2>Interactive Leave-One-Out Minimality Proof</h2><p>Click any history below to drop it from the core and inspect the verified joint recovery for the remaining ' + (C.helly_core_size - 1) + ' histories:</p><div id="btns"></div><div id="loo-detail"></div></div>';
  el("conflict-view").innerHTML = html;
  let sel = 0;
  function renderLoo() {{
    el("btns").innerHTML = C.leave_one_out.map((item, idx) =>
      '<button class="' + (idx === sel ? 'active' : '') + '" data-i="' + idx + '">Drop H' + item.omitted_history + '</button>'
    ).join("") + '<button class="' + (sel === -1 ? 'active' : '') + '" data-i="-1">Keep All ' + C.helly_core_size + ' (Empty Intersection)</button>';
    for (const b of el("btns").querySelectorAll("button")) {{
      b.onclick = () => {{ sel = Number(b.dataset.i); renderLoo(); }};
    }}
    if (sel === -1) {{
      el("loo-detail").innerHTML = '<p style="color:#932f14;font-weight:600">All ' + C.anchor_candidates_checked + ' candidate cosets in anchor ball H' + C.anchor_history_id + ' are rejected. Joint recovery count = 0.</p>';
    }} else {{
      const L = C.leave_one_out[sel];
      const rows = C.witness_histories.map((h, i) => {{
        const rw = L.residual_reduced_weights[i];
        const ok = i !== (L.omitted_history - 1);
        return 'H' + h.id + ': residual_wt=' + (rw === null ? ('>' + D.budget) : rw) + ' (limit ' + h.internal_faults + ') ' + (ok ? 'PASS' : 'VIOLATED');
      }}).join(' · ');
      el("loo-detail").innerHTML = '<p>Joint recovery support: <code>[' + L.recovery_support.join(", ") + ']</code> (' + L.valid_coset_options + ' valid coset(s))<br><small>' + rows + '</small></p>';
    }}
  }}
  renderLoo();
}}
</script>
</body>
</html>
"""


def audit_schedule_data(data: dict, input_sha256: str | None, max_states: int = DEFAULT_MAX_STATES) -> dict:
    if type(max_states) is not int or max_states <= 0:
        raise ValueError("max_states must be positive")
    spec = _validate_spec(data)
    n = spec["n"]
    budget = spec["budget"]
    batches = spec["batches"]
    own_piv = spec["own_piv"]
    own_sorted = spec["own_sorted"]

    balls, _, rep_mask = _build_quotient_balls(n, budget, own_piv, own_sorted)
    base = {
        "input_sha256": input_sha256,
        "label": spec["label"],
        "side": spec["side"],
        "n": n,
        "rank_x": spec["rank_x"],
        "rank_z": spec["rank_z"],
        "k": spec["k"],
        "budget": budget,
        "num_batches": len(batches),
        "total_measurements": sum(len(b) for b in batches),
    }

    if spec["target_report"] is not None:
        enum_mode, tested, histories = _enumerate_histories_for_report(
            n, budget, batches, spec["target_report"], own_piv, own_sorted
        )
        analysis = _analyze_conflict_for_histories(
            n, histories, balls, rep_mask, own_piv, own_sorted
        )
        if analysis["recoverable"]:
            return {
                **base,
                "status": "TARGET_REPORT_RECOVERABLE",
                "full_schedule_checked": False,
                "enumeration_mode": enum_mode,
                "target_report": _report_tuple_to_lists(spec["target_report"], batches),
                "histories_tested": tested,
                "resolution": analysis,
            }
        return {
            **base,
            "status": "HELLY_CONFLICT",
            "full_schedule_checked": False,
            "enumeration_mode": enum_mode,
            "failing_report": _report_tuple_to_lists(spec["target_report"], batches),
            "histories_tested": tested,
            "conflict": analysis,
        }

    # Full schedule audit across all reachable reports!
    reachable_reports, failing_rep = _full_schedule_audit(spec, balls, max_states=max_states)
    if failing_rep is None:
        return {
            **base,
            "status": "EXACT_FT_PASS",
            "full_schedule_checked": True,
            "reachable_reports": reachable_reports,
        }

    enum_mode, tested, histories = _enumerate_histories_for_report(
        n, budget, batches, failing_rep, own_piv, own_sorted
    )
    analysis = _analyze_conflict_for_histories(
        n, histories, balls, rep_mask, own_piv, own_sorted
    )
    if analysis["recoverable"]:
        raise RuntimeError("internal mismatch between forward belief audit and witness solver")
    return {
        **base,
        "status": "HELLY_CONFLICT",
        "full_schedule_checked": True,
        "enumeration_mode": enum_mode,
        "reachable_reports_before_halt": reachable_reports,
        "failing_report": _report_tuple_to_lists(failing_rep, batches),
        "histories_tested": tested,
        "conflict": analysis,
    }


def audit_schedule_raw(raw: bytes, max_states: int = DEFAULT_MAX_STATES) -> dict:
    data = json.loads(
        raw.decode("ascii"), object_pairs_hook=_unique_object, parse_constant=_not_json
    )
    digest = hashlib.sha256(raw).hexdigest()
    return audit_schedule_data(data, input_sha256=digest, max_states=max_states)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="qec-xcheck audit-schedule",
        description="Audit a CSS measurement schedule for multi-fault Helly conflicts.",
    )
    parser.add_argument(
        "input",
        nargs="?",
        help="ASCII JSON schedule file, or builtin:<name> (see --list-builtins)",
    )
    parser.add_argument(
        "--list-builtins",
        action="store_true",
        help="List built-in reproducible schedule audit cases and exit 0",
    )
    parser.add_argument(
        "--max-states",
        type=int,
        default=DEFAULT_MAX_STATES,
        help=f"Maximum distinct belief states during full schedule audit (default {DEFAULT_MAX_STATES})",
    )
    parser.add_argument(
        "--html",
        type=Path,
        default=None,
        help="Write a self-contained offline HTML report to a new file path (never overwrites)",
    )
    args = parser.parse_args(argv)

    builtins = builtin_specs()
    if args.list_builtins:
        listing = {name: spec["label"] for name, spec in sorted(builtins.items())}
        print(json.dumps(listing, indent=2, sort_keys=True))
        return 0

    if not args.input:
        print(
            json.dumps({"status": "INVALID", "reason": "input path or builtin:<name> is required"}),
            file=sys.stderr,
        )
        return 2
    if args.max_states < 1:
        print(
            json.dumps({"status": "INVALID", "reason": "max-states must be positive"}),
            file=sys.stderr,
        )
        return 2
    if args.html is not None and args.html.exists():
        print(
            json.dumps({"status": "INVALID", "reason": f"refusing to overwrite existing file: {args.html}"}),
            file=sys.stderr,
        )
        return 2

    try:
        if args.input in builtins:
            raw_canon = json.dumps(builtins[args.input], sort_keys=True).encode("ascii")
            result = audit_schedule_data(
                builtins[args.input],
                input_sha256=hashlib.sha256(raw_canon).hexdigest(),
                max_states=args.max_states,
            )
        elif args.input.startswith("builtin:"):
            raise ValueError(f"unknown builtin schedule: {args.input}")
        else:
            in_path = Path(args.input)
            with in_path.open("rb") as stream:
                raw = stream.read(MAX_INPUT_BYTES + 1)
            if len(raw) > MAX_INPUT_BYTES:
                raise ValueError(f"input exceeds {MAX_INPUT_BYTES} bytes")
            result = audit_schedule_raw(raw, max_states=args.max_states)

        if args.html is not None:
            html_text = render_schedule_html(result)
            with args.html.open("x", encoding="utf-8") as out_f:
                out_f.write(html_text)
            result["html_report"] = str(args.html)
    except ResourceLimit as exc:
        print(json.dumps({"status": "UNKNOWN", "reason": str(exc)}), file=sys.stderr)
        return 2
    except (OSError, ValueError, RecursionError) as exc:
        print(json.dumps({"status": "INVALID", "reason": str(exc)}), file=sys.stderr)
        return 2

    print(json.dumps(result, sort_keys=True))
    if result["status"] == "HELLY_CONFLICT":
        return 1
    if result["status"] == "EXACT_FT_PASS":
        return 0
    # TARGET_REPORT_RECOVERABLE: single report passed, not a full schedule guarantee -> exit 3 (like SAMPLED_NONE)
    return 3
