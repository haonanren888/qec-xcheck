"""Offline end-to-end tests against the retained #193 archive."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import DEFAULT, patch

import numpy as np
import stim
from xcheck import __version__
from xcheck.distance import extract_faults
from xcheck.explain_shot import explain

REPO = Path(__file__).resolve().parents[1]
ARCHIVE = REPO / 'examples/paired_193/samples.npz'
MANIFEST = REPO / 'examples/paired_193/manifest.json'
CIRCUIT = REPO / 'examples/paired_193/circuit.stim'


def cli(*args):
    with tempfile.TemporaryDirectory() as temp:
        pythonpath = os.pathsep.join(filter(None, (str(REPO), os.environ.get('PYTHONPATH'))))
        env = dict(os.environ, PYTHONPATH=pythonpath, PYTHONDONTWRITEBYTECODE='1',
                   MPLCONFIGDIR=temp, XDG_CACHE_HOME=temp)
        process = subprocess.run([sys.executable, '-m', 'xcheck', *map(str, args)],
                                 cwd=temp, env=env, text=True, capture_output=True, timeout=30)
    return process, json.loads(process.stdout)


class ExplainE2E(unittest.TestCase):
    def test_six_minimal_discordant_shots(self):
        with np.load(ARCHIVE) as archive:
            det, truth = archive['detectors'], archive['observables']
            eb = np.any(archive['baseline_predictions'] != truth, axis=1)
            ec = np.any(archive['candidate_predictions'] != truth, axis=1)
            expected = {'rescued': [67923, 151155, 514480], 'harmed': [17912, 60534, 116233]}
            dem = stim.Circuit.from_file(str(CIRCUIT)).detector_error_model(decompose_errors=True)
            faults = extract_faults(dem)
            vectors = np.concatenate((faults['syndromes'], faults['observables']), axis=1)
            for category, ids in expected.items():
                candidates = np.flatnonzero((eb & ~ec) if category == 'rescued' else (~eb & ec))
                selected = candidates[np.argsort(det[candidates].sum(axis=1), kind='stable')[:3]]
                self.assertEqual(selected.tolist(), ids)
                for i in ids:
                    with self.subTest(category=category, shot=i):
                        p, result = cli('explain-shot', ARCHIVE, i, '--manifest', MANIFEST,
                                        '--circuit', CIRCUIT, '--replay')
                        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
                        self.assertEqual(result['difference'], f'Candidate: {category}.')
                        self.assertEqual(result['triggered_detectors'], np.flatnonzero(det[i]).tolist())
                        self.assertTrue(all(x['replay']['matches_archive'] for x in result['arms'].values()))
                        self.assertTrue(all(x['path']['status'] == 'redecoded' for x in result['arms'].values()))
                        minimum = result['minimum_fault_set']
                        self.assertEqual(minimum['status'], 'minimum_proven')
                        indices = [x['index'] for x in minimum['mechanisms']]
                        reconstructed = np.zeros(vectors.shape[1], dtype=np.uint8)
                        for idx in indices:
                            reconstructed ^= vectors[idx]
                        target = np.r_[det[i], truth[i]]
                        np.testing.assert_array_equal(reconstructed, target)
                        if len(indices) == 2:
                            self.assertFalse(np.any(np.all(vectors == target, axis=1)))
                            self.assertTrue(np.any(target))

    def test_identical_decoders_and_embedded_replay(self):
        with tempfile.TemporaryDirectory() as temp:
            sample = Path(temp) / 'same.npz'
            source = Path(temp) / 'input.npz'
            with np.load(ARCHIVE) as data:
                np.savez_compressed(source, detectors=data['detectors'][[17912, 67923]],
                                    observables=data['observables'][[17912, 67923]])
            p, paired = cli('paired-shots', '--circuit', CIRCUIT, '--samples', source,
                            '--baseline', 'pymatching', '--candidate', 'pymatching',
                            '--output-samples', sample)
            self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
            self.assertEqual(paired['counts']['rescued'], 0)
            self.assertEqual(paired['counts']['harmed'], 0)
            p, result = cli('explain-shot', sample, 0, '--replay')
            self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
            self.assertEqual(result['arms']['baseline']['archived_prediction'], result['arms']['candidate']['archived_prediction'])
            self.assertEqual(result['arms']['baseline']['path']['edges'], result['arms']['candidate']['path']['edges'])
            self.assertTrue(all(a['replay']['matches_archive'] for a in result['arms'].values()))
            self.assertEqual(paired['versions']['xcheck'], __version__)
            self.assertEqual(result['current_versions']['xcheck'], __version__)
            self.assertEqual(result['archived_versions']['xcheck'], __version__)

    def test_legacy_hash_and_bounds_fail_closed(self):
        p, r = cli('explain-shot', ARCHIVE, 0, '--manifest', MANIFEST, '--circuit', REPO / 'examples/repetition_d3_r3.stim', '--replay')
        self.assertEqual((p.returncode, r['status']), (2, 'ERROR'))
        p, r = cli('explain-shot', ARCHIVE, -1, '--manifest', MANIFEST, '--circuit', CIRCUIT)
        self.assertEqual((p.returncode, r['status']), (2, 'ERROR'))
        p, r = cli('explain-shot', ARCHIVE, 0, '--replay')
        self.assertEqual((p.returncode, r['status']), (2, 'ERROR'))

    def test_tampered_prediction_is_reported(self):
        with tempfile.TemporaryDirectory() as temp:
            sample = Path(temp) / 'same.npz'
            p, _ = cli('paired-shots', '--circuit', CIRCUIT, '--shots', 1, '--seed', 1,
                       '--baseline', 'pymatching', '--candidate', 'pymatching', '--output-samples', sample)
            self.assertEqual(p.returncode, 0)
            with np.load(sample) as data:
                values = {k: np.array(data[k], copy=True) for k in data.files}
            values['candidate_predictions'][0, 0] ^= 1
            np.savez_compressed(sample, **values)
            p, result = cli('explain-shot', sample, 0, '--replay')
            self.assertEqual((p.returncode, result['status']), (1, 'REPLAY_MISMATCH'))
            self.assertFalse(result['arms']['candidate']['replay']['matches_archive'])

    def test_archive_cannot_authorize_custom_replay(self):
        name = 'custom:uninstalled.fixture:factory'
        source = {'before_decode': {'status': 'recorded'}, 'after_decode': {'status': 'recorded'}}
        circuit = 'R 0\nX_ERROR(0.1) 0\nM 0\nDETECTOR rec[-1]\nOBSERVABLE_INCLUDE(0) rec[-1]'
        metadata = dict(format=1, circuit=circuit, baseline='pymatching', candidate=name,
                        allow_custom_decoders=[name], custom_decoder_sources={'candidate': source})
        dummy = np.zeros((1, 1), dtype=np.uint8)
        with tempfile.TemporaryDirectory() as temp:
            archive = Path(temp) / 'custom.npz'
            np.savez_compressed(archive, detectors=dummy, observables=dummy,
                                baseline_predictions=dummy, candidate_predictions=dummy,
                                metadata_json=np.array(json.dumps(metadata)))
            with patch.multiple('xcheck.explain_shot', custom_source_identity=DEFAULT,
                                load_decoder=DEFAULT, custom_path=DEFAULT) as decoders:
                for allowed in ((), ('custom:uninstalled.fixture:other_factory',)):
                    with self.subTest(allowed=allowed):
                        with self.assertRaisesRegex(ValueError, '--allow-custom-decoder'):
                            explain(archive, 0, replay=True, allow_custom_decoders=allowed)
                result = explain(archive, 0)
                self.assertEqual(result['arms']['candidate']['path']['status'], 'not_replayed')
                for method in decoders.values():
                    method.assert_not_called()
            proc, denied = cli('explain-shot', archive, 0, '--replay')
            self.assertEqual((proc.returncode, denied['status']), (2, 'ERROR'))
            self.assertIn('--allow-custom-decoder', denied['message'])


if __name__ == '__main__':
    unittest.main(verbosity=2)
