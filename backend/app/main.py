import asyncio
import json
import shutil
import time
import uuid
import zipfile
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Annotated, AsyncIterator, Literal

from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from app.ai.highlights import select_highlights
from app.ai.subtitles import to_srt
from app.ai.whisper import TranscriptionError, transcribe_file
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
    allow_methods=["GET", "POST", "PUT"],
    allow_headers=["Content-Type"],
)

SUPPORTED_SUFFIXES = {".mp4", ".mov", ".m4v", ".webm", ".mkv"}


@dataclass
class ClipRecord:
    media_id: str
    path: Path
    source: Path
    start: float
    end: float
    aspect_ratio: str
    subtitles_path: Path | None = None
    subtitle_segments: list[dict] = field(default_factory=list)


OUTPUTS: dict[str, ClipRecord] = {}
ANALYSIS_JOBS: dict[str, dict] = {}
ANALYSIS_TASKS: dict[str, asyncio.Task] = {}


class ClipRequest(BaseModel):
    media_id: str = Field(pattern=r"^[0-9a-f-]{36}$")
    start: float = Field(ge=0)
    end: float = Field(gt=0)
    aspect_ratio: Literal["9:16", "1:1", "16:9"] = "9:16"


class AnalysisRequest(BaseModel):
    media_id: str = Field(pattern=r"^[0-9a-f-]{36}$")
    language: Literal["auto", "fr", "en"] = "auto"
    aspect_ratio: Literal["9:16", "1:1", "16:9"] = "9:16"
    max_clips: int = Field(default=5, ge=1, le=8)
    min_clip_seconds: float = Field(default=15, ge=5, le=90)
    max_clip_seconds: float = Field(default=60, ge=10, le=180)


class SubtitleSegment(BaseModel):
    start: float = Field(ge=0)
    end: float = Field(gt=0)
    text: str = Field(min_length=1, max_length=500)


class SubtitleEditRequest(BaseModel):
    segments: list[SubtitleSegment] = Field(max_length=2000)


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
    expired_clips = [clip_id for clip_id, clip in OUTPUTS.items() if not clip.path.exists()]
    for clip_id in expired_clips:
        OUTPUTS.pop(clip_id, None)
    expired_jobs = [
        job_id for job_id, job in ANALYSIS_JOBS.items()
        if job["created_at"] < expires_before and job["status"] not in {"queued", "processing"}
    ]
    for job_id in expired_jobs:
        ANALYSIS_JOBS.pop(job_id, None)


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


@app.get("/api/features")
async def features() -> dict:
    return {
        "automatic_analysis": bool(settings.whisper_api_url),
        "whisper_model": settings.whisper_model if settings.whisper_api_url else None,
        "subtitle_export": bool(settings.whisper_api_url),
        "subtitle_editing": bool(settings.whisper_api_url),
        "face_tracking": False,
        "timeline_editor": False,
    }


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


async def render_clip(
    media_id: str,
    source: Path,
    start: float,
    end: float,
    aspect_ratio: str,
    subtitle_segments: list[dict] | None = None,
) -> tuple[str, ClipRecord]:
    width, height = {
        "9:16": (1080, 1920),
        "1:1": (1080, 1080),
        "16:9": (1920, 1080),
    }[aspect_ratio]
    clip_id = str(uuid.uuid4())
    output = settings.media_dir / f"{clip_id}.mp4"
    subtitles_path = settings.media_dir / f"{clip_id}.srt" if subtitle_segments is not None else None
    relative_segments = [
        {
            "start": max(0, float(segment["start"]) - start),
            "end": min(end - start, float(segment["end"]) - start),
            "text": str(segment["text"]),
        }
        for segment in subtitle_segments or []
        if float(segment["end"]) > start and float(segment["start"]) < end
    ]
    if subtitles_path:
        subtitles_path.write_text(to_srt(relative_segments), encoding="utf-8")
    try:
        process = await asyncio.create_subprocess_exec(
            settings.ffmpeg_bin, "-nostdin", "-hide_banner", "-loglevel", "error", "-y",
            "-ss", str(start), "-i", str(source), "-t", str(end - start),
            "-vf", f"scale={width}:{height}:force_original_aspect_ratio=increase,crop={width}:{height}",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "23",
            "-c:a", "aac", "-movflags", "+faststart", str(output),
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.PIPE,
        )
    except FileNotFoundError as exc:
        output.unlink(missing_ok=True)
        if subtitles_path:
            subtitles_path.unlink(missing_ok=True)
        raise HTTPException(status_code=503, detail="FFmpeg n'est pas installé sur le serveur.") from exc
    try:
        _, stderr = await asyncio.wait_for(process.communicate(), timeout=300)
    except TimeoutError as exc:
        process.kill()
        await process.communicate()
        output.unlink(missing_ok=True)
        if subtitles_path:
            subtitles_path.unlink(missing_ok=True)
        raise HTTPException(status_code=504, detail="Le traitement a dépassé le délai autorisé.") from exc
    if process.returncode != 0:
        output.unlink(missing_ok=True)
        if subtitles_path:
            subtitles_path.unlink(missing_ok=True)
        raise HTTPException(status_code=422, detail=f"Échec FFmpeg : {stderr.decode(errors='replace')[-500:]}")

    record = ClipRecord(
        media_id=media_id,
        path=output,
        source=source,
        start=start,
        end=end,
        aspect_ratio=aspect_ratio,
        subtitles_path=subtitles_path,
        subtitle_segments=relative_segments,
    )
    OUTPUTS[clip_id] = record
    return clip_id, record


