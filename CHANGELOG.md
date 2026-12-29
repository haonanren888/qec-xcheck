# Changelog

## 0.9.0rc1 (unreleased)

- Add `audit-change` for comparing accept/reject decisions on fixed records. Strict checking requires independently registered evidence for that batch.
- Separate the local wheel instructions from older online demos and CI recipes. Keep historical report versions intact. Replay compares the engine field too.
- Update the package version and its matching assertion. This candidate has no installation or independent acceptance result.

## 0.8.0

- Add `audit-plan` for a finite single-fault schedule and recovery table, with JSON replay and an offline report.
- Add `audit-schedule` for one side of a CSS code. A failing report gives a replayable conflict and recoveries for the remaining histories when each witness is removed.
- Return exit 2 and a JSON error on stderr when `known` cannot load or run its checks, including when Cirq is missing.
- Keep the full-table verdict separate from a single-report result. Resource limits return an unknown verdict.
- Allow keyboard scrolling in wide conflict tables. Suppress worker tracebacks in known-case error rows while preserving error status.

The new schedule commands, examples, reports and tests were developed with substantial AI assistance, including implementation, documentation and local checks. See NOTICE for attribution.

## 0.7.0

- Add `audit-cert` to verify side-specific upper bounds from algebraic CSS logical witnesses. This does not verify lower bounds or exact distances.

## 0.6.1

- Lead with fixed-shot settings comparisons for the Tesseract queue and PyMatching correlated matching.
- Add `explain-shot` to inspect one retained shot, optionally replay both decoders, and enumerate minimum fault sets in the supplied detector error model.
- Allow optional decoder path capture for selected shots. Replaying a custom factory requires explicit caller authorization for its exact decoder name.
- Audit per-shot validity for status-aware decoders, including Tesseract and optional LDPC belief propagation. Report strict and prediction-only paired counts and replay the retained statuses.

## 0.6.0 — 2026-12-06

- Add `paired-shots` to compare two decoders on the same detector shots: four-cell outcomes, exact McNemar test, Newcombe method 10 confidence interval and optional Hoeffding bound, smallest observed counterexamples, retained and replayable NPZ samples, per-shot timing, and interval-based CI decisions.
- Add a command-line entry point `qec-xcheck` and a reproducible PyMatching #193 paired audit example.
- The default paired interval implements Newcombe (1998) method 10 with its continuity-corrected phi coefficient and is tested against every row of the paper's Table III. An earlier 0.6.0 candidate computed method 8 while labelling it method 10; it was never released.
- `paired-shots` gives each decoder its own copy of the detector rows and of the detector error model, so an adapter that preprocesses either in place cannot change the other decoder's input or the retained samples; the JSON output reports `input_isolation` per arm.

## 0.5.0 — 2026-12-04

- Add an optional exact model-weighted logical error rate to the decoder regression report for small detector error models. The command still lists newly missed single faults and uses them to determine its exit code.
- Include a five-bit repetition-memory example where one new single-fault miss coincides with a lower overall logical error rate.

## 0.4.3 — 2026-12-04

- Compare repeated detector-error mechanisms and detector offsets during Stim–Cirq conversion checks. Preserve measurement-flip noise during comparison.
- Resolve local qubit and classical-bit bindings when comparing supported OpenQASM 3 control-flow blocks.

## 0.4.2 — 2026-12-01

- Run the bundled distance-3 example with `python -m xcheck demo` from any directory.
- Compare two decoder runs with `python -m xcheck regression`. Each new single-fault miss and recovery is reported. A downstream CI example and a trial feedback form are included.

## 0.4.1 — 2026-11-20

- When `--timeout` stops pair enumeration after counterexamples were found, the text output reports `pair_failures: partial (N failing pairs found before the timeout; ...)` instead of "not enumerated", and the JSON adds `pair_failures_found_before_timeout`.

- **Upgrade note:** 0.4.0 reported `EXHAUSTIVE_NONE` (exit 0) on circuits whose Stim search result is below 3, although no fault was tested, and wrote 0 instead of null for weights that were not enumerated. Please upgrade.

- A Stim search result below 3 makes the default cutoff 0. That run is now `UNAVAILABLE` (exit 4). The message is `0 faults tested; Stim search result is <n>, so the derived cutoff is 0; use --max-weight 1 to test single faults`. It is not `EXHAUSTIVE_NONE` and it does not use the no-counterexample scope sentence. `--max-weight 1` enumerates single faults and reports that result.
- When a run does not enumerate weight 2, JSON `pairs_tested` and `pair_failures` are null and `enumeration_note` is set. The text line stays `not enumerated`. A pair-limit stop still reports `pairs_tested` 0, because zero pairs were checked, with `pair_failures` null.
- A custom factory that raises, or a `custom:` module that fails to import, is `UNAVAILABLE` (exit 4). The message keeps the exception type and the original text. An import failure names the module and, under `python -I`, says that isolated mode left it off `sys.path`. A bad spec or another parameter error is still exit 2.
- `--timeout SECONDS` stops the check. The status is `TIMEOUT` (exit 4) when no counterexample was found before the deadline. A counterexample found before the deadline stays `COUNTEREXAMPLE` (exit 1) and keeps its lines. Neither text is "no counterexample within the stated scope".
- `python -m xcheck --help` and `python -m xcheck distance --help` exit 0.
- The `cirq` extra now installs `ply`, which Cirq's QASM importer needs for the Cirq #8530 check. With 0.4.0 that row was `ERROR` (exit 2 for `known`) after a clean install of the extras.
- `LICENSE` is the Apache-2.0 license text. `NOTICE` sits beside it. The `license` field in `pyproject.toml` still points at `LICENSE`.
- The README says how to place a `custom:` module on `sys.path` under `python -I`, and gives two short adapters: cast a `bool` prediction to `uint8`, and split sinter `BUILT_IN_DECODERS["fusion_blossom"]` bit-packed observables into one column per observable.

