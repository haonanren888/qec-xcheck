"""Bounded provenance and separately decoded Tesseract fault paths."""
import hashlib
import importlib.util


def custom_source_identity(name):
    """Fingerprint the resolved entry module only, not its dependencies or state."""
    if not name.startswith('custom:'):
        return None
    module, _, factory = name[len('custom:'):].rpartition(':')
    try:
        spec = importlib.util.find_spec(module)
        if spec is None or not spec.origin or spec.origin in ('built-in', 'frozen'):
            raise ValueError('entry module has no file-backed origin')
        digest = hashlib.sha256()
        with open(spec.origin, 'rb') as source:
            for chunk in iter(lambda: source.read(1024 * 1024), b''):
                digest.update(chunk)
        return {'status': 'recorded', 'module': module, 'factory': factory,
                'sha256': digest.hexdigest(),
                'scope': 'resolved entry module file only; dependencies, configuration and state are not captured'}
    except Exception as exc:
        return {'status': 'unavailable', 'module': module, 'factory': factory,
                'reason': f'{type(exc).__name__}: {exc}'}


def custom_path(name, dem, syndrome, saved):
    """Opt-in adapter contract: explain_shot(row) returns DEM error indices."""
    import numpy as np
    try:
        from xcheck.distance import _as_decode_batch, _load_custom, _require_decoder_output
        if dem.num_errors > 10_000:
            raise ValueError('DEM mechanism count exceeds path validation limit')
        adapter = _load_custom(name)(dem.copy())
        method = getattr(adapter, 'explain_shot', None)
        if not callable(method):
            return {'status': 'unavailable', 'reason': 'custom adapter does not implement explain_shot'}
        decode = _as_decode_batch(adapter)
        prediction = _require_decoder_output(decode(np.array(syndrome[None, :], copy=True)), 1, len(saved))[0]
        payload = method(np.array(syndrome, dtype=np.uint8, copy=True))
        if not isinstance(payload, dict) or set(payload) != {'dem_error_indices'}:
            raise ValueError('explain_shot must return only {dem_error_indices: list[int]}')
        indices = payload['dem_error_indices']
        if not isinstance(indices, list) or any(type(i) is not int or i < 0 for i in indices):
            raise ValueError('dem_error_indices must be a list of nonnegative integers')
        if len(indices) != len(set(indices)):
            raise ValueError('dem_error_indices must be unique')
        selected = set(indices)
        dparity = np.zeros(len(syndrome), dtype=np.uint8)
        oparity = np.zeros(len(saved), dtype=np.uint8)
        mechanisms = []
        n = 0
        for inst in dem.flattened():
            if inst.type != 'error':
                continue
            if n in selected:
                mechanisms.append({'index': n, 'instruction': str(inst)})
                for target in inst.targets_copy():
                    if target.is_relative_detector_id():
                        dparity[target.val] ^= 1
                    elif target.is_logical_observable_id():
                        oparity[target.val] ^= 1
            n += 1
        if len(mechanisms) != len(selected):
            raise ValueError('dem_error_indices contains an out-of-range index')
        return {'status': 'captured', 'dem_error_indices': indices,
                'mechanisms': mechanisms, 'additional_prediction': prediction.tolist(),
                'additional_prediction_matches_archive': bool(np.array_equal(prediction, saved)),
                'fault_observable_parity': oparity.tolist(),
                'fault_parity_matches_archive': bool(np.array_equal(oparity, saved)),
                'fault_boundary_matches_input': bool(np.array_equal(dparity, syndrome)),
                'provenance': 'Fresh custom adapter: separate decode_batch and explain_shot calls; not the original batch path.'}
    except Exception as exc:
        return {'status': 'unavailable', 'reason': f'{type(exc).__name__}: {exc}'}


def tesseract_path(dem, syndrome, saved):
    """Extra decode only: validate chosen DEM indices against syndrome and saved prediction."""
    import numpy as np
    try:
        import tesseract_decoder
        from xcheck.distance import _require_decoder_output
        config = tesseract_decoder.tesseract.TesseractConfig()
        config.dem = dem.copy()
        decoder = tesseract_decoder.tesseract.TesseractDecoder(config)
        source = np.asarray(syndrome, dtype=bool)
        raw = decoder.decode(source.copy())
        low_confidence = bool(decoder.low_confidence_flag)
        prediction = _require_decoder_output(np.asarray(raw).reshape(1, -1), 1, len(saved))[0]
        indices = list(decoder.decode_to_errors(source.copy()))
        if any(not isinstance(i, (int, np.integer)) or i < 0 for i in indices):
            raise ValueError('decoder returned invalid DEM indices')
        if len(set(indices)) != len(indices):
            raise ValueError('decoder returned duplicate DEM indices')
        desired = set(map(int, indices))
        det_parity = np.zeros(len(syndrome), dtype=np.uint8)
        obs_parity = np.zeros(len(saved), dtype=np.uint8)
        mechanisms = []
        n = 0
        for inst in dem.flattened():
            if inst.type != 'error':
                continue
            if n in desired:
                mechanisms.append({'index': n, 'instruction': str(inst)})
                for target in inst.targets_copy():
                    if target.is_relative_detector_id():
                        det_parity[target.val] ^= 1
                    elif target.is_logical_observable_id():
                        obs_parity[target.val] ^= 1
            n += 1
        if len(mechanisms) != len(desired):
            raise ValueError('decoder returned out-of-range DEM index')
        native_obs = _require_decoder_output(np.asarray(decoder.get_observables_from_errors(indices)).reshape(1, -1), 1, len(saved))[0]
        return {'status': 'captured', 'dem_error_indices': [int(i) for i in indices],
                'mechanisms': mechanisms, 'additional_prediction': prediction.tolist(),
                'additional_prediction_matches_archive': bool(np.array_equal(prediction, saved)),
                'fault_observable_parity': obs_parity.tolist(),
                'fault_parity_matches_archive': bool(np.array_equal(obs_parity, saved)),
                'fault_boundary_matches_input': bool(np.array_equal(det_parity, syndrome)),
                'native_observables_match_parity': bool(np.array_equal(native_obs, obs_parity)),
                'low_confidence': low_confidence,
                'provenance': 'Fresh Tesseract decode and separate decode_to_errors after the paired prediction.'}
    except Exception as exc:
        return {'status': 'unavailable', 'reason': f'{type(exc).__name__}: {exc}'}
