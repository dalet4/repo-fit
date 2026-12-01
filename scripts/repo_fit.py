#!/usr/bin/env python3
"""repo-fit helper: the deterministic half of the repo-fit skill. Standard library only.

  repo_fit.py profile PATH...            what the projects are made of
  repo_fit.py search QUERY... [--days N] recently pushed repos matching GitHub search queries, best match first
  repo_fit.py facts OWNER/REPO...        stars, licence, activity, gate flags, previous verdict
  repo_fit.py record OWNER/REPO VERDICT [--use MODE]  remember a verdict so the next run does not flip it

All output is JSON on stdout. Set GITHUB_TOKEN for a higher API rate limit.
"""
import argparse
import base64
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

API = "https://api.github.com"
CONTEXT_FILES = ("CLAUDE.md", "AGENTS.md", "README.md")
CONTEXT_CHARS = 6000  # instruction-only repos have no manifests, so these files are the whole profile
MANIFESTS = ("package.json", "requirements.txt", "pyproject.toml", "go.mod", "Cargo.toml", "Gemfile", "composer.json")


class ApiError(Exception):
    pass


# Once GitHub says a quota is spent, calls to that part of the API fail at once until it returns, so a
# run does not make (and wait on) dozens of requests that cannot succeed. Search and core have separate
# quotas. In-process only, so each helper run finds out with one request.
# ponytail: persist to --state if that one request per run ever matters.
_LIMITED = {}  # resource ("core" or "search") -> epoch seconds when the quota returns


def _resets(epoch):
    return datetime.fromtimestamp(epoch, timezone.utc).strftime("%H:%M UTC")


def gh(path, **params):
    res = "search" if path.startswith("/search") else "core"
    if time.time() < _LIMITED.get(res, 0):
        raise ApiError(f"GitHub API 403 for {path} (rate limited, not retried: quota returns {_resets(_LIMITED[res])})")
    url = API + path + ("?" + urllib.parse.urlencode(params) if params else "")
    headers = {"Accept": "application/vnd.github+json", "User-Agent": "repo-fit"}
    if os.environ.get("GITHUB_TOKEN"):
        headers["Authorization"] = "Bearer " + os.environ["GITHUB_TOKEN"]
    for attempt in (1, 2):  # one retry: timeouts on a single lookup are common and transient
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=20) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            hint = ""
            if e.code in (403, 429):
                if e.headers.get("X-RateLimit-Remaining") == "0":
                    reset = e.headers.get("X-RateLimit-Reset") or ""
                    until = int(reset) if reset.isdigit() else 0
                    if until:
                        _LIMITED[res] = until
                    hint = " (rate limited" + ("" if os.environ.get("GITHUB_TOKEN") else ": set GITHUB_TOKEN")
                    hint += (f"; quota returns {_resets(until)}" if until else "") + ")"
                else:  # a proxy or policy block, not a limit: a token will not help, so say what it said
                    try:
                        hint = f" ({json.load(e)['message']})"
                    except (ValueError, KeyError, AttributeError):
                        pass
                    wait = e.headers.get("Retry-After") or ""  # secondary limit: GitHub says how long to back off
                    if wait.isdigit():
                        _LIMITED[res] = time.time() + int(wait)
            raise ApiError(f"GitHub API {e.code} for {path}{hint}")
        except (urllib.error.URLError, TimeoutError) as e:
            if attempt == 2:
                raise ApiError(f"network error for {path}: {getattr(e, 'reason', e)}")


def days_since(stamp, now):
    return (now - datetime.fromisoformat(stamp.replace("Z", "+00:00"))).days


