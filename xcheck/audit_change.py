"""Offline, ID-paired regression check for deterministic accept/reject changes.

The reference supplies scoring truth, the baseline result and the observation
available to the candidate. An independent expected decision can also be supplied.
The gate is empirical: no lost correct acceptances, no new incorrect acceptances.
"""
from __future__ import annotations

import argparse
import csv
from dataclasses import dataclass
from hashlib import sha256
import io
import json
from pathlib import Path

from xcheck import __version__

SCHEMA = "xcheck.audit-change/1"
LIMIT = 100_000
MAX_BYTES = 16 * 1024 * 1024
SAMPLE = 6
REF = ["id", "correct", "baseline", "observation"]
CAND = ["id", "accept"]
ZH_VERDICTS = {
    "PASS": "通过本批记录的改版检查",
    "REPAIR": "暂不通过，可改筛选表后重验",
    "FAIL": "不通过，只靠这些输入改筛选表也无法达标",
    "MISMATCH": "不通过，逐条结果或可见信息不一致",
    "UNKNOWN": "证据不足，暂不判定",
}
VERDICTS = {
    "PASS": (0, "Passed for this batch"),
    "REPAIR": (1, "Revise the decision table and retest"),
    "FAIL": (1, "No table on the supplied observations meets both requirements"),
    "MISMATCH": (1, "Decisions disagree with the specification or the allowed inputs"),
    "UNKNOWN": (2, "Insufficient evidence"),
}


class EvidenceError(ValueError):
    pass


def _require(ok, message):
    if not ok:
        raise EvidenceError(message)


def _read(path, role, cap=MAX_BYTES):
    path = Path(path)
    _require(path.is_file(), f"{role} is missing or is not a regular file")
    with path.open("rb") as f:
        raw = f.read(cap + 1)
    _require(len(raw) <= cap, f"{role} exceeds the file size limit")
    return raw


def _csv(raw, role):
    reader = csv.reader(io.StringIO(raw.decode("utf-8-sig"), newline=""), strict=True)
    fields = next(reader, None)
    _require(fields and all(s and s.isprintable() and s == s.strip() for s in fields)
             and len(set(fields)) == len(fields), f"{role} has missing, repeated or malformed column names")
    return fields, reader


def _token(s):
    return 0 < len(s) <= 256 and s.isprintable() and s.strip() == s


def _rows(raw, role, schemas):
    fields, reader = _csv(raw, role)
    _require(fields in schemas, f"{role} has incorrect columns or order. Expected {','.join(schemas[0])}")
    rows = {}
    for n, row in enumerate(reader, 1):
        _require(n <= LIMIT, f"{role} exceeds {LIMIT} rows")
        _require(len(row) == len(fields), f"{role} row {n} has the wrong number of columns")
        sid = row[0]
        _require(_token(sid) and sid not in rows, f"{role} row {n} has an invalid or duplicate id")
        for name, value in zip(fields[1:], row[1:]):
            if name == "observation":
                _require(_token(value), f"{role} row {n} has an empty or invalid observation")
            else:
                _require(value in ("0", "1"), f"{role} row {n} requires 0 or 1 for {name}")
        rows[sid] = tuple(row[1:])
    _require(rows, f"{role} has no records")
    return fields, rows


def _csv_shape(raw):
    fields, reader = _csv(raw, "Companion table")
    bad, samples, total = 0, [], 0
    for total, row in enumerate(reader, 1):
        _require(total <= LIMIT, "Companion table exceeds the row limit")
        if len(row) != len(fields):
            bad += 1
            if len(samples) < SAMPLE:
                samples.append({"row": total, "columns": len(row)})
    _require(total, "Companion table has no records")
    return {"rows": total, "columns": len(fields), "wrong_width": bad, "examples": samples,
            "sha256": sha256(raw).hexdigest()}


@dataclass(slots=True)
class Group:
    keep: int = 0
    reject: int = 0
    first_keep: str = ""
    first_reject: str = ""
    first_yes: str = ""
    first_no: str = ""

    def add(self, sid, correct, old, new):
        if correct and old:
            self.keep += 1
            self.first_keep = self.first_keep or sid
        if not correct and not old:
            self.reject += 1
            self.first_reject = self.first_reject or sid
        if new:
            self.first_yes = self.first_yes or sid
        else:
            self.first_no = self.first_no or sid

    @property
    def conflict(self):
        return self.keep > 0 and self.reject > 0

    @property
    def inconsistent(self):
        return bool(self.first_yes and self.first_no)


def _result(status, reason, **extra):
    return {"schema": SCHEMA, "check": "audit-change", "engine": __version__, "status": status,
            "exit_code": VERDICTS[status][0], "reason": reason, **extra}


