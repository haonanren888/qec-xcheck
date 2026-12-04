import pytest
import stim

from xcheck import stim_cirq
from xcheck.stim_cirq import dem_equal, dem_rows


@pytest.mark.parametrize(
    ('left_source', 'right_source', 'expected'),
    [
        ('repeat 3 {\n error(0.125) D0 L0\n shift_detectors 1\n}',
         'repeat 3 {\n error(0.25) D0 L0\n shift_detectors 1\n}', False),
        ('repeat 3 {\n error(0.125) D0 L0\n shift_detectors 1\n}',
         'error(0.125) D0 L0\nerror(0.125) D1 L0\nerror(0.125) D2 L0', True),
        ('shift_detectors 1\nerror(0.125) D0 L0\ndetector D5',
         'shift_detectors 2\nerror(0.125) D0 L0\ndetector D4', False),
    ],
)
def test_dem_comparison_uses_expanded_absolute_targets(left_source, right_source, expected):
    left = stim.DetectorErrorModel(left_source)
    right = stim.DetectorErrorModel(right_source)
    assert dem_equal(dem_rows(left), dem_rows(right)) is expected


def test_identical_folded_model_counts_all_errors_without_expansion(monkeypatch):
    circuit = stim.Circuit.generated(
        'repetition_code:memory', distance=3, rounds=1200, after_clifford_depolarization=0.01
    )
    monkeypatch.setattr(stim_cirq.stimcirq, 'cirq_circuit_to_stim_circuit', lambda _: circuit)

    def expansion_unexpected(_):
        pytest.fail('an identical compact model should not be expanded')

    monkeypatch.setattr(stim_cirq, 'dem_rows', expansion_unexpected)
    result = stim_cirq.check_circuit(circuit, 'identical-long-repeat')
    assert result['status'] == 'pass', result
    assert result['invariants']['dem_errors'] == [10800, 10800]