# What a licence class means per way of using the repo: ok, review (judge must address it) or gate
# (hard Skip). Not legal advice. One row per class, so a wrong cell is a one-line fix.
USES = ("personal", "internal", "client", "saas")
DEFAULT_USE = "client"  # the strictest common case; the report must say it was assumed
FIT = {
    "permissive":       dict(zip(USES, ("ok", "ok", "ok", "ok"))),
    "weak-copyleft":    dict(zip(USES, ("ok", "ok", "review", "review"))),
    "strong-copyleft":  dict(zip(USES, ("ok", "ok", "review", "review"))),
    "network-copyleft": dict(zip(USES, ("ok", "review", "review", "review"))),
    "source-available": dict(zip(USES, ("ok", "review", "gate", "gate"))),
    "noncommercial":    dict(zip(USES, ("ok", "gate", "gate", "gate"))),
    "open-core-mixed":  dict(zip(USES, ("review",) * 4)),
    "unknown":          dict(zip(USES, ("review", "gate", "gate", "gate"))),
}
CLASS_NOTE = {
    "permissive": "permissive: few conditions beyond keeping the notice",
    "weak-copyleft": "weak copyleft: changes to the library itself usually have to be shared",
    "strong-copyleft": "strong copyleft: code you ship that includes it usually has to be shared under the same licence",
    "network-copyleft": "network copyleft (AGPL): hosting it for others usually triggers the share obligation too",
    "source-available": "source-available: not open source; commercial or competing use is usually restricted",
    "noncommercial": "non-commercial: not for paid work",
    "open-core-mixed": "mixed: different parts of the repo carry different licences; read which part you would use",
    "unknown": "licence not recognised: read the LICENSE file",
}
# Checked in this order, first match wins: a mixed LICENSE can also name a source-available one below.
TEXT_CLASSES = (
    ("open-core-mixed", ("portions of this software are licensed as follows",)),
    # Full phrases, never the bare word: every GPL text says "noncommercially" or "noncommercial distribution".
    ("noncommercial", ("polyform noncommercial", "attribution-noncommercial", "attribution-non-commercial",
                       "for noncommercial purposes", "for non-commercial purposes", "noncommercial use only",
                       "non-commercial use only", "may not be used for commercial purposes")),
    ("source-available", ("business source license", "server side public license", "elastic license",
                          "functional source license", "commons clause", "sustainable use license")),
)
# Matched against the opening of the file only, where a licence names itself: an MIT file that
# mentions the GPL in a third-party notice further down is not GPL. LGPL and AGPL headings come first
# because their texts also name the plain GPL.
HEAD_CHARS = 400
HEAD_CLASSES = (
    ("network-copyleft", ("gnu affero general public license", "european union public licence")),
    ("weak-copyleft", ("gnu lesser general public license", "gnu library general public license",
                       "mozilla public license", "eclipse public license")),
    ("strong-copyleft", ("gnu general public license",)),
)
PERMISSIVE = {"mit", "mit-0", "apache-2.0", "bsd-2-clause", "bsd-3-clause", "isc", "unlicense", "0bsd",
              "cc0-1.0", "zlib", "bsl-1.0", "wtfpl", "python-2.0", "psf-2.0", "blueoak-1.0.0", "cc-by-4.0",
              "upl-1.0", "mulanpsl-2.0", "bsd-3-clause-clear", "artistic-2.0", "postgresql", "unicode-3.0",
              "unicode-dfs-2016", "ncsa", "x11", "cecill-b", "ms-pl", "afl-3.0", "bsd-4-clause", "cc-by-3.0"}


def classify_spdx(spdx):
    s = (spdx or "").lower()
    if re.search(r"(^|-)nc(-|$)|noncommercial", s):
        return "noncommercial"
    if s in PERMISSIVE:
        return "permissive"
    if s.startswith(("agpl", "osl", "eupl")):  # OSL-3.0 and EUPL count network use as distribution
        return "network-copyleft"
    if s.startswith(("lgpl", "mpl", "epl", "cddl", "cecill-c", "ofl", "ms-rl")):
        return "weak-copyleft"
    if s.startswith(("gpl", "cecill", "cc-by-sa")):
        return "strong-copyleft"
    if s.startswith(("busl", "sspl", "elastic", "fsl")):
        return "source-available"
    return "unknown"


def classify_text(text):
    """Class named by a LICENSE file's own words, or None when no known phrase appears."""
    low = (text or "").lower()
    for cls, phrases in TEXT_CLASSES:
        if any(p in low for p in phrases):
            return cls
    head = " ".join(low[:HEAD_CHARS].split())  # headings are often split or spaced across lines
    for cls, phrases in HEAD_CLASSES:
        if any(p in head for p in phrases):
            return cls
    return None


def license_text(slug):
    """LICENSE file text as GitHub serves it (one call), or None if unavailable."""
    try:
        return base64.b64decode(gh(f"/repos/{slug}/license")["content"]).decode("utf-8", "replace")[:20000]
    except (ApiError, KeyError, ValueError):
        return None