def _evaluate(ref, cand, has_target, *, zh=False):
    missing, extra = ref.keys() - cand.keys(), cand.keys() - ref.keys()
    if missing or extra:
        return _result("UNKNOWN", (f"两表编号未对齐，缺 {len(missing)} 条，多 {len(extra)} 条" if zh else
                                   f"ID sets differ. Missing {len(missing)}, extra {len(extra)}"),
                       missing_ids=sorted(missing)[:SAMPLE], extra_ids=sorted(extra)[:SAMPLE]), [], [], {}
    changes = []
    groups = {}
    mismatches = []
    totals = dict(old_right=0, old_wrong=0, new_right=0, new_wrong=0,
                  gained_right=0, lost_right=0, added_wrong=0, removed_wrong=0)
    for sid in sorted(ref):
        row = ref[sid]
        correct, old, new = row[0] == "1", row[1] == "1", cand[sid][0] == "1"
        obs = row[2]
        if obs not in groups:
            groups[obs] = Group()
        groups[obs].add(sid, correct, old, new)
        if old:
            totals["old_right" if correct else "old_wrong"] += 1
        if new:
            totals["new_right" if correct else "new_wrong"] += 1
        kind = "unchanged"
        if old != new:
            if correct:
                kind = "gained_right" if new else "lost_right"
            else:
                kind = "added_wrong" if new else "removed_wrong"
            totals[kind] += 1
        discrepancy = has_target and cand[sid][0] != row[3]
        if discrepancy:
            mismatches.append(sid)
        if old != new or discrepancy:
            changes.append((sid, obs, int(correct), int(old), int(new),
                            row[3] if has_target else "", kind, int(discrepancy)))
    conflicts = []
    inconsistent = []
    fixes = {}
    for obs, g in groups.items():
        if g.inconsistent:
            inconsistent.append(dict(observation=obs, accepts=g.first_yes, rejects=g.first_no))
        if g.conflict:
            conflicts.append(dict(observation=obs, keep_id=g.first_keep, reject_id=g.first_reject,
                                  protected_right=g.keep, forbidden_wrong=g.reject))
        elif g.keep and g.first_no:
            fixes[obs] = "1"
        elif g.reject and g.first_yes:
            fixes[obs] = "0"
    if mismatches or inconsistent:
        status = "MISMATCH"
        reason = ("先核对逐条实现与可见字段，再决定是否改规则" if zh else
                  "Check the implementation and observation keys for the affected IDs")
    elif conflicts:
        status = "FAIL"
        reason = ("同一观测既有必须放行又有必须拒绝的记录" if zh else
                  "The same observation requires both acceptance and rejection")
    elif fixes:
        status = "REPAIR"
        reason = ("存在满足要求的筛选表，修订结果已按全部记录复算" if zh else
                  "An alternative decision table was checked against every record")
    else:
        status = "PASS"
        reason = ("旧版放对的全部保留，没有新增错放" if zh else
                  "All previous correct accepts retained and no new incorrect accepts")
    if status == "REPAIR":
        for sid, (truth, old, obs, *_) in ref.items():
            action = fixes.get(obs, cand[sid][0])
            if old == truth:
                _require(action == old, "Rechecking the proposed table failed")
    else:
        fixes = {}
    info = _result(status, reason, shots=len(ref), observation_count=len(groups), counts=totals,
                   expected_checked=has_target, mismatch_count=len(mismatches),
                   mismatch_ids=mismatches[:SAMPLE], inconsistent_count=len(inconsistent),
                   inconsistent_examples=inconsistent[:SAMPLE], conflict_count=len(conflicts),
                   conflict_examples=conflicts[:SAMPLE], patch_keys=len(fixes),
                   min_added_wrong_if_keep_all=sum(g.reject for g in groups.values() if g.conflict),
                   min_lost_right_if_no_new_wrong=sum(g.keep for g in groups.values() if g.conflict))
    return info, changes, conflicts, fixes