## 0.4.0 — 2026-11-19

- Add `python -m xcheck distance`. One fault is one DEM error mechanism after `detector_error_model(decompose_errors=True)`. One correlated fault counts as 1. Faults are not counted by decomposed graph edges. The distance line is a Stim search result (upper bound from the stated search).
- Statuses: `COUNTEREXAMPLE` (exit 1, with DEM text), `EXHAUSTIVE_NONE` (exit 0), `SAMPLED_NONE` (exit 3, `not a guarantee`, with the sampling ratio), `UNAVAILABLE` (exit 4). Usage errors exit 2. `--sample-pairs` returns only `SAMPLED_NONE` or `COUNTEREXAMPLE`.
- `toy-broken` flips the observable of DEM error mechanism 0 and delegates every other syndrome to PyMatching with correlations off. A PyMatching 2.4.0 count is a historical reproduction: a different version string skips that test instead of failing the run.
- A run with no counterexample says: no counterexample found within the stated scope (versions, noise model, enumerated weights).
- Each counterexample is labeled `DECODER_SPECIFIC`, `REFERENCE_ALSO_FAILS`, or `REFERENCE_UNAVAILABLE` by a second decode with ordinary PyMatching on the same DEM. The three counts are separate. Exit codes are unchanged. `REFERENCE_ALSO_FAILS` adds the hint that the truncation may exceed the true correction radius, because the Stim search result is an upper bound.
- Weight-2 enumeration counts pairs first. The default limit is 2000000. Above that limit, without `--sample-pairs`, the command does not enumerate pairs and returns `UNAVAILABLE` (exit 4), with the pair count, a time estimate from a local decoder timing, and suggested `--sample-pairs` / `--max-pairs` commands. `--max-pairs` raises the limit. The distance-5 rotated memory example has 1906128 pairs and is still enumerated.
- If `enable_correlations` raises `TypeError` or `AttributeError`, correlated matching returns `UNAVAILABLE` (exit 4) with the installed PyMatching version and the missing feature, and does not print a traceback.
- The `distance` extra requires `stim>=1.13`, `numpy>=1.21`, and `pymatching>=2.4.0`. Verified on stim 1.17.dev1793242987, pymatching 2.4.0, numpy 2.2.6, and Python 3.12. The NumPy floor is the 1.21 series used by the array operations in this check, not the machine that ran the verification.
- A counterexample found at any weight stays `COUNTEREXAMPLE` (exit 1), including when a later weight is not enumerated because the pair budget stopped it. The output keeps the counterexample lines and notes `weight 2: not enumerated (0 pairs checked, reason ...)`. That run is not rewritten as `UNAVAILABLE`.
- `decode_batch` must return shape `(samples, observables)` with values 0 or 1. Any other rank, shape, value, `None`, or exception is `DECODER_OUTPUT_INVALID` (exit 2). The check does not truncate, broadcast, or pad the array. A DEM with no observables, or with no error mechanisms, is a usage error (exit 2), not `EXHAUSTIVE_NONE`.
- The PyMatching #193 row compares the full one-observable prediction. An extra column or a value outside {0, 1} is `ERROR`, not a pass made by keeping the first entry.
- The README findings table lists each cited issue as `open (checked 2026-11-19)`.
- `docs/low-weight-vs-ler.md` states that the reweighting counts were reproduced with the PyMatching pull request 188 implementation at commit 176534d.
- `docs/low-weight-vs-ler.md` links the tqec gallery CNOT circuit (Apache-2.0, commit 7f767289). The file is not copied into this repository. A re-run on that file reported 15/4419 single-fault counterexamples for correlated matching and 0/4419 for ordinary matching.

## 0.3.0 — 2026-11-19

- Add Stim #1146 checks for the binomial lower-edge grid and the float32 upper half-width.
- Add a watch-only PyMatching #193 distance-3 correlated-matching row. A watch-only row records a problem reported by someone else. It does not draft a comment.
- The known table has a mark column. README lists each cited issue with `status: TBD`.

## 0.2.0 — 2026-11-18

- Command output, known-defect descriptions, expected results, and error text are English.
- `python -m xcheck known` prints one row per published conversion defect and a JSON summary.
- Checks cover a Stim/Cirq round trip, Cirq classical control with an optional independent oracle, and an OpenQASM 3 round trip.
- Cache directories are chosen at runtime from the environment or the working directory. No interpreter path is stored in the package.