def gates(repo, now=None, personal=False, use=None, lclass=None):
    """Hard-skip flags for a GitHub API repo object. Empty list means it passes.

    `lclass` is the licence class when the caller already resolved it from the LICENSE text.
    """
    now = now or datetime.now(timezone.utc)
    use = "personal" if personal else (use or DEFAULT_USE)
    flags = []
    if repo.get("archived"):
        flags.append("archived")
    if not repo.get("pushed_at"):
        flags.append("empty")  # GitHub gives no push date for a repo with no commits
    elif days_since(repo["pushed_at"], now) > 90:
        flags.append("unmaintained")
    lic = (repo.get("license") or {}).get("spdx_id")
    if not lic:
        if use != "personal":  # no licence means all rights reserved: fine to read and try, not to ship
            flags.append("no-licence")
    else:
        cls = lclass or classify_spdx(lic)
        if FIT[cls][use] == "gate":
            flags.append("licence-unclear" if cls == "unknown" else cls)
    young = bool(repo.get("created_at")) and days_since(repo["created_at"], now) < 14
    if young and repo.get("stargazers_count", 0) < 50 and (repo.get("owner") or {}).get("type") == "User":
        flags.append("too-new")
    return flags


def load_history(state, use=DEFAULT_USE):
    """Latest verdict per repo for this use mode. A licence Skip for client work says nothing about personal use."""
    last = {}
    f = Path(state) / "history.jsonl"
    if f.exists():
        for line in f.read_text(errors="replace").splitlines():
            try:
                row = json.loads(line)
                if row.get("use", DEFAULT_USE) == use:  # rows from before v1 carry no use: they were client runs
                    last[row["repo"].lower()] = row  # later rows win
            except (ValueError, AttributeError, KeyError):
                continue  # a hand-edited or truncated line is skipped, not fatal
    return last


def record(repo, verdict, reason, state, today=None, use=DEFAULT_USE):
    Path(state).mkdir(parents=True, exist_ok=True)
    row = {"repo": repo, "verdict": verdict, "reason": reason, "use": use,
           "date": today or datetime.now().date().isoformat()}
    with open(Path(state) / "history.jsonl", "a") as f:
        f.write(json.dumps(row) + "\n")
    return row


INSTALL_HOOKS = ("preinstall", "install", "postinstall", "prepare")  # prepare runs on install from git


def lookup(path):
    """(data, error). A 404 is an ordinary 'not there', so it carries no error."""
    try:
        return gh(path), None
    except ApiError as e:
        return None, (None if "API 404" in str(e) else str(e))


SCORECARD = "https://api.securityscorecards.dev/projects/github.com/"


def scorecard(slug):
    """(score 0-10, error) from OpenSSF Scorecard. Most small repos are never scanned: a 404 is (None, None)."""
    req = urllib.request.Request(SCORECARD + slug, headers={"Accept": "application/json", "User-Agent": "repo-fit"})
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            return json.load(r).get("score"), None
    except urllib.error.HTTPError as e:
        return None, (None if e.code == 404 else f"Scorecard {e.code} for {slug}")
    except (urllib.error.URLError, TimeoutError, ValueError, AttributeError) as e:
        return None, f"Scorecard unavailable for {slug}: {getattr(e, 'reason', e)}"


def extras(r, now=None):
    """Plain observed facts, never a verdict: owner account age, root package.json install hooks and
    the OpenSSF Scorecard score.

    None means not checked (no root package.json, bad JSON, or the lookup failed).
    """
    now = now or datetime.now(timezone.utc)
    out, errors = {"owner_age_days": None, "install_scripts": None, "scorecard": None}, []
    login = (r.get("owner") or {}).get("login")
    if login:
        user, err = lookup(f"/users/{login}")
        errors += [err] if err else []
        if user and user.get("created_at"):
            out["owner_age_days"] = days_since(user["created_at"], now)
    pkg, err = lookup(f"/repos/{r['full_name']}/contents/package.json")
    errors += [err] if err else []
    try:
        scripts = json.loads(base64.b64decode(pkg["content"])).get("scripts", {})
        if isinstance(scripts, dict):
            out["install_scripts"] = [h for h in INSTALL_HOOKS if h in scripts]
    except (TypeError, KeyError, ValueError, AttributeError):
        pass
    out["scorecard"], err = scorecard(r["full_name"])
    errors += [err] if err else []
    if errors:
        out["extras_error"] = "; ".join(errors)
    return out


