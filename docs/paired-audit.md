# Paired audit of decoder changes

Run both decoders on the same detector and observable arrays. Strict scoring
treats incorrect predictions and non-`ok` statuses as errors. The separate
prediction-only grid uses shots with a binary prediction from both decoders.
See the [validity audit guide](validity-audit.md) for the status contract. The four
cells are both correct, rescued (baseline wrong, candidate correct), harmed
(baseline correct, candidate wrong), and both wrong. The signed rate difference
is candidate minus baseline, so positive is worse. The exact two-sided McNemar
test conditions on discordant pairs; the default 95% interval uses Newcombe
(1998), method 10, a paired hybrid Wilson score interval. `--ci-method
hoeffding` selects a conservative 95% bound. These tests and intervals assume
independent shots under comparable sampling conditions; hardware drift,
correlated shots or post-selection can invalidate that interpretation. The
Newcombe interval is approximate and may be degenerate under perfect agreement;
zero width does not establish zero population difference. The conditional test
and interval need not agree.

## Save and replay

```sh
qec-xcheck paired-shots --circuit memory.stim --shots 100000 --seed 1 \
  --baseline pymatching --candidate pymatching-correlated --output-samples shots.npz
qec-xcheck paired-shots --circuit memory.stim --samples shots.npz \
  --baseline pymatching --candidate pymatching-correlated --output-samples replay.npz
```

Output must be a new path. The NPZ stores unpacked detector and observable
arrays and both prediction and status arrays. For the `--samples` command,
the detector and observable arrays supply the inputs to fresh decodes. The report records the
circuit and output sample SHA-256, versions, counts, examples and timings.
Separate Stim b8 detector and observable files are supported through `--samples`
and `--observables`. A seed is not a cross-machine per-shot guarantee: Stim
version, SIMD width and other execution conditions can change samples. Retain
the actual NPZ and circuit to replay the same inputs; nondeterministic or
changed decoders can still produce different predictions.

## Custom decoders and versions

A `custom:module:function` factory must be importable in the current Python
environment, accept the decomposed Stim DEM, and return a callable or an object
with `decode_batch(dets)`. It receives a two-dimensional binary array and must
return a binary `(shots, observables)` array. For example, in `adapters.py`:

```python
import pymatching

def baseline(dem):
    return pymatching.Matching.from_detector_error_model(dem)

def candidate(dem):
    matcher = pymatching.Matching.from_detector_error_model(dem, enable_correlations=True)
    return lambda dets: matcher.decode_batch(dets, enable_correlations=True)
```

Use `--baseline custom:adapters:baseline --candidate custom:adapters:candidate`
with the directory containing `adapters.py` on `PYTHONPATH`. The two factories
run in one process and receive the same DEM and shots. To compare two package
versions in that process, vendor compatible pure-Python versions under distinct
package names (including their internal imports), and import each under its own
name in the factories; another feasible case is a library exposing two distinct
versioned modules or APIs that support simultaneous loading. Pin and record all
transitive dependencies. Merely installing two versions under the same import
name does not work: Python caches modules in `sys.modules`. Native extensions,
absolute imports, incompatible shared dependencies or process-global state may
prevent safe side-by-side loading; do not claim a same-process comparison in
that case. Separate processes require an external same-shot comparison workflow;
this command does not provide subprocess isolation.

Within one process, each decoder receives its own copy of the detector rows
and of the detector error model. If an adapter modifies its copy in place, the
other decoder and the retained samples are unaffected, and `input_isolation`
in the JSON output records which arm modified which input. Global state outside
those two inputs is not isolated.

## CI on a dependency upgrade

This revision excludes the historical 0.6.0 online CI template. Supply and verify your
own same-process baseline and candidate adapters before enabling the check.
`--ci` returns 1 if the selected 95% interval's lower bound is positive;
`--max-upper X` additionally fails if the upper bound exceeds X (rate units),
and enables CI. Exit 2 indicates an input, dependency, or runtime error. A pass
is not proof of equal performance. Choose sample size and threshold beforehand.
Timings use sequential individual decode calls with setup and validation
excluded; they are not batch throughput or production latency benchmarks.
