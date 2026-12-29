# Optional acceptance-rule audit

This revision describes the offline 0.9.0rc1 candidate. It compares two deterministic filters on the same scored records. Python 3.10 or later is required.

## Offline entry after independent approval

Use a fresh private environment without system packages. Obtain the exact wheel name and SHA-256 from an independent reviewer before installation. The wheel must be `qec_xcheck-0.9.0rc1-py3-none-any.whl`. The actual digest is pending. Stop until both the build and its identity have been approved for this check.

For an authorized install, the local requirements file must contain only a relative path to that wheel and `--hash=sha256:` followed by its previously registered digest. Require hashes, no index, no dependencies, no cache and no bytecode compilation. Use an empty directory outside all checkouts for the commands below. Clear Python path overrides and disable user packages and bytecode writes. The script and the interpreter must both come from the approved environment. Verify the installed script, interpreter, package root, dispatcher and audit module against a separate allowlist. A version string alone cannot establish their origin.

Set `ENV_ROOT` to the absolute approved environment path and `CHANGE_DATA` to the absolute path of the matching `examples/change` source files. The expected results below describe the contract. This candidate has not been run.

```sh
"${ENV_ROOT:?}/bin/qec-xcheck" audit-change "${CHANGE_DATA:?}/reference.csv" "${CHANGE_DATA:?}/improved.csv" --json
"${ENV_ROOT:?}/bin/python" -IB -m xcheck audit-change "${CHANGE_DATA:?}/reference.csv" "${CHANGE_DATA:?}/candidate.csv" --json
```

The first example should return PASS/0. The second should return REPAIR/1. Both use a four-column reference. A swap can preserve aggregate counts. Neither result grants approval. Never derive expected decisions from an export. A proposed repair still needs an independent specification.

## Strict check of a recorded batch

Obtain a reference pin from an independent proposal register. Obtain a separate
run-record pin from a trusted runner that generated the actual decisions on the
frozen input. Keep both pins outside the submitted files. For example, supply
the two previously recorded digests as REF_PIN and RUN_PIN.

```bash
"${ENV_ROOT:?}/bin/python" -IB -m xcheck audit-change reference.csv decisions.csv --strict \
  --reference-sha256 "$REF_PIN" --source-record run.json --source-sha256 "$RUN_PIN" \
  --json > boundary.json
```

The run record is a UTF-8 JSON object up to 16 KiB with exactly these fields.
Use a stable implementation revision or build identifier (1 to 256 printable
characters, no surrounding spaces). Replace all placeholders with registered
values. SHA-256 values are 64 lowercase hex digits over the original file bytes.

```json
{
  "schema": "xcheck.audit-source/1",
  "kind": "implementation-run",
  "implementation": "<build-id>",
  "input_sha256": "<frozen-input-digest>",
  "reference_sha256": "<approved-reference-digest>",
  "candidate_sha256": "<actual-decision-export-digest>"
}
```

Only consume a fresh exit 0 with schema `xcheck.audit-boundary/1`, status `PASS`
and `strict=ALLOW`. The scope is this recorded batch. `relative` covers only the two
loss constraints. `consistency` checks equal observations. `per_row` checks expected
bits by ID. `reference_binding=BOUND` requires the separate reference pin.
`source.state=RECORD_BOUND` means the pinned run record names these two exact files.
The checker does not execute the implementation, inspect the original input,
authenticate the runner or establish that the expectations were independently
derived. Require those guarantees upstream. A self-issued record or a table
exported by `--out` cannot provide them. Without a trusted source, stop at comparison.

Use `--strict --verify-strict boundary.json` with the same evidence, pins and language
to compare all strict report fields after fresh computation. A failed replay produces
UNKNOWN/2. A rejection with complete evidence exits 1. Missing or unverifiable
evidence exits 2. Both deny approval. `comparison` is the embedded original report,
whose PASS or `decision_status` alone never suffices. Save strict JSON separately.
`--out` remains comparison-only. `--verify` checks only a v1 comparison, even when
combined with a new strict check. The comparison schema remains `xcheck.audit-change/1`. Replay checks all fields, including `engine`. A saved 0.8.0 report cannot validate a 0.9.0rc1 run. Keep its original bytes and version. Expect UNKNOWN/2 on a cross-version replay.

## Inputs

