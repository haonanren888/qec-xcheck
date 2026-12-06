"""Explain one retained paired shot; indices are zero-based."""
import argparse
from bisect import bisect_right
import importlib.metadata
import json
import sys
from pathlib import Path

from xcheck import __version__
from xcheck.distance import extract_faults, load_decoder, _require_decoder_output
from xcheck.paired_shots import _NO_PREDICTION, _SHOT_STATUSES, _bits, _prediction_record, _sha, _timed_decode
from xcheck.decoder_evidence import custom_path, custom_source_identity, tesseract_path


_MAX_DENSE_BYTES = 8 * 1024 * 1024
_MAX_PAIR_CHECKS = 200_000
_MAX_MECHANISMS = 10_000


def minimum_faults(dem, detectors, truth, max_weight=2, max_pair_checks=_MAX_PAIR_CHECKS):
    """Exact minimum through weight 2 or 3, with explicit work limits."""
    import numpy as np

    if max_weight not in (2, 3) or not 0 <= max_pair_checks <= _MAX_PAIR_CHECKS:
        raise ValueError('invalid search weight or pair-check budget')
    dense_bytes = int(dem.num_errors) * (len(detectors) + len(truth))
    if dense_bytes > _MAX_DENSE_BYTES or dem.num_errors > _MAX_MECHANISMS:
        return {'status': 'search_resource_limit', 'search_max_weight': max_weight,
                'completed_through_weight': None, 'weight': None, 'mechanisms': [],
                'minimum_set_count': None, 'examples': [], 'examples_truncated': None,
                'estimated_dense_bytes': dense_bytes, 'dense_bytes_limit': _MAX_DENSE_BYTES,
                'mechanism_count': int(dem.num_errors), 'mechanism_limit': _MAX_MECHANISMS,
                'interpretation': 'Search not performed: dense signature estimate or mechanism count exceeds limit; other process memory is not bounded.'}
    faults = extract_faults(dem)
    vectors = np.concatenate((faults['syndromes'], faults['observables']), axis=1)
    target = np.concatenate((detectors, truth)).tobytes()
    zero = bytes(len(detectors) + len(truth))
    examples = []
    count = 0
    weight = None
    limit = 5
    if target == zero:
        weight, count, examples = 0, 1, [[]]
    by_signature = {}
    for i, v in enumerate(vectors):
        by_signature.setdefault(v.tobytes(), []).append(i)
    if weight is None and target in by_signature:
        ids = by_signature[target]
        weight, count = 1, len(ids)
        examples = [[i] for i in ids[:limit]]
    if weight is None:
        t = np.frombuffer(target, dtype=np.uint8)
        for i, v in enumerate(vectors):
            ids = by_signature.get(np.bitwise_xor(v, t).tobytes(), [])
            start = bisect_right(ids, i)
            count += len(ids) - start
            for j in ids[start:start + max(0, limit - len(examples))]:
                examples.append([i, j])
        if count:
            weight = 2
    pair_checks = 0
    required_pair_checks = 0
    budget_exceeded = False
    if weight is None and max_weight == 3:
        n = len(vectors)
        required_pair_checks = (n - 1) * (n - 2) // 2 if n >= 3 else 0
        if required_pair_checks > max_pair_checks:
            budget_exceeded = True
        else:
            t = np.frombuffer(target, dtype=np.uint8)
            for i in range(n - 2):
                partial = np.bitwise_xor(vectors[i], t)
                for j in range(i + 1, n - 1):
                    pair_checks += 1
                    ids = by_signature.get(np.bitwise_xor(partial, vectors[j]).tobytes(), [])
                    start = bisect_right(ids, j)
                    count += len(ids) - start
                    for k in ids[start:start + max(0, limit - len(examples))]:
                        examples.append([i, j, k])
            if count:
                weight = 3
    def describe(indices):
        return [{'index': i, 'instruction': faults['texts'][i]} for i in indices]
    status = ('minimum_proven' if weight is not None else
              'search_budget_exceeded' if budget_exceeded else f'not_found_through_weight_{max_weight}')
    return {'status': status,
            'search_max_weight': max_weight, 'weight': weight,
            'completed_through_weight': weight if weight is not None else (2 if budget_exceeded else max_weight),
            'pair_checks': pair_checks, 'required_pair_checks': required_pair_checks,
            'pair_check_budget': max_pair_checks,
            'estimated_dense_bytes': dense_bytes, 'dense_bytes_limit': _MAX_DENSE_BYTES,
            'mechanisms': describe(examples[0]) if examples else [],
            'minimum_set_count': None if budget_exceeded else count,
            'examples': [describe(indices) for indices in examples],
            'examples_truncated': None if budget_exceeded else count > len(examples),
            'interpretation': 'Minimum-cardinality DEM explanations consistent with detector and observable parity; these do not identify the physical faults.'}


