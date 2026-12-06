import json
import sys

import numpy as np
import pytest

from xcheck.paired_shots import main, _timed_decode


class Synthetic:
    def __init__(self):
        self.i = 0
    def decode_batch(self, rows):
        return np.zeros((len(rows), 1), dtype=np.uint8)
    def decode_batch_with_status(self, rows):
        states = ['ok', 'low_confidence', 'invalid', 'timeout']
        state = states[self.i % 4]
        self.i += 1
        return self.decode_batch(rows), [state]


def synthetic(dem):
    return Synthetic()


def ordinary(dem):
    return lambda rows: np.zeros((len(rows), 1), dtype=np.uint8)


def test_four_statuses_and_ci(tmp_path, capsys):
    circuit = tmp_path / 'c.stim'
    circuit.write_text('R 0\nM 0\nDETECTOR rec[-1]\nOBSERVABLE_INCLUDE(0) rec[-1]\n')
    inp = tmp_path / 'in.npz'
    np.savez(inp, detectors=np.zeros((100, 1)), observables=np.zeros((100, 1)))
    module = sys.modules[__name__].__name__
    output = tmp_path / 'out.npz'
    code = main(['--circuit', str(circuit), '--samples', str(inp), '--baseline',
                 f'custom:{module}:ordinary', '--candidate', f'custom:{module}:synthetic',
                 '--output-samples', str(output), '--ci'])
    result = json.loads(capsys.readouterr().out)
    assert code == 1
    assert result['validity_audit']['prediction_only'] == dict(both_correct=100, rescued=0, harmed=0, both_wrong=0)
    assert result['counts'] == dict(both_correct=25, rescued=0, harmed=75, both_wrong=0)
    assert result['validity_audit']['shots_with_changed_cell'] == 75
    assert result['validity_audit']['status_counts']['candidate'] == dict(ok=25, low_confidence=25, invalid=25, timeout=25)
    assert result['ci']['scoring'] == 'strict'
    with np.load(output, allow_pickle=False) as saved:
        assert list(saved['candidate_statuses'][:4]) == ['ok', 'low_confidence', 'invalid', 'timeout']


@pytest.mark.parametrize('value', [['bad'], [], ['ok', 'ok'], 'ok'])
def test_invalid_status_rejected(value):
    def decode(rows):
        return np.zeros((1, 1)), value
    decode.decode_batch_with_status = decode
    with pytest.raises(ValueError):
        _timed_decode(decode, np.zeros((1, 1)), 1)


def test_tesseract_reads_per_shot_low_confidence(monkeypatch):
    import stim
    from xcheck import distance

    class Decoder:
        def __init__(self, config):
            self.low_confidence_flag = False
            self.output = np.zeros(1, dtype=np.uint8)

        def decode(self, row):
            self.low_confidence_flag = bool(row[0])
            self.output[0] = row[0]
            return self.output

    class Config: pass
    class Namespace:
        TesseractConfig = Config
        TesseractDecoder = Decoder
    class Module: tesseract = Namespace

    monkeypatch.setattr(distance, '_import_tesseract', lambda: Module)
    dem = stim.DetectorErrorModel('error(0.1) D0 L0')
    fn, error = distance.load_decoder('tesseract', dem)
    assert error is None
    rows = np.array([[0], [1], [0]])
    predictions, statuses, _ = _timed_decode(fn, rows, 1)
    np.testing.assert_array_equal(predictions, rows)
    assert list(statuses) == ['ok', 'low_confidence', 'ok']
    predictions, statuses = fn.decode_batch_with_status(rows)
    np.testing.assert_array_equal(predictions, rows)
    assert statuses == ['ok', 'low_confidence', 'ok']


def test_missing_predictions_are_not_guessed(tmp_path, capsys):
    class Missing:
        def decode_batch(self, rows): return np.zeros((len(rows), 1))
        def decode_batch_with_status(self, rows): return None, ['timeout']
    prediction, state, _ = _timed_decode(Missing().decode_batch, np.zeros((1, 1)), 1)
    assert prediction.tolist() == [[255]] and list(state) == ['timeout']


