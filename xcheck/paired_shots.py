"""Paired comparison of decoder outcomes on retained detector shots."""
from __future__ import annotations

import argparse
import hashlib
import json
import math
from pathlib import Path
import sys
import time

from xcheck.distance import _require_decoder_output, load_decoder


def exact_mcnemar(rescued, harmed):
    """Two-sided exact binomial tail conditional on discordance."""
    n = rescued + harmed
    if not n:
        return 1.0
    k = min(rescued, harmed)
    if 2 * k == n:
        return 1.0
    term = 1.0
    total = term
    for j in range(k, 0, -1):
        term *= j / (n - j + 1)
        total += term
    log_p = (math.lgamma(n + 1) - math.lgamma(k + 1)
             - math.lgamma(n - k + 1) - n * math.log(2) + math.log(total))
    return min(1.0, 2 * math.exp(log_p))


_Z95 = 1.959963984540054


def _wilson(count, n):
    p = count / n
    z2 = _Z95 ** 2
    center = (p + z2 / (2 * n)) / (1 + z2 / n)
    radius = _Z95 * math.sqrt(p * (1 - p) / n + z2 / (4 * n * n)) / (1 + z2 / n)
    return max(0.0, center - radius), min(1.0, center + radius)


def paired_interval(rescued, harmed, n, both_wrong=0, method='newcombe'):
    """95% interval for candidate error rate minus baseline error rate."""
    if n < 1 or min(rescued, harmed, both_wrong) < 0 or rescued + harmed + both_wrong > n:
        raise ValueError('invalid paired counts')
    diff = (harmed - rescued) / n
    if method == 'hoeffding':
        radius = math.sqrt(2 * math.log(40) / n)
        return [max(-1.0, diff - radius), min(1.0, diff + radius)]
    if method == 'wald':
        radius = _Z95 * math.sqrt(max(0.0, ((harmed + rescued) / n - diff * diff) / n))
        return [max(-1.0, diff - radius), min(1.0, diff + radius)]
    if method != 'newcombe':
        raise ValueError('unknown interval method')

    # Newcombe (1998), Statistics in Medicine 17:2635-2650, method 10 (p. 2639):
    # square-and-add of Wilson score limits with a continuity-corrected phi.
    # In the paper's notation e = both wrong, f = harmed, g = rescued,
    # h = both correct; p1 = (e+f)/n, p2 = (e+g)/n, theta = (f-g)/n.
    # Method 8 uses phi = (eh-fg)/sqrt((e+f)(g+h)(e+g)(f+h)); method 10 replaces
    # the numerator by max(eh-fg-n/2, 0) when eh > fg. Checked against every
    # row of the paper's Table III (tests/test_paired_shots.py).
    # Lower = theta - sqrt((p1-L1)^2 + (U2-p2)^2 - 2*phi*(p1-L1)*(U2-p2));
    # upper = theta + sqrt((U1-p1)^2 + (p2-L2)^2 - 2*phi*(U1-p1)*(p2-L2)).
    # If a margin is empty, phi is undefined: use phi = 0.
    e, f, g = both_wrong, harmed, rescued
    h = n - e - f - g
    p1, p2 = (e + f) / n, (e + g) / n
    l1, u1 = _wilson(e + f, n)
    l2, u2 = _wilson(e + g, n)
    numerator = e * h - f * g
    if numerator > 0:
        numerator = max(numerator - n / 2, 0.0)
    denominator = math.sqrt((e + f) * (g + h) * (e + g) * (f + h))
    r = numerator / denominator if denominator else 0.0
    r = max(-1.0, min(1.0, r))
    def radius(x, y):
        return math.sqrt(max(0.0, x*x + y*y - 2*r*x*y))
    return [max(-1.0, diff - radius(p1-l1, u2-p2)),
            min(1.0, diff + radius(u1-p1, p2-l2))]


def _bits(arr, columns, label):
    import numpy as np
    arr = np.asarray(arr)
    if arr.ndim != 2 or arr.shape[1] != columns or not np.all((arr == 0) | (arr == 1)):
        raise ValueError(f"{label} must be a two-dimensional binary array with {columns} columns")
    return np.ascontiguousarray(arr, dtype=np.uint8)


