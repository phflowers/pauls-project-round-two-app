# References

Links and inspiration collected for this app. Add new entries at the top.

## Instagram

- **Reel — https://www.instagram.com/reel/Db1USzsMNnZ/**
  - Saved: 2026-08-18 · Watched: 2026-08-18 · 66s · 7 scenes
  - **Claim:** you can give a Claude Code agent almost any real-world skill by
    teaching it to watch YouTube.
  - **The three systems it names:**
    1. The [`bradautomates/claude-video`](https://github.com/bradautomates/claude-video)
       `/watch` plugin — `yt-dlp` download, scene-aware `ffmpeg` frame extraction,
       captions with a Whisper API fallback, then the agent reads the frames.
    2. A free Gemini API key from Google AI Studio (the reel misspeaks and says
       "GitHub Studio"), because Gemini ingests a YouTube URL natively.
    3. A framework prompt that turns "timestamped frames + timestamped
       transcript" into a specialised agent.
  - **Structure:** contrarian hook ("Most people don't realize…") → save/share
    prompt at 0:11 → three systems, one per beat → social proof at 0:45 →
    comment-gate CTA ("comment YouTube") at 0:54.
  - **What we built from it:** [`docs/watchtower.md`](watchtower.md). The reel's
    pipeline is YouTube-only and one-shot; Watchtower generalises it to
    Instagram as well and makes it continuous and cumulative.
  - Full walkthrough: [`data/seed/instagram_Db1USzsMNnZ.md`](../data/seed/instagram_Db1USzsMNnZ.md)
