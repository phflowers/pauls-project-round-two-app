# Watchtower

A pipeline that keeps watching Instagram reels and YouTube videos, records what
each one does scene by scene, and distils the result into patterns you can reuse.

```
sources ──discover──▶ items ──analyze──▶ walkthroughs ──distill──▶ lessons ──▶ playbook
   │                    │                     │                       │
 channels,          de-duped by          scene-by-scene           hook type,
 handles,        platform:content_id     markdown, one            CTA type,
 inbox                                   file per item          tactics, beats
```

## Why there are three analyzer backends

No single "watch a video" backend covers both platforms cheaply, so the analyzer
is pluggable and every backend emits the same markdown shape.

| Backend | Reaches | Cost | Needs |
|---|---|---|---|
| `agent` (default) | Instagram, YouTube, TikTok | 10 credits short-form / 25 long-form | A Claude session holding the vidIQ MCP tools |
| `gemini` | YouTube natively; other platforms only from a local file | Free tier at [aistudio.google.com](https://aistudio.google.com) | `GEMINI_API_KEY` |
| `manual` | anything | free | A human pasting a walkthrough |

### How the `agent` lane reaches Instagram

Instagram reel pages are login-gated, and many sandboxes (including Claude Code
on the web) block `instagram.com` at the egress proxy outright. vidIQ's watch
tools sidestep both: they are **asynchronous, server-side jobs**. Calling
`vidiq_watch_shortform_content` returns an `mcpJobId` immediately; vidIQ fetches
and analyses the media on its own infrastructure and `vidiq_job_poll` returns

```json
{"status": "completed",
 "result": {"platform": "instagram", "contentId": "Db1USzsMNnZ",
            "canonicalUrl": "…", "analysisText": "### Scene 1: …",
            "durationSeconds": 66.08}}
```

The machine running Watchtower never touches instagram.com — which is exactly
why the `agent` lane is the default. Watchtower writes a **work order** naming
the tool and arguments; a Claude session (see `/watch-and-learn`) executes it and
pipes the payload back with `watchtower ingest --vidiq-json`.

### How the `gemini` lane works

Gemini accepts a YouTube URL as a `file_data` part and ingests the video without
any download, ffmpeg, or Whisper step — which makes it the cheapest way to keep a
YouTube watchlist current. For non-YouTube media it needs the bytes: put the file
at `data/watchtower/media/<platform>_<id>.mp4` and Watchtower resumable-uploads
it through the Files API, waits for the file to leave `PROCESSING`, then
generates.

## Commands

```bash
python -m watchtower init

# what to keep watching
python -m watchtower add-source youtube channel @somehandle     # resolves @handle -> UC…
python -m watchtower add-source instagram handle bradautomates
python -m watchtower add-url "https://www.instagram.com/reel/…/" "https://youtu.be/…"

# the loop
python -m watchtower run --limit 5        # discover + analyze + distill
python -m watchtower queue                # work orders awaiting a Claude session
python -m watchtower ingest --vidiq-json job.json

# what was learned
python -m watchtower playbook
python -m watchtower show instagram:Db1USzsMNnZ
python -m watchtower show instagram:Db1USzsMNnZ --markdown
python -m watchtower status
```

## Configuration

| Variable | Default | Meaning |
|---|---|---|
| `WATCHTOWER_HOME` | `./data/watchtower` | Library root (db, queue, analyses, media) |
| `WATCHTOWER_ANALYZER` | `agent` | Default backend |
| `WATCHTOWER_BATCH_SIZE` | `10` | Items analysed per `run` |
| `GEMINI_API_KEY` | unset | Enables the `gemini` backend |
| `WATCHTOWER_GEMINI_MODEL` | `gemini-2.5-flash` | Run `watchtower models` to list what your key can use |

## De-duplication

Everything is keyed on `platform:content_id`, derived after share-tracking
parameters (`igsh`, `si`, `utm_*`, …) are stripped. So `youtu.be/X?si=…`,
`youtube.com/watch?v=X&t=30s`, `youtube.com/shorts/X` and `youtube.com/embed/X`
are one library entry, and re-sharing a reel never costs a second analysis.

## What a lesson holds

Distillation parses the walkthrough into a `Lesson`:

- **beats** — every scene with start/end, spoken line, and burned-in text
- **hook_type** — `contrarian`, `question`, `listicle`, `tutorial-promise`, `personal-result`, `direct-address`, `statement`
- **cta_type** — `comment-gate`, `dm-gate`, `link-out`, `subscribe`, `follow`, `save-share`, `signup`, `none`
- **tactics** — production devices detected in the description (jump cuts, PiP overlay, screen-capture demo, attention pointers, proof cards…)
- **topics** — salient terms, weighted toward domain vocabulary

`build_playbook` then aggregates lessons into cross-video counts — which hooks
recur, which CTAs, which tactics, average beat count and hook length.

## Scheduling

- **GitHub Actions** — `.github/workflows/watchtower.yml` runs a cycle daily and
  caches the library between runs.
- **Claude Code** — ask for a Routine that runs `/watch-and-learn catch up` on a
  schedule; that lane can execute the vidIQ work orders, which CI cannot.
- **Anywhere else** — `python -m watchtower run --limit 5` is safe to run on a
  cron; every stage is idempotent.

## Limits worth knowing

- Instagram discovery has no public feed. `discover` emits a
  `vidiq_ig_profile_reels` work order rather than pretending to poll, and that
  tool returns at most 12 reels from the first Reels-tab page with no pagination.
- The YouTube Atom feed carries roughly the 15 most recent uploads and does not
  mark Shorts, so `form` stays `unknown` until a duration arrives.
- `resolve_youtube_handle` scrapes the channel page for a `UC…` id. If YouTube
  changes that markup it will fail loudly — pass the channel id directly.
- Hook and CTA classification are transparent keyword heuristics, not a model.
  They are meant to be read and edited in `watchtower/distill.py`.
