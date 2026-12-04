import pytest
import stim

from xcheck import stim_cirq


@pytest.mark.parametrize(
    ('operation', 'expected'),
    [
        ('M(0.125) 0', True),
        ('MR(0.125) 0', True),
        ('MXX(0.125) 0 1', True),
        ('MPP(0.125) X0*X1', True),
        ('M(0) 0', False),
        ('M 0', False),
        ('X_ERROR(0.125) 0', True),
        ('DETECTOR(1, 2, 3)', False),
    ],
)
def test_noise_classification_respects_measurement_probabilities(operation, expected):
    assert stim_cirq.has_noise(stim.Circuit(operation)) is expected


def test_noisy_measurements_in_a_repeat_use_the_error_model(monkeypatch):
    circuit = stim.Circuit('REPEAT 3 {\n R 0\n M(0.5) 0\n DETECTOR rec[-1]\n}')

    def sample_unexpected(_):
        pytest.fail('independent draws cannot compare two noisy round trips')

    monkeypatch.setattr(stim_cirq, 'detector_sample', sample_unexpected)
    result = stim_cirq.check_circuit(circuit, 'nested-measurement-noise')
    assert result['status'] == 'pass', result
    assert result['invariants']['dem_errors'] == [3, 3]
    assert result['invariants']['detector_sample_equal'] is None