Use UTF-8 CSV with headers in the exact order shown. A leading UTF-8 BOM and standard CSV quoting are supported. Each file is limited to 16 MiB and 100,000 data rows. IDs and observation keys are printable strings of 1 to 256 characters without surrounding spaces. Use a stable ID scoped to a known data release and shot. The ID sets must be equal and nonempty with no duplicates. Row order may differ.

The trusted reference has five columns. The last column can be omitted for a relative comparison.

```csv
id,correct,baseline,observation,expected
s1,1,1,A,1
s2,1,0,A,1
s3,0,0,B,0
s4,0,1,B,0
```

* `correct` is an independent 0/1 score for the record, including previously rejected records. Changing the filter must leave this score meaningful.
* `baseline` indicates whether the old filter accepted the record.
* `observation` identifies everything the new rule is allowed to see. Equal keys require equal decisions. Encode tuples without ambiguity. Omit IDs, grading labels, hidden measurements and any answer known only after the decision. Missing fields can create spurious conflicts. Leaking fields can hide real conflicts.
* `expected` is an independently computed decision under the **proposed** specification. Use `--require-expected` for implementation checks. Without it and without this column, some row swaps can be undetectable. Never copy this column from the candidate.

Use `id,accept` for the candidate. The value is the actual new decision, 1 for accept and 0 for reject. Use exact 0 or 1 for every binary column.

```csv
id,accept
s4,0
s1,1
s2,1
s3,0
```

Keep the scoring method, input release and visibility contract fixed. Version the reference separately whenever these or the expected rule change. Supply its independently recorded lowercase SHA-256 with `--reference-sha256 HEX` to detect accidental changes, including rows removed from both inputs. A matching ID cannot establish data provenance on its own.

## Reading the result

The chosen policy protects every old correct acceptance and prohibits every new incorrect acceptance. More correct acceptances cannot compensate for new wrong ones under this policy. Existing errors may remain. Requiring zero absolute error or optimizing a weighted trade-off would be different policies.

| Result | Exit | Meaning |
|---|---:|---|
| PASS | 0 | All requested checks hold for the given records. |
| MISMATCH | 1 | The candidate disagrees with an expected decision or gives different answers for identical inputs. Recheck the implementation and observation definition first. |
| FAIL | 1 | No deterministic table on these observation keys can meet both requirements. |
| REPAIR | 1 | The candidate violates a requirement. A table satisfying both exists and has been checked against every input. |
| UNKNOWN | 2 | Missing, malformed, inconsistent or unverifiable evidence, or an export error. Do not approve. |

For each observation, count protected correct accepts and forbidden wrong accepts. A group containing both forces a conflict. To keep every protected shot one must accept the entire group. This proves the reported lower bound on added wrong shots. Accepting only groups with protected shots attains that bound on these data. Reversing the argument gives the minimum loss of old correct shots if no new wrong ones are allowed. Without conflicts, changing only the groups that violate their required decision suffices. These claims concern arbitrary deterministic tables on the specified observations, with no hardware, cost or timing guarantee.

## Outputs and replay

* `--json` emits a machine-readable report. Its schema is `xcheck.audit-change/1`. The engine field states the project version. It cannot authenticate the build.
* English is the default. Use `--zh` for a Chinese verdict and summary. Supply the same language option again on replay, including `--zh` for reports from the Chinese pilot. The reason text is checked along with the data.
* `--out DIR` exports `report.json`, `changes.csv` and `conflicts.csv`. The first CSV includes every change from baseline or disagreement with the expected rule. The second gives one conflicting pair and the two counts for each conflicting group. JSON example lists are limited to six. Inspect the status before interpreting empty exports.
* For REPAIR the directory also includes `patch.csv` and `repaired.csv`. No source file is edited. The patch addresses the two regression constraints. If the specification changes, independently regenerate its expected column before testing the implementation against it.
* `--check-csv FILE` additionally checks a companion table for a nonempty, unique header and consistent field counts. A width error yields UNKNOWN and preserves the filter verdict in `decision_status`. The tool cannot validate the table's numeric meaning or provenance.
* `--verify DIR/report.json` recomputes the report and compares all fields, including input byte digests. Supply the same input files and companion, if used. An identical verdict preserves its original exit code. Row reordering changes the digest even if a fresh comparison still passes. Verify exported CSVs separately or regenerate them from the inputs.

A pass applies to this batch under the declared policy. The tool cannot verify an untrusted score, identify omitted information without a reference, or certify a physical device.