def _write_csv(path, fields, rows):
    with path.open("x", encoding="utf-8", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(fields)
        writer.writerows(rows)


def _export(out, payload, changes, conflicts, fixes, ref, cand):
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    _require(not any(out.iterdir()), "Output directory must be new or empty")
    _write_csv(out / "changes.csv",
               ["id", "observation", "correct", "baseline", "accept", "expected", "change", "mismatch"],
               changes)
    columns = ["observation", "keep_id", "reject_id", "protected_right", "forbidden_wrong"]
    _write_csv(out / "conflicts.csv", columns, ([c[k] for k in columns] for c in conflicts))
    if fixes and payload["status"] == "REPAIR":
        _write_csv(out / "patch.csv", ["observation", "accept"], sorted(fixes.items()))
        _write_csv(out / "repaired.csv", CAND,
                   ((sid, fixes.get(ref[sid][2], cand[sid][0])) for sid in sorted(ref)))
    with (out / "report.json").open("x", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2, sort_keys=True)
        f.write("\n")


def _unique(pairs):
    obj = dict(pairs)
    _require(len(obj) == len(pairs), "Duplicate key in replay report")
    return obj


def run(reference, candidate, *, check_csv=None, reference_sha256=None,
        require_expected=False, verify=None, out=None, zh=False):
    """Compare two CSV files. Bad or incomplete data cannot produce a pass."""
    try:
        base = _read(reference, "Reference")
        base_sha = sha256(base).hexdigest()
        _require(reference_sha256 is None or reference_sha256 == base_sha, "Reference digest does not match the pinned digest")
        fields, ref = _rows(base, "Reference", [REF, REF + ["expected"]])
        has_target = "expected" in fields
        _require(has_target or not require_expected, "Missing independent expected column")
        raw = _read(candidate, "Candidate")
        _, cand = _rows(raw, "Candidate", [CAND])
        payload, changes, conflicts, fixes = _evaluate(ref, cand, has_target, zh=zh)
        payload["reference_sha256"] = base_sha
        payload["candidate_sha256"] = sha256(raw).hexdigest()
        if check_csv is not None:
            table = _csv_shape(_read(check_csv, "Companion table"))
            payload["companion"] = table
            payload["decision_status"] = payload["status"]
            if table["wrong_width"]:
                payload["status"] = "UNKNOWN"
                payload["exit_code"] = 2
                example = table["examples"][0]
                if zh:
                    payload["reason"] = (f"附表有 {table['wrong_width']} 行列数不符，"
                                         f"表头 {table['columns']} 列，第 {example['row']} 条有 {example['columns']} 列")
                else:
                    payload["reason"] = (f"Companion table has {table['wrong_width']} wrong-width rows. "
                                         f"Header has {table['columns']} columns, row {example['row']} "
                                         f"has {example['columns']}")
                payload["patch_keys"] = 0
        if verify is not None:
            original = json.loads(_read(verify, "Replay report", 1024 * 1024).decode("utf-8"),
                                  object_pairs_hook=_unique)
            _require(json.dumps(original, sort_keys=True) == json.dumps(payload, sort_keys=True),
                     "Replay differs from the report. Check the inputs and options, including --zh")
        if out is not None:
            _export(out, payload, changes, conflicts, fixes, ref, cand)
        return payload
    except EvidenceError as exc:
        return _result("UNKNOWN", str(exc))
    except (OSError, csv.Error, ValueError, RecursionError):
        return _result("UNKNOWN", "I/O error or malformed CSV, UTF-8 or replay report")


# Internal boundary candidate. Keep the v1 comparison payload byte-compatible.
def _axes(report, pin):
    relative = rows = observed = "UNKNOWN"
    if "counts" in report:
        n = report["counts"]
        relative = "FAIL" if n["lost_right"] or n["added_wrong"] else "PASS"
        observed = "FAIL" if report["inconsistent_count"] else "PASS"
        rows = ("NOT_CHECKED" if not report["expected_checked"] else
                "FAIL" if report["mismatch_count"] else "PASS")
    binding = ("UNPINNED" if pin is None else
               "BOUND" if pin == report.get("reference_sha256") else "UNVERIFIED")
    return dict(relative=relative, per_row=rows, consistency=observed, reference_binding=binding)


def _source(path, pin, report):
    """Check a separately trusted run record. Never infer origin from CSV contents."""
    if path is None or pin is None:
        return {"state": "UNBOUND"}
    try:
        raw = _read(path, "Run record", 16384)
        actual = sha256(raw).hexdigest()
        if pin != actual:
            return {"state": "DIGEST_MISMATCH", "sha256": actual}
        record = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique)
        digests = ("input_sha256", "reference_sha256", "candidate_sha256")
        _require(isinstance(record, dict) and
                 set(record) == {"schema", "kind", "implementation", *digests} and
                 record["schema"] == "xcheck.audit-source/1" and
                 record["kind"] == "implementation-run" and
                 isinstance(record["implementation"], str) and _token(record["implementation"]),
                 "Invalid run record")
        for key in digests:
            value = record[key]
            _require(isinstance(value, str) and len(value) == 64 and
                     all(c in "0123456789abcdef" for c in value), "Invalid digest")
        if any(record[k] != report.get(k) for k in ("reference_sha256", "candidate_sha256")):
            return {"state": "UNVERIFIED", "sha256": actual}
        return {"state": "RECORD_BOUND", "sha256": actual,
                "implementation": record["implementation"], "input_sha256": record["input_sha256"]}
    except (OSError, ValueError, RecursionError):
        return {"state": "INVALID"}


