import http.client
import json
import uuid
from pathlib import Path
from urllib.parse import urlsplit

from app.config import Settings

MAX_RESPONSE_BYTES = 20 * 1024 * 1024


class TranscriptionError(Exception):
    pass


def transcribe_file(audio_path: Path, language: str, settings: Settings) -> dict:
    if not settings.whisper_api_url:
        raise TranscriptionError("Le serveur Whisper n'est pas configuré.")
    endpoint = urlsplit(settings.whisper_api_url)
    if endpoint.scheme not in {"http", "https"} or not endpoint.hostname:
        raise TranscriptionError("WHISPER_API_URL doit être une URL HTTP ou HTTPS valide.")

    boundary = f"----videoclip-{uuid.uuid4().hex}"
    fields = [("model", settings.whisper_model), ("response_format", "verbose_json")]
    if language != "auto":
        fields.append(("language", language))
    fields.extend(
        [
            ("timestamp_granularities[]", "segment"),
            ("timestamp_granularities[]", "word"),
        ]
    )
    prefix = b"".join(
        (
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="{name}"\r\n\r\n'
            f"{value}\r\n"
        ).encode()
        for name, value in fields
    )
    file_header = (
        f"--{boundary}\r\n"
        'Content-Disposition: form-data; name="file"; filename="audio.wav"\r\n'
        "Content-Type: audio/wav\r\n\r\n"
    ).encode()
    suffix = f"\r\n--{boundary}--\r\n".encode()
    file_size = audio_path.stat().st_size
    request_path = endpoint.path or "/"
    if endpoint.query:
        request_path = f"{request_path}?{endpoint.query}"
    connection_class = http.client.HTTPSConnection if endpoint.scheme == "https" else http.client.HTTPConnection
    connection = connection_class(endpoint.hostname, endpoint.port, timeout=settings.whisper_timeout_seconds)
    try:
        connection.putrequest("POST", request_path)
        connection.putheader("Content-Type", f"multipart/form-data; boundary={boundary}")
        connection.putheader("Content-Length", str(len(prefix) + len(file_header) + file_size + len(suffix)))
        if settings.whisper_api_key:
            connection.putheader("Authorization", f"Bearer {settings.whisper_api_key.get_secret_value()}")
        connection.endheaders()
        connection.send(prefix)
        connection.send(file_header)
        with audio_path.open("rb") as audio:
            while chunk := audio.read(1024 * 1024):
                connection.send(chunk)
        connection.send(suffix)
        response = connection.getresponse()
        payload = response.read(MAX_RESPONSE_BYTES + 1)
        if len(payload) > MAX_RESPONSE_BYTES:
            raise TranscriptionError("La réponse de transcription dépasse la taille autorisée.")
        if response.status < 200 or response.status >= 300:
            detail = payload.decode(errors="replace")[:500]
            raise TranscriptionError(f"Le serveur Whisper a répondu {response.status} : {detail}")
    except (OSError, http.client.HTTPException, TimeoutError) as exc:
        raise TranscriptionError(f"Impossible de joindre le serveur Whisper : {exc}") from exc
    finally:
        connection.close()

    try:
        data = json.loads(payload)
        segments = data["segments"]
        if not isinstance(segments, list):
            raise TypeError
        normalized_segments = []
        for segment in segments:
            start = float(segment["start"])
            end = float(segment["end"])
            text = str(segment["text"]).strip()
            if start < 0 or end <= start or not text:
                continue
            words = [
                {
                    "start": float(word["start"]),
                    "end": float(word["end"]),
                    "text": str(word["word"]).strip(),
                }
                for word in segment.get("words", [])
                if float(word.get("end", 0)) > float(word.get("start", 0))
            ]
            normalized_segments.append({"start": start, "end": end, "text": text, "words": words})
    except (json.JSONDecodeError, KeyError, TypeError, ValueError) as exc:
        raise TranscriptionError("Le serveur Whisper a renvoyé un format de transcription invalide.") from exc
    if not normalized_segments:
        raise TranscriptionError("Aucune parole n'a été détectée dans cette vidéo.")
    return {
        "language": str(data.get("language", "unknown")),
        "text": str(data.get("text", " ".join(segment["text"] for segment in normalized_segments))),
        "segments": normalized_segments,
    }
