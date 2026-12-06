"""Subprocess acceptance for Tesseract paths and custom-module provenance."""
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


class OtherDecoderTests(unittest.TestCase):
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

    def test_tesseract_and_custom_source_fingerprint(self):
        module = self.work / 'qec_fixture_custom.py'
        module.write_text('import numpy as np\ndef make(dem):\n    return lambda rows: np.zeros((len(rows), dem.num_observables), dtype=np.uint8)\n')
        archive = self.work / 'custom_tesseract.npz'
        p, result = self.cli('paired-shots', '--circuit', CIRCUIT, '--samples', self.work / 'input.npz',
                        '--baseline', 'custom:qec_fixture_custom:make', '--candidate', 'tesseract',
                        '--capture-path-shot', '0', '--capture-path-shot', '1', '--output-samples', archive)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertEqual(result['path_capture']['unavailable_arms'], 2)
        self.assertEqual(result['path_capture']['inconsistent_arms'], 0)
        with np.load(archive) as data:
            meta = json.loads(str(data['metadata_json'].item()))
            predictions = data['candidate_predictions'].copy()
        source = meta['custom_decoder_sources']['baseline']
        self.assertEqual(source['before_decode']['status'], 'recorded')
        self.assertEqual(source['before_decode']['sha256'], source['after_decode']['sha256'])
        dem = stim.Circuit.from_file(str(CIRCUIT)).detector_error_model(decompose_errors=True)
        instructions = [i for i in dem.flattened() if i.type == 'error']
        config = tesseract_decoder.tesseract.TesseractConfig()
        config.dem = dem
        decoder = tesseract_decoder.tesseract.TesseractDecoder(config)
        for index in (0, 1):
            captured = meta['captured_paths'][str(index)]['candidate']
            self.assertEqual(captured['status'], 'captured')
            expected = list(decoder.decode_to_errors(self.dets[index].astype(bool)))
            self.assertEqual(captured['dem_error_indices'], expected)
            parity_d = np.zeros(dem.num_detectors, dtype=np.uint8)
            parity_o = np.zeros(dem.num_observables, dtype=np.uint8)
            for fault in expected:
                for target in instructions[fault].targets_copy():
                    if target.is_relative_detector_id(): parity_d[target.val] ^= 1
                    elif target.is_logical_observable_id(): parity_o[target.val] ^= 1
            np.testing.assert_array_equal(parity_d, self.dets[index])
            np.testing.assert_array_equal(parity_o, predictions[index])
            for field in ('additional_prediction_matches_archive', 'fault_parity_matches_archive',
                          'fault_boundary_matches_input', 'native_observables_match_parity'):
                self.assertTrue(captured[field], field)
        p, explained = self.cli('explain-shot', archive, 0, '--replay',
                                '--allow-custom-decoder', 'custom:qec_fixture_custom:make')
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertEqual(explained['arms']['baseline']['custom_source']['status'], 'match')
        self.assertEqual(explained['arms']['candidate']['archived_path']['status'], 'captured')
        self.assertEqual(explained['arms']['candidate']['path']['status'], 'redecoded')
        self.assertTrue(all(x['replay']['matches_archive'] for x in explained['arms'].values()))
        module.write_text(module.read_text() + '# changed provenance\n')
        p, explained = self.cli('explain-shot', archive, 0, '--replay',
                                '--allow-custom-decoder', 'custom:qec_fixture_custom:make')
        self.assertEqual((p.returncode, explained['status']), (4, 'SOURCE_MISMATCH'))
        self.assertEqual(explained['arms']['baseline']['replay']['status'], 'not_run_source_mismatch')
        self.assertEqual(explained['arms']['baseline']['custom_source']['status'], 'mismatch')
        self.assertTrue(explained['arms']['candidate']['replay']['matches_archive'])
        module.write_text('import numpy as np\ndef make(dem):\n    return lambda rows: np.zeros((len(rows), dem.num_observables), dtype=np.uint8)\n')

    def test_stateful_decoder_source_match_is_not_reproducibility(self):
        (self.work / 'qec_fixture_stateful.py').write_text('import numpy as np\ndef make(dem):\n    n = 0\n    def decode(rows):\n        nonlocal n\n        n += 1\n        return np.full((len(rows), dem.num_observables), n % 2, dtype=np.uint8)\n    return decode\n')
        archive = self.work / 'stateful.npz'
        p, _ = self.cli('paired-shots', '--circuit', CIRCUIT, '--samples', self.work / 'input.npz',
                   '--baseline', 'custom:qec_fixture_stateful:make', '--candidate', 'tesseract', '--output-samples', archive)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        p, result = self.cli('explain-shot', archive, 1, '--replay',
                              '--allow-custom-decoder', 'custom:qec_fixture_stateful:make')
        self.assertEqual((p.returncode, result['status']), (1, 'REPLAY_MISMATCH'))
        self.assertEqual(result['arms']['baseline']['custom_source']['status'], 'match')
        self.assertFalse(result['arms']['baseline']['replay']['matches_archive'])

if __name__ == '__main__':
    unittest.main(verbosity=2)
