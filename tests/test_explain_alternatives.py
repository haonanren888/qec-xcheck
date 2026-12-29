# We modified this file for qec-xcheck 0.9.0rc1.
"""Independent enumeration and subprocess checks for minimum-set ambiguity."""
import itertools
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import numpy as np
import stim
from xcheck.distance import extract_faults
from xcheck.explain_shot import minimum_faults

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


class MinimumSetTests(unittest.TestCase):
    def test_multiple_minimum_pairs(self):
        process = replay(116233)
        self.assertEqual(process.returncode, 0, process.stderr + process.stdout)
        result = json.loads(process.stdout)
        report = result['minimum_fault_set']
        with np.load(ARCHIVE) as data:
            target = np.r_[data['detectors'][116233], data['observables'][116233]]
        dem = stim.Circuit.from_file(str(CIRCUIT)).detector_error_model(decompose_errors=True)
        faults = extract_faults(dem)
        vectors = np.c_[faults['syndromes'], faults['observables']]
        self.assertTrue(np.any(target))
        self.assertFalse(any(np.array_equal(v, target) for v in vectors))
        pairs = [(i, j) for i, j in itertools.combinations(range(len(vectors)), 2)
                 if np.array_equal(vectors[i] ^ vectors[j], target)]
        self.assertGreater(len(pairs), 1)
        self.assertEqual(report['weight'], 2)
        self.assertEqual(report['minimum_set_count'], len(pairs))
        self.assertEqual([tuple(item['index'] for item in example) for example in report['examples']], pairs[:5])
        self.assertEqual(report['examples_truncated'], len(pairs) > 5)
        self.assertTrue(all(a['replay']['matches_archive'] for a in result['arms'].values()))

    def test_zero_one_and_no_solution(self):
        dem = stim.DetectorErrorModel('error(0.1) D0\nerror(0.2) D0\nerror(0.1) D1\ndetector D2\nlogical_observable L0')
        zero = minimum_faults(dem, np.array([0, 0, 0], dtype=np.uint8), np.array([0], dtype=np.uint8))
        self.assertEqual((zero['weight'], zero['minimum_set_count'], zero['examples']), (0, 1, [[]]))
        one = minimum_faults(dem, np.array([1, 0, 0], dtype=np.uint8), np.array([0], dtype=np.uint8))
        self.assertEqual((one['weight'], one['minimum_set_count']), (1, 2))
        self.assertEqual([[x['index'] for x in row] for row in one['examples']], [[0], [1]])
        missing = minimum_faults(dem, np.array([0, 0, 1], dtype=np.uint8), np.array([0], dtype=np.uint8))
        self.assertEqual((missing['status'], missing['minimum_set_count'], missing['examples']), ('not_found_through_weight_2', 0, []))

if __name__ == '__main__':
    unittest.main(verbosity=2)
