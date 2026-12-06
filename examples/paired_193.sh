#!/bin/sh
set -eu
root=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
outdir=$(mktemp -d "${TMPDIR:-/tmp}/qec-paired-193.XXXXXX")
printf 'Replay output: %s/replay.npz\n' "$outdir" >&2
qec-xcheck paired-shots --circuit "$root/examples/paired_193/circuit.stim" \
  --samples "$root/examples/paired_193/samples.npz" --baseline pymatching \
  --candidate pymatching-correlated --output-samples "$outdir/replay.npz" --json
