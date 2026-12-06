"""Real subprocess coverage of opt-in, separately captured matching edges."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import numpy as np
import stim
import pymatching
from xcheck.paired_shots import _capture_pymatching_path

REPO = Path(__file__).resolve().parents[1]
ARCHIVE = REPO / 'examples/paired_193/samples.npz'
MANIFEST = REPO / 'examples/paired_193/manifest.json'
CIRCUIT = REPO / 'examples/paired_193/circuit.stim'


class PathCaptureTests(unittest.TestCase):
    def cli(self, *args):
        pythonpath = os.pathsep.join(filter(None, (str(REPO), os.environ.get('PYTHONPATH'))))
        env = dict(os.environ, PYTHONPATH=pythonpath, PYTHONDONTWRITEBYTECODE='1',
                   MPLCONFIGDIR=str(self.work), XDG_CACHE_HOME=str(self.work))
        process = subprocess.run([sys.executable, '-m', 'xcheck', *map(str, args)],
                                 cwd=self.work, env=env, text=True, capture_output=True, timeout=45)
        return process, json.loads(process.stdout)

    def test_inconsistent_additional_decode_is_visible(self):
        class FakeMatcher:
            def decode(self, *args, **kwargs):
                return np.array([1], dtype=np.uint8)
            def decode_to_edges_array(self, *args, **kwargs):
                return np.array([[0, -1]])
            def get_boundary_edge_data(self, node):
                return {'fault_ids': {0}}
        with patch.object(pymatching.Matching, 'from_detector_error_model', return_value=FakeMatcher()):
            result = _capture_pymatching_path('pymatching', stim.DetectorErrorModel(),
                                              np.array([1], dtype=np.uint8), np.array([0], dtype=np.uint8))
        self.assertEqual(result['status'], 'captured')
        self.assertFalse(result['additional_prediction_matches_archive'])
        self.assertFalse(result['edge_parity_matches_archive'])
        self.assertTrue(result['edge_boundary_matches_input'])

    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.work = Path(temp.name)
        with np.load(ARCHIVE) as data:
            cls.detectors = data['detectors'][[17912, 116233, 67923]]
            cls.truth = data['observables'][[17912, 116233, 67923]]
            cls.archived_base = data['baseline_predictions'][[17912, 116233, 67923]]
            cls.archived_candidate = data['candidate_predictions'][[17912, 116233, 67923]]
        np.savez_compressed(cls.work / 'input.npz', detectors=cls.detectors, observables=cls.truth)

    def paired(self, label, base, candidate, extra=()):
        path = self.work / f'{label}.npz'
        p, result = self.cli('paired-shots', '--circuit', CIRCUIT,
            '--samples', self.work / 'input.npz', '--baseline', base, '--candidate', candidate,
            '--output-samples', path, *extra)
        return p, result, path

    def test_capture_replay_and_independent_parities(self):
        p, _, plain = self.paired('uncaptured', 'pymatching', 'pymatching-correlated')
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        p, summary, saved = self.paired('captured', 'pymatching', 'pymatching-correlated',
                                 ('--capture-path-shot', '0', '--capture-path-shot', '1'))
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertEqual(summary['path_capture'], {'requested_shots': [0, 1],
            'unavailable_arms': 0, 'inconsistent_arms': 0})
        with np.load(plain) as a, np.load(saved) as b:
            for key in ('detectors', 'observables', 'baseline_predictions', 'candidate_predictions'):
                np.testing.assert_array_equal(a[key], b[key])
            np.testing.assert_array_equal(b['baseline_predictions'], self.archived_base)
            np.testing.assert_array_equal(b['candidate_predictions'], self.archived_candidate)
            meta = json.loads(str(b['metadata_json'].item()))
        self.assertEqual(set(meta['captured_paths']), {'0', '1'})
        circuit = stim.Circuit.from_file(str(CIRCUIT))
        dem = circuit.detector_error_model(decompose_errors=True)
        for shot in (0, 1):
            for arm, correlated, prediction in [('baseline', False, self.archived_base),
                                                ('candidate', True, self.archived_candidate)]:
                info = meta['captured_paths'][str(shot)][arm]
                self.assertEqual(info['status'], 'captured')
                self.assertTrue(info['additional_prediction_matches_archive'])
                self.assertTrue(info['edge_parity_matches_archive'])
                self.assertTrue(info['edge_boundary_matches_input'])
                matcher = pymatching.Matching.from_detector_error_model(dem, enable_correlations=correlated)
                edges = matcher.decode_to_edges_array(self.detectors[shot], enable_correlations=correlated)
                self.assertEqual(info['edges'], edges.tolist())
                parity = np.zeros(dem.num_observables, dtype=np.uint8)
                syndrome = np.zeros(dem.num_detectors, dtype=np.uint8)
                for x, y in edges:
                    x, y = int(x), int(y)
                    if x == -1:
                        x, y = y, x
                    syndrome[x] ^= 1
                    if y == -1:
                        edge = matcher.get_boundary_edge_data(x)
                    else:
                        syndrome[y] ^= 1
                        edge = matcher.get_edge_data(x, y)
                    for bit in edge['fault_ids']:
                        parity[bit] ^= 1
                np.testing.assert_array_equal(syndrome, self.detectors[shot])
                np.testing.assert_array_equal(parity, prediction[shot])
        p, explained = self.cli('explain-shot', saved, 0, '--replay')
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        for arm in ('baseline', 'candidate'):
            self.assertEqual(explained['arms'][arm]['archived_path'], meta['captured_paths']['0'][arm])
            self.assertEqual(explained['arms'][arm]['path']['status'], 'redecoded')
            self.assertTrue(explained['arms'][arm]['replay']['matches_archive'])
        p, explained = self.cli('explain-shot', saved, 2)
        self.assertEqual(p.returncode, 0)
        self.assertTrue(all(v['archived_path']['status'] == 'not_captured' for v in explained['arms'].values()))
        p, explained = self.cli('explain-shot', ARCHIVE, 17912,
                               '--manifest', MANIFEST, '--circuit', CIRCUIT)
        self.assertEqual(p.returncode, 0)
        self.assertTrue(all(v['archived_path']['status'] == 'not_captured' for v in explained['arms'].values()))

    def test_same_decoder_and_unsupported_adapter(self):
        p, _, saved = self.paired('identical', 'pymatching', 'pymatching', ('--capture-path-shot', '0'))
        self.assertEqual(p.returncode, 0)
        with np.load(saved) as data:
            meta = json.loads(str(data['metadata_json'].item()))
        self.assertEqual(meta['captured_paths']['0']['baseline'], meta['captured_paths']['0']['candidate'])
        p, summary, saved = self.paired('unsupported', 'pymatching', 'toy-broken', ('--capture-path-shot', '0'))
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertEqual(summary['path_capture']['unavailable_arms'], 1)
        p, explained = self.cli('explain-shot', saved, 0)
        self.assertEqual(p.returncode, 0)
        self.assertEqual(explained['arms']['candidate']['archived_path']['status'], 'unavailable')

    def test_invalid_capture_is_rejected_before_output(self):
        for label, extra in [('out_of_range', ('--capture-path-shot', '3')),
                             ('duplicate', ('--capture-path-shot', '0', '--capture-path-shot', '0'))]:
            p, result, output = self.paired(label, 'pymatching', 'pymatching', extra)
            self.assertEqual((p.returncode, result['status']), (2, 'ERROR'))
            self.assertFalse(output.exists())

if __name__ == '__main__':
    unittest.main(verbosity=2)
