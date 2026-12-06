"""Synthetic four-status adapter; deterministic for a fixed call order."""
import numpy as np

class Decoder:
    def __init__(self, dem):
        self.n_obs = dem.num_observables
        self.i = 0

    def decode_batch(self, rows):
        return np.zeros((len(rows), self.n_obs), dtype=np.uint8)

    def decode_batch_with_status(self, rows):
        state = ('ok', 'low_confidence', 'invalid', 'timeout')[self.i % 4]
        self.i += 1
        return self.decode_batch(rows), [state]

def make(dem):
    return Decoder(dem)


def make_ok(dem):
    return lambda rows: np.zeros((len(rows), dem.num_observables), dtype=np.uint8)
