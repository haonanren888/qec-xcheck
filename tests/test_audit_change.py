"""Offline regression tests. All sample shots here are synthetic."""
import contextlib
import csv
import io
import itertools
import json
from pathlib import Path
import tempfile
import unittest

from xcheck.__main__ import main
from xcheck.audit_change import _evaluate, run

HERE = Path(__file__).resolve().parents[1]
EXAMPLE = HERE / "examples" / "change"
REF = EXAMPLE / "reference.csv"
GOOD = EXAMPLE / "improved.csv"
BAD = EXAMPLE / "candidate.csv"


class AuditChangeTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir=HERE)
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def write(self, data, name="a.csv"):
        p = self.root / name
        p.write_text(data, encoding="utf-8")
        return p

    def test_cli_opt_in(self):
        for cand, status, code in ((GOOD, "PASS", 0), (BAD, "REPAIR", 1), (self.root / "missing", "UNKNOWN", 2)):
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                result = main(["audit-change", str(REF), str(cand), "--json"])
            report = json.loads(buf.getvalue())
            self.assertEqual((result, report["exit_code"], report["status"]), (code, code, status))
            self.assertEqual(report["schema"], "xcheck.audit-change/1")

    def test_cli_language_and_explicit_pilot_replay(self):
        args = ["audit-change", str(REF), str(GOOD)]

        def invoke(argv, expected_code):
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                try:
                    result = main(argv)
                except SystemExit as exc:
                    result = exc.code
            self.assertEqual(result, expected_code)
            return buf.getvalue()

        for argv, code in [(["audit-change", "--help"], 0), (args, 0),
                           (args + ["--json"], 0), (args + ["--require-expected"], 2)]:
            self.assertNotRegex(invoke(argv, code), r"[\u4e00-\u9fff]")
        dest = self.root / "local"
        self.assertIn("通过", invoke(args + ["--zh", "--out", str(dest)], 0))
        replay = args + ["--verify", str(dest / "report.json"), "--json"]
        zh = json.loads(invoke(replay + ["--zh"], 0))
        en = json.loads(invoke(args + ["--json"], 0))
        self.assertNotEqual(en.pop("reason"), zh.pop("reason"))
        self.assertEqual(en, zh)
        self.assertEqual(json.loads(invoke(replay, 2))["status"], "UNKNOWN")

    def test_positive_changes_not_equivalence(self):
        report = run(REF, GOOD)
        self.assertEqual(report["status"], "PASS")
        self.assertFalse(report["expected_checked"])
        self.assertEqual(report["counts"], dict(old_right=1, old_wrong=1, new_right=2, new_wrong=0,
                                                gained_right=1, lost_right=0, added_wrong=0, removed_wrong=1))
        self.assertEqual(run(REF, GOOD, require_expected=True)["status"], "UNKNOWN")

    def test_repair_then_retest(self):
        dest = self.root / "report"
        report = run(REF, BAD, out=dest)
        self.assertEqual(report["status"], "REPAIR")
        self.assertEqual(report["patch_keys"], 2)
        self.assertEqual((dest / "patch.csv").read_text(), "observation,accept\nA,1\nB,0\n")
        self.assertEqual(run(REF, dest / "repaired.csv")["status"], "PASS")
        self.assertEqual((dest / "repaired.csv").read_text(), GOOD.read_text())
        before = {p.name: p.read_bytes() for p in dest.iterdir()}
        self.assertEqual(run(REF, GOOD, out=dest)["status"], "UNKNOWN")
        self.assertEqual({p.name: p.read_bytes() for p in dest.iterdir()}, before)

    def test_conflict_counts_each_shot(self):
        ref = self.write("id,correct,baseline,observation,expected\na,1,1,K,1\nb,0,0,K,1\nc,0,0,K,1\n")
        cand = self.write("id,accept\nc,1\na,1\nb,1\n", "b.csv")
        result = run(ref, cand, out=self.root / "r")
        self.assertEqual(result["status"], "FAIL")
        self.assertEqual(result["min_added_wrong_if_keep_all"], 2)
        self.assertEqual(result["min_lost_right_if_no_new_wrong"], 1)
        self.assertEqual(result["conflict_examples"][0]["keep_id"], "a")
        self.assertEqual(result["conflict_examples"][0]["reject_id"], "b")
        self.assertFalse((self.root / "r" / "patch.csv").exists())

    def test_equal_counts_wrong_ids_even_with_distinct_observations(self):
        ref = self.write("id,correct,baseline,observation,expected\na,0,1,A,1\nb,0,1,B,0\n")
        cand = self.write("id,accept\nb,1\na,0\n", "b.csv")
        result = run(ref, cand, out=self.root / "r")
        self.assertEqual(result["status"], "MISMATCH")
        self.assertEqual(result["mismatch_ids"], ["a", "b"])
        self.assertEqual(result["inconsistent_count"], 0)
        with (self.root / "r" / "changes.csv").open(newline="") as f:
            self.assertEqual([r["id"] for r in csv.DictReader(f) if r["mismatch"] == "1"], ["a", "b"])

    def test_same_information_must_give_one_decision(self):
        candidate = self.write("id,accept\ns1,1\ns2,0\ns3,0\ns4,0\n")
        report = run(REF, candidate)
        self.assertEqual(report["status"], "MISMATCH")
        self.assertEqual(report["inconsistent_count"], 1)
        self.assertEqual(report["counts"]["added_wrong"] + report["counts"]["lost_right"], 0)

    def test_missing_extra_or_malformed(self):
        for csv_data in ("", "id,accept\n", "id,accept\ns1,1\ns1,0\n", "id,other\ns1,0\n",
                         "id,accept\n ,1\n", "id,accept\ns1,true\n", "id,accept\ns1,0,1\n",
                         'id,accept\n"s1,0\n', "id,id\ns1,1\n", "id,accept\ns1,0\n\n"):
            self.assertEqual(run(REF, self.write(csv_data))["status"], "UNKNOWN")
        mixed = self.write(GOOD.read_text().replace("s1", "other"))
        result = run(REF, mixed, out=self.root / "u")
        self.assertEqual(result["status"], "UNKNOWN")
        self.assertEqual(result["missing_ids"], ["s1"])
        self.assertEqual(result["extra_ids"], ["other"])
        for original, change in [("s1", "s2"), ("1,1,A", "1,1,"), ("1,1,A", "01,1,A")]:
            self.assertEqual(run(self.write(REF.read_text().replace(original, change)), GOOD)["status"], "UNKNOWN")

    def test_companion_respects_quoted_commas(self):
        table = self.write('id,range\ns,"[1,2]"\n')
        self.assertEqual(run(REF, GOOD, check_csv=table)["status"], "PASS")
        self.write('id,range\ns,[1,2]\n')
        report = run(REF, GOOD, check_csv=table)
        self.assertEqual((report["status"], report["decision_status"]), ("UNKNOWN", "PASS"))
        self.assertEqual(report["companion"]["wrong_width"], 1)
        self.assertEqual(report["companion"]["examples"], [{"row": 1, "columns": 3}])
        self.assertEqual(run(REF, BAD, check_csv=table, out=self.root / "r")["status"], "UNKNOWN")
        self.assertFalse((self.root / "r" / "patch.csv").exists())

    def test_replay_binds_both_inputs_and_report(self):
        dest = self.root / "out"
        orig = run(REF, GOOD, out=dest)
        report = dest / "report.json"
        self.assertEqual(run(REF, GOOD, verify=report, reference_sha256=orig["reference_sha256"]), orig)
        self.assertEqual(run(REF, GOOD, reference_sha256="0" * 64)["status"], "UNKNOWN")
        for src in (REF, GOOD):
            data = src.read_text().splitlines()
            other = self.write("\n".join(data[:1] + data[:0:-1]) + "\n")
            pair = (other, GOOD) if src == REF else (REF, other)
            self.assertEqual(run(*pair)["status"], "PASS")
            self.assertEqual(run(*pair, verify=report)["status"], "UNKNOWN")
        for altered in (report.read_text().replace('"shots": 4', '"shots": 3'),
                        '{"status":"PASS",' + report.read_text()[1:], "{}"):
            self.assertEqual(run(REF, GOOD, verify=self.write(altered))["status"], "UNKNOWN")

    def test_bruteforce_three_shots(self):
        # Try all five partitions of three IDs, all old/truth masks and all candidate masks.
        for keys in ("AAA", "ABB", "ABA", "AAB", "ABC"):
            tables = list(itertools.product("01", repeat=len(set(keys))))
            actions = [tuple(t[ord(k) - ord("A")] for k in keys) for t in tables]
            bits = list(itertools.product("01", repeat=3))
            for correct, old in itertools.product(bits, repeat=2):
                ref = {str(i): (correct[i], old[i], keys[i]) for i in range(3)}

                def harms(row):
                    lost = sum(c == b == "1" and a == "0" for c, b, a in zip(correct, old, row))
                    extra = sum(c == b == "0" and a == "1" for c, b, a in zip(correct, old, row))
                    return lost, extra

                costs = [harms(row) for row in actions]
                possible = (0, 0) in costs
                for new in bits:
                    cand = {str(i): (new[i],) for i in range(3)}
                    result, _, _, patch = _evaluate(ref, cand, False)
                    if new not in actions:
                        expected = "MISMATCH"
                    elif harms(new) == (0, 0):
                        expected = "PASS"
                    else:
                        expected = "REPAIR" if possible else "FAIL"
                    self.assertEqual(result["status"], expected)
                    self.assertEqual(result["min_added_wrong_if_keep_all"], min(y for x, y in costs if x == 0))
                    self.assertEqual(result["min_lost_right_if_no_new_wrong"], min(x for x, y in costs if y == 0))
                    if patch:
                        edited = tuple(patch.get(k, v) for k, v in zip(keys, new))
                        self.assertIn(edited, actions)
                        self.assertEqual(harms(edited), (0, 0))


if __name__ == "__main__":
    unittest.main()
