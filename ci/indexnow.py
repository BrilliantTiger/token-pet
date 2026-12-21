#!/usr/bin/env python3
"""Tells IndexNow which site pages a GitHub Pages build changed (TOK-19).

Run by .github/workflows/indexnow.yml on ``page_build``:

    python3 ci/indexnow.py --commit <the commit Pages built>

It lists the files that commit changed against its first parent, keeps the ones that are pages
in docs/sitemap.xml (an asset change counts as a change of the home page), and sends those URLs
in one request to https://api.indexnow.org/indexnow, which shares them with the engines that use
IndexNow.  Nothing is sent when no page changed.  The key is the one file docs/<32 hex>.txt whose
content is its own name; the host is docs/CNAME.

Exit status: 0 when sent (200/202), when nothing needed sending, or on 429 (written down — the
server asked us to wait, and the next build sends again); 1 on any other answer.  Stdlib only.
"""
import argparse
import json
import re
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DOCS = ROOT / "docs"
ENDPOINT = "https://api.indexnow.org/indexnow"
KEY_NAME = re.compile(r"^[0-9a-f]{32}\.txt$")


def find_key(docs):
    """The IndexNow key: exactly one docs/<32 hex>.txt whose content is its own name."""
    found = [p for p in Path(docs).iterdir() if p.is_file() and KEY_NAME.match(p.name)]
    if len(found) != 1:
        sys.exit(f"indexnow: expected one key file under docs/, found {len(found)}")
    key = found[0].name[:-4]
    if found[0].read_text(encoding="utf-8").strip() != key:
        sys.exit("indexnow: the key file's content is not its own name")
    return key


def sitemap_urls(docs):
    text = (Path(docs) / "sitemap.xml").read_text(encoding="utf-8")
    return set(re.findall(r"<loc>([^<]+)</loc>", text))


def urls_for_changes(paths, site, pages):
    """Changed repository paths -> the sitemap URLs to send (sorted, no duplicates)."""
    out = set()
    for p in paths:
        if not p.startswith("docs/"):
            continue
        rel = p[len("docs/"):]
        if rel == "index.html" or rel.startswith("assets/"):
            url = site
        else:
            url = site + rel
        if url in pages:
            out.add(url)
    return sorted(out)


def notify(host, key, urls, opener=urllib.request.urlopen):
    if not urls:
        print("indexnow: no page changed in this build; nothing sent")
        return 0
    for u in urls:
        if not u.startswith(f"https://{host}/"):
            sys.exit(f"indexnow: {u} is not on {host}")
    body = json.dumps({"host": host, "key": key, "keyLocation": f"https://{host}/{key}.txt",
                       "urlList": urls}).encode("utf-8")
    req = urllib.request.Request(ENDPOINT, data=body, method="POST",
                                 headers={"Content-Type": "application/json; charset=utf-8"})
    try:
        with opener(req, timeout=30) as resp:
            status = resp.status
    except urllib.error.HTTPError as e:
        status = e.code
    except OSError as e:
        print(f"indexnow: request failed: {type(e).__name__}")
        return 1
    if status in (200, 202):
        print(f"indexnow: sent {len(urls)} URL(s), HTTP {status}: " + " ".join(urls))
        return 0
    if status == 429:
        print(f"::warning::indexnow: HTTP 429 (too many requests); {len(urls)} URL(s) not sent this time")
        return 0
    print(f"::error::indexnow: HTTP {status}")
    return 1


def changed_paths(commit):
    if not re.fullmatch(r"[0-9a-f]{40}", commit or ""):
        sys.exit("indexnow: --commit must be a full commit hash")
    out = subprocess.run(["git", "diff", "--name-only", f"{commit}^1", commit],
                         cwd=ROOT, capture_output=True, text=True, check=True).stdout
    return [l for l in out.splitlines() if l]


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--commit", required=True)
    a = ap.parse_args(argv)
    host = (DOCS / "CNAME").read_text(encoding="utf-8").strip()
    site = f"https://{host}/"
    urls = urls_for_changes(changed_paths(a.commit), site, sitemap_urls(DOCS))
    return notify(host, find_key(DOCS), urls)


if __name__ == "__main__":
    sys.exit(main())
