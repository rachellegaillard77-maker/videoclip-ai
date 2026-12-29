"use client";

import { ChangeEvent, FormEvent, useEffect, useState } from "react";

type UploadedMedia = { media_id: string; filename: string; size_bytes: number; duration: number; width: number; height: number };
type CreatedClip = { clip_id: string; duration: number; aspect_ratio: string; download_url: string };
const API_URL = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

function formatTime(seconds: number) {
  const minutes = Math.floor(seconds / 60);
  const remainder = Math.floor(seconds % 60);
  return `${minutes}:${String(remainder).padStart(2, "0")}`;
}

export default function ClipMaker() {
  const [media, setMedia] = useState<UploadedMedia | null>(null);
  const [previewUrl, setPreviewUrl] = useState("");
  const [clips, setClips] = useState<CreatedClip[]>([]);
  const [start, setStart] = useState(0);
  const [end, setEnd] = useState(15);
  const [ratio, setRatio] = useState("9:16");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [status, setStatus] = useState("");

  useEffect(() => () => { if (previewUrl) URL.revokeObjectURL(previewUrl); }, [previewUrl]);

  async function upload(event: ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0];
    if (!file) return;
    setBusy(true);
    setError("");
    setStatus("Import de la vidéo…");
    setClips([]);
    setMedia(null);
    if (previewUrl) URL.revokeObjectURL(previewUrl);
    const localUrl = URL.createObjectURL(file);
    setPreviewUrl(localUrl);
    try {
      const body = new FormData();
      body.append("file", file);
      const response = await fetch(`${API_URL}/api/media`, { method: "POST", body });
      const result = await response.json();
      if (!response.ok) throw new Error(result.detail ?? "L’import a échoué.");
      setMedia(result as UploadedMedia);
      setStart(0);
      setEnd(Math.min(15, Math.floor(result.duration)));
      setStatus(`Vidéo importée · ${formatTime(result.duration)} · ${result.width} × ${result.height}`);
    } catch (cause) {
      setPreviewUrl("");
      URL.revokeObjectURL(localUrl);
      setError(cause instanceof Error ? cause.message : "Impossible de joindre le serveur vidéo. Vérifiez qu’il est démarré.");
      setStatus("");
    } finally {
      setBusy(false);
      event.target.value = "";
    }
  }

  async function createClip(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!media) return;
    setBusy(true);
    setError("");
    setStatus("Création du clip avec FFmpeg…");
    try {
      const response = await fetch(`${API_URL}/api/clips`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ media_id: media.media_id, start, end, aspect_ratio: ratio }),
      });
      const result = await response.json();
      if (!response.ok) throw new Error(result.detail ?? "Le traitement a échoué.");
      setClips((created) => [...created, result as CreatedClip]);
      setStatus("Votre clip est prêt.");
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Le traitement a échoué.");
      setStatus("");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="maker">
      <div className="maker-intro"><span className="maker-icon">✳</span><div><h3>Créer un clip</h3><p>Choisissez un passage et son format de sortie.</p></div><span className="engine-label"><i /> MOTEUR VIDÉO ACTIF</span></div>
      {!media ? (
        <label className={`upload-zone ${busy ? "uploading" : ""}`}>
          <input type="file" accept="video/mp4,video/quicktime,video/webm,video/x-matroska,.m4v,.mkv" onChange={upload} disabled={busy} />
          <span className="upload-icon">↑</span><strong>{busy ? "Import en cours…" : "Choisissez une vidéo à importer"}</strong>
          <span>MP4, MOV, WebM ou MKV · 500 Mo max · 60 min max</span>
          <span className="choose-file">Parcourir les fichiers</span>
        </label>
      ) : (
        <form className="editor" onSubmit={createClip}>
          <div className="preview-wrap">
            <video src={previewUrl} controls playsInline preload="metadata" />
            <div className="source-name"><span className="video-file-icon">▶</span><span><b>{media.filename}</b><small>{formatTime(media.duration)} · {Math.round(media.size_bytes / 1024 / 1024)} Mo</small></span><button className="text-button" type="button" onClick={() => { setMedia(null); setClips([]); setStatus(""); }}>Changer</button></div>
          </div>
          <div className="clip-settings">
            <label>Début (secondes)<input type="number" min="0" max={media.duration} step="0.5" value={start} onChange={(event) => setStart(Number(event.target.value))} required /></label>
            <label>Fin (secondes)<input type="number" min="0.5" max={media.duration} step="0.5" value={end} onChange={(event) => setEnd(Number(event.target.value))} required /></label>
            <label className="format-select">Format
              <select value={ratio} onChange={(event) => setRatio(event.target.value)}>
                <option value="9:16">Vertical · 9:16</option><option value="1:1">Carré · 1:1</option><option value="16:9">Paysage · 16:9</option>
              </select>
            </label>
            <p className="clip-hint">Durée max. du clip : 3 minutes. Le cadrage remplit le format choisi.</p>
            <button className="primary-button create-button" type="submit" disabled={busy || start >= end || end > media.duration}>{busy ? "Traitement…" : "Générer le clip"} <span aria-hidden="true">→</span></button>
            {clips.map((created, index) => <a className="download-button" href={`${API_URL}${created.download_url}`} key={created.clip_id}>Télécharger le MP4 {index + 1} <span aria-hidden="true">↓</span></a>)}
            {clips.length > 0 && <a className="download-button" href={`${API_URL}/api/media/${media.media_id}/download`}>Télécharger les clips (ZIP) <span aria-hidden="true">↓</span></a>}
          </div>
        </form>
      )}
      {status && <p className="status-message" role="status">{status}</p>}
      {error && <p className="error-message" role="alert">{error}</p>}
      <p className="privacy-note"><span aria-hidden="true">◈</span> Import réservé aux vidéos dont vous détenez les droits. Les fichiers sont automatiquement supprimés après 24 h.</p>
    </div>
  );
}