async def extract_audio(source: Path, destination: Path) -> None:
    try:
        process = await asyncio.create_subprocess_exec(
            settings.ffmpeg_bin, "-nostdin", "-hide_banner", "-loglevel", "error", "-y",
            "-i", str(source), "-vn", "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", str(destination),
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.PIPE,
        )
    except FileNotFoundError as exc:
        raise TranscriptionError("FFmpeg n'est pas installé sur le serveur.") from exc
    try:
        _, stderr = await asyncio.wait_for(process.communicate(), timeout=600)
    except TimeoutError as exc:
        process.kill()
        await process.communicate()
        raise TranscriptionError("L'extraction audio a dépassé le délai autorisé.") from exc
    if process.returncode != 0:
        raise TranscriptionError(f"Impossible d'extraire l'audio : {stderr.decode(errors='replace')[-500:]}")


async def run_analysis(job_id: str, source: Path, duration: float, request: AnalysisRequest) -> None:
    job = ANALYSIS_JOBS[job_id]
    audio_path = settings.media_dir / f"{job_id}.wav"
    try:
        job.update(status="processing", progress=5, message="Extraction de la piste audio…")
        await extract_audio(source, audio_path)
        job.update(status="processing", progress=20, message="Transcription Whisper en cours…")
        transcript = await asyncio.to_thread(transcribe_file, audio_path, request.language, settings)
        job.update(status="processing", progress=65, message="Classement des passages…", language=transcript["language"])
        highlights = select_highlights(
            transcript["segments"],
            duration,
            min_clip_seconds=request.min_clip_seconds,
            max_clip_seconds=request.max_clip_seconds,
            max_clips=request.max_clips,
        )
        if not highlights:
            raise TranscriptionError(
                "Aucun passage assez long pour créer un clip. Réduisez la durée minimale ou utilisez une vidéo plus longue."
            )
        job["clips"] = []
        for index, highlight in enumerate(highlights):
            job.update(progress=70 + int(25 * index / len(highlights)), message=f"Génération du clip {index + 1}/{len(highlights)}…")
            clip_id, record = await render_clip(
                request.media_id,
                source,
                highlight["start"],
                highlight["end"],
                request.aspect_ratio,
                highlight["segments"],
            )
            job["clips"].append(
                {
                    **{key: value for key, value in highlight.items() if key != "segments"},
                    "clip_id": clip_id,
                    "download_url": f"/api/clips/{clip_id}/download",
                    "subtitle_url": f"/api/clips/{clip_id}/subtitles.srt",
                    "subtitle_segments": record.subtitle_segments,
                }
            )
        job.update(status="ready", progress=100, message="Analyse et clips terminés.")
    except (TranscriptionError, HTTPException) as exc:
        message = exc.detail if isinstance(exc, HTTPException) else str(exc)
        job.update(status="failed", progress=100, message="Le traitement a échoué.", error=message)
    except Exception:
        import logging

        logging.getLogger(__name__).exception("Unexpected failure while processing analysis job %s", job_id)
        job.update(
            status="failed",
            progress=100,
            message="Le traitement a échoué.",
            error="Erreur inattendue du moteur vidéo. Consultez les journaux du serveur.",
        )
    finally:
        audio_path.unlink(missing_ok=True)
        ANALYSIS_TASKS.pop(job_id, None)


