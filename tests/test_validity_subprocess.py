import json
import os
from pathlib import Path
import subprocess
import sys

import numpy as np

SOURCE = Path(__file__).resolve().parents[1]


def test_missing_and_low_confidence_replay_cli(tmp_path):
    (tmp_path / 'adapter.py').write_text('''import numpy as np
class Decoder:
    def __init__(self, state): self.state = state
    def decode_batch(self, rows): return np.zeros((len(rows), 1), dtype=np.uint8)
    def decode_batch_with_status(self, rows):
        return (None if self.state == "timeout" else self.decode_batch(rows)), [self.state]
    def explain_shot(self, row): return {"dem_error_indices": []}
def missing(dem): return Decoder("timeout")
def low(dem): return Decoder("low_confidence")
def ok(dem): return Decoder("ok")
''')
    circuit = tmp_path/'c.stim'
    circuit.write_text('R 0\nM 0\nDETECTOR rec[-1]\nOBSERVABLE_INCLUDE(0) rec[-1]\n')
    paths = [str(tmp_path)]
    if (SOURCE / 'xcheck' / '__init__.py').is_file():
        paths.append(str(SOURCE))
    if inherited_path := os.environ.get('PYTHONPATH'):
        paths.append(inherited_path)
    env = dict(os.environ, PYTHONPATH=os.pathsep.join(paths), PYTHONDONTWRITEBYTECODE='1',
               MPLCONFIGDIR=str(tmp_path / 'mplconfig'), XDG_CACHE_HOME=str(tmp_path / 'xdg_cache'))

    def cli(*args):
        p = subprocess.run([sys.executable, '-m', 'xcheck', *map(str, args)], cwd=tmp_path,
                           env=env, text=True, capture_output=True, timeout=30)
        return p, json.loads(p.stdout)

    def replay(path, candidate):
        return cli('explain-shot', path, 0, '--replay',
                   '--allow-custom-decoder', 'custom:adapter:ok',
                   '--allow-custom-decoder', f'custom:adapter:{candidate}')

    archive = tmp_path/'out.npz'
    p, paired = cli('paired-shots', '--circuit', circuit, '--shots', 1, '--baseline', 'custom:adapter:ok',
                    '--candidate', 'custom:adapter:missing', '--output-samples', archive, '--capture-path-shot', '0')
    assert p.returncode == 0 and paired['counts']['harmed'] == 1
    assert paired['examples']['harmed'][0]['candidate_prediction'] is None
    p, denied = cli('explain-shot', archive, 0, '--replay', '--allow-custom-decoder', 'custom:adapter:ok')
    assert (p.returncode, denied['status']) == (2, 'ERROR')
    assert 'custom:adapter:missing' in denied['message']
    p, explained = replay(archive, 'missing')
    assert p.returncode == 0, p.stdout + p.stderr
    arm = explained['arms']['candidate']
    assert explained['difference'] == 'Candidate: harmed.'
    assert arm['archived_status'] == 'timeout' and arm['archived_prediction'] is None
    assert arm['prediction_correct'] is None and not arm['correct']
    assert arm['replay']['matches_archive'] and arm['replay']['status_matches_archive']
    assert arm['path']['reason'] == 'missing prediction'
    assert arm['archived_path'] == {'status': 'unavailable', 'reason': 'missing prediction'}
    with np.load(archive, allow_pickle=False) as source:
        values = {k: np.array(source[k], copy=True) for k in source.files}
    assert values['candidate_predictions'].tolist() == [[255]]

    # The same adapter can expose different prediction and status-aware calls.
    # An old archive follows the original prediction-only replay contract.
    legacy_values = {key: value for key, value in values.items() if not key.endswith('_statuses')}
    legacy_values['candidate_predictions'] = np.array([[0]], dtype=np.uint8)
    legacy = tmp_path / 'legacy.npz'
    np.savez_compressed(legacy, **legacy_values)
    p, explained = replay(legacy, 'missing')
    assert (p.returncode, explained['status']) == (0, 'OK')
    legacy_arm = explained['arms']['candidate']
    assert legacy_arm['archived_status'] is None and legacy_arm['replay']['status_matches_archive'] is None
    assert legacy_arm['archived_prediction'] == legacy_arm['replay']['prediction'] == [0]

    values['candidate_statuses'][0] = 'invalid'
    mismatch = tmp_path/'mismatch.npz'
    np.savez_compressed(mismatch, **values)
    p, explained = replay(mismatch, 'missing')
    assert p.returncode == 1 and explained['status'] == 'REPLAY_MISMATCH'
    assert explained['arms']['candidate']['replay']['prediction_matches_archive']
    assert not explained['arms']['candidate']['replay']['status_matches_archive']
    low = tmp_path/'low.npz'
    p, paired = cli('paired-shots', '--circuit', circuit, '--shots', 1, '--baseline', 'custom:adapter:ok',
                    '--candidate', 'custom:adapter:low', '--output-samples', low)
    assert p.returncode == 0
    p, explained = replay(low, 'low')
    assert p.returncode == 0 and explained['difference'] == 'Candidate: harmed.'
    assert explained['arms']['candidate']['prediction_correct'] is True
    assert explained['arms']['candidate']['correct'] is False
    assert explained['arms']['candidate']['replay']['matches_archive']
    values['candidate_statuses'][0] = 'ok'
    invalid = tmp_path/'invalid.npz'
    np.savez_compressed(invalid, **values)
    p, explained = cli('explain-shot', invalid, 0)
    assert p.returncode == 2 and explained['status'] == 'ERROR'

    incomplete = tmp_path / 'incomplete.npz'
    del values['baseline_statuses']
    np.savez_compressed(incomplete, **values)
    p, explained = cli('explain-shot', incomplete, 0)
    assert (p.returncode, explained['status']) == (2, 'ERROR')
    assert 'both status arrays' in explained['message']
