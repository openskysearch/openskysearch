# For maintainers

## Set up once

1. **Settings > Pages:** set the source to "GitHub Actions" and the custom domain to `openskysearch.org`. Turn on "Enforce HTTPS" when it is offered.
2. **Settings > Secrets and variables > Actions:** add the secret `CONTROLS_B64`, the answer key for the known planet in each batch. Never put the key in this repository.
3. **Issues > Labels:** create a label named `accept`.
4. **Settings > Actions > General:** allow all actions, and keep "Read repository contents" as the default permission.

## Every few days

| What you see | What to do |
|---|---|
| An issue "Search log XXX-000" with "All checks passed" | Look at the credit name. If it is fine, add the label `accept`. The rest is automatic. |
| A pull request with "All checks passed" | Look at the files and merge it. |
| "A maintainer will look at it" | The log came from another tool, or the archive was down. Run `tools/audit.py` yourself, or edit the issue to start the check again. |
| A red cross | Nothing. The comment tells the sender what to fix. |

Signals go through the gate by themselves. That can take from ten minutes to a few hours each. Results are in `verdicts/`, and signals that pass are in `candidates/`.

## Before you send a candidate to ExoFOP

A passed gate is not a planet. Look at the light curve and the pixel test, search for the star in ExoFOP and in papers, and send candidates in small batches. If an outside body accepts one, put its name in `accepted_by` in the candidate's file.

## Launch day

`python web/build.py 2027-01-05` puts the page together and sets the game's calendar. Night 1 is a Tuesday.