def circuit_locations(circuit, dem, minimum):
    """Map displayed DEM mechanisms to Stim's single-circuit-error candidates."""
    import stim

    ids = sorted({item['index'] for example in minimum['examples'] for item in example})
    instructions = [inst for inst in dem.flattened() if inst.type == 'error'] if ids else []
    results = []
    for index in ids:
        try:
            filtered = stim.DetectorErrorModel(str(instructions[index]))
            explained = circuit.explain_detector_error_model_errors(dem_filter=filtered)
            locations = [str(loc) for item in explained for loc in item.circuit_error_locations]
            results.append({'dem_index': index,
                'status': 'candidates_found' if locations else 'no_single_circuit_error_found',
                'candidate_count': len(locations), 'candidates': locations[:3],
                'candidates_truncated': len(locations) > 3})
        except Exception as exc:
            results.append({'dem_index': index, 'status': 'mapping_unavailable',
                            'reason': f'{type(exc).__name__}: {exc}'})
    return {'scope': 'Only mechanisms in displayed minimum-set examples; Stim maps DEM effects to possible individual circuit errors, not the actual sampled fault.',
            'mechanisms': results}


def _archive_predictions(value, statuses, rows, columns, arm):
    import numpy as np

    if value.shape != (rows, columns):
        raise ValueError(f'{arm} predictions have invalid shape')
    if statuses is None:
        return _bits(value, columns, f'{arm}_predictions')
    if statuses.shape != (rows,) or not np.all(np.isin(statuses, _SHOT_STATUSES)):
        raise ValueError(f'{arm} statuses invalid')
    binary = np.all((value == 0) | (value == 1), axis=1)
    missing = np.all(value == _NO_PREDICTION, axis=1)
    if not np.all(binary | (missing & (statuses != 'ok'))):
        raise ValueError(f'{arm} prediction invalid for its status')
    return np.ascontiguousarray(value, dtype=np.uint8)


