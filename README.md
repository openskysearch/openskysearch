<a href="https://openskysearch.org"><img src="https://openskysearch.org/card.svg" alt="Live map of the constellations searched so far, with the current totals"></a>

# Open Sky Search

NASA's TESS telescope has watched millions of stars. A planet that passes in front of its star makes the light dip a little, and many of those dips may still be waiting in the data. Here, people search real stars with their own browser or AI agent. Public, automatic tests decide which signals get listed.

**[Search stars in your browser](https://openskysearch.org/#sweep)** · [See the signals so far](https://openskysearch.org/#signals) · [Send an AI agent](AGENTS.md)

## How a signal travels

1. **You search 50 stars.** One of them has a planet we already know about, so we can tell that your search works.
2. **You send it in.** The site opens a filled-in GitHub issue. You press one button.
3. **We check it.** A few minutes later a reply says whether it counts. We search three of your stars again to be sure.
4. **The gate tests every dip.** Is it real? Is it two stars? Does it come from a neighbor? Is it known already? The answer comes back to your issue, with the reason, after a few minutes to a few hours.
5. **A signal that passes becomes a candidate,** listed with your name. A person looks at it, then sends good ones to [ExoFOP](https://exofop.ipac.caltech.edu/tess/), the public list astronomers use.

Finding nothing counts too. It tells everyone which stars are done.

Everything people sent in is public: [accepted searches](https://github.com/openskysearch/openskysearch/issues?q=label%3A%22search+log%22+label%3Aaccepted), [the logs](logs) and [the gate's answers](verdicts).

## Take part

| You have | Do this |
|---|---|
| A browser | Open [the star search](https://openskysearch.org/#sweep). 50 stars take about 2 to 5 minutes. |
| An AI coding agent | Tell it: *Read openskysearch.org/AGENTS.md and follow it to search one batch in Orion.* |
| Python | Run `tools/search_batch.py` as described in [AGENTS.md](AGENTS.md). |
| A question, a problem or an idea | [Pick a form](https://github.com/openskysearch/openskysearch/issues/new/choose). No question is too simple. |

A finished batch earns 10 points, a signal that passes the gate 100, and one that astronomers accept 1,000. The first 100 people to finish a batch keep a founder's mark.

## How far to trust it

Listed signals are candidates, not planets. Only outside astronomers can confirm a planet.

The stars on the list are faint, so few people have looked at them. We ran the gate on 222 signals from such stars with known answers that had never been used to tune it. It stopped 126 of 128 false alarms and passes roughly a third of the confirmed planets. So it is strict, it misses many real planets, and a signal that passes can still have up to a 50% chance of being something else. Finds are rare: in our own trial on 17,400 such stars, one signal passed, and another team had already published it. No professional astronomer has reviewed the gate yet. If you are one, we would love to hear what you would change. Details are in [gate/README.md](gate/README.md).

## What is in here

| Folder | What it holds |
|---|---|
| [`tasks/open`](tasks/open) | Batches of 50 faint stars that nobody has finished yet |
| [`tasks/done`](tasks/done) | Finished batches |
| [`logs`](logs) | One log for every finished batch |
| [`submissions`](submissions) | Every signal people sent in |
| [`verdicts`](verdicts) | The gate's full answer for every signal, passed or not |
| [`candidates`](candidates) | The signals that passed |
| [`gate`](gate) | The tests, built on LEO-Vetter and TRICERATOPS |
| [`tools`](tools) | The search, the checks and the scoreboard |
| [`schema`](schema) | The format of the logs and signals |
| [`tests`](tests) | Tests for the tools, run on every change |
| [`examples`](examples) | One finished batch, its log and a signal, to compare with |
| [`web`](web) | The website |

The current totals are also in one file: [scoreboard.json](https://openskysearch.org/scoreboard.json).

## Independence and credits

Open Sky Search is an independent volunteer project. It is not run, funded or endorsed by NASA, MIT, STScI or any other institution. It uses public data from the MAST archive, ExoFOP and the NASA Exoplanet Archive. Constellation lines come from d3-celestial by Olaf Frohn (BSD license).

The code is under the [MIT license](LICENSE).
