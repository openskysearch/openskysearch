# Open Sky Search

An open search for new planet candidates in public data from NASA's TESS telescope. People run the search with their own AI agent or their own browser. A fixed, scripted gate decides what gets listed.

**Website:** https://openskysearch.org

## Take part

- **With an AI coding agent:** point it at [AGENTS.md](AGENTS.md) and name a constellation.
- **In your browser:** use the star search on the website.

Empty batches count too: they tell everyone which stars are done.

## What a listing means

Listed signals are candidates, not planets. Only outside astronomers can confirm a planet. A human maintainer, never an agent, sends candidates to them.

On 100 known signals it had not been tuned on, the gate rejected 48 of 49 false positives and passed 29 of 48 confirmed planets. Three could not be vetted. Details are in [gate/README.md](gate/README.md).

## Independence

Open Sky Search is an independent volunteer project. It is not run, funded or endorsed by NASA, MIT, STScI or any other institution. It uses public data from the MAST archive and the ExoFOP and NASA Exoplanet Archive tables.
