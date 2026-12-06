"""Real CLI tests for the optional custom adapter path contract."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import numpy as np
import pytest
import stim


tesseract_decoder = pytest.importorskip('tesseract_decoder')

REPO = Path(__file__).resolve().parents[1]
ARCHIVE = REPO / 'examples/paired_193/samples.npz'
CIRCUIT = REPO / 'examples/paired_193/circuit.stim'


class CustomPathTests(unittest.TestCase):
    def cli(self, *args):
        pythonpath = os.pathsep.join(filter(None, (str(REPO), str(self.work), os.environ.get('PYTHONPATH'))))
        env = dict(os.environ, PYTHONPATH=pythonpath,
                   PYTHONDONTWRITEBYTECODE='1', MPLCONFIGDIR=str(self.work), XDG_CACHE_HOME=str(self.work))
        process = subprocess.run([sys.executable, '-m', 'xcheck', *map(str, args)],
                                 cwd=self.work, env=env, text=True, capture_output=True, timeout=30)
        return process, json.loads(process.stdout)

    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.work = Path(temp.name)
        with np.load(ARCHIVE) as data:
            cls.dets = data['detectors'][[17912, 116233, 67923]]
            cls.obs = data['observables'][[17912, 116233, 67923]]
        np.savez_compressed(cls.work / 'input.npz', detectors=cls.dets, observables=cls.obs)
        (cls.work / 'fixture_path_adapter.py').write_text('''import numpy as np
import tesseract_decoder
class Adapter:
    def __init__(self, dem):
        config = tesseract_decoder.tesseract.TesseractConfig()
        config.dem = dem
        self.decoder = tesseract_decoder.tesseract.TesseractDecoder(config)
    def decode_batch(self, rows):
        return self.decoder.decode_batch(np.asarray(rows, dtype=bool))
    def explain_shot(self, row):
        return {"dem_error_indices": [int(i) for i in self.decoder.decode_to_errors(np.asarray(row, dtype=bool))]}
class Bad(Adapter):
    def explain_shot(self, row):
        return {"dem_error_indices": [999999]}
class Wrong(Adapter):
    def explain_shot(self, row):
        return {"dem_error_indices": []}
class NoPath(Adapter):
    explain_shot = None
class Stateful(Adapter):
    def __init__(self, dem):
        super().__init__(dem)
        self.calls = 0
    def decode_batch(self, rows):
        self.calls += 1
        return np.full((len(rows), 1), self.calls % 2, dtype=np.uint8)
def good(dem): return Adapter(dem)
def bad(dem): return Bad(dem)
def wrong(dem): return Wrong(dem)
def no_path(dem): return NoPath(dem)
def stateful(dem): return Stateful(dem)
''')

    def pair(self, label, factory, shot=0):
        archive = self.work / f'{label}.npz'
        p, result = self.cli('paired-shots', '--circuit', CIRCUIT, '--samples', self.work / 'input.npz',
                        '--baseline', f'custom:fixture_path_adapter:{factory}', '--candidate', 'tesseract',
                        '--capture-path-shot', shot, '--output-samples', archive)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        with np.load(archive) as f:
            metadata = json.loads(str(f['metadata_json'].item()))
        return archive, result, metadata['captured_paths'][str(shot)]['baseline']

    def test_good_custom_path_and_replay(self):
        archive, result, path = self.pair('good', 'good')
        self.assertEqual(result['path_capture']['unavailable_arms'], 0)
        self.assertEqual(result['path_capture']['inconsistent_arms'], 0)
        self.assertEqual(path['status'], 'captured')
        dem = stim.Circuit.from_file(str(CIRCUIT)).detector_error_model(decompose_errors=True)
        config = tesseract_decoder.tesseract.TesseractConfig()
        config.dem = dem
        decoder = tesseract_decoder.tesseract.TesseractDecoder(config)
        expected = list(decoder.decode_to_errors(self.dets[0].astype(bool)))
        self.assertEqual(path['dem_error_indices'], expected)
        instructions = [item for item in dem.flattened() if item.type == 'error']
        dets, obs = np.zeros(dem.num_detectors, dtype=np.uint8), np.zeros(dem.num_observables, dtype=np.uint8)
        for i in expected:
            for target in instructions[i].targets_copy():
                if target.is_relative_detector_id(): dets[target.val] ^= 1
                elif target.is_logical_observable_id(): obs[target.val] ^= 1
        np.testing.assert_array_equal(dets, self.dets[0])
        np.testing.assert_array_equal(obs, path['additional_prediction'])
        p, explained = self.cli('explain-shot', archive, 0, '--replay',
                                '--allow-custom-decoder', 'custom:fixture_path_adapter:good')
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        arm = explained['arms']['baseline']
        self.assertEqual(arm['custom_source']['status'], 'match')
        self.assertEqual(arm['archived_path']['dem_error_indices'], expected)
        self.assertEqual(arm['path']['status'], 'redecoded')
        self.assertEqual(arm['path']['dem_error_indices'], expected)
        self.assertTrue(arm['replay']['matches_archive'])

    def test_unavailable_and_invalid_are_not_invented(self):
        _, result, path = self.pair('absent', 'no_path')
        self.assertEqual(path['status'], 'unavailable')
        self.assertIn('does not implement', path['reason'])
        self.assertEqual(result['path_capture']['unavailable_arms'], 1)
        _, result, path = self.pair('invalid', 'bad')
        self.assertEqual(path['status'], 'unavailable')
        self.assertIn('out-of-range', path['reason'])
        self.assertEqual(result['path_capture']['unavailable_arms'], 1)

    def test_valid_but_inconsistent_path_is_flagged(self):
        _, result, path = self.pair('wrong', 'wrong')
        self.assertEqual(path['status'], 'captured')
        self.assertFalse(path['fault_boundary_matches_input'])
        self.assertEqual(result['path_capture']['inconsistent_arms'], 1)

    def test_stateful_replay_reports_prediction_drift(self):
        archive, result, path = self.pair('stateful', 'stateful', shot=1)
        self.assertFalse(path['additional_prediction_matches_archive'])
        self.assertEqual(result['path_capture']['inconsistent_arms'], 1)
        p, explained = self.cli('explain-shot', archive, 1, '--replay',
                                '--allow-custom-decoder', 'custom:fixture_path_adapter:stateful')
        self.assertEqual((p.returncode, explained['status']), (1, 'REPLAY_MISMATCH'))
        self.assertEqual(explained['arms']['baseline']['custom_source']['status'], 'match')
        self.assertFalse(explained['arms']['baseline']['replay']['matches_archive'])

if __name__ == '__main__':
    unittest.main(verbosity=2)
