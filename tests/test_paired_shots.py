import json
import math
import sys

import numpy as np
import pytest
import stim

from xcheck.paired_shots import exact_mcnemar, main, paired_interval


def baseline(dem):
    return lambda dets: np.zeros((len(dets), dem.num_observables), dtype=np.uint8)


def candidate(dem):
    return lambda dets: dets[:, :1]


def test_exact_statistics():
    assert exact_mcnemar(1, 3) == pytest.approx(0.625)
    assert exact_mcnemar(0, 0) == 1
    assert exact_mcnemar(1000, 0) == pytest.approx(2 ** -999)
    radius = math.sqrt(2 * math.log(40) / 6)
    assert paired_interval(1, 3, 6, method='hoeffding') == pytest.approx(
        [max(-1, 1/3-radius), min(1, 1/3+radius)])


def test_newcombe_manual_and_wald():
    # n=6, both wrong=1, rescued=1, harmed=3: p1=4/6, p2=2/6,
    # d=1/3; phi=(1/6 - (4/6)*(2/6))/sqrt((4/6)*(2/6)*(2/6)*(4/6))=-1/4.
    # With z=1.95996398454, Wilson limits are (0.299993315138, 0.903228588894)
    # and (0.096771411106, 0.700006684862). Substituting those limits and phi
    # into method 10 yields the two bounds independently written below.
    assert paired_interval(1, 3, 6, 1) == pytest.approx(
        [-0.246428140725, 0.707370574287], abs=1e-12)
    # Wald: d +/- z*sqrt(((b+c)/n-d^2)/n), not a score calculation.
    assert paired_interval(1, 3, 6, 1, 'wald') == pytest.approx(
        [-0.263064714572, 0.929731381239], abs=1e-12)
    new = paired_interval(205, 528, 1_000_000, 575)
    wald = paired_interval(205, 528, 1_000_000, 575, 'wald')
    assert new == pytest.approx([0.000270371539742, 0.000376832595240], abs=1e-12)
    assert wald == pytest.approx([0.000269939765, 0.000376060235], abs=1e-12)
    assert new[0] > 0 and max(abs(a-b) for a,b in zip(new, wald)) < 1e-5


# Newcombe (1998), Statistics in Medicine 17:2635-2650, Table III, method 10
# (pp. 2640-2641). Cells (e, f, g, h) = (both wrong, harmed, rescued, both
# correct); limits are printed to four decimals.
NEWCOMBE_TABLE_III_METHOD_10 = [
    ((36, 12, 2, 0), (0.0569, 0.3404)), ((20, 12, 2, 16), (0.0562, 0.3292)),
    ((18, 12, 2, 18), (0.0562, 0.3290)), ((36, 14, 0, 0), (0.1528, 0.4167)),
    ((35, 14, 0, 1), (0.1461, 0.4175)), ((18, 14, 0, 18), (0.1441, 0.3963)),
    ((2, 97, 1, 0), (0.8721, 0.9854)), ((1, 97, 1, 1), (0.8736, 0.9850)),
    ((0, 29, 1, 0), (0.6666, 0.9882)), ((2, 98, 0, 0), (0.9178, 0.9945)),
    ((1, 98, 0, 1), (0.9171, 0.9916)), ((0, 30, 0, 0), (0.8395, 1.0)),
    ((54, 0, 0, 0), (-0.0664, 0.0664)), ((53, 0, 0, 1), (-0.0729, 0.0729)),
    ((30, 0, 0, 24), (-0.0358, 0.0358)), ((29, 0, 0, 25), (-0.0354, 0.0354)),
    ((28, 0, 0, 26), (-0.0352, 0.0352)), ((27, 0, 0, 27), (-0.0351, 0.0351)),
]


@pytest.mark.parametrize('cells, limits', NEWCOMBE_TABLE_III_METHOD_10)
def test_newcombe_table_iii_method_10(cells, limits):
    e, f, g, h = cells
    lo, hi = paired_interval(g, f, e + f + g + h, e)
    assert lo == pytest.approx(limits[0], abs=1.01e-4)
    assert hi == pytest.approx(limits[1], abs=1.01e-4)


