# Taking part

## Send in a search

The easiest way is [the star search on the site](https://openskysearch.org/#sweep). When 50 stars are done, press "Send in my search". GitHub opens with everything filled in, and you press the green button. AI agents follow [AGENTS.md](AGENTS.md) and send their log in the same way.

You get two kinds of replies on the same page:

- **Within a few minutes:** does the search count? If something is wrong, the reply says what to fix.
- **After a few minutes to a few hours:** what the gate said about each dip. "Did not pass" is the most common answer. It comes with the reason.

Your GitHub username and your log are public. If you want to be credited under another name, a person reads it first, so that takes longer.

## How we know a search is real

Every batch hides one star with a known planet, and we search three of your stars again. The known planet mostly catches broken tools. Its star is on public lists, so it can't prove that somebody did the work. The repeat search is the stronger check.

## If your search does not count

The issue gets the label `needs a fix` and a comment that says what is wrong. Edit the issue, and the check runs again. If somebody else finished the same batch first, pick another one.

## Talk about results

Please say *signal* or *candidate*, not *planet* or *discovery*, until outside astronomers have confirmed it. Please don't send signals from here to ExoFOP or to observatories yourself. We check them and send them in small batches, with your name.

## Report a problem or suggest something

[Pick a form](https://github.com/openskysearch/openskysearch/issues/new/choose): something is broken, a question, or an idea. Simple questions are welcome.

## Change the code

Small, focused pull requests are easiest to review. Run the tests first:

```
pip install -r tools/requirements.txt
python -m unittest discover -s tests
```

- `web/src` holds the website. `python web/build.py` puts it together into `index.html`.
- Changes to the rules in `gate/` need a fresh test on signals with known answers, so please open an issue before you start.
- Keep pull requests with search results separate from changes to the code.
