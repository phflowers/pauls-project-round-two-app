"""Gemini analyzer — the free lane the reel points at.

Gemini ingests a YouTube URL natively (no download, no ffmpeg), which makes it
the cheapest way to keep a YouTube watchlist current. Other platforms need the
media on disk first; Watchtower uploads it through the Files API and waits for
the file to become ACTIVE before generating.
"""

from __future__ import annotations

import mimetypes
import time
from pathlib import Path
from typing import Any, Optional

from ..config import Config
from ..models import Analysis, ContentItem
from ..prompts import WALKTHROUGH_PROMPT
from . import STATUS_COMPLETED, STATUS_FAILED, AnalyzerResult

API_ROOT = "https://generativelanguage.googleapis.com"
GENERATE_TIMEOUT = 600
UPLOAD_TIMEOUT = 600
FILE_ACTIVE_TIMEOUT = 300
FILE_POLL_INTERVAL = 3


class GeminiError(RuntimeError):
    """Raised for any non-recoverable Gemini API failure."""


def _requests():
    try:
        import requests  # imported lazily so the rest of the CLI works without it
    except ImportError as exc:  # pragma: no cover - environment dependent
        raise GeminiError(
            "the gemini analyzer needs `requests` (pip install -r requirements.txt)"
        ) from exc
    return requests


