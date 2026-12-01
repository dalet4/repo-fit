# repo-fit

[![tests](https://github.com/dalet4/repo-fit/actions/workflows/test.yml/badge.svg)](https://github.com/dalet4/repo-fit/actions/workflows/test.yml)

**Point your coding agent at your projects. It tells you which actively maintained GitHub repos are worth using, and why most of them aren't.**

```
git clone https://github.com/dalet4/repo-fit ~/.claude/skills/repo-fit
```

Start a new Claude Code session, then ask: "run repo-fit on this project".

**See it work in 10 seconds**, with no agent and no token:

```
python3 ~/.claude/skills/repo-fit/scripts/repo_fit.py facts NextAdminHQ/nextjs-admin-dashboard --use saas
```

On 1 Dec 2026 that repo looked like a good Next.js admin dashboard and had no licence, so for a
paid product it came back `"gates": ["no-licence"]`: all rights reserved, Skip.

![repo-fit judging a week of GitHub repos for a Next.js SaaS starter and a Python research agent: 88 candidates, 14 checked, 1 Medium, 13 skipped, then a live facts call that skips a 612-star dashboard with no licence](docs/demo.gif)

<sub>A real run on 1 Dec 2026 against [ixartz/SaaS-Boilerplate](https://github.com/ixartz/SaaS-Boilerplate) and [assafelovic/gpt-researcher](https://github.com/assafelovic/gpt-researcher), with their frictions taken from their open issues. The report is trimmed for the screen; the last command is a live call.</sub>

A skill for Claude Code and other agents that read `SKILL.md`. It reads what you are actually
building, searches GitHub, checks the real stars, licence, maintenance and install scripts, and
writes a dated report that scores each repo **High**, **Medium** or **Skip** with a reason.

What makes it different from a trending list:

- **It judges fit to your projects**, not general popularity. A High needs a named project, a
  named problem and a first step you could run today. A run with zero High is a normal answer.
- **It checks the licence against how you'll use the code**: personal, internal, client work or
  hosted SaaS. GPL is fine for a side project and a question for client work.
- **It remembers.** Verdicts are saved per use mode, and your ticks in the report feed the next
  run, so a repo is not Skip on Monday and High on Tuesday for no reason.
- **It never installs anything**, and its instructions tell the agent to treat everything in a
  candidate repo as data, never as instructions to follow.

## What it touches

- Python standard library only. Nothing to install beyond the clone.
- Network calls go to `api.github.com` and `api.securityscorecards.dev` only. No telemetry.
- It writes two folders in the project you run it from, `.repo-fit/` (profile and verdict
  history) and `repo-fit-reports/` (dated reports), and nothing else.
- Read-only on candidate repos: it reads their metadata, README and `package.json`, and never
  clones or runs them.

## Install

Claude Code:

```
git clone https://github.com/dalet4/repo-fit ~/.claude/skills/repo-fit
```

Then, in a new session, ask: "run repo-fit on ~/code/my-app and ~/code/client-site".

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

You need Python 3 and internet access. Use Python 3.11 or later to read `pyproject.toml` and
`Cargo.toml`: macOS ships 3.9, which lists them with no dependencies (the profile says so in a
`warnings` entry). With Homebrew, `/opt/homebrew/bin/python3` is usually newer.

Set a GitHub token before a full run: `export GITHUB_TOKEN=$(gh auth token)`. Without one GitHub
allows 60 lookups an hour and about 10 searches a minute, and each repo checked costs about three
lookups, so a typical run uses most of the hour's allowance.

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

An excerpt from the real run on 1 Dec 2026 shown in the GIF: ixartz/SaaS-Boilerplate judged for
hosted SaaS use, assafelovic/gpt-researcher for internal use.

```
Summary: 14 reviewed · 0 High · 1 Medium · 13 skipped

## Search
Candidates: 88 from 7 queries, 14 got a `facts` lookup. Queries that returned nothing: none.

## High
None.

## Medium
**Kiranism/next-shadcn-dashboard-starter** ⭐ 7335 · MIT (permissive) · pushed 28/11/2026
- Project: SaaS-Boilerplate, use `saas`.
- Friction: issue #92, "Missing Admin Dashboard". The only file in `src` that mentions "admin"
  is `src/types/Auth.ts`, so there is no admin area.
- Why this one: an admin dashboard on the same Next.js 16 and Clerk the boilerplate already uses.
  No Drizzle, so the data layer would need adapting.
- Install scripts: `prepare` only, which is `husky`. OpenSSF Scorecard: null (never scanned).
- Would promote to High: its Clerk organisation and role model maps onto the boilerplate's.
- [ ] tried   [ ] parked   [ ] rejected

## Skipped
- NextAdminHQ/nextjs-admin-dashboard (licence: `no-licence` gate, ⭐ 612, all rights reserved)
- langfuse/langfuse (already-covered: gpt-researcher already documents LangSmith tracing)
- coollabsio/coolify (no-fit), traceloop/openllmetry (already-covered), and 9 more
```

A High entry also gets a first step you could run today on a throwaway branch.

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