def test_missing_prediction_in_report(tmp_path, capsys):
    circuit = tmp_path / 'c.stim'
    circuit.write_text('R 0\nM 0\nDETECTOR rec[-1]\nOBSERVABLE_INCLUDE(0) rec[-1]\n')
    output = tmp_path / 'out.npz'
    module = sys.modules[__name__].__name__
    assert main(['--circuit', str(circuit), '--shots', '4', '--baseline',
                 f'custom:{module}:ordinary', '--candidate', f'custom:{module}:missing',
                 '--output-samples', str(output)]) == 0
    audit = json.loads(capsys.readouterr().out)['validity_audit']
    assert audit['strict']['harmed'] == 4
    assert sum(audit['prediction_only'].values()) == 0
    assert audit['prediction_only_missing_shots'] == 4
    assert audit['shots_with_changed_cell'] == 0


def missing(dem):
    class Missing:
        def decode_batch(self, rows): return np.zeros((len(rows), 1))
        def decode_batch_with_status(self, rows): return None, ['timeout']
    return Missing()


def test_real_tesseract_status_matches_native(monkeypatch):
    import stim
    from xcheck import distance

    native = pytest.importorskip('tesseract_decoder')
    circuit = stim.Circuit.generated('surface_code:rotated_memory_z', distance=3, rounds=3,
                                    after_clifford_depolarization=0.02)
    dem = circuit.detector_error_model(decompose_errors=True)
    rows, _ = circuit.compile_detector_sampler(seed=2).sample(256, separate_observables=True)
    def config():
        c = native.tesseract.TesseractConfig()
        c.det_beam = 1
        c.pqlimit = 1
        return c
    class Namespace:
        TesseractConfig = staticmethod(config)
        TesseractDecoder = native.tesseract.TesseractDecoder
    class Module: tesseract = Namespace
    monkeypatch.setattr(distance, '_import_tesseract', lambda: Module)
    actual, error = distance.load_decoder('tesseract', dem)
    assert error is None
    predictions, statuses, _ = _timed_decode(actual, rows, dem.num_observables)
    c = config(); c.dem = dem
    reference = native.tesseract.TesseractDecoder(c)
    expected = []
    for i, row in enumerate(rows):
        pred = reference.decode(np.ascontiguousarray(row, dtype=bool))
        expected.append('low_confidence' if reference.low_confidence_flag else 'ok')
        np.testing.assert_array_equal(predictions[i], pred)
    assert list(statuses) == expected
    assert 'low_confidence' in expected


def test_real_ldpc_status_checks_convergence_and_syndrome():
    import stim
    from xcheck import distance

    ldpc = pytest.importorskip('ldpc')
    sparse = pytest.importorskip('scipy.sparse')
    # The first error's two components jointly trigger D0 and D1. Their
    # repeated L0 cancels. The components are not independent BP columns.
    dem = stim.DetectorErrorModel('error(0.1) D0 L0 ^ D1 L0\nerror(0.2) D0 D1 D2 L1')
    matrix = sparse.csc_matrix(np.array([[1, 1], [1, 1], [0, 1]], dtype=np.uint8))
    logical = np.array([[0, 0], [0, 1]], dtype=np.uint8)
    native = ldpc.BpDecoder(matrix, error_channel=[0.1, 0.2], max_iter=0,
                           bp_method='minimum_sum', schedule='parallel',
                           omp_thread_count=1, input_vector_type='syndrome')
    rows = np.array([[0, 0, 0], [1, 1, 0], [1, 0, 0], [1, 1, 1], [0, 0, 0]], dtype=np.uint8)
    adapter, error = distance.load_decoder('ldpc-bp', dem)
    assert error is None
    predictions, statuses, timing = _timed_decode(adapter, rows, dem.num_observables)
    assert timing['status_source'] == 'decoder_reported'

    expected = []
    for i, row in enumerate(rows):
        decoded = np.asarray(native.decode(row))
        converged = bool(native.converge)
        np.testing.assert_array_equal(predictions[i], (logical @ decoded) % 2)
        valid = np.array_equal((matrix @ decoded) % 2, row)
        expected.append('ok' if converged and valid else 'invalid')
    assert list(statuses) == expected
    assert expected[0] == expected[-1] == 'ok'
    assert expected[2] == 'invalid'
