"""Offline subprocess acceptance for bounded weight-3 DEM search."""
import itertools
import json
import os
import random
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest

import numpy as np
import stim
from xcheck.distance import extract_faults
from xcheck.explain_shot import minimum_faults

REPO = Path(__file__).resolve().parents[1]
ARCHIVE = REPO / 'examples/paired_193/samples.npz'
MANIFEST = REPO / 'examples/paired_193/manifest.json'
CIRCUIT = REPO / 'examples/paired_193/circuit.stim'


def make_archive(directory, n):
    circuit = stim.Circuit()
    circuit.append('R', list(range(n)))
    circuit.append('X_ERROR', list(range(n)), 0.1)
    circuit.append('M', list(range(n)))
    for i in range(n):
        circuit.append('DETECTOR', [stim.target_rec(i - n)])
    circuit.append('OBSERVABLE_INCLUDE', [stim.target_rec(-n)], 0)
    detectors = np.zeros((1, n), dtype=np.uint8)
    detectors[0, :3] = 1
    truth = np.array([[1]], dtype=np.uint8)
    metadata = {'format': 1, 'circuit': str(circuit), 'baseline': 'pymatching',
                'candidate': 'pymatching', 'versions': {}}
    path = directory / f'input_{n}.npz'
    np.savez_compressed(path, detectors=detectors, observables=truth,
                        baseline_predictions=truth, candidate_predictions=truth,
                        metadata_json=np.array(json.dumps(metadata)))
    return path, circuit, detectors[0], truth[0]


class WeightThreeTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.work = Path(temp.name)

    def run_shot(self, archive, *extra, shot=0):
        start = time.perf_counter()
        pythonpath = os.pathsep.join(filter(None, (str(REPO), os.environ.get('PYTHONPATH'))))
        env = dict(os.environ, PYTHONPATH=pythonpath, PYTHONDONTWRITEBYTECODE='1',
                   MPLCONFIGDIR=str(self.work), XDG_CACHE_HOME=str(self.work))
        process = subprocess.run([sys.executable, '-m', 'xcheck', 'explain-shot',
                                  str(archive), str(shot), *extra], cwd=self.work, env=env,
                                 capture_output=True, text=True, timeout=30)
        return process, json.loads(process.stdout), time.perf_counter() - start

    def test_multiple_three_fault_solutions(self):
        model = stim.DetectorErrorModel('error(0.1) D0 L0\nerror(0.2) D0 L0\n'
                                       'error(0.1) D1\nerror(0.2) D1\n'
                                       'error(0.1) D2\nerror(0.2) D2')
        result = minimum_faults(model, np.ones(3, dtype=np.uint8),
                                np.ones(1, dtype=np.uint8), max_weight=3)
        expected = list(itertools.product((0, 1), (2, 3), (4, 5)))
        self.assertEqual((result['weight'], result['minimum_set_count']), (3, 8))
        self.assertEqual([tuple(x['index'] for x in row) for row in result['examples']], expected[:5])
        self.assertTrue(result['examples_truncated'])

    def test_no_solution_through_three_subprocess(self):
        archive, _, _, _ = make_archive(self.work, 3)
        with np.load(archive) as data:
            values = {name: np.array(data[name], copy=True) for name in data.files}
        values['observables'][0, 0] = 0
        path = self.work / 'no_solution_input.npz'
        np.savez_compressed(path, **values)
        p, result, _ = self.run_shot(path, '--max-weight', '3')
        r = result['minimum_fault_set']
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertEqual((r['status'], r['weight'], r['minimum_set_count'], r['completed_through_weight']),
                         ('not_found_through_weight_3', None, 0, 3))

    def test_random_models_against_brute_force(self):
        rng = random.Random(291)
        for case in range(40):
            model = stim.DetectorErrorModel()
            for _ in range(9):
                targets = [stim.target_relative_detector_id(i) for i in range(5) if rng.randrange(2)]
                if rng.randrange(2):
                    targets.append(stim.target_logical_observable_id(0))
                if not targets:
                    targets.append(stim.target_relative_detector_id(0))
                model.append('error', 0.1, targets)
            model.append('detector', [], [stim.target_relative_detector_id(4)])
            model.append('logical_observable', [], [stim.target_logical_observable_id(0)])
            data = extract_faults(model)
            vectors = np.c_[data['syndromes'], data['observables']]
            target = np.array([rng.randrange(2) for _ in range(6)], dtype=np.uint8)
            expected = []
            for weight in range(4):
                for indices in itertools.combinations(range(len(vectors)), weight):
                    combined = np.zeros(6, dtype=np.uint8)
                    for index in indices:
                        combined ^= vectors[index]
                    if np.array_equal(combined, target):
                        expected.append(indices)
                if expected:
                    break
            actual = minimum_faults(model, target[:5], target[5:], max_weight=3)
            with self.subTest(case=case):
                self.assertEqual(actual['minimum_set_count'], len(expected))
                self.assertEqual(actual['weight'], len(expected[0]) if expected else None)
                self.assertEqual([tuple(x['index'] for x in example) for example in actual['examples']], expected[:5])
                self.assertEqual(actual['examples_truncated'], len(expected) > 5)

    def test_three_fault_and_bounded_no_solution(self):
        archive, circuit, det, truth = make_archive(self.work, 3)
        p, default, _ = self.run_shot(archive)
        self.assertEqual(p.returncode, 0)
        self.assertEqual(default['minimum_fault_set']['status'], 'not_found_through_weight_2')
        p, result, _ = self.run_shot(archive, '--max-weight', '3', '--replay')
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        r = result['minimum_fault_set']
        faults = extract_faults(circuit.detector_error_model(decompose_errors=True))
        vectors = np.c_[faults['syndromes'], faults['observables']]
        target = np.r_[det, truth]
        solutions = []
        for weight in range(4):
            for indices in itertools.combinations(range(len(vectors)), weight):
                combined = np.zeros(len(target), dtype=np.uint8)
                for i in indices:
                    combined ^= vectors[i]
                if np.array_equal(combined, target):
                    solutions.append(indices)
            if solutions:
                break
        self.assertEqual(solutions, [(0, 1, 2)])
        self.assertEqual((r['status'], r['weight'], r['minimum_set_count']), ('minimum_proven', 3, 1))
        self.assertEqual([x['index'] for x in r['mechanisms']], [0, 1, 2])
        self.assertTrue(all(a['replay']['matches_archive'] for a in result['arms'].values()))
        p, incomplete, _ = self.run_shot(archive, '--max-weight', '3', '--max-pair-checks', '0')
        r = incomplete['minimum_fault_set']
        self.assertEqual((p.returncode, incomplete['status'], r['status']), (3, 'SEARCH_INCOMPLETE', 'search_budget_exceeded'))
        self.assertEqual((r['completed_through_weight'], r['pair_checks'], r['required_pair_checks']), (2, 0, 1))
        self.assertIsNone(r['minimum_set_count'])
        self.assertIsNone(r['examples_truncated'])

    def test_500_mechanism_runtime_and_budget(self):
        archive, _, _, _ = make_archive(self.work, 500)
        p, result, elapsed = self.run_shot(archive, '--max-weight', '3')
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        r = result['minimum_fault_set']
        self.assertEqual((r['weight'], r['minimum_set_count'], r['pair_checks']), (3, 1, 124251))
        self.assertLess(elapsed, 30)
        p, incomplete, _ = self.run_shot(archive, '--max-weight', '3', '--max-pair-checks', '100')
        self.assertEqual((p.returncode, incomplete['status']), (3, 'SEARCH_INCOMPLETE'))
        self.assertEqual(incomplete['minimum_fault_set']['pair_checks'], 0)
        self.assertEqual(incomplete['minimum_fault_set']['required_pair_checks'], 124251)

    def test_signature_memory_preflight_and_invalid_budget(self):
        archive, _, _, _ = make_archive(self.work, 3000)
        p, result, _ = self.run_shot(archive, '--max-weight', '3')
        self.assertEqual((p.returncode, result['status']), (3, 'SEARCH_INCOMPLETE'))
        r = result['minimum_fault_set']
        self.assertEqual(r['status'], 'search_resource_limit')
        self.assertGreater(r['estimated_dense_bytes'], r['dense_bytes_limit'])
        self.assertIsNone(r['completed_through_weight'])
        self.assertIsNone(r['minimum_set_count'])
        small, _, _, _ = make_archive(self.work, 3)
        p, result, _ = self.run_shot(small, '--max-weight', '3', '--max-pair-checks', '200001')
        self.assertEqual((p.returncode, result['status']), (2, 'ERROR'))

    def test_existing_193_default_and_weight3(self):
        p, r, _ = self.run_shot(ARCHIVE, '--manifest', str(MANIFEST), '--circuit', str(CIRCUIT),
                                '--max-weight', '3', '--replay', shot=17912)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertEqual((r['minimum_fault_set']['weight'], r['minimum_fault_set']['pair_checks']), (2, 0))
        self.assertTrue(all(a['replay']['matches_archive'] for a in r['arms'].values()))

if __name__ == '__main__':
    unittest.main(verbosity=2)