def test_newcombe_method_10_differs_from_method_8():
    # Same paper, Table III, cells 20/12/2/16: method 8 (uncorrected phi) gives
    # [0.0618, 0.3242]; method 10 gives [0.0562, 0.3292].
    lo, hi = paired_interval(2, 12, 50, 20)
    assert abs(lo - 0.0618) > 5e-3 and abs(hi - 0.3242) > 4e-3


@pytest.mark.parametrize('n,b,c,w', [(1,0,0,0), (1,0,0,1), (1,0,1,0),
    (1,1,0,0), (2,0,0,1), (2,0,1,0), (2,1,0,0), (6,0,0,3), (6,1,3,1)])
def test_interval_boundaries(n, b, c, w):
    for method in ('newcombe', 'wald', 'hoeffding'):
        lo, hi = paired_interval(b, c, n, w, method)
        assert -1 <= lo <= (c-b)/n <= hi <= 1



def test_paired_cli_replay_and_ci(tmp_path, capsys):
    circuit = tmp_path / 'c.stim'
    circuit.write_text('R 0\nM 0\nDETECTOR rec[-1]\nOBSERVABLE_INCLUDE(0) rec[-1]\n')
    source = tmp_path / 'in.npz'
    np.savez(source, detectors=np.array([[0],[1],[1],[1],[1],[0]]),
             observables=np.array([[0],[1],[0],[0],[0],[1]]))
    module = sys.modules[__name__].__name__
    output = tmp_path / 'out.npz'
    args = ['--circuit', str(circuit), '--samples', str(source), '--baseline',
            f'custom:{module}:baseline', '--candidate', f'custom:{module}:candidate',
            '--output-samples', str(output), '--examples', '2', '--json']
    assert main(args) == 0
    result = json.loads(capsys.readouterr().out)
    assert result['counts'] == {'both_correct': 1, 'rescued': 1, 'harmed': 3, 'both_wrong': 1}
    assert result['mcnemar_exact_two_sided_p'] == pytest.approx(.625)
    assert result['interval_95']['lower'] == paired_interval(1, 3, 6, 1)[0]
    assert result['interval_95']['method'] == 'newcombe'
    assert len(result['examples']['harmed']) == 2
    with np.load(output) as saved:
        assert np.array_equal(saved['detectors'], np.load(source)['detectors'])
        assert saved['candidate_predictions'].shape == (6, 1)
    replay = tmp_path / 'replay.npz'
    args[3] = str(output)
    args[9] = str(replay)
    assert main(args + ['--max-upper', '0']) == 1
    replayed = json.loads(capsys.readouterr().out)
    assert replayed['counts'] == result['counts']
    assert replayed['sample_sha256'] != ''


def test_same_decoder_and_bad_data(tmp_path, capsys):
    circuit = tmp_path / 'c.stim'
    circuit.write_text('R 0\nM 0\nDETECTOR rec[-1]\nOBSERVABLE_INCLUDE(0) rec[-1]\n')
    module = sys.modules[__name__].__name__
    output = tmp_path / 'out.npz'
    args = ['--circuit', str(circuit), '--shots', '10', '--baseline', f'custom:{module}:baseline',
            '--candidate', f'custom:{module}:baseline', '--output-samples', str(output), '--ci', '--json']
    assert main(args) == 0
    result = json.loads(capsys.readouterr().out)
    assert result['counts']['rescued'] == result['counts']['harmed'] == 0
    assert main(args) == 2  # will not overwrite retained sample
    assert json.loads(capsys.readouterr().out)['status'] == 'ERROR'


def test_b8_input(tmp_path, capsys):
    circuit = tmp_path / 'c.stim'
    circuit.write_text('R 0\nM 0\nDETECTOR rec[-1]\nOBSERVABLE_INCLUDE(0) rec[-1]\n')
    (tmp_path / 'd.b8').write_bytes(bytes([0, 1]))
    (tmp_path / 'o.b8').write_bytes(bytes([0, 1]))
    module = sys.modules[__name__].__name__
    args = ['--circuit', str(circuit), '--samples', str(tmp_path/'d.b8'), '--observables', str(tmp_path/'o.b8'),
            '--baseline', f'custom:{module}:baseline', '--candidate', f'custom:{module}:candidate',
            '--output-samples', str(tmp_path/'out.npz'), '--json']
    assert main(args) == 0
    assert json.loads(capsys.readouterr().out)['counts']['rescued'] == 1


