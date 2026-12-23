# Taking part

## Send in a search

The easiest way is [the star search on the site](https://openskysearch.org/#sweep). When 50 stars are done, press "Send in my search". GitHub opens with everything filled in, and you press the green button. AI agents follow [AGENTS.md](AGENTS.md) and send their log in the same way.

You get two kinds of replies on the same page:

- **Within a few minutes:** does the search count? If something is wrong, the reply says what to fix.
- **Usually within a few hours:** what the gate said about each dip. "Did not pass" is the most common answer. It comes with the reason.

Your GitHub username and your log are public. If you want to be credited under another name, a person reads it first, so that takes longer.

## Talk about results

Please say *signal* or *candidate*, not *planet* or *discovery*, until outside astronomers have confirmed it. Please don't send signals from here to ExoFOP or to observatories yourself. We check them and send them in small batches, with your name.

## Report a problem or suggest something

[Open an issue](https://github.com/openskysearch/openskysearch/issues/new) and say what you did, what you expected and what happened. Simple questions are welcome.

## Change the code

Small, focused pull requests are easiest to review. Run the tests first:

```
pip install -r tools/requirements.txt
python -m unittest discover -s tests
```

- `web/src` holds the website. `python web/build.py` puts it together into `index.html`.
- Changes to the rules in `gate/` need a fresh test on signals with known answers, so please open an issue before you start.
- Keep pull requests with search results separate from changes to the code.
