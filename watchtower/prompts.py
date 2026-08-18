"""Prompts shared by every analyzer so their output distils identically."""

WALKTHROUGH_PROMPT = """\
Watch this video end to end and return a scene-by-scene walkthrough in markdown.

Use exactly this structure, and no JSON:

### Scene 1: <short label>
**(mm:ss-mm:ss):** <what is visible on screen: shot type, subject, setting, cuts>
- **Spoken:** "<verbatim speech for this scene>"
- **Delivery:** <tone in two or three words>
- **On-screen text:** "<each burned-in text element, quoted and comma separated>"

Repeat for every scene, in order, covering the whole runtime.

Then:

### Audio
- **First 1-2 seconds:** <what a viewer hears immediately>
- **Overall:** <music and voiceover character>

### Summary
- **Thesis:** <the single claim the video makes>
- **Core Framework:** <the structure or steps it walks through>
- **Call to Action:** <what the viewer is asked to do, verbatim if stated>

Be literal about what is on screen and verbatim about what is said. Do not add
commentary, ratings, or advice.\
"""

#: Guidance handed to a Claude session picking up a queued work order.
AGENT_WORK_ORDER_INSTRUCTIONS = """\
Call the named vidIQ tool with the given arguments, poll vidiq_job_poll until the
job status is "completed", then record the walkthrough:

    python -m watchtower ingest --key <key> --analyzer vidiq --markdown-file <path>

Pass --duration and --cover when the job result carries them. Do not summarise or
edit the walkthrough before ingesting: the distiller parses the raw markdown.\
"""