class GeminiAnalyzer:
    """Calls ``models.generateContent`` with the video attached."""

    name = "gemini"

    def __init__(self, config: Config) -> None:
        self.config = config

    # -- capability --------------------------------------------------------
    def supports(self, item: ContentItem) -> bool:
        if not self.config.gemini_api_key:
            return False
        if item.platform == "youtube":
            return True
        return self.local_media(item) is not None

    def local_media(self, item: ContentItem) -> Optional[Path]:
        """A pre-downloaded file for this item, if one was placed in media/."""
        stem = item.key.replace(":", "_")
        for suffix in (".mp4", ".mov", ".mkv", ".webm", ".m4v"):
            candidate = self.config.media_dir / f"{stem}{suffix}"
            if candidate.exists():
                return candidate
        return None

    # -- analysis ----------------------------------------------------------
    def analyze(self, item: ContentItem) -> AnalyzerResult:
        if not self.config.gemini_api_key:
            return AnalyzerResult(
                status=STATUS_FAILED,
                detail="GEMINI_API_KEY is not set; get a free key at aistudio.google.com",
            )
        try:
            if item.platform == "youtube":
                part = {"file_data": {"file_uri": item.url}}
            else:
                media = self.local_media(item)
                if media is None:
                    return AnalyzerResult(
                        status=STATUS_FAILED,
                        detail=(
                            f"Gemini cannot fetch {item.platform} URLs directly. Download the "
                            f"media to {self.config.media_dir}/{item.key.replace(':', '_')}.mp4 "
                            "or use the `agent` analyzer (vidIQ) instead."
                        ),
                    )
                uploaded = self.upload_file(media)
                part = {"file_data": {"file_uri": uploaded["uri"], "mime_type": uploaded["mimeType"]}}
            markdown = self.generate(part)
        except GeminiError as exc:
            return AnalyzerResult(status=STATUS_FAILED, detail=str(exc))

        return AnalyzerResult(
            status=STATUS_COMPLETED,
            analysis=Analysis(
                key=item.key,
                analyzer=f"gemini:{self.config.gemini_model}",
                markdown=markdown,
                duration_seconds=item.duration_seconds,
                raw={"model": self.config.gemini_model},
            ),
        )

    def generate(self, media_part: dict[str, Any]) -> str:
        requests = _requests()
        url = f"{API_ROOT}/v1beta/models/{self.config.gemini_model}:generateContent"
        body = {
            "contents": [{"parts": [{"text": WALKTHROUGH_PROMPT}, media_part]}],
            "generationConfig": {"temperature": 0.2},
        }
        response = requests.post(
            url,
            params={"key": self.config.gemini_api_key},
            json=body,
            timeout=GENERATE_TIMEOUT,
        )
        if response.status_code >= 400:
            raise GeminiError(f"generateContent failed [{response.status_code}]: {response.text[:400]}")
        payload = response.json()
        return _extract_text(payload)

    # -- files api ---------------------------------------------------------
    def upload_file(self, path: Path) -> dict[str, Any]:
        """Resumable-upload a local video and block until it is ACTIVE."""
        requests = _requests()
        mime = mimetypes.guess_type(path.name)[0] or "video/mp4"
        size = path.stat().st_size

        start = requests.post(
            f"{API_ROOT}/upload/v1beta/files",
            params={"key": self.config.gemini_api_key},
            headers={
                "X-Goog-Upload-Protocol": "resumable",
                "X-Goog-Upload-Command": "start",
                "X-Goog-Upload-Header-Content-Length": str(size),
                "X-Goog-Upload-Header-Content-Type": mime,
            },
            json={"file": {"display_name": path.name}},
            timeout=60,
        )
        if start.status_code >= 400:
            raise GeminiError(f"upload start failed [{start.status_code}]: {start.text[:300]}")
        upload_url = start.headers.get("X-Goog-Upload-URL") or start.headers.get("x-goog-upload-url")
        if not upload_url:
            raise GeminiError("upload start returned no X-Goog-Upload-URL header")

        with path.open("rb") as handle:
            finish = requests.post(
                upload_url,
                headers={
                    "Content-Length": str(size),
                    "X-Goog-Upload-Offset": "0",
                    "X-Goog-Upload-Command": "upload, finalize",
                },
                data=handle,
                timeout=UPLOAD_TIMEOUT,
            )
        if finish.status_code >= 400:
            raise GeminiError(f"upload finalize failed [{finish.status_code}]: {finish.text[:300]}")
        file_info = finish.json().get("file", {})
        if not file_info.get("uri"):
            raise GeminiError("upload finalize returned no file uri")
        return self.wait_active(file_info)

    def wait_active(self, file_info: dict[str, Any]) -> dict[str, Any]:
        """Video files are transcoded asynchronously; generating too early 400s."""
        requests = _requests()
        name = file_info.get("name")
        deadline = time.monotonic() + FILE_ACTIVE_TIMEOUT
        while file_info.get("state") == "PROCESSING" and time.monotonic() < deadline:
            time.sleep(FILE_POLL_INTERVAL)
            probe = requests.get(
                f"{API_ROOT}/v1beta/{name}",
                params={"key": self.config.gemini_api_key},
                timeout=30,
            )
            if probe.status_code >= 400:
                raise GeminiError(f"file poll failed [{probe.status_code}]: {probe.text[:200]}")
            file_info = probe.json()
        state = file_info.get("state")
        if state == "FAILED":
            raise GeminiError("Gemini failed to process the uploaded file")
        if state == "PROCESSING":
            raise GeminiError(f"file still PROCESSING after {FILE_ACTIVE_TIMEOUT}s")
        return file_info

    # -- introspection -----------------------------------------------------
    def list_models(self) -> list[str]:
        """Names of models that can generate content — verifies the key works."""
        requests = _requests()
        if not self.config.gemini_api_key:
            raise GeminiError("GEMINI_API_KEY is not set")
        response = requests.get(
            f"{API_ROOT}/v1beta/models",
            params={"key": self.config.gemini_api_key, "pageSize": 200},
            timeout=60,
        )
        if response.status_code >= 400:
            raise GeminiError(f"list models failed [{response.status_code}]: {response.text[:300]}")
        models = response.json().get("models", [])
        return sorted(
            model["name"].removeprefix("models/")
            for model in models
            if "generateContent" in model.get("supportedGenerationMethods", [])
        )


def _extract_text(payload: dict[str, Any]) -> str:
    candidates = payload.get("candidates") or []
    if not candidates:
        feedback = payload.get("promptFeedback", {})
        raise GeminiError(f"Gemini returned no candidates (promptFeedback={feedback})")
    parts = candidates[0].get("content", {}).get("parts", [])
    text = "\n".join(part["text"] for part in parts if "text" in part).strip()
    if not text:
        reason = candidates[0].get("finishReason", "unknown")
        raise GeminiError(f"Gemini returned an empty walkthrough (finishReason={reason})")
    return text
