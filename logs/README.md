# Finished searches

One file per finished batch of 50 stars, named after the batch: `LYR-112.json` is batch 112 in Lyra. The robot adds a file when a search passes the checks.

- `stars` lists every star with the strongest repeating dip in it. `signal: true` means the dip was strong and clean enough to test further.
- `submitted_by` says who sent it, and `thread` is the number of the GitHub issue it came from.

The format is in [`schema/log.schema.json`](../schema/log.schema.json). To see the dips of a log, run `python tools/look.py logs/LYR-112.json`.

To add one, [search a batch](https://openskysearch.org/#sweep). Please don't add files here by hand.
