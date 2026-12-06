"""Test circuit-error candidate mapping against independent Stim calls."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import stim
from xcheck.explain_shot import circuit_locations

REPO = Path(__file__).resolve().parents[1]
ARCHIVE = REPO / 'examples/paired_193/samples.npz'
MANIFEST = REPO / 'examples/paired_193/manifest.json'
CIRCUIT = REPO / 'examples/paired_193/circuit.stim'


def replay(shot):
    with tempfile.TemporaryDirectory() as temp:
        pythonpath = os.pathsep.join(filter(None, (str(REPO), os.environ.get('PYTHONPATH'))))
        env = dict(os.environ, PYTHONPATH=pythonpath, PYTHONDONTWRITEBYTECODE='1',
                   MPLCONFIGDIR=temp, XDG_CACHE_HOME=temp)
        return subprocess.run([sys.executable, '-m', 'xcheck', 'explain-shot',
                               str(ARCHIVE), str(shot), '--manifest', str(MANIFEST),
                               '--circuit', str(CIRCUIT), '--replay'], cwd=temp, env=env,
                              capture_output=True, text=True, timeout=30)


class CircuitLocationTests(unittest.TestCase):
    def test_legacy_single_explanation_subprocess(self):
        proc = replay(17912)
        self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)
        result = json.loads(proc.stdout)
        entries = result['circuit_error_candidates']['mechanisms']
        self.assertEqual([e['dem_index'] for e in entries], [31, 100])
        self.assertEqual([e['candidate_count'] for e in entries], [25, 9])
        self.assertTrue(all(e['candidates_truncated'] for e in entries))
        self.assertTrue(all(a['replay']['matches_archive'] for a in result['arms'].values()))

    def test_real_archive_subprocess_and_correlated_mechanism(self):
        proc = replay(116233)
        self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)
        result = json.loads(proc.stdout)
        circuit = stim.Circuit.from_file(str(CIRCUIT))
        dem = circuit.detector_error_model(decompose_errors=True)
        errors = [inst for inst in dem.flattened() if inst.type == 'error']
        used = {m['index'] for example in result['minimum_fault_set']['examples'] for m in example}
        mapping = result['circuit_error_candidates']['mechanisms']
        self.assertEqual({m['dem_index'] for m in mapping}, used)
        self.assertTrue(any('^' in str(errors[i]) for i in used))
        self.assertTrue(all(arm['replay']['matches_archive'] for arm in result['arms'].values()))
        for entry in mapping:
            index = entry['dem_index']
            expected = [str(location) for explanation in circuit.explain_detector_error_model_errors(
                dem_filter=stim.DetectorErrorModel(str(errors[index])))
                for location in explanation.circuit_error_locations]
            self.assertTrue(expected, f'{index} should have an actual circuit candidate')
            self.assertEqual(entry['status'], 'candidates_found')
            self.assertEqual(entry['candidate_count'], len(expected))
            self.assertEqual(entry['candidates'], expected[:3])
            self.assertEqual(entry['candidates_truncated'], len(expected) > 3)
        self.assertTrue(any(entry['candidates_truncated'] for entry in mapping))

    def test_no_circuit_candidate_is_not_fabricated(self):
        circuit = stim.Circuit('R 0\nM 0\nDETECTOR rec[-1]')
        dem = stim.DetectorErrorModel('error(0.1) D0')
        minimum = {'examples': [[{'index': 0}]]}
        mapped = circuit_locations(circuit, dem, minimum)['mechanisms'][0]
        self.assertEqual(mapped['status'], 'no_single_circuit_error_found')
        self.assertEqual(mapped['candidate_count'], 0)
        self.assertEqual(mapped['candidates'], [])
        self.assertFalse(mapped['candidates_truncated'])

    def test_mapping_failure_is_explicit(self):
        circuit = stim.Circuit('R 0\nM 0\nDETECTOR rec[-1]')
        dem = stim.DetectorErrorModel('error(0.1) D0')
        entry = circuit_locations(circuit, dem, {'examples': [[{'index': 99}]]})['mechanisms'][0]
        self.assertEqual(entry['status'], 'mapping_unavailable')
        self.assertIn('IndexError', entry['reason'])

if __name__ == '__main__':
    unittest.main(verbosity=2)
