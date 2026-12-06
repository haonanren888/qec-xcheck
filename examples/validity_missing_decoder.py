"""Synthetic decoder that reports a timeout without a prediction."""
import numpy as np

class Decoder:
    def __init__(self, dem): self.num_observables = dem.num_observables
    def decode_batch(self, rows):
        return np.zeros((len(rows), self.num_observables), dtype=np.uint8)
    def decode_batch_with_status(self, rows): return None, ['timeout']

def make(dem): return Decoder(dem)
