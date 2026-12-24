# Replaying a recovery audit

This audit uses the Python standard library. Use Python 3.10 or newer. Install the local wheel in an empty environment or run the first command from the source root with `python -m xcheck` in place of `qec-xcheck`. Choose a fresh output directory.

```sh
qec-xcheck audit-plan examples/plans/cycle4-4.json --out four
qec-xcheck audit-plan examples/plans/cycle4-4.json --verify four/report.json
qec-xcheck audit-plan examples/plans/cycle4-5.json --out five
qec-xcheck audit-plan examples/plans/incomplete.json --out gap
```

The first two commands deliberately return 1. Open four/audit.html locally, choose 0010 and select step 2. X on site 0 yields 0010 with no flipped report. A flipped third readout yields 0010 from clean data. These histories require 1000 and 0000 respectively. One deterministic correction cannot satisfy both. Adding the other parity at the start separates the histories in the five-step example. Download plan.json and report.json from a report to replay them with the same engine. Keep the original input separately. A matching digest establishes agreement with the supplied plan, not authorship.

## Contract

Each plan declares the complete Z check catalogue as nonzero, equally wide binary rows, site 0 on the left. The schedule is an ordered list of zero-based indices into that catalogue. Every declared check must appear. To deliberately study a smaller catalogue, remove its unused rows and reindex it explicitly. Up to 64 sites, 64 check rows, 64 X generators, 128 readouts. The input is UTF-8 JSON up to 64 KiB, with no repeated keys or extra fields. See examples/plans for literal files.

The only model is single-pre-x-or-readout/1. Start at zero error. Enumerate a clean history, every persistent single X present before the first read, and every single readout inversion, one fault at most in total. A valid X recovery leaves a residual in the binary span of the declared x_generators. Every generator must preserve every parity. An empty list requires exact restoration. This model makes no claim about circuit faults, noisy gates, both Pauli sectors, code distance, physical rates or optimal schedules.

Without a recovery table the question is existence. For error e, recoveries form e plus the allowed span. Binary elimination gives a unique representative for each coset. For a given observation compare every representative to the first one. Their agreement is equivalent to nonempty intersection of all sets, and a mismatch gives two witnesses. The report lists a sufficient set of witness pairs, not every pair. The optional recovery object maps exactly the reachable observation strings to correction masks. It is checked against every history. map-wrong fails even though a different recovery works. map-partial has insufficient evidence.

The CLI prints JSON. PASS (0) requires exhaustive coverage in this model. FAIL (1) gives conflicting histories or a concrete failure of the supplied table. UNKNOWN (2) covers unsupported or incomplete input, missing evidence during verification, nonpositive or exhausted enumeration time, and replay differences. CLI argument errors also return 2. The timer bounds enumeration, not file I/O. Verification recomputes the report from the separately supplied plan and compares all fields, ignoring JSON layout. Never treat an exit code of 1 as verification success without checking the verdict. Output folders must be empty. HTML is a viewer of the embedded report. Use the CLI to verify its saved JSON. The viewer does not verify itself.

The example files are included in the source distribution. After installing a wheel, run the examples from an extracted source distribution of the same version.