def explain(path, shot, manifest=None, circuit_path=None, replay=False, max_weight=2,
            max_pair_checks=_MAX_PAIR_CHECKS, *, allow_custom_decoders=()):
    """Inspect one shot. Only caller-approved custom identifiers may be replayed."""
    import numpy as np
    import stim

    with np.load(path, allow_pickle=False) as data:
        metadata = json.loads(str(data['metadata_json'].item())) if 'metadata_json' in data else None
        arrays = {key: np.array(data[key], copy=True) for key in
                  ('detectors', 'observables', 'baseline_predictions', 'candidate_predictions')}
        status_keys = ('baseline_statuses', 'candidate_statuses')
        if any(key in data for key in status_keys) and not all(key in data for key in status_keys):
            raise ValueError('archive must contain both status arrays or neither')
        archived_statuses = {arm: data[f'{arm}_statuses'] for arm in ('baseline', 'candidate')} if all(
            key in data for key in status_keys) else {}
    if metadata is None:
        if not manifest or not circuit_path:
            raise ValueError('legacy archive requires --manifest paired-shots.json and --circuit original.stim')
        metadata = json.loads(Path(manifest).read_text())
        if _sha(path) != metadata['sample_sha256'] or _sha(circuit_path) != metadata['circuit_sha256']:
            raise ValueError('archive or circuit SHA-256 does not match manifest')
        circuit = stim.Circuit.from_file(str(circuit_path))
        provenance = 'legacy manifest: archive and circuit SHA-256 verified'
    else:
        if manifest or circuit_path:
            raise ValueError('embedded archive does not require --manifest or --circuit')
        if metadata.get('format') != 1:
            raise ValueError('unsupported metadata format')
        circuit = stim.Circuit(metadata['circuit'])
        provenance = 'embedded metadata; archive authenticity is not independently verified'
    names = {arm: metadata[arm] for arm in ('baseline', 'candidate')}
    if not all(isinstance(name, str) for name in names.values()):
        raise ValueError('archive decoder names must be strings')
    if replay:
        approved = set(allow_custom_decoders)
        denied = sorted({name for name in names.values()
                         if name.startswith('custom:') and name not in approved})
        if denied:
            identifiers = ', '.join(repr(name) for name in denied)
            raise ValueError(f'custom replay requires an exact --allow-custom-decoder for {identifiers}')

    dem = circuit.detector_error_model(decompose_errors=True)
    dets = _bits(arrays['detectors'], circuit.num_detectors, 'detectors')
    obs = _bits(arrays['observables'], circuit.num_observables, 'observables')
    if circuit.num_observables < 1:
        raise ValueError('circuit must have at least one observable')
    base, cand = (_archive_predictions(arrays[f'{arm}_predictions'], archived_statuses.get(arm),
                                       len(dets), circuit.num_observables, arm)
                  for arm in ('baseline', 'candidate'))
    if not len(dets) or len(obs) != len(dets):
        raise ValueError('arrays must have equal nonzero row counts')
    if not 0 <= shot < len(dets):
        raise ValueError('shot index out of range')
    d, truth = dets[shot], obs[shot]
    bw, cw = bool(np.any(base[shot] != truth)), bool(np.any(cand[shot] != truth))
    if archived_statuses:
        bw = bw or archived_statuses['baseline'][shot] != 'ok'
        cw = cw or archived_statuses['candidate'][shot] != 'ok'
    category = {(True, False): 'rescued', (False, True): 'harmed',
                (False, False): 'both correct', (True, True): 'both wrong'}[bw, cw]
    result = {'status': 'OK', 'shot_index_zero_based': shot, 'archive_sha256': _sha(path),
              'provenance': provenance, 'triggered_detectors': np.flatnonzero(d).tolist(),
              'truth': truth.tolist(), 'difference': f'Candidate: {category}.',
              'minimum_fault_set': minimum_faults(dem, d, truth, max_weight, max_pair_checks), 'arms': {}}
    if result['minimum_fault_set']['status'] in ('search_budget_exceeded', 'search_resource_limit'):
        result['status'] = 'SEARCH_INCOMPLETE'
    result['circuit_error_candidates'] = circuit_locations(circuit, dem, result['minimum_fault_set'])
    mismatch = False
    source_mismatch = False
    for arm, saved in [('baseline', base[shot]), ('candidate', cand[shot])]:
        name = names[arm]
        archived_prediction = _prediction_record(saved)
        status = str(archived_statuses[arm][shot]) if archived_statuses else None
        predicted_correct = None if archived_prediction is None else bool(np.array_equal(saved, truth))
        details = {'decoder': name, 'archived_prediction': archived_prediction,
                   'archived_status': status, 'prediction_correct': predicted_correct,
                   'correct': bool(predicted_correct and (status is None or status == 'ok')),
                   'path': {'status': 'not_replayed'}}
        details['archived_path'] = metadata.get('captured_paths', {}).get(str(shot), {}).get(
            arm, {'status': 'not_captured'})
        if name.startswith('custom:'):
            source = metadata.get('custom_decoder_sources', {}).get(arm)
            details['custom_source'] = {'status': 'not_recorded'}
            if source:
                details['custom_source'] = {'status': 'not_checked', 'archived': source}
        if replay:
            if name.startswith('custom:') and source:
                current = custom_source_identity(name)
                before, after = source['before_decode'], source['after_decode']
                if before.get('status') == 'recorded':
                    same = (after.get('status') == 'recorded' and current.get('status') == 'recorded'
                            and before.get('sha256') == after.get('sha256') == current.get('sha256')
                            and before.get('module') == current.get('module')
                            and before.get('factory') == current.get('factory'))
                    details['custom_source'] = {'status': 'match' if same else 'mismatch',
                                                'archived': source, 'current': current}
                    if not same:
                        details['replay'] = {'status': 'not_run_source_mismatch'}
                        details['path'] = {'status': 'not_run_source_mismatch'}
                        source_mismatch = True
                        result['arms'][arm] = details
                        continue
                else:
                    details['custom_source'] = {'status': 'unverified', 'archived': source, 'current': current}
            decoder, error = load_decoder(name, dem.copy())
            if error:
                raise ValueError(error)
            replay_rows = np.array(d[None, :], copy=True)
            if status is None:
                prediction = _require_decoder_output(decoder(replay_rows), 1, len(truth))[0]
                replay_status = same_status = status_source = None
            else:
                predictions, statuses, timing = _timed_decode(decoder, replay_rows, len(truth))
                prediction = predictions[0]
                replay_status = str(statuses[0])
                same_status = replay_status == status
                status_source = timing['status_source']
            same_prediction = bool(np.array_equal(prediction, saved))
            same = same_prediction and same_status is not False
            mismatch |= not same
            replay_prediction = _prediction_record(prediction)
            details['replay'] = {'prediction': replay_prediction, 'status': replay_status,
                                 'status_source': status_source,
                                 'prediction_matches_archive': same_prediction,
                                 'status_matches_archive': same_status, 'matches_archive': same}
            details['path'] = {'status': 'unavailable', 'reason': 'decoder adapter exposes predictions only'}
            if archived_prediction is None or replay_prediction is None:
                details['path'] = {'status': 'unavailable', 'reason': 'missing prediction'}
            elif name in ('pymatching', 'pymatching-correlated'):
                import pymatching
                correlated = name == 'pymatching-correlated'
                try:
                    matcher = pymatching.Matching.from_detector_error_model(dem.copy(), enable_correlations=correlated)
                    edges = matcher.decode_to_edges_array(np.array(d, copy=True), enable_correlations=correlated)
                    details['path'] = {'status': 'redecoded', 'edges': edges.tolist(),
                        'note': 'Edges are freshly decoded, not archived; -1 denotes boundary. Check replay match and version before attributing to archived run.'}
                except Exception as exc:
                    details['path'] = {'status': 'unavailable', 'reason': f'{type(exc).__name__}: {exc}'}
            elif name == 'tesseract':
                details['path'] = tesseract_path(dem, d, saved)
                if details['path']['status'] == 'captured':
                    details['path']['status'] = 'redecoded'
            elif name.startswith('custom:'):
                details['path'] = custom_path(name, dem, d, saved)
                if details['path']['status'] == 'captured':
                    details['path']['status'] = 'redecoded'
        result['arms'][arm] = details
    result['archived_versions'] = metadata.get('versions', {})
    current = {'xcheck': __version__, 'python': sys.version.split()[0],
               'stim': stim.__version__, 'numpy': np.__version__}
    for pkg in ('pymatching', 'tesseract-decoder', 'ldpc'):
        try:
            current[pkg] = importlib.metadata.version(pkg)
        except importlib.metadata.PackageNotFoundError:
            pass
    result['current_versions'] = current
    result['version_differences'] = {k: {'archived': v, 'current': current.get(k)} for k, v in metadata.get('versions', {}).items() if current.get(k) != v}
    if mismatch:
        result['status'] = 'REPLAY_MISMATCH'
    elif source_mismatch:
        result['status'] = 'SOURCE_MISMATCH'
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('archive')
    parser.add_argument('shot', type=int, help='zero-based shot index')
    parser.add_argument('--manifest', help='paired-shots JSON for a legacy archive')
    parser.add_argument('--circuit', help='original circuit for a legacy archive')
    parser.add_argument('--replay', action='store_true')
    parser.add_argument('--allow-custom-decoder', metavar='custom:module:factory',
                        action='append', default=[],
                        help='authorize one exact, trusted custom decoder for replay; repeat for each')
    parser.add_argument('--max-weight', type=int, choices=(2, 3), default=2,
                        help='search minimum DEM mechanism count through this weight (default 2)')
    parser.add_argument('--max-pair-checks', type=int, default=_MAX_PAIR_CHECKS,
                        help='weight-3 pair-check budget, 0 to 200000 (default 200000)')
    args = parser.parse_args(argv)
    try:
        result = explain(args.archive, args.shot, args.manifest, args.circuit, args.replay,
                         args.max_weight, args.max_pair_checks,
                         allow_custom_decoders=args.allow_custom_decoder)
        code = (1 if result['status'] == 'REPLAY_MISMATCH' else
                4 if result['status'] == 'SOURCE_MISMATCH' else
                3 if result['status'] == 'SEARCH_INCOMPLETE' else 0)
    except Exception as exc:
        result, code = {'status': 'ERROR', 'message': f'{type(exc).__name__}: {exc}'}, 2
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return code