def _sha(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for block in iter(lambda: f.read(1024 * 1024), b''):
            h.update(block)
    return h.hexdigest()


def _timed_decode(fn, dets, n_obs):
    import numpy as np
    # Each measurement wraps exactly one decode_batch call; validation excluded.
    predictions = np.empty((len(dets), n_obs), dtype=np.uint8)
    elapsed = np.empty(len(dets), dtype=np.int64)
    for i in range(len(dets)):
        start = time.perf_counter_ns()
        raw = fn(dets[i:i + 1])
        elapsed[i] = time.perf_counter_ns() - start
        predictions[i:i + 1] = _require_decoder_output(raw, 1, n_obs)
    return predictions, {"mean_seconds": float(elapsed.mean() / 1e9),
                         "p95_seconds": float(np.percentile(elapsed, 95) / 1e9),
                         "measurement": "one decode_batch call per shot; validation and setup excluded"}


def run(args):
    import numpy as np
    import stim
    circuit_path = Path(args.circuit)
    circuit = stim.Circuit.from_file(str(circuit_path))
    if circuit.num_observables < 1:
        raise ValueError("circuit must have at least one observable")
    dem = circuit.detector_error_model(decompose_errors=True)
    if args.samples:
        if args.samples.endswith('.npz'):
            with np.load(args.samples, allow_pickle=False) as data:
                dets, obs = data['detectors'], data['observables']
        elif args.samples.endswith('.b8'):
            if not args.observables:
                raise ValueError("b8 detector input requires --observables (separate b8 file)")
            dets = stim.read_shot_data_file(path=args.samples, format='b8', num_detectors=circuit.num_detectors)
            obs = stim.read_shot_data_file(path=args.observables, format='b8', num_observables=circuit.num_observables)
        else:
            raise ValueError("samples must be .npz or .b8")
    else:
        if args.shots is None or args.shots < 1:
            raise ValueError("--shots must be positive when sampling")
        dets, obs = circuit.compile_detector_sampler(seed=args.seed).sample(args.shots, separate_observables=True)
    dets = _bits(dets, circuit.num_detectors, 'detectors')
    obs = _bits(obs, circuit.num_observables, 'observables')
    n = len(dets)
    if not n or len(obs) != n:
        raise ValueError("input must have equal, nonzero detector and observable rows")
    if args.samples and args.shots is not None:
        raise ValueError("--shots cannot be combined with --samples")
    if args.observables and (not args.samples or not args.samples.endswith('.b8')):
        raise ValueError("--observables is only used with b8 detector input")
    output = Path(args.output_samples)
    input_paths = [Path(p).resolve() for p in (args.circuit, args.samples, args.observables) if p]
    if output.resolve() in input_paths or output.exists():
        raise ValueError("output sample path must not overwrite an existing file or input")
    if output.suffix != '.npz':
        raise ValueError("--output-samples must end in .npz")
    # Input isolation: each arm gets its own detector-error model and its own copy
    # of the detector rows, so an adapter that preprocesses either in place cannot
    # change what the other arm sees or what is saved.
    dets.setflags(write=False)
    source_digest = hashlib.sha256(dets.tobytes()).hexdigest()
    dem_text = str(dem)
    decoders, arm_inputs, isolation = [], [], {}
    for arm, name in (('baseline', args.baseline), ('candidate', args.candidate)):
        arm_dem = dem.copy()
        decoder, error = load_decoder(name, arm_dem)
        if error:
            raise ValueError(error)
        decoders.append(decoder)
        arm_inputs.append((arm, arm_dem, np.array(dets, dtype=np.uint8, copy=True, order='C')))
    outputs = []
    for decoder, (arm, arm_dem, arm_dets) in zip(decoders, arm_inputs):
        outputs.append(_timed_decode(decoder, arm_dets, circuit.num_observables))
        isolation[arm] = {"modified_its_detector_copy": not np.array_equal(arm_dets, dets),
                          "modified_its_model_copy": str(arm_dem) != dem_text}
    if hashlib.sha256(dets.tobytes()).hexdigest() != source_digest or str(dem) != dem_text:
        raise RuntimeError("source detector rows or model changed during decoding")
    (baseline, t_base), (candidate, t_cand) = outputs
    eb = np.any(baseline != obs, axis=1)
    ec = np.any(candidate != obs, axis=1)
    both_correct = int(np.count_nonzero(~eb & ~ec))
    rescued = int(np.count_nonzero(eb & ~ec))
    harmed = int(np.count_nonzero(~eb & ec))
    both_wrong = int(np.count_nonzero(eb & ec))
    p = exact_mcnemar(rescued, harmed)
    ci = paired_interval(rescued, harmed, n, both_wrong, args.ci_method)
    examples = {}
    for name, mask in [('rescued', eb & ~ec), ('harmed', ~eb & ec)]:
        ids = np.flatnonzero(mask)
        order = np.argsort(dets[ids].sum(axis=1), kind='stable')[:args.examples]
        examples[name] = [{"shot_index": int(i), "detectors": np.flatnonzero(dets[i]).tolist(),
                           "baseline_prediction": baseline[i].tolist(),
                           "candidate_prediction": candidate[i].tolist(), "observables": obs[i].tolist()}
                          for i in ids[order]]
    # Exclusive creation protects user files, including against races.
    with open(output, 'xb') as f:
        np.savez_compressed(f, detectors=dets, observables=obs,
                            baseline_predictions=baseline, candidate_predictions=candidate)
    ci_fail = args.ci and ((ci[0] > 0) or
                           (args.max_upper is not None and ci[1] > args.max_upper))
    import importlib.metadata
    versions = {"python": sys.version.split()[0], "stim": stim.__version__, "numpy": np.__version__}
    for package in ("pymatching", "tesseract-decoder"):
        try:
            versions[package] = importlib.metadata.version(package)
        except importlib.metadata.PackageNotFoundError:
            pass
    return {"status": "CI_FAIL" if ci_fail else "OK", "exit_code": int(ci_fail),
            "versions": versions,
            "shots": n, "seed": None if args.samples else args.seed,
            "baseline": args.baseline, "candidate": args.candidate,
            "circuit_sha256": _sha(circuit_path),
            "counts": {"both_correct": both_correct, "rescued": rescued,
                       "harmed": harmed, "both_wrong": both_wrong},
            "net_error_count_candidate_minus_baseline": harmed - rescued,
            "net_error_rate_candidate_minus_baseline": (harmed - rescued) / n,
            "mcnemar_exact_two_sided_p": p,
            "interval_95": {"lower": ci[0], "upper": ci[1],
                "method": args.ci_method,
                "reference": ("Newcombe (1998), Statistics in Medicine 17:2635-2650, method 10"
                    if args.ci_method == "newcombe" else
                    "Hoeffding (1963), JASA 58:13-30, doi:10.1080/01621459.1963.10500830")},
            "examples": examples, "sample_file": str(output), "sample_sha256": _sha(output),
            "timing": {"baseline": t_base, "candidate": t_cand},
            "input_isolation": isolation,
            "ci": {"enabled": args.ci, "alpha_two_sided": 0.05, "max_upper": args.max_upper}}


class _ArgumentParser(argparse.ArgumentParser):
    def error(self, message):
        raise ValueError(message)


def main(argv=None):
    parser = _ArgumentParser(description=__doc__)
    parser.add_argument('--circuit', required=True, help='Stim circuit (also required for saved samples)')
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument('--shots', type=int)
    source.add_argument('--samples', help='NPZ with detectors/observables, or detector b8')
    parser.add_argument('--observables', help='separate b8 observables for b8 detector input')
    parser.add_argument('--baseline', required=True)
    parser.add_argument('--candidate', required=True)
    parser.add_argument('--seed', type=int, default=1)
    parser.add_argument('--examples', type=int, default=5, help='maximum examples per direction')
    parser.add_argument('--output-samples', default='paired-shots.npz')
    parser.add_argument('--ci', action='store_true')
    parser.add_argument('--ci-method', choices=('newcombe', 'hoeffding'), default='newcombe')
    parser.add_argument('--max-upper', type=float, help='maximum acceptable upper 95%% bound, in error-rate units; enables CI')
    parser.add_argument('--json', action='store_true')
    try:
        args = parser.parse_args(argv)
        if args.examples < 0 or not 0 <= args.seed < 2**64:
            raise ValueError('--examples must be nonnegative and seed in [0, 2**64)')
        if args.max_upper is not None:
            if not math.isfinite(args.max_upper) or not -1 <= args.max_upper <= 1:
                raise ValueError('--max-upper must be finite and in [-1, 1]')
            args.ci = True
        result = run(args)
    except Exception as exc:
        result = {"status": "ERROR", "exit_code": 2, "message": f"{type(exc).__name__}: {exc}"}
    # The pretty JSON is also the default human-readable report.
    print(json.dumps(result, indent=2, ensure_ascii=False, allow_nan=False))
    return result['exit_code']