def test_ci_method_changes_decision(tmp_path, capsys):
    circuit = tmp_path / 'c.stim'
    circuit.write_text('R 0\nM 0\nDETECTOR rec[-1]\nOBSERVABLE_INCLUDE(0) rec[-1]\n')
    source = tmp_path / 'input.npz'
    # 20 harmed out of 100; exact McNemar is significant, Hoeffding includes zero.
    np.savez(source, detectors=np.array([[1]] * 20 + [[0]] * 80),
             observables=np.zeros((100, 1), dtype=np.uint8))
    module = sys.modules[__name__].__name__
    args = ['--circuit', str(circuit), '--samples', str(source), '--baseline',
            f'custom:{module}:baseline', '--candidate', f'custom:{module}:candidate', '--ci']
    assert main(args + ['--output-samples', str(tmp_path/'new.npz')]) == 1
    new = json.loads(capsys.readouterr().out)
    assert new['interval_95']['lower'] > 0
    assert main(args + ['--ci-method', 'hoeffding', '--output-samples', str(tmp_path/'old.npz')]) == 0
    old = json.loads(capsys.readouterr().out)
    assert old['interval_95']['method'] == 'hoeffding'
    assert old['interval_95']['lower'] < 0 and old['mcnemar_exact_two_sided_p'] < .05


# Input-isolation counterexamples (reported 2026-12-06 against the first 0.6.0 candidate):
# an adapter that preprocesses detector rows or the detector error model in place
# must not change what the other arm decodes or what is saved.
def iso_identity(_dem):
    return lambda dets: dets[:, :1].copy()


def iso_in_place_adapter(_dem):
    def decode(dets):
        prediction = dets[:, :1].copy()
        dets[:, :1] ^= 1
        return prediction
    return decode


def iso_preprocess_model(dem):
    dem.append('error', 0.2, [stim.target_relative_detector_id(0), stim.target_logical_observable_id(0)])
    return iso_identity(dem)


def iso_checks_model(dem):
    invert = dem.num_errors != 1
    return lambda dets: (dets[:, :1] ^ invert).copy()


@pytest.mark.parametrize('base, cand, mutated', [
    ('iso_identity', 'iso_checks_model', None),
    ('iso_in_place_adapter', 'iso_identity', 'modified_its_detector_copy'),
    ('iso_preprocess_model', 'iso_checks_model', 'modified_its_model_copy'),
])
def test_input_isolation_between_arms(tmp_path, capsys, base, cand, mutated):
    circuit = tmp_path / 'c.stim'
    circuit.write_text('R 0\nX_ERROR(0.1) 0\nM 0\nDETECTOR rec[-1]\nOBSERVABLE_INCLUDE(0) rec[-1]\n')
    rows = (np.arange(12, dtype=np.uint8) % 2).reshape(12, 1)
    source = tmp_path / 'in.npz'
    np.savez(source, detectors=rows, observables=rows)
    before = source.read_bytes()
    module = sys.modules[__name__].__name__
    output = tmp_path / 'out.npz'
    args = ['--circuit', str(circuit), '--samples', str(source), '--baseline', f'custom:{module}:{base}',
            '--candidate', f'custom:{module}:{cand}', '--output-samples', str(output), '--ci', '--json']
    assert main(args) == 0
    result = json.loads(capsys.readouterr().out)
    assert result['counts'] == {'both_correct': 12, 'rescued': 0, 'harmed': 0, 'both_wrong': 0}
    assert source.read_bytes() == before
    with np.load(output) as saved:
        assert np.array_equal(saved['detectors'], rows)
        assert np.array_equal(saved['baseline_predictions'], rows)
        assert np.array_equal(saved['candidate_predictions'], rows)
    flags = result['input_isolation']
    assert flags['candidate'] == {'modified_its_detector_copy': False, 'modified_its_model_copy': False}
    expected = {'modified_its_detector_copy': False, 'modified_its_model_copy': False}
    if mutated:
        expected[mutated] = True
    assert flags['baseline'] == expected


def test_package_version_matches_metadata():
    import importlib.metadata
    import xcheck
    # Match the revised release candidate metadata.
    assert xcheck.__version__ == "0.9.0rc1"
    try:
        installed = importlib.metadata.version("qec-xcheck")
    except importlib.metadata.PackageNotFoundError:
        return  # running from a source tree that is not installed
    assert installed == xcheck.__version__