@app.post("/api/analysis", status_code=202)
async def create_analysis(request: AnalysisRequest) -> dict:
    if not settings.whisper_api_url:
        raise HTTPException(
            status_code=503,
            detail="Analyse IA désactivée : configurez WHISPER_API_URL vers un serveur Whisper compatible.",
        )
    if request.max_clip_seconds < request.min_clip_seconds:
        raise HTTPException(status_code=422, detail="La durée maximale doit être supérieure à la durée minimale.")
    sources = [
        path for path in settings.media_dir.glob(f"{request.media_id}.*")
        if path.suffix.lower() in SUPPORTED_SUFFIXES
    ]
    if not sources:
        raise HTTPException(status_code=404, detail="Vidéo introuvable ou supprimée après expiration.")
    metadata = await probe_video(sources[0])
    running_jobs = sum(1 for job in ANALYSIS_JOBS.values() if job["status"] in {"queued", "processing"})
    if running_jobs >= 1:
        raise HTTPException(status_code=429, detail="Une analyse est déjà en cours sur ce serveur.")
    job_id = str(uuid.uuid4())
    ANALYSIS_JOBS[job_id] = {
        "job_id": job_id,
        "media_id": request.media_id,
        "status": "queued",
        "progress": 0,
        "message": "Analyse en attente…",
        "language": None,
        "clips": [],
        "created_at": time.time(),
    }
    ANALYSIS_TASKS[job_id] = asyncio.create_task(run_analysis(job_id, sources[0], metadata["duration"], request))
    return {"job_id": job_id, "status": "queued", "polling_url": f"/api/analysis/{job_id}"}


@app.get("/api/analysis/{job_id}")
async def get_analysis(job_id: str) -> dict:
    job = ANALYSIS_JOBS.get(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Analyse introuvable ou expirée.")
    return job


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

    clip_id, record = await render_clip(
        request.media_id, source, request.start, request.end, request.aspect_ratio
    )
    return {
        "clip_id": clip_id,
        "duration": round(request.end - request.start, 2),
        "aspect_ratio": request.aspect_ratio,
        "download_url": f"/api/clips/{clip_id}/download",
        "subtitle_url": f"/api/clips/{clip_id}/subtitles.srt" if record.subtitles_path else None,
    }


@app.get("/api/clips/{clip_id}/download")
async def download_clip(clip_id: str) -> FileResponse:
    clip = OUTPUTS.get(clip_id)
    if clip is None or not clip.path.is_file():
        raise HTTPException(status_code=404, detail="Clip introuvable ou expiré.")
    return FileResponse(clip.path, media_type="video/mp4", filename=f"clip-{clip_id[:8]}.mp4")


@app.get("/api/clips/{clip_id}/subtitles")
async def get_clip_subtitles(clip_id: str) -> dict:
    clip = OUTPUTS.get(clip_id)
    if clip is None or not clip.path.is_file():
        raise HTTPException(status_code=404, detail="Clip introuvable ou expiré.")
    return {"segments": clip.subtitle_segments}


@app.put("/api/clips/{clip_id}/subtitles")
async def update_clip_subtitles(clip_id: str, request: SubtitleEditRequest) -> dict:
    clip = OUTPUTS.get(clip_id)
    if clip is None or not clip.path.is_file():
        raise HTTPException(status_code=404, detail="Clip introuvable ou expiré.")
    clip_duration = clip.end - clip.start
    segments = sorted((segment.model_dump() for segment in request.segments), key=lambda item: item["start"])
    for segment in segments:
        if segment["end"] <= segment["start"] or segment["end"] > clip_duration:
            raise HTTPException(status_code=422, detail="Les temps des sous-titres doivent rester dans la durée du clip.")
    if clip.subtitles_path is None:
        clip.subtitles_path = settings.media_dir / f"{clip_id}.srt"
    clip.subtitle_segments = segments
    clip.subtitles_path.write_text(to_srt(segments), encoding="utf-8")
    return {"segments": segments, "download_url": f"/api/clips/{clip_id}/subtitles.srt"}


@app.get("/api/clips/{clip_id}/subtitles.srt")
async def download_clip_subtitles(clip_id: str) -> FileResponse:
    clip = OUTPUTS.get(clip_id)
    if clip is None or clip.subtitles_path is None or not clip.subtitles_path.is_file():
        raise HTTPException(status_code=404, detail="Aucun sous-titre disponible pour ce clip.")
    return FileResponse(clip.subtitles_path, media_type="application/x-subrip", filename=f"clip-{clip_id[:8]}.srt")


@app.get("/api/media/{media_id}/download")
async def download_all_clips(media_id: str) -> FileResponse:
    clips = [
        clip.path for clip in OUTPUTS.values()
        if clip.media_id == media_id and clip.path.is_file()
    ]
    if not clips:
        raise HTTPException(status_code=404, detail="Aucun clip disponible pour cette vidéo.")
    archive = settings.media_dir / f"{media_id}-clips.zip"
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as bundle:
        for clip in clips:
            bundle.write(clip, arcname=clip.name)
    return FileResponse(archive, media_type="application/zip", filename="mes-clips.zip")
