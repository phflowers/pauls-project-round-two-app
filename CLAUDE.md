# pauls-project-round-two-app

Two things live here:

- `streamlit_app.py` — the original ML model-building page. Untouched, still the default Streamlit page.
- `watchtower/` — the pipeline that watches Instagram reels and YouTube videos and learns from them. This is the active work.

## Watchtower in one paragraph

A watchlist of creators feeds a loop: **discover → analyze → distill → playbook**.
Every item is keyed `platform:content_id` (after share-tracking params are
stripped), analysed into a scene-by-scene markdown walkthrough, then distilled
into a `Lesson` — beat sheet, hook archetype, CTA type, production tactics,
topics. `playbook` aggregates lessons across the library. Full architecture is in
[`docs/watchtower.md`](docs/watchtower.md).

## The one thing you provide that the code cannot

Instagram is login-gated and blocked on many networks. The default `agent`
analyzer does not scrape it — it writes a **work order** naming a vidIQ MCP tool,
and expects a Claude session holding those tools to execute it. If you have the
vidIQ tools, use the `/watch-and-learn` skill; it is the whole procedure.

If you do **not** have the vidIQ tools in this session, say so rather than
improvising. The fallbacks are real and documented: `--analyzer gemini` covers
YouTube with a `GEMINI_API_KEY`, and `--analyzer manual` covers anything a human
pastes in.

## Working here

```bash
pip install -r requirements.txt -r requirements-dev.txt
python -m pytest -q          # must stay green; it is fast
python -m watchtower status
```

Conventions that matter:

- **Never fabricate a walkthrough.** Every aggregate in the playbook is built on
  them; one invented scene list corrupts the whole library. If a tool returned
  nothing, report that.
- **Ingest walkthroughs raw.** The distiller parses the scene markdown directly;
  reformatting or summarising first silently costs beats.
- **The SQLite library is generated state** and is gitignored. The portable copy
  is `data/library.json` — run `python -m watchtower export` after learning
  anything you want other machines to have, and commit it.
- Heuristics in `watchtower/distill.py` (hook/CTA/tactic classification) are
  deliberately plain keyword rules meant to be read and edited, not a model.

## Moving between machines

`python -m watchtower export` / `import` carry the library. See
[`docs/handoff.md`](docs/handoff.md).
