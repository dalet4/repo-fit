# repo-fit

**Point your coding agent at your projects. It tells you which new GitHub repos are worth using, and why most of them aren't.**

![repo-fit judging a week of GitHub repos for a Next.js SaaS starter: 88 candidates, 14 checked, 1 Medium, 13 skipped, and a live check that rejects a 612-star dashboard with no licence](docs/demo.gif)

<sub>A real run on 1 Dec 2026 against [ixartz/SaaS-Boilerplate](https://github.com/ixartz/SaaS-Boilerplate), with its frictions taken from its open issues. The report is trimmed for the screen; the last command is a live call.</sub>

A skill for Claude Code and other agents that read `SKILL.md`. It reads what you are actually
building, searches GitHub, checks the real stars, licence, maintenance and install scripts, and
writes a dated report that scores each repo **High**, **Medium** or **Skip** with a reason.

```
## Medium
**Farenhytee/database-sentinel** ⭐ 48 · MIT: read-only Supabase RLS and
exposed-key audit. Fits a dashboard holding customer data, but overlaps with the Supabase
advisors already in use. Promote it if a trial on a throwaway branch finds gaps they miss.

## Skipped
ohad6k/VibeRaven (already-covered), DBDiff/DBDiff (no-fit), ozgurcd/gograph (wrong-stack) ...
```

What makes it different from a trending list:

- **It judges fit to your projects**, not general popularity. A High needs a named project, a
  named problem and a first step you could run today. A run with zero High is a normal answer.
- **It checks the licence against how you'll use the code**: personal, internal, client work or
  hosted SaaS. GPL is fine for a side project and a question for client work.
- **It remembers.** Verdicts are saved per use mode, and your ticks in the report feed the next
  run, so a repo is not Skip on Monday and High on Tuesday for no reason.
- **It never installs anything**, and treats everything in a candidate repo as data, never as
  instructions to follow.

## Install

Claude Code:

```
git clone https://github.com/dalet4/repo-fit ~/.claude/skills/repo-fit
```

Then ask: "run repo-fit on ~/code/my-app and ~/code/client-site".

Update with `git -C ~/.claude/skills/repo-fit pull`. Uninstall with
`rm -r ~/.claude/skills/repo-fit`.

Other editors and agents (Cursor, Codex, Gemini CLI, Zed, VS Code, Windsurf, Cline, Junie, Goose
and others that read the [Agent Skills](https://agentskills.io/specification) format), from your
project folder:

```
npx skills add dalet4/repo-fit -a cursor
```

Swap `cursor` for your agent's name, or leave `-a` off to choose from a list. This copies the skill
into that agent's skills folder (`.agents/skills/` for the agents that share it). The installer
sends anonymous usage data; set `DISABLE_TELEMETRY=1` to switch that off. Review the skill before
use, since an installed skill runs with your agent's permissions.

You need Python 3 (3.11 or later to read `pyproject.toml` and `Cargo.toml`) and internet access.
Set `GITHUB_TOKEN` to avoid the unauthenticated rate limit (about 10 searches a minute).

It writes two folders into the project you run it from: `.repo-fit/` (your profile and verdict
history) and `repo-fit-reports/` (the dated reports). Add them to that project's `.gitignore` if
you don't want them committed.

## What it does

1. **Profile**: reads manifests and dependencies (npm, pip, pyproject, Cargo, Go, Gemfile,
   Composer) and README/CLAUDE.md/AGENTS.md for each project, and keeps a short
   `.repo-fit/profile.md` including the frictions you name.
2. **Search**: turns that into GitHub queries for repos pushed in the last N days, best match first.
3. **Facts**: for each candidate, fetches stars, licence, last push, age and archived status, and
   applies hard gates: archived, empty, unmaintained, a brand-new single-author repo, and a
   licence that doesn't allow your use (no licence, non-commercial or source-available for paid
   work). For repos that pass, it adds the owner's account age, any npm install scripts
   (`preinstall`, `install`, `postinstall`, `prepare`) and the
   [OpenSSF Scorecard](https://scorecard.dev) score. Search snippets are never trusted for numbers.
4. **Judge**: High needs a named project, a named friction and a first step you could run today.
5. **Report**: `repo-fit-reports/YYYY-MM-DD.md`, with tick boxes on every High and Medium entry.
   Your ticks are read on the next run.

Run it on a schedule with whatever you already use (a Claude Code routine, cron, a CI job).

## Example report

An excerpt from a real run on 2026-10-05, with the project details generalised. The run reviewed
17 repos for a Next.js and Supabase dashboard and found nothing worth a High. It predates v1.0, so
it has no Scorecard column and its search still sorted by most recently updated.

```
Summary: 17 reviewed · 0 High · 1 Medium · 16 skipped
Profile: 2026-10-05 (new, `.repo-fit/profile.md`)

## Notes on the run
- Search worked: 8 queries (2 to 3 words), `--days 7 --min-stars 20`, 66 candidates, no errors.
  Most were noise; 12 got a `facts` lookup.
- One friction in the profile came from the project's notes and could not be checked live (no
  database access in a read-only run), so it is marked **unverified**.

## High
None.

## Medium
**Farenhytee/database-sentinel** ⭐ 48 · MIT · pushed 2026-10-05: read-only Supabase RLS and
exposed-key audit (MCP server, CLI and Claude skill) that returns fix SQL. It fits a dashboard
holding customer data. It overlaps with the Supabase advisors and a security skill that is already
installed, and it is only 7 months old. It would be promoted if a read-only trial on a throwaway
branch finds gaps those two miss.

## Skipped
ohad6k/VibeRaven (already-covered), happyDomain/happydeliver (licence: unclear),
DBDiff/DBDiff (no-fit), ozgurcd/gograph (wrong-stack), czlonkowski/n8n-mcp (already-covered),
and 11 more

Not reviewed, not recorded: the other ~54 search hits were off-topic and never got a `facts` lookup.
```

A High entry also gets a project, a friction and a first step. High and Medium entries get three
tick boxes (`tried`, `parked`, `rejected`), read on the next run.

## The helper

```
python3 scripts/repo_fit.py profile ./app
python3 scripts/repo_fit.py search "mcp server" --days 7 --exclude me/my-app
python3 scripts/repo_fit.py facts owner/repo --personal
python3 scripts/repo_fit.py record owner/repo Skip --reason wrong-stack --use client
```

Tests: `python3 -m unittest discover tests`

## Limits

- The gates are rules of thumb: 90 days without a push, under 14 days old with under 50 stars from
  a personal account, and so on. Edit `gates()` if yours differ.
- `licence-unclear` means neither GitHub nor the LICENSE text matched a known licence. Open the
  file yourself. Licence classes are a guide, not legal advice.
- Install scripts are read from the root `package.json` only, so a monorepo's packages and
  non-JavaScript installers such as `setup.py` are not covered.
- Scorecard only scores repos it has scanned, so most small repos show no score.
- Tested end to end in Claude Code. In Codex CLI (0.156.1) the skill is listed when installed in the
  project folder and the `profile` helper runs; search, facts and the report are not yet tested
  there, nor is loading the skill in any other editor. The helper is a plain command line script,
  so any agent that can run Python can use it.
- A recommendation is a starting point. It never installs anything.

MIT licence.
