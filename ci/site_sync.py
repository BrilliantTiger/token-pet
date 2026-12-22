#!/usr/bin/env python3
"""Keeps the site's version and release notes in step with GitHub Releases.

Run by .github/workflows/site-sync.yml after a release is published, when one is edited, and once
a day:

    python3 ci/site_sync.py            # read the releases, rewrite docs/ where they differ
    python3 ci/site_sync.py --check    # change nothing; exit 1 when docs/ is behind

What it writes, all under docs/:

* index.html — the list between the "releases:start" and "releases:end" comments (the newest
  releases with their notes), the version on the three version chips and the two links to the
  latest release, and softwareVersion, releaseNotes and dateModified in the structured data;
* sitemap.xml — the home page's lastmod, which a test holds equal to dateModified.

The notes of one release are the bullets under the line "**vX.Y.Z**" of its body (release.yml
publishes the top of RELEASE_NOTES.md as the body, so that body repeats older versions too).
Only top-level bullets are taken.  The page reads a body with the same rules, in the script
block between "release notes: reading a release body" and "release notes: end";
tests/test_site_sync.py runs both on the same bodies and compares.

Release text is somebody's writing, not markup: everything is escaped, and the only tags this
writes into a note are <code> and <strong>.  Links in a note keep their text and lose their
address.  Tags are taken only when they look like vX.Y.Z, and every address is built here from
the repository name and that tag.

The dates change only together with something else: when the page's content changed, dateModified
and lastmod become today's date (UTC), never an earlier one than they had.  Running it twice in a
row therefore writes nothing the second time.

Exit status: 0 when up to date or written; 1 with --check when a file would change; 2 when the
page has lost a place this fills in; 3 when the releases could not be read.  Nothing is written
on 2 or 3.  Stdlib only.
"""
import argparse
import datetime
import html
import json
import os
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DOCS = ROOT / "docs"
REPO = "BrilliantTiger/token-pet"
API = "https://api.github.com"
TAG = re.compile(r"^v[0-9]+(\.[0-9]+){1,3}$")
LIST_MAX = 6    # releases shown on the page
NOTES_MAX = 4   # bullets shown for one release; the rest is a link to the release

# The same patterns as the page's script.  Explicit character classes, because "\s", "\w" and "\d"
# do not mean the same in Python and in JavaScript.
_STOP = re.compile(r"^[ \t]*\*\*v[0-9][0-9A-Za-z_.-]*\*\*[ \t]*$|^#{1,6}[ \t]")
_BULLET = re.compile(r"^- +(.*[^ \t])[ \t]*$", re.S)
_INLINE = re.compile(r"`([^`]+)`|\*\*([^*]+)\*\*|\[([^\]]+)\]\([^) \t]*\)")


class PageError(Exception):
    """The page no longer has a place this script fills in."""


def version_key(tag):
    return tuple(int(x) for x in tag[1:].split("."))


def release_notes(body, tag):
    """The top-level bullets under the line "**<tag>**" of a release body."""
    lines = str(body or "").replace("\r", "").split("\n")
    head = "**" + tag + "**"
    start = next((i for i, line in enumerate(lines) if line.strip(" \t") == head), None)
    out = []
    if start is None:
        return out
    for line in lines[start + 1:]:
        if _STOP.search(line):
            break
        m = _BULLET.match(line)
        if m:
            out.append(m.group(1))
    return out


def inline_parts(text):
    """A note as [kind, text] pieces; kind is "text", "code" or "strong".  A link keeps its text,
    and that text is read for marks in turn."""
    out, last = [], 0
    for m in _INLINE.finditer(text):
        if m.start() > last:
            out.append(["text", text[last:m.start()]])
        if m.group(1) is not None:
            out.append(["code", m.group(1)])
        elif m.group(2) is not None:
            out.append(["strong", m.group(2)])
        else:
            out.extend(inline_parts(m.group(3)))
        last = m.end()
    if last < len(text):
        out.append(["text", text[last:]])
    return out


