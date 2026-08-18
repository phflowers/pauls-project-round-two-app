"""Watchtower — continuously watch, ingest and learn from short- and long-form video.

The package is deliberately split into small, independently testable pieces:

* :mod:`watchtower.urls`       canonicalise + de-duplicate video URLs
* :mod:`watchtower.models`     plain dataclasses for the domain objects
* :mod:`watchtower.store`      SQLite persistence (stdlib only)
* :mod:`watchtower.discovery`  find new content for a watched source
* :mod:`watchtower.analyzers`  pluggable "watch this video" backends
* :mod:`watchtower.distill`    turn a walkthrough into structured lessons
* :mod:`watchtower.pipeline`   glue: discover -> queue -> analyze -> distill
* :mod:`watchtower.cli`        ``python -m watchtower ...``
"""

__version__ = "0.1.0"

__all__ = ["__version__"]
