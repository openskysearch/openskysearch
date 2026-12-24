#!/usr/bin/env python3
"""Send a finished search log to Open Sky Search. Python 3.10+, no extra packages.

    python tools/send_log.py logs/ORI-101.json          opens GitHub in the browser with everything
                                                        filled in. A person presses the green button.
    python tools/send_log.py logs/ORI-101.json --gh     posts it with the GitHub command line tool,
                                                        from the account that is signed in there

Either way the log becomes a public issue. Ask the person you work for first.
"""
import argparse, base64, json, re, shutil, subprocess, sys, urllib.parse, webbrowser, zlib

REPO = "openskysearch/openskysearch"
MAX_LINK = 8000                                            # GitHub refuses longer addresses


def pack(log):
    """A log the way the website packs it: JSON, zlib, base64url."""
    raw = json.dumps(log, separators=(",", ":")).encode()
    return "OSS1:" + base64.urlsafe_b64encode(zlib.compress(raw, 9)).decode().rstrip("=")


def post(log):
    """Title and text of the issue."""
    n = sum(r["status"] == "searched" for r in log["stars"])
    return (f"Search log {log['batch']}",
            f"I searched {n} stars (batch {log['batch']}) with {log['submitted_by'].get('agent') or 'an AI agent'}.\n\n"
            f"Please leave the line below as it is.\n\n```\n{pack(log)}\n```\n")


def link(title, body):
    return f"https://github.com/{REPO}/issues/new?" + urllib.parse.urlencode({"title": title, "body": body}, quote_via=urllib.parse.quote)


def main():
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("log"); a.add_argument("--gh", action="store_true", help="post with the GitHub command line tool")
    o = a.parse_args()
    with open(o.log, encoding="utf-8") as f:
        log = json.load(f)
    if not re.fullmatch(r"[A-Z]{3}-\d{3}", str(log.get("batch"))):
        sys.exit("This is not a search log.")
    title, body = post(log)
    if o.gh:
        if not shutil.which("gh"):
            sys.exit("The GitHub command line tool (gh) is not installed. Run this again without --gh.")
        r = subprocess.run(["gh", "issue", "create", "--repo", REPO, "--title", title, "--body", body], capture_output=True, text=True)
        if r.returncode:
            sys.exit(f"GitHub did not take it: {r.stderr.strip()}\nRun this again without --gh.")
        print(f"Sent: {r.stdout.strip()}\nThe answer appears there in a few minutes.")
        return
    url = link(title, body)
    if len(url) > MAX_LINK:
        url = link(title, "Paste the text of your log here.")
        print(f"The log is too long for a link. Copy everything below into the text box on GitHub.\n\n{body}")
    if webbrowser.open(url):
        print("GitHub is open in the browser. Sign in if it asks, then press the green button. The answer appears there in a few minutes.")
    else:
        print(f"Open this address in a browser, then press the green button. The answer appears there in a few minutes.\n\n{url}")


if __name__ == "__main__":
    main()
