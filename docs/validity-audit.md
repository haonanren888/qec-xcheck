# Paired-shot validity audit

`paired-shots` reports two four-cell grids. The strict grid counts an incorrect
prediction or a non-`ok` status as a failure. The prediction-only grid uses
the predicted observables from pairs where both sides returned binary
predictions. The report gives the number of missing pairs and the number of
comparable shots whose four-cell classification changes between the two
grids. The top-level counts, examples, confidence interval, McNemar test and
CI decisions all use strict scoring.

## Adapter contract

A custom factory can optionally expose `decode_batch_with_status(dets)` on
its callable or on its decoder object alongside `decode_batch(dets)`. The
status-aware method returns a tuple of predictions and statuses. Binary
predictions have shape `(n, num_observables)`. Statuses have shape `(n,)`
and contain `ok`, `low_confidence`, `invalid` or `timeout`. This command
calls the decoder once per shot. To report a non-`ok` shot without a
prediction, return `None` for its prediction. An `ok` shot requires a binary
prediction. A malformed response or raised exception stops the command. The
adapter is responsible for reporting timeouts.

The minimum tested Tesseract build is `tesseract-decoder`
`0.1.1.dev20261102041404`. Install a supported build with
`python -m pip install 'tesseract-decoder>=0.1.1.dev20261102041404'`.
Tesseract reads `low_confidence_flag` immediately after each `decode` call
when its installed API exposes both. PyMatching and other adapters without a
status interface use the `assumed_ok_unavailable` fallback. The status source
is reported alongside the timing.

The optional `ldpc-bp` adapter runs pure belief propagation using `ldpc` and
`scipy`. Each error instruction in the flattened DEM is one fault column
with its stated probability and detector and logical parities. It uses
minimum-sum, a parallel schedule, adaptive `max_iter=0`, one thread and
syndrome input. An estimate is marked `invalid` if BP fails to converge or its
detector parity differs from the input. Fault probabilities must be strictly
between zero and one, with at least one DEM error and detector. BP+OSD
adapters can supply their own final status through the custom contract.

## Saved status and replay

The NPZ stores both status arrays and represents a missing prediction with a
row of 255s. JSON displays these predictions as `null` and reports path
evidence as unavailable for those shots. `explain-shot` compares both
predictions and statuses on replay when both status arrays exist in the
archive. Legacy archives use the original prediction interface and compare
predictions only. A fresh single-shot replay of a stateful or random decoder
can disagree with the archived run.

See the synthetic [four-status adapter](../examples/validity_decoder.py) and
[missing-prediction adapter](../examples/validity_missing_decoder.py).
