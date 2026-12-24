# qec-xcheck

Audit decoder and setting changes on the same detector shots. See which predictions improve, which get worse, and replay an individual disagreement. You can also check circuit conversions between Stim, Cirq and OpenQASM.

## Audit a measurement schedule

Use [audit-plan](docs/audit-plan.md) to replay a finite table with a single input or readout fault. For data faults between batches, use [audit-schedule](#multi-fault-helly-schedule-audit). Both commands work offline with the Python standard library.

## Same error count, different shots

On 32,768 retained rotated-memory d5 X shots, raising Tesseract's queue limit from 4,096 to 200,000 with `det_beam=5` gives **329 prediction errors on each side**, while **rescuing 3 shots and harming 3 others**. Counting either a wrong prediction or a low-confidence result as a failure gives 338 → 329.

Install the checkout with `python -m pip install ".[distance]"`. The [archived predictions and flags](examples/paired_settings_d5/) reproduce these counts.

```bash
python examples/paired_settings_d5/recount_queue.py
```

## Turn on correlated matching on the same shots

Comparing ordinary with correlated PyMatching on the same 32,768 detector records **rescues 264 and harms 122**. The prediction error count goes from 549 to 407. The 95% Newcombe method 10 interval for candidate minus baseline is [−0.55290, −0.31669] percentage points. The extra arrays in the input archive are ignored when these two decoders generate their own predictions.

```bash
replay_dir="$(mktemp -d)"
python -m xcheck paired-shots \
  --circuit examples/paired_settings_d5/circuit.stim \
  --samples examples/paired_settings_d5/tesseract_queue.npz \
  --baseline pymatching --candidate pymatching-correlated --examples 5 --json \
  --output-samples "$replay_dir/paired.npz"
```

## Replay one harmed shot

Shot 6496 (zero-based) is one of the 122 harmed shots in the correlated-matching example. The reference and ordinary matching predict `1`; correlated matching predicts `0`. Replay it from the archive created above.

```bash
python -m xcheck explain-shot "$replay_dir/paired.npz" 6496 --replay
```

The report shows the triggered detectors, both archived predictions and fresh decoder paths. For this shot the default fault search completes through weight two without finding a matching set.

## Reproduce a decoder regression in one command

With [uv](https://docs.astral.sh/uv/getting-started/installation/) installed, run this from any writable directory. uv sets up Python 3.12 and the pinned release in an isolated environment.

```bash
uv run --script https://raw.githubusercontent.com/haonanren888/qec-xcheck/main/examples/first_report.py
```

On this five-data-qubit repetition circuit, switching from equal weights to calibrated matching newly misses **one single fault** (DEM instruction 4, `D3 L0`), even as the **model-weighted logical error rate falls from 5.18359375% to 0.5%**. The report covers all five single errors and all 32 combinations under the example's noise model. [Explore the result in your browser](https://huggingface.co/spaces/asf88/qec-xcheck) or [inspect the circuit](docs/low-weight-vs-ler.md#exact-rate-on-a-five-bit-repetition-memory).

## Get a report on your own circuit

Append the path to your local, noisy Stim circuit. It must produce a decomposable detector error model (DEM) with at least one error and one logical observable.

```bash
uv run --script https://raw.githubusercontent.com/haonanren888/qec-xcheck/main/examples/first_report.py "./my circuit.stim"
```

This compares ordinary and correlated PyMatching on every single DEM fault in your file. Your circuit stays on your machine. Both commands print the path to a new `qec-report-*.json` in the working directory. Read `newly_missed` and `recovered` for the changed fault indices and instructions. The snapshots include the decoder versions, circuit and DEM hashes. The five-bit demo also includes exact logical error probabilities. The report command exits successfully when it writes the report, including when it finds a regression.

## Check an upgrade in CI

For a failing CI gate on new misses, install the same qec-xcheck release into your old and new decoder environments:

```bash
python -m pip install "qec-xcheck[distance] @ https://github.com/haonanren888/qec-xcheck/releases/download/v0.5.0/qec_xcheck-0.5.0-py3-none-any.whl"
```

```bash
old-env/bin/python -m xcheck regression --circuit memory.stim --decoder pymatching --save-baseline baseline.json
new-env/bin/python -m xcheck regression --circuit memory.stim --decoder pymatching --baseline baseline.json
```

The baseline records **every** missed single DEM instruction. The comparison lists the indices and instructions newly missed or recovered. Exit 1 means at least one previously corrected fault is now missed, even if another fault improved. Exit 0 means no new miss on these singles. Invalid decoder output, an empty experiment or a changed circuit or DEM gives exit 2. These results apply to the specified circuit, decoder and single DEM faults.

**Compare overall logical error on a small model.** Add `--exact-dem-rate` when saving the baseline and when comparing it. The report lists each newly missed and recovered single fault, then shows both model-weighted logical error rates and their difference in percentage points. The CI exit criteria above still apply. For an existing baseline without a rate, run the baseline decoder again with the option. [Reproduce the five-bit example](docs/low-weight-vs-ler.md#exact-rate-on-a-five-bit-repetition-memory).

**Use in a pull request.** Copy [decoder-upgrade.yml](examples/decoder-upgrade.yml) into your repository at `.github/workflows/decoder-upgrade.yml`. Set `CIRCUIT` to your tracked Stim file under `candidate/`. Commit a `requirements-decoder.txt` in your base branch with your working decoder and Stim versions pinned. In a PR change the decoder pin, keeping Stim fixed for a comparable DEM. The workflow runs the same candidate circuit in two separate environments. For your own decoder, install your package from `base/` and `candidate/` in the respective environments and set `DECODER` to `custom:module:factory`.

**Trying it on your own circuit?** [Share a first run, repeat run or CI result](https://github.com/haonanren888/qec-xcheck/issues/new?template=decoder-trial.md). A short output excerpt and the library versions are enough. Your circuit can stay private.

The installed wheel also includes a rotated-memory single-fault example. Run `python -m xcheck demo` to print its first counterexample. Exit 1 means a counterexample was found.

## More checks

From a checkout, install the extra libraries for conversion checks:

```bash
python -m pip install -e ".[stim,cirq,qiskit,distance]"
```

The [technical note](docs/TECHNICAL_NOTE.md) describes the eighteen public cases and their scope.

## Commands

```bash
python -m xcheck known
python -m xcheck stim-cirq-roundtrip examples/repetition_d3_r3.stim
python -m xcheck qasm3-roundtrip examples/bell.qasm
python -m xcheck distance --circuit examples/rotated_memory_z_d3_r3.stim --decoder pymatching
python -m xcheck distance --circuit examples/rotated_memory_z_d3_r3.stim --decoder pymatching-correlated
```

`known`, `stim-cirq-roundtrip`, `qasm3-roundtrip`, and `cirq-classical-control` exit `0` when the check matches, `1` when it does not, and `2` on a usage or runtime error. A completed `known` run prints a table and then one JSON object. An `ERROR` row takes precedence and returns `2`. Otherwise any `FAIL` row returns `1`.

If `known` cannot load or run the suite, both CLI entry points return `2` with empty stdout. A single JSON object on stderr reports `check`, `status` (`ERROR`), `exit_code`, `error_type` and `reason`. For a missing module, `module` names it (for example, `cirq` on a base install). Install the extras listed above before retrying.

`distance` does not use that scale. It exits `0` for `EXHAUSTIVE_NONE`, `1` for `COUNTEREXAMPLE`, `2` on a usage error, `3` for `SAMPLED_NONE`, and `4` for `UNAVAILABLE`. The next section defines those words.

From a checkout, a normal `python -m xcheck` finds this package because Python puts the working directory on the module path. Isolated mode (`python -I`) drops `PYTHONPATH` and does not put the working directory on `sys.path`. Insert the checkout and the directory that contains a `custom:` module into `sys.path` before importing them. See the custom-decoder section below.

`PASS` means this install matches the cited spec. `FAIL` means the published defect is still present. `UNAVAILABLE` means a saved reproduction needs a component this interpreter does not have.

A row marked `watch_only` records a problem reported by someone else. The suite observes the current result and does not draft a comment. The mark does not change the exit rule: a `FAIL` on that row still makes `known` exit 1.

## Distance-preservation check

`distance` compares a decoder's observable prediction with the observable on enumerated DEM faults from one Stim file. A hit is a counterexample on that fault. A miss is not a proof outside the stated scope.

```bash
python -m xcheck distance --circuit examples/rotated_memory_z_d3_r3.stim --decoder pymatching
python -m xcheck distance --circuit examples/rotated_memory_z_d3_r3.stim --decoder pymatching-correlated
python -m xcheck distance --circuit examples/rotated_memory_z_d3_r3.stim --decoder toy-broken
python -m xcheck distance --circuit examples/rotated_memory_z_d5_r5.stim --decoder pymatching
python -m xcheck distance --circuit examples/rotated_memory_z_d5_r5.stim --decoder pymatching-correlated
python -m xcheck distance --circuit examples/repetition_d5_r5.stim --decoder pymatching
python -m xcheck distance --circuit examples/repetition_d5_r5.stim --decoder pymatching --sample-pairs 4
```

### What is counted

The command builds `detector_error_model(decompose_errors=True)`. One fault is one DEM `error` instruction. One correlated fault counts as 1. A `^` separator only splits that instruction into edges; the fault syndrome and the fault observable are the parity of every target. Faults are not counted by decomposed graph edges. Weight 2 is an unordered pair of those faults, combined by parity. This is not two Pauli errors inserted into the circuit. Weights above 2 are outside this command's enumeration.

The noise model is whatever error instruction the circuit file already contains. This command does not add a channel. JSON field `stated_scope.noise_model` records that source and the instruction counts. `stated_scope.observable_count` is the DEM observable count. `stated_scope.distance.search_params` is the argument list passed to Stim.

### Distance line

The distance line is `Stim search result (upper bound from the stated search)`. The number is the shorter positive length from `shortest_graphlike_error(canonicalize_circuit_errors=True)` and `search_for_undetectable_logical_errors` with the parameters in the JSON. A truncated search can miss a shorter error, so the number is an upper bound from that search. The enumerated cutoff is `floor((that result - 1) / 2)`, and this command caps enumeration at weight 2. `--max-weight 1` or `--max-weight 2` enumerates that weight instead.

### Statuses

| Status | Exit | When |
| --- | ---: | --- |
| `COUNTEREXAMPLE` | 1 | At least one enumerated fault disagreed. JSON `counterexamples` holds up to eight DEM texts, and the text output prints those lines. |
| `EXHAUSTIVE_NONE` | 0 | The stated weight range was fully enumerated and no counterexample was found. The text is `no counterexample found within the stated scope (versions, noise model, enumerated weights)`. |
| `SAMPLED_NONE` | 3 | `--sample-pairs` was set, the sample contained no counterexample, and the text includes `not a guarantee` plus the sampling ratio `pairs_tested/pair_space`. |
| `UNAVAILABLE` | 4 | The check could not be evaluated: missing `stim`, `numpy`, `pymatching`, or `tesseract_decoder`; correlated matching does not provide `enable_correlations`; Stim returned no logical-error length and neither `--max-weight` nor `--sample-pairs` was set; the derived cutoff is 0 because the Stim search result is below 3; a `custom:` module failed to import or its factory raised; or the weight-2 pair count is above the limit, `--sample-pairs` was not set, and no counterexample was found at a lower weight. A cutoff of 0 says `0 faults tested; Stim search result is <n>, so the derived cutoff is 0; use --max-weight 1 to test single faults` and does not use the no-counterexample sentence. The default pair limit is 2000000. `--max-pairs N` raises it. The pair-limit message gives the pair count, an estimated exhaustive time from a local timing of the decoder, and suggested `--sample-pairs` and `--max-pairs` commands. If a lower weight already produced a counterexample, the status stays `COUNTEREXAMPLE` and the text notes `weight 2: not enumerated (0 pairs checked, reason ...)`. |
| `TIMEOUT` | 4 | `--timeout SECONDS` expired before the requested weights finished, and no counterexample had been found. The text does not say the scope had no counterexample. A counterexample found before the deadline stays `COUNTEREXAMPLE` (exit 1), with its lines kept. |
| `DECODER_OUTPUT_INVALID` | 2 | `decode_batch` returned `None`, the wrong rank, the wrong shape, a value other than 0 or 1, or raised. The message contains `expected (rows, observables) got ...`. |

Usage errors exit 2: a bad argument, `--max-weight` outside 1 or 2, `--timeout` that is not a positive number of seconds, a missing or unreadable circuit file, a `custom:` spec that is not `custom:module:function`, a DEM with no observables, or a DEM with no error mechanisms. A custom module that cannot be imported, or a factory that raises while it is built, is `UNAVAILABLE` (exit 4); the message keeps the exception type and the original text. `DECODER_OUTPUT_INVALID` is also exit 2. `--sample-pairs` never exits 0. It is `SAMPLED_NONE` or `COUNTEREXAMPLE` only, including when the requested sample happens to cover every pair. `--json` prints one JSON object. When weight 2 is not part of the run, JSON `pairs_tested` and `pair_failures` are null and `enumeration_note` is set. The text line stays `pair_failures: not enumerated`. The pair-limit stop is separate: `pairs_tested` is 0 and `pair_failures` is null, with the reason the pair space was above the limit. `--help` exits 0.

`toy-broken` is a built-in test decoder. It decodes with PyMatching, correlations off, then replaces the observable of DEM error mechanism 0 with that observable flipped on the first bit. Every other syndrome keeps the PyMatching prediction. A run that does not report `COUNTEREXAMPLE` for `toy-broken` is a broken check.

### Counterexample attribution

Every counterexample, single fault or fault pair, is decoded once more with ordinary PyMatching on the same DEM (`Matching.from_detector_error_model` with correlations left off). The three labels are counted separately in the text line `attribution:` and in the JSON object `attribution`. They do not change the exit code. `COUNTEREXAMPLE` is still exit 1 whether the reference agrees or not.

| Label | Meaning |
| --- | --- |
| `DECODER_SPECIFIC` | Ordinary PyMatching predicts the fault observable. The miss belongs to the decoder under test. |
| `REFERENCE_ALSO_FAILS` | Ordinary PyMatching misses it too. The enumerated weight may sit past the true correction radius: the cutoff is computed from a Stim search result, and that result is an upper bound. The output then includes `The truncation may exceed the true correction radius (the Stim search result is an upper bound).` |
| `REFERENCE_UNAVAILABLE` | Ordinary PyMatching could not be constructed or called. The counterexample is still reported. |

When the decoder under test is already `pymatching`, the reference is that same decoder, so each of its counterexamples is `REFERENCE_ALSO_FAILS`. One such case is repetition-code memory, distance 3, rounds 3, `after_clifford_depolarization=0.001`, with `--max-weight 2`. The Stim search result there is 3, so the derived cutoff is weight 1. Weight 2 is outside that cutoff. How to read a low-weight miss next to a logical error rate is discussed in [docs/low-weight-vs-ler.md](docs/low-weight-vs-ler.md).

### Recorded results

The three example files were written from `stim.Circuit.generated` with `rounds` equal to the distance argument below and `after_clifford_depolarization=0.001`:

```python
stim.Circuit.generated("surface_code:rotated_memory_z", distance=3, rounds=3, after_clifford_depolarization=0.001)
stim.Circuit.generated("surface_code:rotated_memory_z", distance=5, rounds=5, after_clifford_depolarization=0.001)
stim.Circuit.generated("repetition_code:memory", distance=5, rounds=5, after_clifford_depolarization=0.001)
```

The table is a historical reproduction on PyMatching `2.4.0` and Stim `1.17.dev1793242987`. A different PyMatching version is not a failure of this package; re-run and explain the new counts. Plain PyMatching builds and decodes with correlations off. Correlated PyMatching sets `enable_correlations=True` both when the matcher is built and when it decodes. Upstream discussion: [PyMatching #193](https://github.com/oscarhiggott/PyMatching/issues/193) and [PyMatching #188](https://github.com/oscarhiggott/PyMatching/issues/188).

| Decoder | Circuit | Stim search result | Enumerated weight | Recorded outcome |
| --- | --- | ---: | ---: | --- |
| pymatching | rotated memory Z | 3 | 1 | no counterexample found within the stated scope (versions, noise model, enumerated weights); 0 of 286 single faults |
| pymatching | rotated memory Z | 5 | 2 | no counterexample found within the stated scope (versions, noise model, enumerated weights); 0 of 1953 singles and 0 of 1906128 pairs |
| pymatching-correlated | rotated memory Z | 3 | 1 | 6 single-fault counterexamples out of 286 |
| pymatching-correlated | rotated memory Z | 5 | 2 | 1173 pair counterexamples out of 1906128; 0 of 1953 singles |

On that same noise, repetition-code memory whose Stim search result is 5 enumerates weight 2. In that historical run, both decoders had no counterexample on all 95 singles and all 4465 pairs. `examples/repetition_d5_r5.stim` is that circuit. The wording for that outcome is: no counterexample found within the stated scope (versions, noise model, enumerated weights).

`--max-weight 2` on the search-result-3 file also checks pairs. Those pairs are outside the cutoff derived from that search result. A counterexample there is still a `COUNTEREXAMPLE` for the weight you asked to enumerate. The default command stops at weight 1 when the Stim search result is 3.

`--sample-pairs 4` on `examples/repetition_d5_r5.stim` with plain PyMatching asks for four pairs out of 4465. With no hit, the status is `SAMPLED_NONE`, the exit code is 3, and the text includes `not a guarantee` and the ratio `4/4465`.

Before a weight-2 enumeration the command counts pairs. `examples/rotated_memory_z_d5_r5.stim` has 1906128 pairs, which is under the default limit of 2000000, so that file is still fully enumerated. A larger pair count, with no `--sample-pairs`, exits 4 and does not start the pair enumeration. `--max-pairs` set to at least that count enumerates it. `--sample-pairs` still samples when the count is above the limit.

A custom decoder is a callable `factory(dem)` that returns an object with `decode_batch(dets)`. `dets` has shape `(shots, detectors)`. The array it returns must have shape `(shots, observables)` and values 0 or 1 only. A returned function is used as `decode_batch` directly. A wrong return is `DECODER_OUTPUT_INVALID` (exit 2), with the expected shape and the actual shape. The check does not truncate, broadcast, or pad.

```python
class MyDecoder:
    def __init__(self, dem):
        self.dem = dem

    def decode_batch(self, dets):
        raise NotImplementedError

def factory(dem):
    return MyDecoder(dem)
```

```bash
python -m xcheck distance --circuit examples/rotated_memory_z_d3_r3.stim --decoder custom:my_decoder:factory
```

`python -I` does not put the working directory or `PYTHONPATH` on `sys.path`, so `custom:module:factory` cannot see `module` until that process inserts the directory which contains it:

```python
import sys
sys.path.insert(0, "path/to/checkout")
sys.path.insert(0, "path/to/custom/parent")
from xcheck.__main__ import main
raise SystemExit(main(["distance", "--circuit", "your.stim", "--decoder", "custom:module:factory"]))
```

If that import fails, the status is `UNAVAILABLE` (exit 4). The message names the module. When the interpreter is in isolated mode, it also says that `python -I` left the module off `sys.path`.

A decoder that returns `bool` has to be cast to `uint8` before this check will accept it:

```python
import numpy as np

def factory(dem):
    decoder = build_bool_decoder(dem)

    def decode_batch(dets):
        return np.asarray(decoder.decode_batch(dets), dtype=np.uint8)

    return decode_batch
```

Sinter's bit-packed decoders take packed detector bytes and return packed observable bytes. `sinter.BUILT_IN_DECODERS["fusion_blossom"]` is one entry point. Split those bytes into one column per observable:

```python
import numpy as np
from sinter import BUILT_IN_DECODERS

def factory(dem):
    compiled = BUILT_IN_DECODERS["fusion_blossom"].compile_decoder_for_dem(dem=dem)

    def decode_batch(dets):
        dets = np.atleast_2d(np.asarray(dets, dtype=np.uint8))
        packed = np.packbits(dets, axis=1, bitorder="little")
        predicted = compiled.decode_shots_bit_packed(bit_packed_detection_event_data=packed)
        columns = np.unpackbits(np.asarray(predicted, dtype=np.uint8), axis=1, bitorder="little")
        return np.ascontiguousarray(columns[:, : dem.num_observables])

    return decode_batch
```

## Known defects

```text
| id | status | issue | summary | expected | observed | mark |
| --- | --- | --- | --- | --- | --- | --- |
| cirq-8525 | FAIL | https://github.com/quantumlib/Cirq/issues/8525 | ... | out == [[0]] | [[1]] | |
| pymatching-193-d3 | ... | https://github.com/oscarhiggott/PyMatching/issues/193 | ... | single-fault failure count == 0 | ... | watch_only |
```

The status column is the result on your install. While the cited defects are still present, `known` exits 1. The 0.2.0 suite, without `stimflow`, reported 14 `FAIL`, 1 `UNAVAILABLE` (Stim #1132), and 0 `ERROR` across 15 rows. One 0.3.0 run without `stimflow`, with PyMatching present, reported 17 `FAIL`, 1 `UNAVAILABLE` (Stim #1132), and 0 `ERROR` across 18 rows. The PyMatching row was `FAIL` and `watch_only`.

The rows and the issues they cite:

| id | What a PASS requires | Issue |
| --- | --- | --- |
| cirq-8525 | `KeyCondition` index 0 inside a `CircuitOperation` reads the earliest measurement | https://github.com/quantumlib/Cirq/issues/8525 |
| cirq-8525-bitmask | `BitMaskKeyCondition.replace_key` keeps bitmask, target, and index | https://github.com/quantumlib/Cirq/issues/8525 |
| cirq-8525-json-index | JSON round-trips `KeyCondition.index` | https://github.com/quantumlib/Cirq/issues/8525 |
| cirq-8528 | A positive symbol is false after substituting measurement 0 | https://github.com/quantumlib/Cirq/issues/8528 |
| cirq-8529 | Swapping measurement keys keeps both sides of the comparison | https://github.com/quantumlib/Cirq/issues/8529 |
| cirq-8530 | An OpenQASM 2 export keeps a multi-bit `m == 2` branch | https://github.com/quantumlib/Cirq/issues/8530 |
| qasm3-69 | The inclusive slice `q[3:-1:0]` is four X gates | https://github.com/Qiskit/qiskit-qasm3-import/issues/69 |
| stim-1136 | `REPEAT` export keeps `measurement_key_map` | https://github.com/quantumlib/Stim/issues/1136 |
| stim-1142 | `control_values=(0,)` acts when the control qubit is 0 | https://github.com/quantumlib/Stim/issues/1142 |
| stim-1143 | stimcirq treats `KeyCondition` index 0 as the earliest measurement | https://github.com/quantumlib/Stim/issues/1143 |
| stim-1144 | Measurement confusion is kept, or the conversion raises | https://github.com/quantumlib/Stim/issues/1144 |
| stim-1145 | An outer `repetitions=1` keeps the inner `REPEAT` | https://github.com/quantumlib/Stim/issues/1145 |
| stim-1135 | Each multi-qubit Pauli measurement contributes one bit | https://github.com/quantumlib/Stim/issues/1135 |
| stim-1137 | A resumed sinter plot counts all 32 shots in the numerator | https://github.com/quantumlib/Stim/issues/1137 |
| stim-1132 | A distance check rejects a distance-1 error inside `repeat` | https://github.com/quantumlib/Stim/issues/1132 |
| stim-1146-grid | With one hit, `fit_binomial`'s lower edge stays within 1.05 of the exact likelihood-ratio edge | https://github.com/quantumlib/Stim/issues/1146 |
| stim-1146-float32 | A large-sample float32 log-likelihood does not stretch the upper half-width past 1.05 times exact | https://github.com/quantumlib/Stim/issues/1146 |
| pymatching-193-d3 | Correlated matching corrects every single fault on distance-3 rotated memory Z. Watch only: no comment is drafted | https://github.com/oscarhiggott/PyMatching/issues/193 |

## Findings so far

Each link below is an issue URL cited by `xcheck/known/suite.py`. Each cited issue was open (checked 2026-11-19).

| issue | checks in this suite | status |
| --- | --- | --- |
| https://github.com/quantumlib/Cirq/issues/8525 | cirq-8525, cirq-8525-bitmask, cirq-8525-json-index | open (checked 2026-11-19) |
| https://github.com/quantumlib/Cirq/issues/8528 | cirq-8528 | open (checked 2026-11-19) |
| https://github.com/quantumlib/Cirq/issues/8529 | cirq-8529 | open (checked 2026-11-19) |
| https://github.com/quantumlib/Cirq/issues/8530 | cirq-8530 | open (checked 2026-11-19) |
| https://github.com/Qiskit/qiskit-qasm3-import/issues/69 | qasm3-69 | open (checked 2026-11-19) |
| https://github.com/quantumlib/Stim/issues/1136 | stim-1136 | open (checked 2026-11-19) |
| https://github.com/quantumlib/Stim/issues/1142 | stim-1142 | open (checked 2026-11-19) |
| https://github.com/quantumlib/Stim/issues/1143 | stim-1143 | open (checked 2026-11-19) |
| https://github.com/quantumlib/Stim/issues/1144 | stim-1144 | open (checked 2026-11-19) |
| https://github.com/quantumlib/Stim/issues/1145 | stim-1145 | open (checked 2026-11-19) |
| https://github.com/quantumlib/Stim/issues/1135 | stim-1135 | open (checked 2026-11-19) |
| https://github.com/quantumlib/Stim/issues/1137 | stim-1137 | open (checked 2026-11-19) |
| https://github.com/quantumlib/Stim/issues/1132 | stim-1132 | open (checked 2026-11-19) |
| https://github.com/quantumlib/Stim/issues/1146 | stim-1146-grid, stim-1146-float32 | open (checked 2026-11-19) |
| https://github.com/oscarhiggott/PyMatching/issues/193 | pymatching-193-d3 (watch_only; someone else's report, observed only) | open (checked 2026-11-19) |

## Independent oracle

```bash
python -m xcheck cirq-classical-control --oracle builtin:8525
```

`--oracle` compares the nested circuit, the unrolled circuit, and the JSON round trip with `xcheck.classical_ref`. That reference reads gates, keys, and `CircuitOperation` fields and evaluates conditions from the Cirq documentation. It does not call `Condition.resolve`, `replace_key`, or `CircuitOperation.mapped_circuit`.

Without `--oracle`, those three simulations can share one bug and still agree. `builtin:8525` is that case: the three paths agree, and `--oracle` reports a mismatch. `examples/measure_then_x.json` is a separate circuit whose default index is the latest measurement.

## Other checks

`stim-cirq-roundtrip` compares detector count, observable count, and `detector_error_model(decompose_errors=False)` as error mechanisms and probabilities. A circuit with no noise also compares one deterministic detector sample. Extra `TICK`s are not a failure: `cirq_circuit_to_stim_circuit` documents that each Cirq moment becomes a `TICK`.

`qasm3-roundtrip` compares the gate sequence, qubit and clbit indexes, and classical condition bits and values. A one-bit condition written as `if (c[0])` loads as `True`, which is the same bit test as the integer `1`. Unitary circuits are also compared with `qiskit.quantum_info.Operator`.

The first run creates `mplconfig/` and `xdg_cache/` in the working directory unless `MPLCONFIGDIR` and `XDG_CACHE_HOME` are already set.

## Limitations

- The oracle accepts `X`, `CNOT`, measurement, `KeyCondition`, `BitMaskKeyCondition`, `SympyCondition`, and the `CircuitOperation` fields implemented in `xcheck/classical_ref.py`. Other gates make `--oracle` return an error.
- Stim #1132 is `UNAVAILABLE` when `stimflow` is not installed. The suite does not invent a reproduction from an issue title.
- PyMatching #193 is `watch_only`. The row records the result and does not draft a comment. It is `UNAVAILABLE` when `pymatching`, NumPy, or Stim is missing.
- `distance` enumerates DEM error mechanisms after `decompose_errors=True`. One correlated fault counts as 1. It does not count decomposed graph edges, and it does not cover every physical error outside that model. `--sample-pairs` prints `not a guarantee` when it finds no counterexample. The distance line is a Stim search result (upper bound from the stated search).
- The tool does not fuzz, does not compare detector coordinates, and does not vendor Stim, Cirq, or Qiskit.
- A `FAIL` row is a defect that is still present. It is not a crash of this package.

## AI statement

This project was developed with AI coding assistants under the direction of the repository owner; all checks were reviewed against the cited documentation and issues.

## License

Apache License 2.0. See [LICENSE](LICENSE).

## Paired audit of a decoder change

From a checkout with `qec-xcheck[distance]` installed, replay the retained
one-million-shot [PyMatching #193 audit](https://github.com/oscarhiggott/PyMatching/issues/193#issuecomment-7453567277):

```sh
sh examples/paired_193.sh
```

With Stim 1.16.0, NumPy 2.2.6 and PyMatching 2.4.0, ordinary to correlated
matching produced 998,692 both correct, 205 rescued, 528 harmed and 575 both
wrong. The candidate-minus-baseline error rate is +0.000323, with Newcombe 95%
interval **[+0.000270, +0.000377]**. This is a replay of retained inputs, not a
promise that a seed produces identical shots on every machine. Decoder versions
or configuration can also change predictions. The sample's SHA-256 is
`a3cdd99ba967e0347301ec1ddf973733311549c3b1b8db7b3b81a681153fe559`.
See [the paired audit guide](docs/paired-audit.md) for assumptions, adapters,
and CI usage. The script writes a new temporary NPZ and reports its path.

## Paired shots: compare two decoders on the same samples

`paired-shots` compares logical-observable predictions for the same detector
readings. It requires NumPy and Stim, plus the chosen decoder dependencies (the
`distance` extra includes PyMatching). The circuit is always required to build
its detector error model with `decompose_errors=True`. Strict scoring counts
incorrect observables and non-`ok` statuses as failures. The baseline and
candidate use the `distance` decoder names and custom factory contract:
`pymatching`, `pymatching-correlated`, `tesseract`, `ldpc-bp`, `toy-broken`, or
`custom:module:function` (the factory receives the DEM and returns a callable
or an object with `decode_batch`). Both run in this Python environment; for
comparisons of versions, make both implementations available through custom
factories. Status-aware decoders can report low confidence, invalid output, or a
timeout even when they produce a binary prediction. The prediction-only result
uses pairs with predictions from both arms. See the
[validity audit guide](docs/validity-audit.md) for the adapter contract and both scores.

```sh
python -m xcheck paired-shots --circuit memory.stim --shots 1000000 --seed 1 \
  --baseline pymatching --candidate pymatching-correlated \
  --output-samples shots.npz --json
python -m xcheck paired-shots --circuit memory.stim --samples shots.npz \
  --baseline pymatching --candidate pymatching-correlated \
  --output-samples replay.npz --json
python -m xcheck paired-shots --circuit memory.stim --samples detectors.b8 \
  --observables observables.b8 --baseline pymatching --candidate pymatching-correlated \
  --output-samples retained.npz --json
```

NPZ input must contain two unpacked, two-dimensional 0/1 arrays named
`detectors` and `observables`, with one row per shot and circuit-matching
column counts. For b8, provide **separate** Stim b8 detector and observable
files, with matching row counts and bit ordering from Stim's b8 format. The
output NPZ retains the input, prediction and status arrays. The report gives the
sample and circuit SHA-256 hashes. Output must be a new `.npz` file and will
never overwrite an input or an existing file. Examples list zero-based shot and
detector indices, sorted by detector count and then shot index. `--examples k`
selects up to k examples per direction (default 5).

The four cells are both correct, rescued (baseline wrong, candidate correct),
harmed (baseline correct, candidate wrong), and both wrong. The signed net
count and error-rate difference are candidate minus baseline; positive is worse.
The exact two-sided McNemar p-value is twice the lower binomial tail conditional
on the number of discordant pairs, capped at 1. The default 95% interval is
Newcombe's paired-proportion hybrid Wilson score interval (method 10): R. G.
Newcombe, "Improved confidence intervals for the difference between binomial
proportions based on paired data", *Statistics in Medicine* 17 (1998),
2635–2650. It uses both marginal Wilson intervals and the estimated correlation
between the paired outcomes. When a marginal variance is zero, the correlation
is undefined and is set to zero. This is an approximate interval, especially
when counts are small or at boundaries. In particular, perfect observed
agreement with equal symmetric marginal Wilson limits can give a zero-width
interval; this does not prove the true difference is exactly zero. For a
non-degenerate conservative bound, select `--ci-method hoeffding`, which uses the
conservative Hoeffding bound for the mean of the paired differences in [-1, 1]:
estimate ± `sqrt(2*log(40)/n)`, clipped to [-1, 1]. Reference: W. Hoeffding,
*JASA* 58 (1963), 13–30, DOI 10.1080/01621459.1963.10500830.

The interval estimates the error-rate difference; exact McNemar tests equal
marginal error rates conditional on the number of discordant pairs. They use
different approximations or conditioning and may disagree, particularly for
small samples or the conservative Hoeffding bound. Both interpretations assume
independent shots drawn under comparable conditions; correlated hardware runs
and post-selection can invalidate them.

`--ci` uses strict scoring and exits 1 when the selected interval's lower bound exceeds zero, indicating
a worse candidate at the interval's confidence level. `--max-upper X` also
enables CI and exits 1 if the selected interval's upper bound exceeds X,
expressed as a rate (e.g. 0.001, not 0.1 percent). Otherwise
the command exits 0; malformed data, unavailable decoders and runtime errors
exit 2. `--json` emits a JSON object (the default output is also formatted
JSON). Each timing uses one decoder call on one shot, with
setup and output validation excluded, and reports mean and p95 wall time. This
includes Python call overhead, is measured sequentially, and is not a batch
throughput or production latency benchmark.

A fixed seed makes sampling repeatable only under compatible Stim versions,
execution and machine conditions. SIMD width and other platform differences can
change individual shots; across machines only statistical reproducibility is
expected. Use the saved NPZ for exact input replay. The same input does not
guarantee identical predictions for nondeterministic decoders or changed
versions/configurations.

### Explain and replay one paired shot

New `paired-shots` archives embed the circuit and decoder names, plus the packages in use. For a legacy archive, give the original JSON report and circuit so the tool can check the saved input hashes.

```bash
python -m xcheck explain-shot old.npz 123 --manifest paired.json --circuit circuit.stim --replay
```

Adding `--capture-path-shot 123` to `paired-shots` stores path evidence for that zero-based row. Repeat it for multiple rows. The path capture performs an additional decode after the original predictions. `archived_path` shows this stored evidence and `--replay` performs a fresh single-row decode for each arm. Depending on the adapter, the path reports PyMatching edges or Tesseract or custom DEM mechanism indices. Each arm uses its own model and copied detector row.

The minimum-fault search counts a DEM error instruction as one mechanism, including its correlated components. It checks weights 0–2 by default. `--max-weight 3` also checks triples when the pair-check budget permits, with `--max-pair-checks` available to reduce that budget. The report counts minimum sets, shows up to five, and lists up to three matching circuit locations per displayed mechanism. These are possible faults within the supplied model.

Replay of `custom:module:factory` requires explicit authorization with `--allow-custom-decoder custom:module:factory`. Repeat the option if both arms use distinct custom factories. Authorize only code you trust to run locally. Replay compares recorded fingerprints of the entry file when available. A custom decoder can expose path evidence with `explain_shot(row)`, returning `{"dem_error_indices": [0, 3]}` with distinct indices into the flattened DEM.

With a status-aware archive, replay compares both predictions and statuses. A
missing prediction is displayed as `null` and has unavailable path evidence.
Legacy archives without statuses use prediction-only replay.

The command exits 0 on success, 1 when a compared prediction or status differs,
2 on invalid input or missing custom authorization, 3 on an incomplete fault
search, and 4 when the saved custom source fingerprint differs.

### CSS upper-bound witness audit

```sh
python -m xcheck audit-cert examples/audit_cert_tiny.json
```

This is an algebraic CSS check, separate from the `distance` circuit/DEM
check. Input is ASCII JSON: `n` is the number of physical coordinates;
`hx` and `hz` contain binary row strings of length `n` (leftmost bit is
coordinate 0); `side` is `X` or `Z`; `support` is a list of distinct
zero-based indices; `weight` is the claimed physical Hamming weight.

The command checks CSS commutation, actual physical weight, zero
opposite-check syndrome, and nonmembership in the same-side stabilizer
row span. Exit 0 means it verified a side-specific **upper bound**, not
exact distance. Optional `reported_exact` (boolean) and `receipt_sha256`
(lowercase hexadecimal) are unverified metadata and cannot change that
result. No lower-bound proof, stripe transition, or search receipt is
checked. Exit 2 reports invalid input/witness without emitting a bound.
The candidate limits inputs to 1,000,000 bytes and `n` to 4096.

### Multi-fault Helly schedule audit

```sh
python -m xcheck audit-schedule --list-builtins
python -m xcheck audit-schedule builtin:steane7-4batch-fail --html conflict.html
python -m xcheck audit-schedule builtin:steane7-5batch-pass
python -m xcheck audit-schedule examples/audit_schedule_steane7_fail.json
```

`audit-schedule` audits a batched CSS stabilizer measurement schedule on error
side `X` or `Z` under phenomenological fault budget `I + D + E <= budget`
(incoming input flips `I`, inter-batch data flips `D`, and measurement readout
flips `E`). Every scheduled check must be nonzero and lie in the opposite-side
stabilizer row span.

- Without `target_report`, it traverses all reachable syndrome reports across
  batches and exits `0` (`EXACT_FT_PASS`) only when every reachable report
  admits at least one joint recovery leaving stabilizer-reduced residual weight
  at most `D + E` for every compatible fault history.
- When a report has empty joint recovery intersection, it exits `1`
  (`HELLY_CONFLICT`), extracts an inclusion-minimal conflict core of fault
  histories, checks all pairwise intersections (`pairwise_blind_spot` is `true`
  when `100%` of pairs pass yet the full core has empty intersection), verifies
  leave-one-out physical recoveries for every `(k-1)`-subset, and exhaustively
  verifies rejection across an anchor quotient ball.
- With `target_report`, only that syndrome report is audited. A recoverable
  single report exits `3` (`TARGET_REPORT_RECOVERABLE`, `full_schedule_checked:
  false`). Invalid inputs and existing HTML targets exit `2` with `INVALID`.
- Reaching the state or class limit exits `2` with `UNKNOWN`. Neither status certifies the schedule.
  The `--max-states` flag limits the full schedule search. It is not a global memory or time bound.
