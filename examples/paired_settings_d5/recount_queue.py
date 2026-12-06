"""Recount the retained rotated-memory d5 X Tesseract settings comparison."""
from pathlib import Path

import numpy as np

from xcheck.paired_shots import paired_interval


def main():
    folder = Path(__file__).resolve().parent
    with np.load(folder / "tesseract_queue.npz", allow_pickle=False) as shots:
        truth = shots["observables"]
        before = (shots["baseline_predictions"] != truth).any(axis=1)
        after = (shots["candidate_predictions"] != truth).any(axis=1)
    with np.load(folder / "tesseract_flags.npz", allow_pickle=False) as flags:
        before_operational = before | flags["low_confidence_baseline"]
        after_operational = after | flags["low_confidence_candidate"]

    rescued = int((before & ~after).sum())
    harmed = int((~before & after).sum())
    both_wrong = int((before & after).sum())
    lower, upper = paired_interval(rescued, harmed, len(truth), both_wrong=both_wrong)
    print(f"Shots: {len(truth):,}")
    print(f"Prediction errors: {before.sum()} -> {after.sum()}")
    print(f"Rescued: {rescued}; harmed: {harmed}")
    print(f"Errors or low confidence: {before_operational.sum()} -> {after_operational.sum()}")
    print(f"95% paired interval in percentage points: [{lower * 100:.5f}, {upper * 100:.5f}]")


if __name__ == "__main__":
    main()