def published(raw):
    """The API's list -> published vX.Y.Z releases, newest version first."""
    out = {}
    for r in raw if isinstance(raw, list) else []:
        if not isinstance(r, dict) or r.get("draft") or r.get("prerelease"):
            continue
        tag = r.get("tag_name")
        date = str(r.get("published_at") or "")[:10]
        if not isinstance(tag, str) or not TAG.match(tag) or not re.match(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$", date):
            continue
        out[tag] = {"tag": tag, "date": date, "notes": release_notes(r.get("body"), tag)}
    return sorted(out.values(), key=lambda r: version_key(r["tag"]), reverse=True)


def release_url(repo, tag):
    return f"https://github.com/{repo}/releases/tag/{tag}"


def _note_html(text):
    out = []
    for kind, piece in inline_parts(text):
        piece = html.escape(piece, quote=False)
        out.append(piece if kind == "text" else f"<{kind}>{piece}</{kind}>")
    return "".join(out)


def render_list(releases, repo=REPO):
    """The release list as it stands in the page.  The page's script repaints the dates and the
    "more" line in the visitor's language; this is what stands there without it."""
    out = ['      <ol class="rel-list" id="relList">']
    for r in releases[:LIST_MAX]:
        url = release_url(repo, r["tag"])
        out.append(f'        <li class="rel" data-tag="{r["tag"]}">')
        out.append(f'          <div class="rel-meta"><a class="rel-tag" href="{url}">{r["tag"]}</a>'
                   f'<time datetime="{r["date"]}">{r["date"]}</time></div>')
        out.append('          <ul class="rel-notes" lang="ko">')
        for note in r["notes"][:NOTES_MAX]:
            out.append(f"            <li>{_note_html(note)}</li>")
        rest = len(r["notes"]) - NOTES_MAX
        if rest > 0:
            out.append(f'            <li class="rel-more"><a href="{url}" data-n="{rest}">+{rest} more on GitHub</a></li>')
        elif not r["notes"]:
            out.append(f'            <li class="rel-more"><a href="{url}" data-n="0">Read the notes on GitHub</a></li>')
        out.append("          </ul>")
        out.append("        </li>")
    out.append("      </ol>")
    return "\n".join(out) + "\n"


def _sub(pattern, repl, text, what, count=1, flags=0):
    """re.sub that insists on finding the place exactly `count` times (0: at least once)."""
    new, n = re.subn(pattern, repl, text, flags=flags)
    if (count and n != count) or (not count and n < 1):
        raise PageError(f"{what}: expected {count or 'at least one'}, found {n}")
    return new


def apply_page(page, releases, today, repo=REPO):
    """docs/index.html with the releases written in.  `today` is used only when something changed."""
    if not releases:
        raise PageError("no published release to write")
    tag = releases[0]["tag"]
    url = release_url(repo, tag)
    out = _sub(r"(<!-- releases:start[^\n]*-->\n).*?(<!-- releases:end -->)",
               lambda m: m.group(1) + render_list(releases, repo) + m.group(2), page, "release list", flags=re.S)
    for chip in ("ver", "ver2"):
        out = _sub(rf'(<b\b[^>]*\bid="{chip}"[^>]*>)[^<]*(</b>)', lambda m: m.group(1) + tag + m.group(2), out, f"#{chip}")
    out = _sub(r'(<b\b[^>]*\bclass="verx"[^>]*>)[^<]*(</b>)', lambda m: m.group(1) + tag + m.group(2), out, ".verx", count=0)
    for link in ("verChip", "relnotes"):
        out = _sub(rf'(<a\b[^>]*\bid="{link}"[^>]*\bhref=")[^"]*(")', lambda m: m.group(1) + url + m.group(2), out, f"#{link}")

    def structured(m):
        block = m.group(2)
        block = _sub(r'("softwareVersion": ")[^"]*(")', lambda k: k.group(1) + tag[1:] + k.group(2), block, "softwareVersion")
        block = _sub(r'("releaseNotes": ")[^"]*(")', lambda k: k.group(1) + url + k.group(2), block, "releaseNotes")
        return m.group(1) + block + m.group(3)

    out = _sub(r'(<script type="application/ld\+json" id="structured-data">)(.*?)(</script>)', structured, out,
               "structured data", flags=re.S)
    if out == page:
        return page
    was = re.search(r'"dateModified": "([0-9-]{10})"', out)
    if not was:
        raise PageError("dateModified: not found")
    return _sub(r'("dateModified": ")[0-9-]{10}(")', lambda m: m.group(1) + max(was.group(1), today) + m.group(2), out, "dateModified")


def page_date(page):
    m = re.search(r'"dateModified": "([0-9-]{10})"', page)
    if not m:
        raise PageError("dateModified: not found")
    return m.group(1)


def apply_sitemap(xml, home, date):
    """docs/sitemap.xml with the home page's lastmod set to `date`."""
    return _sub(r"(<loc>" + re.escape(home) + r"</loc>\s*<lastmod>)[^<]*(</lastmod>)",
                lambda m: m.group(1) + date + m.group(2), xml, "sitemap lastmod of the home page")


def fetch(repo, token=None):
    """Every release of `repo` as the API gives them (newest first, 100 a page)."""
    out = []
    for page in range(1, 6):
        req = urllib.request.Request(f"{API}/repos/{repo}/releases?per_page=100&page={page}", headers={
            "Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "token-pet-site-sync"})
        if token:
            req.add_header("Authorization", f"Bearer {token}")
        with urllib.request.urlopen(req, timeout=30) as res:  # nosemgrep: python.lang.security.audit.dynamic-urllib-use-detected.dynamic-urllib-use-detected
            chunk = json.load(res)
        if not isinstance(chunk, list):
            raise ValueError("the releases API did not answer with a list")
        out += chunk
        if len(chunk) < 100:
            break
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--check", action="store_true", help="write nothing; exit 1 when docs/ is behind")
    ap.add_argument("--from", dest="source", metavar="FILE", help="read the API's release list from a JSON file instead")
    ap.add_argument("--docs", default=str(DOCS), help="the site folder (default: docs/)")
    ap.add_argument("--repo", default=os.environ.get("GITHUB_REPOSITORY") or REPO)
    ap.add_argument("--today", default=None, metavar="YYYY-MM-DD", help="the date to write when the page changes (default: today, UTC)")
    args = ap.parse_args(argv)
    if not re.match(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$", args.repo):
        sys.exit("site-sync: --repo must look like owner/name")
    today = args.today or datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d")
    if not re.match(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$", today):
        sys.exit("site-sync: --today must look like YYYY-MM-DD")

    try:
        if args.source:
            raw = json.loads(Path(args.source).read_text(encoding="utf-8"))
        else:
            raw = fetch(args.repo, os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN"))
    except (OSError, ValueError, urllib.error.URLError) as e:
        print(f"site-sync: could not read the releases: {e}", file=sys.stderr)
        return 3
    releases = published(raw)

    docs = Path(args.docs)
    index, sitemap = docs / "index.html", docs / "sitemap.xml"
    page, xml = index.read_text(encoding="utf-8"), sitemap.read_text(encoding="utf-8")
    home = "https://" + (docs / "CNAME").read_text(encoding="utf-8").strip() + "/"
    try:
        new_page = apply_page(page, releases, today, args.repo)
        new_xml = apply_sitemap(xml, home, page_date(new_page))
    except PageError as e:
        print(f"site-sync: {e}", file=sys.stderr)
        return 2

    changed = [p.name for p, old, new in ((index, page, new_page), (sitemap, xml, new_xml)) if old != new]
    latest = releases[0]["tag"]
    # every line ends with the tag: the workflow takes the last word for its commit subject
    if not changed:
        print(f"site-sync: {len(releases)} releases read, docs/ is up to date with {latest}")
        return 0
    if args.check:
        print(f"site-sync: docs/ is behind — {', '.join(changed)} would be rewritten for {latest}")
        return 1
    if new_page != page:
        index.write_text(new_page, encoding="utf-8")
    if new_xml != xml:
        sitemap.write_text(new_xml, encoding="utf-8")
    print(f"site-sync: wrote {', '.join(changed)} for {latest}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
