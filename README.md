# 🛰️ Watchtower

Continuously watch, ingest and learn from Instagram reels and YouTube videos.

Watchtower keeps a watchlist of creators, records a scene-by-scene walkthrough of
everything new they post, and distils each one into a structured lesson — hook
archetype, call-to-action style, production tactics, and a full beat sheet — so
patterns accumulate across a whole library instead of evaporating after one
viewing.

## Quick start

```bash
pip install -r requirements.txt

python -m watchtower init
python -m watchtower add-url "https://www.instagram.com/reel/Db1USzsMNnZ/"
python -m watchtower run

python -m watchtower queue      # work orders for a Claude session
python -m watchtower playbook   # what the library has learned
```

Then browse it:

```bash
streamlit run streamlit_app.py   # Watchtower is the second page
```

## How it watches

Instagram is login-gated and blocked outright on many networks, so Watchtower
does not try to scrape it. It ships three interchangeable backends:

- **`agent`** (default) — writes a work order for a Claude session holding the
  vidIQ MCP tools. vidIQ fetches and analyses the media server-side, so it
  reaches Instagram from networks that cannot.
- **`gemini`** — calls the Gemini API directly. YouTube URLs are ingested
  natively with no download; set `GEMINI_API_KEY` to enable it.
- **`manual`** — accepts a walkthrough written by a human.

All three emit the same markdown, so the distiller is backend-agnostic.

The `/watch-and-learn` skill (in `.claude/skills/`, so Claude Code discovers it automatically) drives the agent lane end to end: it
reads the queue, calls the vidIQ tools, and pipes the results back into the
library.

## Layout

| Path | What it is |
|---|---|
| `watchtower/` | The pipeline: urls, store, discovery, analyzers, distill, cli |
| `.claude/skills/watch-and-learn/` | Claude Code skill that executes the queue |
| `pages/1_Watchtower.py` | Streamlit dashboard — library, patterns, queue, sources |
| `streamlit_app.py` | The original ML model-building page, unchanged |
| `data/seed/` | Committed fixtures, including the reel that started this |
| `data/library.json` | The learned library, portable between machines |
| `docs/watchtower.md` | Architecture, commands, configuration, known limits |
| `tests/` | `python -m pytest` |

## Moving between machines

The SQLite library is generated state and stays out of git. The portable copy is
`data/library.json`:

```bash
python -m watchtower export        # after learning something worth keeping
python -m watchtower import        # on the other machine, merges without clobbering
```

See [`docs/handoff.md`](docs/handoff.md) for the full checklist, including the
one manual step (connecting the vidIQ tools in the new session).

## Development

```bash
pip install -r requirements.txt -r requirements-dev.txt
python -m pytest -q
```