def facts(slug, state, personal=False, use=None):
    use = "personal" if personal else (use or DEFAULT_USE)
    prev = load_history(state, use).get(slug.lower())
    try:
        r = gh(f"/repos/{slug}")
    except ApiError as e:
        return {"repo": slug, "error": str(e), "unverified": True, "previously": prev}
    try:
        return _facts(r, use, prev, personal)
    except (KeyError, TypeError, ValueError) as e:  # one odd repo object must not sink the whole batch
        return {"repo": slug, "error": f"unexpected API data: {e!r}", "unverified": True, "previously": prev}


def _facts(r, use, prev, personal):
    spdx = (r.get("license") or {}).get("spdx_id")
    text = license_text(r["full_name"]) if spdx in ("NOASSERTION", "Other") else None  # only the unclear ones cost a call
    cls = classify_text(text) or classify_spdx(spdx)
    note = CLASS_NOTE[cls]
    if cls == "unknown" and text:
        note += ". LICENSE starts: " + next((ln.strip() for ln in text.splitlines() if ln.strip()), "")[:120]
    review = [f"{CLASS_NOTE[cls]} (use: {use})"] if FIT[cls][use] == "review" else []
    flags = gates(r, personal=personal, use=use, lclass=cls)
    return {
        "repo": r["full_name"], "url": r["html_url"], "description": r.get("description"),
        "stars": r["stargazers_count"], "licence": spdx,
        "licence_class": cls, "licence_note": note, "licence_review": review, "use_mode": use,
        "pushed_at": r.get("pushed_at"), "created_at": r.get("created_at"), "topics": r.get("topics", []),
        "gates": flags, "previously": prev,
        **({} if flags else extras(r)),  # a repo already Skipped needs no further calls
    }


def search(queries, days, min_stars, limit, exclude=()):
    since = (datetime.now(timezone.utc) - timedelta(days=days)).date().isoformat()
    seen, out, errors = {e.lower() for e in exclude}, [], []  # excluded repos count as already seen
    for q in queries:
        try:
            # No sort: GitHub's default is best match. Sorting by "updated" returned whatever was touched last.
            data = gh("/search/repositories", q=f"{q} pushed:>{since} stars:>={min_stars} archived:false",
                      per_page=limit)
        except ApiError as e:
            errors.append(str(e))
            continue
        for r in data["items"]:
            if r["full_name"].lower() not in seen:
                seen.add(r["full_name"].lower())
                out.append({"repo": r["full_name"], "stars": r["stargazers_count"],
                            "description": r.get("description"), "pushed_at": r["pushed_at"],
                            "created_at": r["created_at"], "query": q})
    return {"candidates": out, "errors": errors}


def head(path, chars):
    try:
        return path.read_text(errors="replace")[:chars]
    except OSError:
        return None


def _toml(path):
    try:
        import tomllib  # Python 3.11+; older Pythons list the manifest with no dependencies
    except ImportError:
        return {}
    try:
        return tomllib.loads(path.read_text(errors="replace"))
    except (OSError, ValueError):
        return {}


def _names(specs):
    """Package names from requirement strings such as 'requests>=2' or 'supabase[async]==2.0'."""
    return {m.group(0) for m in (re.match(r"[A-Za-z0-9_.-]+", s.strip()) for s in specs if isinstance(s, str)) if m}


def deps(path):
    name = path.name
    try:
        if name in ("package.json", "composer.json"):
            d = json.loads(path.read_text())
            if not isinstance(d, dict):
                return []
            keys = ("dependencies", "devDependencies") if name == "package.json" else ("require", "require-dev")
            return sorted({k for key in keys if isinstance(d.get(key), dict) for k in d[key]} - {"php"})
        text = path.read_text(errors="replace")
    except (OSError, ValueError):
        return []
    if name == "requirements.txt":
        return sorted(_names(ln for ln in text.splitlines() if not ln.lstrip().startswith(("#", "-"))))
    if name == "pyproject.toml":
        t = _toml(path)
        proj, poetry = t.get("project", {}), t.get("tool", {}).get("poetry", {})
        found = _names(proj.get("dependencies", []))
        found |= {n for group in proj.get("optional-dependencies", {}).values() for n in _names(group)}
        found |= set(poetry.get("dependencies", {})) - {"python"}
        found |= {n for g in poetry.get("group", {}).values() for n in g.get("dependencies", {})}
        return sorted(found)
    if name == "Cargo.toml":
        t = _toml(path)
        return sorted({*t.get("dependencies", {}), *t.get("dev-dependencies", {})})
    if name == "go.mod":  # "require x v1" lines and the lines inside a "require (...)" block
        return sorted(set(re.findall(r"^\s*(?:require\s+)?([\w.-]+\.[\w.-]+/[\w./-]+)\s+v\d", text, re.M)))
    if name == "Gemfile":
        return sorted(set(re.findall(r"""^\s*gem\s+['"]([^'"]+)['"]""", text, re.M)))
    return []


