# Retained rotated-memory d5 X shots

`circuit.stim` is Stim's `surface_code:rotated_memory_x`, distance 5, five rounds, with the same depolarization/readout/reset noise parameters of 0.005. Stim 1.16.0 sampled the fixed 32,768 rows in `tesseract_queue.npz`. The two Tesseract prediction arrays and `tesseract_flags.npz` flags follow the same detector and observable row order.

The Tesseract runs used `tesseract-decoder` 0.1.1.dev20261117025421, seed 0, `det_beam=5` and beam climbing disabled. The baseline used `pqlimit=4096` and the candidate used `pqlimit=200000`. The PyMatching example reuses the same detector and observable arrays and uses PyMatching 2.4.0 with Stim 1.16.0. These are synthetic Stim inputs from the fixed-input settings audit.

`recount_queue.py` counts the archived predictions. The built-in `tesseract` adapter uses its own settings. Use the registered decoder configuration in a separate run to regenerate the original Tesseract predictions. `paired-shots` reads only the detector and observable arrays when the same NPZ is supplied to the PyMatching example.
