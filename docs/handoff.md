# Picking this up on another machine

Everything needed to continue travels in git. Three commands on the new machine:

```bash
git clone <repo> && cd pauls-project-round-two-app
git checkout claude/instagram-reel-reference-e98ydu
pip install -r requirements.txt -r requirements-dev.txt

python -m watchtower init
python -m watchtower import          # loads data/library.json
python -m watchtower playbook        # confirms the knowledge came across
```

`import` merges: existing entries are skipped, never overwritten, unless you pass
`--replace`. Re-running it is a safe no-op.

## What transfers, and what does not

| | Travels in git | Notes |
|---|---|---|
| Pipeline code, tests, docs | yes | |
| `/watch-and-learn` skill | yes | at `.claude/skills/`, so Claude Code auto-discovers it in this repo |
| Learned library (items, walkthroughs, lessons) | yes, via `data/library.json` | export after learning, then commit |
| `data/watchtower/*.db` | no, gitignored | generated state; rebuilt by `import` |
| Downloaded media | no | re-fetched on demand |
| **vidIQ MCP tools** | **no** | account/session-level connector — see below |
| `GEMINI_API_KEY` | no | a secret; set it in the new environment |

## The vidIQ connector is the one manual step

The `agent` analyzer needs the vidIQ MCP tools present in whatever Claude session
runs it. Those are connected per session/app, not stored in the repo, so connect
vidIQ in the desktop app the same way it is connected in the web session. Verify
with a `vidiq_balance` call before spending anything.

Until that is done, the library still works:

- `python -m watchtower run --analyzer gemini` handles YouTube with a
  `GEMINI_API_KEY` (free tier at aistudio.google.com).
- `python -m watchtower ingest --key <key> --markdown-file <file>` accepts a
  walkthrough from any source.
- `python -m watchtower queue` keeps outstanding Instagram work orders safe until
  a session with vidIQ can run them.

## A desktop machine is strictly more capable

The web sandbox blocks `instagram.com` and `youtube.com` at the egress proxy. A
normal machine does not, which turns on two code paths that could never run here:

- `python -m watchtower discover` genuinely polls YouTube channel Atom feeds, so
  YouTube sources stay current with no API key and no credits.
- `add-source youtube channel @handle` resolves `@handle` to a `UC…` id by
  reading the channel page.

Nothing needs changing for that — the same code simply reaches further.

## Keeping the two machines in sync

```bash
python -m watchtower export        # writes data/library.json
git add data/library.json && git commit -m "Update watched library" && git push
```

On the other machine: `git pull && python -m watchtower import`. The snapshot is
sorted and pretty-printed, so diffs show exactly which videos and lessons were
added.
