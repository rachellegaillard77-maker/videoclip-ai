import asyncio
import json
import shutil
import time
import uuid
import zipfile
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated, AsyncIterator, Literal

from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from app.config import get_settings

settings = get_settings()
settings.media_dir.mkdir(parents=True, exist_ok=True)


async def expire_media_periodically() -> None:
    while True:
        await asyncio.to_thread(remove_expired_files)
        await asyncio.sleep(3600)


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    cleanup_task = asyncio.create_task(expire_media_periodically())
    try:
        yield
    finally:
        cleanup_task.cancel()
        try:
            await cleanup_task
        except asyncio.CancelledError:
            pass


app = FastAPI(title="Videoclip AI API", version="0.1.0", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.origins,
    allow_credentials=False,
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type"],
)

SUPPORTED_SUFFIXES = {".mp4", ".mov", ".m4v", ".webm", ".mkv"}
OUTPUTS: dict[str, tuple[str, Path]] = {}


class ClipRequest(BaseModel):
    media_id: str = Field(pattern=r"^[0-9a-f-]{36}$")
    start: float = Field(ge=0)
    end: float = Field(gt=0)
    aspect_ratio: Literal["9:16", "1:1", "16:9"] = "9:16"


def remove_expired_files() -> None:
    expires_before = time.time() - settings.media_ttl_hours * 3600
    for item in settings.media_dir.iterdir():
        try:
            if item.stat().st_mtime < expires_before:
                if item.is_dir():
                    shutil.rmtree(item)
                else:
                    item.unlink()
        except FileNotFoundError:
            continue


async def probe_video(path: Path) -> dict:
    try:
        process = await asyncio.create_subprocess_exec(
            settings.ffprobe_bin,
            "-v", "error",
            "-show_entries", "format=duration:stream=codec_type,width,height",
            "-of", "json",
            str(path),
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
    except FileNotFoundError as exc:
        raise HTTPException(status_code=503, detail="FFprobe n'est pas installé sur le serveur.") from exc
    stdout, _ = await process.communicate()
    if process.returncode != 0:
        raise HTTPException(status_code=415, detail="Le fichier n'est pas une vidéo lisible.")
    try:
        data = json.loads(stdout)
        duration = float(data["format"]["duration"])
        video_stream = next(stream for stream in data["streams"] if stream.get("codec_type") == "video")
    except (ValueError, KeyError, StopIteration, TypeError) as exc:
        raise HTTPException(status_code=415, detail="Impossible de lire les informations de cette vidéo.") from exc
    if duration <= 0 or duration > settings.max_video_seconds:
        raise HTTPException(
            status_code=413,
            detail=f"La vidéo doit durer au maximum {settings.max_video_seconds // 60} minutes.",
        )
    return {
        "duration": duration,
        "width": video_stream.get("width"),
        "height": video_stream.get("height"),
    }


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/api/media")
async def upload_media(file: Annotated[UploadFile, File()]) -> dict:
    remove_expired_files()
    suffix = Path(file.filename or "").suffix.lower()
    if suffix not in SUPPORTED_SUFFIXES:
        raise HTTPException(status_code=415, detail="Format non pris en charge. Utilisez MP4, MOV, WebM ou MKV.")

    media_id = str(uuid.uuid4())
    destination = settings.media_dir / f"{media_id}{suffix}"
    size_limit = settings.max_upload_mb * 1024 * 1024
    size = 0
    try:
        with destination.open("wb") as output:
            while chunk := await file.read(1024 * 1024):
                size += len(chunk)
                if size > size_limit:
                    raise HTTPException(
                        status_code=413,
                        detail=f"La taille maximale autorisée est de {settings.max_upload_mb} Mo.",
                    )
                output.write(chunk)
        metadata = await probe_video(destination)
    except Exception:
        destination.unlink(missing_ok=True)
        raise
    finally:
        await file.close()
    return {
        "media_id": media_id,
        "filename": Path(file.filename or "video").name,
        "size_bytes": size,
        **metadata,
    }


@app.post("/api/clips")
async def create_clip(request: ClipRequest) -> dict:
    remove_expired_files()
    sources = [
        path for path in settings.media_dir.glob(f"{request.media_id}.*")
        if path.suffix.lower() in SUPPORTED_SUFFIXES
    ]
    if not sources:
        raise HTTPException(status_code=404, detail="Vidéo introuvable ou supprimée après expiration.")
    source = sources[0]
    metadata = await probe_video(source)
    if request.end <= request.start or request.end > metadata["duration"]:
        raise HTTPException(status_code=422, detail="Vérifiez les temps de début et de fin du clip.")
    if request.end - request.start > 180:
        raise HTTPException(status_code=422, detail="Un clip ne peut pas dépasser 3 minutes.")

    width, height = {
        "9:16": (1080, 1920),
        "1:1": (1080, 1080),
        "16:9": (1920, 1080),
    }[request.aspect_ratio]
    clip_id = str(uuid.uuid4())
    output = settings.media_dir / f"{clip_id}.mp4"
    try:
        process = await asyncio.create_subprocess_exec(
            settings.ffmpeg_bin, "-hide_banner", "-loglevel", "error", "-y",
            "-ss", str(request.start), "-i", str(source), "-t", str(request.end - request.start),
            "-vf", f"scale={width}:{height}:force_original_aspect_ratio=increase,crop={width}:{height}",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "23",
            "-c:a", "aac", "-movflags", "+faststart", str(output),
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.PIPE,
        )
        _, stderr = await asyncio.wait_for(process.communicate(), timeout=300)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=503, detail="FFmpeg n'est pas installé sur le serveur.") from exc
    except TimeoutError as exc:
        output.unlink(missing_ok=True)
        raise HTTPException(status_code=504, detail="Le traitement a dépassé le délai autorisé.") from exc
    if process.returncode != 0:
        output.unlink(missing_ok=True)
        raise HTTPException(status_code=422, detail=f"Échec FFmpeg : {stderr.decode(errors='replace')[-500:]}")
    OUTPUTS[clip_id] = (request.media_id, output)
    return {
        "clip_id": clip_id,
        "duration": round(request.end - request.start, 2),
        "aspect_ratio": request.aspect_ratio,
        "download_url": f"/api/clips/{clip_id}/download",
    }


@app.get("/api/clips/{clip_id}/download")
async def download_clip(clip_id: str) -> FileResponse:
    clip = OUTPUTS.get(clip_id)
    if clip is None or not clip[1].is_file():
        raise HTTPException(status_code=404, detail="Clip introuvable ou expiré.")
    return FileResponse(clip[1], media_type="video/mp4", filename=f"clip-{clip_id[:8]}.mp4")


@app.get("/api/media/{media_id}/download")
async def download_all_clips(media_id: str) -> FileResponse:
    clips = [
        path for owner_id, path in OUTPUTS.values()
        if owner_id == media_id and path.is_file()
    ]
    if not clips:
        raise HTTPException(status_code=404, detail="Aucun clip disponible pour cette vidéo.")
    archive = settings.media_dir / f"{media_id}-clips.zip"
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as bundle:
        for clip in clips:
            bundle.write(clip, arcname=clip.name)
    return FileResponse(archive, media_type="application/zip", filename="mes-clips.zip")
