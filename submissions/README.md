# Signals people sent in

One file per signal, in a folder for its batch. `ORI-009/TIC429496397_P0.6107.json` is star TIC 429496397 with a dip every 0.6107 days.

The robot makes these files from the accepted logs, without the known planet hidden in each batch. The gate then tests each one, and its answer goes to [`verdicts`](../verdicts).

The format is in [`schema/submission.schema.json`](../schema/submission.schema.json).
