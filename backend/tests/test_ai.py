import json
import shutil
import subprocess
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO
from zipfile import ZipFile

import pytest
from fastapi.testclient import TestClient

from app import main as api
from app.ai.highlights import select_highlights
from app.ai.subtitles import to_srt
from app.ai.whisper import transcribe_file
from app.config import get_settings


def test_ai_feature_reports_unconfigured_whisper_and_rejects_analysis(monkeypatch):
    monkeypatch.setattr(get_settings(), "whisper_api_url", None)
    with TestClient(api.app) as client:
        features = client.get("/api/features")
        assert features.json()["automatic_analysis"] is False
        assert features.json()["subtitle_export"] is False
        response = client.post(
            "/api/analysis",
            json={"media_id": "00000000-0000-0000-0000-000000000000"},
        )
    assert response.status_code == 503
    assert "WHISPER_API_URL" in response.json()["detail"]


def test_highlights_are_ranked_and_categorized_from_transcript_cues():
    transcript = [
        {"start": 0, "end": 12, "text": "This is an example because it matters.", "words": []},
        {"start": 12, "end": 24, "text": "Haha, what a funny joke!", "words": []},
        {"start": 24, "end": 36, "text": "I am proud and happy today.", "words": []},
    ]
    clips = select_highlights(transcript, 40, min_clip_seconds=10, max_clip_seconds=15, max_clips=2)
    assert len(clips) == 2
    assert clips[0]["score"] >= clips[1]["score"]
    assert {clip["category"] for clip in clips} <= {"informatif", "humoristique", "émotionnel", "conversation"}
    assert all(0 <= clip["score"] <= 100 and clip["title"] and clip["description"] for clip in clips)
    assert not (clips[0]["start"] < clips[1]["end"] and clips[0]["end"] > clips[1]["start"])


def test_srt_timestamps_are_relative_and_valid():
    result = to_srt(
        [{"start": 12.34, "end": 14.1, "text": "Bonjour le monde."}],
        offset=10,
    )
    assert result == "1\n00:00:02,340 --> 00:00:04,100\nBonjour le monde.\n"


def test_transcription_client_sends_audio_and_parses_whisper_segments(tmp_path, monkeypatch):
    received = {}

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            received["content_type"] = self.headers["Content-Type"]
            received["body"] = self.rfile.read(int(self.headers["Content-Length"]))
            payload = json.dumps(
                {
                    "language": "french",
                    "text": "Bonjour.",
                    "segments": [{"start": 0.2, "end": 1.4, "text": " Bonjour.", "words": []}],
                }
            ).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def log_message(self, *_):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    audio_path = tmp_path / "audio.wav"
    audio_path.write_bytes(b"RIFF test audio")
    settings = get_settings()
    monkeypatch.setattr(settings, "whisper_api_url", f"http://127.0.0.1:{server.server_port}/v1/audio/transcriptions")
    try:
        result = transcribe_file(audio_path, "fr", settings)
    finally:
        server.shutdown()
        thread.join(timeout=2)
        server.server_close()

    assert "multipart/form-data" in received["content_type"]
    assert b"Systran/faster-whisper-small" in received["body"]
    assert b"audio.wav" in received["body"] and b"RIFF test audio" in received["body"]
    assert result["language"] == "french"
    assert result["segments"][0]["start"] == 0.2


@pytest.mark.skipif(
    not shutil.which("ffmpeg") or not shutil.which("ffprobe"),
    reason="FFmpeg/FFprobe are required for the automatic clip integration test",
)
def test_analysis_generates_ranked_clips_and_editable_srt(monkeypatch, tmp_path):
    media_dir = tmp_path / "media"
    media_dir.mkdir()
    monkeypatch.setattr(get_settings(), "media_dir", media_dir)
    monkeypatch.setattr(get_settings(), "whisper_api_url", "http://whisper.test/v1/audio/transcriptions")
    source = tmp_path / "source.mp4"
    subprocess.run(
        [
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
            "-f", "lavfi", "-i", "testsrc=size=320x240:rate=15",
            "-f", "lavfi", "-i", "sine=frequency=440:duration=18",
            "-t", "18", "-c:v", "libx264", "-threads", "1",
            "-pix_fmt", "yuv420p", "-c:a", "aac", str(source),
        ],
        check=True,
    )
    transcript = {
        "language": "english",
        "text": "First example because it matters. Haha, what a funny joke! I am proud and happy today.",
        "segments": [
            {"start": 0.1, "end": 5.8, "text": "First example because it matters.", "words": []},
            {"start": 6.0, "end": 11.7, "text": "Haha, what a funny joke!", "words": []},
            {"start": 12.0, "end": 17.8, "text": "I am proud and happy today.", "words": []},
        ],
    }
    monkeypatch.setattr(api, "transcribe_file", lambda *_: transcript)

    with TestClient(api.app) as client:
        upload = client.post(
            "/api/media",
            files={"file": ("source.mp4", source.read_bytes(), "video/mp4")},
        )
        assert upload.status_code == 200
        media_id = upload.json()["media_id"]
        started = client.post(
            "/api/analysis",
            json={
                "media_id": media_id,
                "language": "auto",
                "max_clips": 3,
                "min_clip_seconds": 5,
                "max_clip_seconds": 10,
            },
        )
        assert started.status_code == 202, started.text
        job_id = started.json()["job_id"]
        deadline = time.monotonic() + 30
        job = {}
        while time.monotonic() < deadline:
            job = client.get(f"/api/analysis/{job_id}").json()
            if job["status"] in {"ready", "failed"}:
                break
            time.sleep(0.1)

        assert job["status"] == "ready", job
        assert len(job["clips"]) == 3
        assert all(0 <= clip["score"] <= 100 and clip["title"] and clip["description"] for clip in job["clips"])
        first_clip = job["clips"][0]
        subtitle_response = client.get(first_clip["subtitle_url"])
        assert subtitle_response.status_code == 200
        assert "00:00:00," in subtitle_response.text

        edited = client.put(
            f"/api/clips/{first_clip['clip_id']}/subtitles",
            json={"segments": [{"start": 0, "end": 0.8, "text": "Texte corrigé manuellement."}]},
        )
        assert edited.status_code == 200
        assert "Texte corrigé manuellement." in client.get(edited.json()["download_url"]).text

        archive = client.get(f"/api/media/{media_id}/download")
        assert archive.status_code == 200
        with ZipFile(BytesIO(archive.content)) as bundle:
            assert len(bundle.namelist()) == 3
