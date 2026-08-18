---
name: watch-and-learn
description: Watch Instagram reels and YouTube videos with the vidIQ MCP tools and file what they teach into the Watchtower library. Use when the user shares a reel or video URL, asks what a creator is doing, asks to catch up on watched sources, or asks what the library has learned so far.
argument-hint: "[url | 'catch up' | 'playbook']"
allowed-tools: Bash, Read, Write
user-invocable: true
---

# /watch-and-learn

Watchtower stores the library and does the parsing; you supply the one thing a
script cannot — the vidIQ MCP tools, which fetch and analyse the media
server-side and therefore reach Instagram from networks that cannot.

Run every command from the repository root. The library lives at
`$WATCHTOWER_HOME` (default `./data/watchtower`).

## A. The user shared one or more URLs

1. Track them (canonicalisation and de-duplication are handled for you):

   ```bash
   python3 -m watchtower add-url "<url>" ["<url>" ...]
   ```

   Anything already in the library prints `already tracked` — that is a success,
   not an error. Stop there unless the user wants it re-analysed.

2. Create the work orders, then read them:

   ```bash
   python3 -m watchtower analyze
   python3 -m watchtower --json queue
   ```

3. For each order, call the tool it names with the arguments it carries. Submit
   **all** of them in one message so they run concurrently, then poll each
   `mcpJobId` with `vidiq_job_poll` until `status` is `completed`.

   - `vidiq_watch_shortform_content` — reels, Shorts, TikToks (10 credits)
   - `vidiq_video_watch` — long-form YouTube (25 credits)

   Do not pass a custom `prompt`. The default walkthrough is the format the
   distiller parses; a custom prompt will silently degrade every lesson.

4. Write each completed poll result to a file and ingest it verbatim:

   ```bash
   python3 -m watchtower ingest --vidiq-json /tmp/job-<id>.json
   ```

   The payload carries `platform` and `contentId`, so `--key` is optional. Never
   summarise, trim, or reformat the walkthrough before ingesting — the parser
   reads the raw scene markdown, and an edited one loses beats.

5. Report what was learned, using the printed hook type, CTA type and tactics.

## B. "Catch up" — poll the watched sources

```bash
python3 -m watchtower discover
python3 -m watchtower --json queue
```

YouTube channels resolve from their public Atom feed with no API key, so those
items land in the library directly. Instagram and TikTok handles instead emit a
source work order naming `vidiq_ig_profile_reels` — call it, then register each
returned reel:

```bash
python3 -m watchtower add-url "https://www.instagram.com/reel/<shortcode>/" --source <source_id>
```

Then continue from step A2. Keep a catch-up run bounded — `analyze --limit 5` is
a sensible default, since each item costs credits. Check the budget first with
`vidiq_balance` and tell the user the cost before spending more than ~100 credits.

## C. "What have we learned?"

```bash
python3 -m watchtower playbook          # cross-video patterns
python3 -m watchtower show <key>        # one lesson as JSON
python3 -m watchtower show <key> --markdown   # the raw walkthrough
```

Answer from the aggregates: which hook archetypes recur, which CTA styles, which
production tactics, how many beats a typical video runs. Cite specific keys so
the user can pull the source walkthrough.

## Rules

- **One item, one analysis.** Check `python3 -m watchtower --json status` before
  spending credits; already-analysed items do not need re-watching.
- **Ingest raw.** Every reformat costs the distiller a beat.
- **Failures are data.** If a job fails, vidIQ refunds the credits; record it
  with `python3 -m watchtower add-url` again only if the URL was wrong.
- **Never invent a walkthrough.** If no tool result came back, say so. A
  fabricated scene list poisons every aggregate built on top of it.