def _strict(report, pin, source_record, source_sha256, verify_strict):
    axes = _axes(report, pin)
    source = _source(source_record, source_sha256, report)
    status, code = "UNKNOWN", 2
    if (axes["reference_binding"] == "BOUND" and source["state"] == "RECORD_BOUND"
            and report.get("expected_checked") is True):
        if (report["status"] == "PASS" and report["exit_code"] == 0
                and axes["relative"] == axes["consistency"] == axes["per_row"] == "PASS"
                and report["conflict_count"] == 0):
            status, code = "PASS", 0
        elif report["status"] in ("REPAIR", "MISMATCH", "FAIL"):
            status, code = report["status"], 1
    result = dict(schema="xcheck.audit-boundary/1", engine=__version__, scope="recorded-batch",
                  status=status, exit_code=code, strict="ALLOW" if code == 0 else "DENY",
                  source=source, comparison=report, **axes)
    if verify_strict is not None:
        try:
            raw = _read(verify_strict, "Boundary report", 1024 * 1024)
            saved = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique)
            _require(json.dumps(saved, sort_keys=True) == json.dumps(result, sort_keys=True),
                     "Boundary replay differs")
        except (OSError, ValueError, RecursionError):
            result.update(status="UNKNOWN", exit_code=2, strict="DENY", replay="UNVERIFIED")
    return result


def _headline(report, pin, strict, zh):
    axes = _axes(report, pin)
    source = strict["source"]["state"] if strict else "UNBOUND"
    gate = strict["strict"] if strict else "NOT_REQUESTED"
    status = strict["status"] if strict else report["status"]
    relative, rows = axes["relative"], axes["per_row"]
    observed, binding = axes["consistency"], axes["reference_binding"]
    if zh:
        labels = {"PASS": "通过", "FAIL": "未通过", "UNKNOWN": "未知",
                  "NOT_CHECKED": "未核实装", "BOUND": "已绑定", "UNPINNED": "未锁定",
                  "UNVERIFIED": "未核实", "UNBOUND": "未绑定", "INVALID": "无效",
                  "DIGEST_MISMATCH": "摘要不符", "RECORD_BOUND": "已绑定记录",
                  "ALLOW": "仅本批通过", "DENY": "拒放", "NOT_REQUESTED": "未申请，未放行"}
        return (f"{'严格核验' if strict else '比较'} {status} | 相对回归={labels[relative]} | "
                f"同观测={labels[observed]} | 逐行预期={labels[rows]} | "
                f"来源={labels[source]} | 基准={labels[binding]} | 严格实装={labels[gate]}")
    return (f"{'Strict check' if strict else 'Comparison'} {status} | relative={relative} | "
            f"consistency={observed} | per-row={rows} | source={source} | "
            f"reference={binding} | strict={gate}")


def _describe_zh(report, out, headline):
    lines = [headline, report["reason"]]
    if "companion" in report:
        shape = report["companion"]
        lines.append(f"单看筛选规则为 {report['decision_status']}。附表只查列数，"
                     f"共 {shape['rows']} 行，异常 {shape['wrong_width']} 行。")
    if "counts" not in report:
        return "\n".join(lines)
    n = report["counts"]
    lines.extend([
        f"同一批 {report['shots']:,} 条。放对 {n['old_right']:,} → {n['new_right']:,}，"
        f"错放 {n['old_wrong']:,} → {n['new_wrong']:,}。",
        f"新增正确 {n['gained_right']:,}，丢掉原正确 {n['lost_right']:,}，"
        f"新增错放 {n['added_wrong']:,}，挡住旧错 {n['removed_wrong']:,}。"
    ])
    if report["expected_checked"]:
        lines.append(f"与独立预期不符 {report['mismatch_count']} 条" +
                     ("，例如 " + "、".join(report["mismatch_ids"]) if report["mismatch_ids"] else "") + "。")
    else:
        lines.append("未提供 expected，仅核相对旧版的变化及同观测一致性。")
    if report["inconsistent_count"]:
        lines.append(f"同样的可见信息作出不同决定的组数为 {report['inconsistent_count']}。")
    if report["conflict_count"]:
        pair = report["conflict_examples"][0]
        lines.append(f"按所列信息保住全部旧正确，至少新增错放 {report['min_added_wrong_if_keep_all']:,} 条。"
                     f"例如 {pair['keep_id']} 应放行，{pair['reject_id']} 应拒绝。")
    if report.get("patch_keys"):
        lines.append(f"需修改 {report['patch_keys']} 个观测组。"
                     + ("改法见 patch.csv。" if out else "用 --out 新目录 导出改法。"))
    return "\n".join(lines)