MAX_DEPS = 60  # keeps the profile readable; dependencies_total says when the list was cut


def github_slug(path):
    """owner/repo of the project's GitHub origin remote, or None. Used to keep a project out of its own search."""
    try:  # ask git, so linked worktrees and submodules (where .git is a file) work too
        url = subprocess.run(["git", "-C", str(path), "config", "--get", "remote.origin.url"],
                             capture_output=True, text=True, timeout=10).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return None
    m = re.search(r"github\.com[:/]([\w.-]+/[\w.-]+?)(?:\.git)?/?$", url)
    return m.group(1) if m else None


def profile(paths):
    try:
        import tomllib  # noqa: F401
        toml_ok = True
    except ImportError:
        toml_ok = False
    out = []
    for p in map(Path, paths):
        found = [m for m in MANIFESTS if (p / m).exists()]
        all_deps = sorted({d for m in found for d in deps(p / m)})
        unread = [m for m in found if m in ("pyproject.toml", "Cargo.toml")] if not toml_ok else []
        out.append({
            "path": str(p), "name": p.resolve().name, "github": github_slug(p), "manifests": found,
            "dependencies": all_deps[:MAX_DEPS], "dependencies_total": len(all_deps),
            "context": {c: head(p / c, CONTEXT_CHARS) for c in CONTEXT_FILES if (p / c).exists()},
            **({"warnings": [f"Python {sys.version.split()[0]} has no tomllib, so {', '.join(unread)} "
                             "could not be read. Run the helper with Python 3.11 or later."]} if unread else {}),
        })
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--state", default=".repo-fit", help="where verdict history lives (default ./.repo-fit)")
    # Same flag on every subcommand so it works on either side of it. SUPPRESS keeps a value
    # given before the subcommand from being overwritten by the subcommand's default.
    shared = argparse.ArgumentParser(add_help=False)
    shared.add_argument("--state", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("profile", parents=[shared]).add_argument("paths", nargs="+")
    s = sub.add_parser("search", parents=[shared])
    s.add_argument("queries", nargs="+")
    s.add_argument("--days", type=int, default=7)
    s.add_argument("--min-stars", type=int, default=0)
    s.add_argument("--limit", type=int, default=15)
    s.add_argument("--exclude", nargs="*", default=[], metavar="OWNER/REPO",
                   help="repos to leave out, such as the profiled projects themselves")
    f = sub.add_parser("facts", parents=[shared])
    f.add_argument("repos", nargs="+")
    f.add_argument("--use", choices=USES, help=f"how the repo will be used (default {DEFAULT_USE})")
    f.add_argument("--personal", action="store_true", help="same as --use personal")
    r = sub.add_parser("record", parents=[shared])
    r.add_argument("repo")
    r.add_argument("verdict", choices=["High", "Medium", "Skip"])
    r.add_argument("--reason", default="")
    r.add_argument("--use", choices=USES, default=DEFAULT_USE, help=f"the use mode this verdict was for (default {DEFAULT_USE})")
    a = ap.parse_args(argv)

    if a.cmd == "profile":
        res = profile(a.paths)
    elif a.cmd == "search":
        res = search(a.queries, a.days, a.min_stars, a.limit, a.exclude)
    elif a.cmd == "facts":
        res = [facts(x, a.state, a.personal, a.use) for x in a.repos]
    else:
        res = record(a.repo, a.verdict, a.reason, a.state, use=a.use)
    json.dump(res, sys.stdout, indent=2)
    print()


if __name__ == "__main__":
    main()
