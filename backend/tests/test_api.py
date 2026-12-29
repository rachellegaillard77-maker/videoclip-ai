from io import BytesIO
import json
import shutil
import subprocess
from zipfile import ZipFile

import pytest
from fastapi.testclient import TestClient

from app.config import get_settings
from app.main import app

client = TestClient(app)


def test_health_is_available():
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_upload_rejects_unsupported_extension():
    response = client.post(
        "/api/media",
        files={"file": ("notes.txt", b"not a video", "text/plain")},
    )
    assert response.status_code == 415
    assert "Format non pris en charge" in response.json()["detail"]


def test_clip_requires_an_uploaded_source():
    response = client.post(
        "/api/clips",
        json={
            "media_id": "00000000-0000-0000-0000-000000000000",
            "start": 0,
            "end": 5,
            "aspect_ratio": "9:16",
        },
    )
    assert response.status_code == 404


def test_upload_size_limit_is_enforced(monkeypatch, tmp_path):
    monkeypatch.setattr(get_settings(), "media_dir", tmp_path)
    monkeypatch.setattr(get_settings(), "max_upload_mb", 0)
    response = client.post(
        "/api/media",
        files={"file": ("video.mp4", b"video data", "video/mp4")},
    )
    assert response.status_code == 413
    assert list(tmp_path.iterdir()) == []


@pytest.mark.skipif(
    not shutil.which("ffmpeg") or not shutil.which("ffprobe"),
    reason="FFmpeg/FFprobe are required for the media integration test",
)
def test_upload_render_and_download_real_mp4(monkeypatch, tmp_path):
    media_dir = tmp_path / "media"
    media_dir.mkdir()
    monkeypatch.setattr(get_settings(), "media_dir", media_dir)
    source = tmp_path / "source.mp4"
    subprocess.run(
        [
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
            "-f", "lavfi", "-i", "testsrc=size=320x240:rate=15",
            "-f", "lavfi", "-i", "sine=frequency=440:duration=4",
            "-t", "4", "-c:v", "libx264", "-threads", "1",
            "-pix_fmt", "yuv420p", "-c:a", "aac", str(source),
        ],
        check=True,
    )

    upload = client.post(
        "/api/media",
        files={"file": ("source.mp4", source.read_bytes(), "video/mp4")},
    )
    assert upload.status_code == 200
    media_id = upload.json()["media_id"]
    assert upload.json()["duration"] == pytest.approx(4, abs=0.2)

    formats = {"9:16": (1080, 1920), "1:1": (1080, 1080), "16:9": (1920, 1080)}
    for aspect_ratio, dimensions in formats.items():
        rendered = client.post(
            "/api/clips",
            json={"media_id": media_id, "start": 1, "end": 3, "aspect_ratio": aspect_ratio},
        )
        assert rendered.status_code == 200, rendered.text
        download = client.get(rendered.json()["download_url"])
        assert download.status_code == 200
        assert download.headers["content-type"] == "video/mp4"
        clip_path = tmp_path / f"rendered-{aspect_ratio.replace(':', '-')}.mp4"
        clip_path.write_bytes(download.content)
        probe = subprocess.run(
            [
                "ffprobe", "-v", "error", "-select_streams", "v:0",
                "-show_entries", "stream=width,height:format=duration", "-of", "json", str(clip_path),
            ],
            check=True,
            capture_output=True,
            text=True,
        )
        probe_result = json.loads(probe.stdout)
        video_stream = probe_result["streams"][0]
        assert (video_stream["width"], video_stream["height"]) == dimensions
        assert float(probe_result["format"]["duration"]) == pytest.approx(2, abs=0.3)

    archive = client.get(f"/api/media/{media_id}/download")
    assert archive.status_code == 200
    with ZipFile(BytesIO(archive.content)) as bundle:
        assert len(bundle.namelist()) == len(formats)