def describe(report, out=None, *, zh=False, pin=None, strict=None):
    headline = _headline(report, pin, strict, zh)
    if strict and strict.get("replay"):
        headline += " | 重放未核实" if zh else " | replay=UNVERIFIED"
    if zh:
        return _describe_zh(report, out, headline)
    lines = [headline, report["reason"]]
    if "companion" in report:
        table = report["companion"]
        lines.append(f"Filter verdict {report['decision_status']}. Checked column counts only, "
                     f"{table['wrong_width']} of {table['rows']} rows malformed.")
    if "counts" not in report:
        return "\n".join(lines)
    n = report["counts"]
    lines.extend([
        f"{report['shots']:,} shots. Correct accepts {n['old_right']:,} -> {n['new_right']:,}, "
        f"incorrect accepts {n['old_wrong']:,} -> {n['new_wrong']:,}.",
        f"Correct gained {n['gained_right']:,}, lost {n['lost_right']:,}. "
        f"Incorrect added {n['added_wrong']:,}, removed {n['removed_wrong']:,}."
    ])
    if report["expected_checked"]:
        examples = ", ".join(report["mismatch_ids"])
        lines.append(f"Per-shot mismatches {report['mismatch_count']}"
                     + (f" ({examples})" if examples else "") + ".")
    else:
        lines.append("No expected column. Only relative changes and observation consistency checked.")
    if report["inconsistent_count"]:
        lines.append(f"Observations with inconsistent decisions {report['inconsistent_count']}.")
    if report["conflict_count"]:
        pair = report["conflict_examples"][0]
        lines.append(f"Keeping all previous correct accepts forces at least "
                     f"{report['min_added_wrong_if_keep_all']:,} new incorrect accepts. "
                     f"Example pair requires keeping {pair['keep_id']} and rejecting {pair['reject_id']}.")
    if report.get("patch_keys"):
        lines.append(f"Change {report['patch_keys']} observation keys. "
                     + ("See patch.csv." if out else "Use --out DIR to export the patch."))
    return "\n".join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(prog="qec-xcheck audit-change",
                                     description="Check paired shots for lost correct or new incorrect accepts.")
    parser.add_argument("reference", help="CSV with id,correct,baseline,observation[,expected]")
    parser.add_argument("candidate", help="CSV with id,accept")
    parser.add_argument("--check-csv", metavar="FILE", help="check a companion CSV header and row widths")
    parser.add_argument("--reference-sha256", metavar="HEX", help="require a previously pinned reference digest")
    parser.add_argument("--require-expected", action="store_true", help="require independent expected decisions")
    parser.add_argument("--out", metavar="DIR", help="export to a new or empty directory")
    parser.add_argument("--verify", metavar="REPORT", help="compare all report fields and file digests")
    parser.add_argument("--json", action="store_true", help="print v1 comparison JSON or, with --strict, a boundary report")
    parser.add_argument("--zh", action="store_true", help="use Chinese verdicts for local review and replay")
    parser.add_argument("--strict", action="store_true",
                        help="require per-row agreement plus independent reference and run record pins")
    parser.add_argument("--source-record", metavar="FILE", help="trusted implementation-run record (strict)")
    parser.add_argument("--source-sha256", metavar="HEX", help="independent pin of the run record (strict)")
    parser.add_argument("--verify-strict", metavar="REPORT", help="replay a strict JSON report (strict)")
    options = vars(parser.parse_args(argv))
    want_json = options.pop("json")
    strict_mode = options.pop("strict")
    evidence = {k: options.pop(k) for k in ("source_record", "source_sha256", "verify_strict")}
    if not strict_mode and any(v is not None for v in evidence.values()):
        parser.error("run records and --verify-strict require --strict")
    if strict_mode and options["out"] is not None:
        parser.error("--out is for comparison exports. Save --strict --json separately")
    report = run(**options)
    pin, zh = options["reference_sha256"], options["zh"]
    boundary = _strict(report, pin, **evidence) if strict_mode else None
    result = boundary or report
    if want_json:
        print(json.dumps(result, ensure_ascii=not zh, sort_keys=True))
    else:
        print(describe(report, options["out"], zh=zh, pin=pin, strict=boundary))
    return result["exit_code"]
