"""Uncalibrated PyMatching control for asymmetric_repetition_d5.stim."""
import pymatching
import stim


def make(dem):
    equal = stim.DetectorErrorModel()
    for term in dem.flattened():
        if term.type == "error":
            equal.append("error", 0.1, term.targets_copy())
        else:
            equal.append(term)
    return pymatching.Matching.from_detector_error_model(equal)
