"use client";

import { ChangeEvent, FormEvent, useEffect, useState } from "react";

type UploadedMedia = { media_id: string; filename: string; size_bytes: number; duration: number; width: number; height: number };
type CreatedClip = { clip_id: string; duration: number; aspect_ratio: string; download_url: string };
type SubtitleSegment = { start: number; end: number; text: string };
type AnalysisClip = {
  clip_id: string; start: number; end: number; duration: number; transcript: string; title: string;
  description: string; category: string; score: number; reasons: string[];
  download_url: string; subtitle_url: string; subtitle_segments: SubtitleSegment[];
};
type AnalysisJob = { job_id: string; status: string; progress: number; message: string; error?: string; language?: string; clips: AnalysisClip[] };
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
  const [aiAvailable, setAiAvailable] = useState(false);
  const [analysis, setAnalysis] = useState<AnalysisJob | null>(null);
  const [language, setLanguage] = useState("auto");
  const [subtitleBusy, setSubtitleBusy] = useState("");
  const [start, setStart] = useState(0);
  const [end, setEnd] = useState(15);
  const [ratio, setRatio] = useState("9:16");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [status, setStatus] = useState("");
  const analysisJobId = analysis?.job_id;
  const analysisStatus = analysis?.status;
  const analysisRunning = Boolean(analysis && ["queued", "processing"].includes(analysis.status));

  useEffect(() => () => { if (previewUrl) URL.revokeObjectURL(previewUrl); }, [previewUrl]);

  useEffect(() => {
    let active = true;
    fetch(`${API_URL}/api/features`)
      .then((response) => response.json())
      .then((features: { automatic_analysis?: boolean }) => { if (active) setAiAvailable(Boolean(features.automatic_analysis)); })
      .catch(() => { if (active) setAiAvailable(false); });
    return () => { active = false; };
  }, []);

  useEffect(() => {
    if (!analysisJobId || !analysisStatus || !["queued", "processing"].includes(analysisStatus)) return;
    let active = true;
    const poll = async () => {
      try {
        const response = await fetch(`${API_URL}/api/analysis/${analysisJobId}`);
        const result = await response.json();
        if (active && response.ok) setAnalysis(result as AnalysisJob);
      } catch {
        if (active) setError("Connexion interrompue pendant l’analyse. Réessayez de consulter le statut.");
      }
    };
    const timer = window.setInterval(poll, 1500);
    void poll();
    return () => { active = false; window.clearInterval(timer); };
  }, [analysisJobId, analysisStatus]);

  async function upload(event: ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0];
    if (!file) return;
    setBusy(true);
    setError("");
    setStatus("Import de la vidéo…");
    setClips([]);
    setAnalysis(null);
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

  async function startAnalysis() {
    if (!media || !aiAvailable) return;
    setBusy(true);
    setError("");
    try {
      const response = await fetch(`${API_URL}/api/analysis`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ media_id: media.media_id, language, aspect_ratio: ratio, max_clips: 5 }),
      });
      const result = await response.json();
      if (!response.ok) throw new Error(result.detail ?? "Impossible de lancer l’analyse.");
      setAnalysis({ ...result, progress: 0, message: "Analyse en attente…", clips: [] } as AnalysisJob);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Impossible de lancer l’analyse.");
    } finally {
      setBusy(false);
    }
  }

  function editSubtitle(clipId: string, index: number, text: string) {
    setAnalysis((current) => current ? ({
      ...current,
      clips: current.clips.map((clip) => clip.clip_id === clipId
        ? { ...clip, subtitle_segments: clip.subtitle_segments.map((segment, segmentIndex) => segmentIndex === index ? { ...segment, text } : segment) }
        : clip),
    }) : current);
  }

  async function saveSubtitles(clip: AnalysisClip) {
    setSubtitleBusy(clip.clip_id);
    setError("");
    try {
      const response = await fetch(`${API_URL}/api/clips/${clip.clip_id}/subtitles`, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ segments: clip.subtitle_segments }),
      });
      const result = await response.json();
      if (!response.ok) throw new Error(result.detail ?? "Impossible d’enregistrer les sous-titres.");
      setStatus(`Sous-titres du clip « ${clip.title} » enregistrés.`);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Impossible d’enregistrer les sous-titres.");
    } finally {
      setSubtitleBusy("");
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
            <div className="source-name"><span className="video-file-icon">▶</span><span><b>{media.filename}</b><small>{formatTime(media.duration)} · {Math.round(media.size_bytes / 1024 / 1024)} Mo</small></span><button className="text-button" type="button" disabled={analysisRunning} onClick={() => { setMedia(null); setClips([]); setAnalysis(null); setStatus(""); }}>Changer</button></div>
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
          <section className="analysis-panel" aria-labelledby="analysis-title">
            <div className="analysis-title"><span className="maker-icon">✳</span><div><h3 id="analysis-title">Détection automatique de clips</h3><p>Transcription Whisper et classement des passages avec repères explicables.</p></div></div>
            <div className="analysis-actions">
              <label>Langue de transcription
                <select value={language} onChange={(event) => setLanguage(event.target.value)} disabled={!aiAvailable || busy}>
                  <option value="auto">Détection automatique</option><option value="fr">Français</option><option value="en">Anglais</option>
                </select>
              </label>
              <button className="primary-button create-button" type="button" disabled={!aiAvailable || busy || analysisRunning} onClick={startAnalysis}>
                {analysisRunning ? "Analyse en cours…" : "Analyser et générer jusqu’à 5 clips"} <span aria-hidden="true">→</span>
              </button>
            </div>
            {!aiAvailable && <p className="analysis-note">Whisper n’est pas configuré. Renseignez <code>WHISPER_API_URL</code> vers un service Whisper auto-hébergé compatible avant d’activer l’analyse.</p>}
            {aiAvailable && <p className="analysis-note">L’audio de cette vidéo sera transmis au serveur Whisper configuré par l’administrateur.</p>}
            {analysis && <div className="analysis-progress" role="status"><span>{analysis.message}</span><progress max="100" value={analysis.progress} />{analysis.error && <p className="error-message">{analysis.error}</p>}</div>}
            {analysis?.status === "ready" && <div className="analysis-results">
              <div className="analysis-summary">Langue détectée : <b>{analysis.language ?? "inconnue"}</b> · {analysis.clips.length} clip(s), classés par score.</div>
              {analysis.clips.map((suggestion, index) => <article className="suggested-clip" key={suggestion.clip_id}>
                <div className="suggested-heading"><div><span className="clip-rank">#{index + 1}</span><h4>{suggestion.title}</h4></div><span className="clip-score">{suggestion.score}/100 · {suggestion.category}</span></div>
                <p className="suggested-description">{suggestion.description}</p>
                <p className="score-reasons">Repères : {suggestion.reasons.join(" · ")}</p>
                <video className="suggested-preview" src={`${API_URL}${suggestion.download_url}`} controls playsInline preload="metadata" />
                <div className="suggested-downloads"><a className="download-button" href={`${API_URL}${suggestion.download_url}`}>Télécharger le MP4 <span aria-hidden="true">↓</span></a><a className="download-button" href={`${API_URL}${suggestion.subtitle_url}`}>Télécharger le SRT <span aria-hidden="true">↓</span></a></div>
                <div className="subtitle-editor"><strong>Sous-titres synchronisés · modifiables</strong>
                  {suggestion.subtitle_segments.map((segment, segmentIndex) => <label className="subtitle-line" key={`${segment.start}-${segmentIndex}`}><span>{formatTime(segment.start)} – {formatTime(segment.end)}</span><textarea value={segment.text} onChange={(event) => editSubtitle(suggestion.clip_id, segmentIndex, event.target.value)} rows={2} /></label>)}
                  <button className="text-button save-subtitles" type="button" disabled={subtitleBusy === suggestion.clip_id} onClick={() => saveSubtitles(suggestion)}>{subtitleBusy === suggestion.clip_id ? "Enregistrement…" : "Enregistrer les sous-titres SRT"}</button>
                </div>
              </article>)}
              <p className="analysis-note">Le score combine la durée, la densité de parole et des repères lexicaux FR/EN. Les catégories sont des indices textuels, pas une compréhension sémantique avancée.</p>
            </div>}
          </section>
        </form>
      )}
      {status && <p className="status-message" role="status">{status}</p>}
      {error && <p className="error-message" role="alert">{error}</p>}
      <p className="privacy-note"><span aria-hidden="true">◈</span> Import réservé aux vidéos dont vous détenez les droits. Les fichiers sont automatiquement supprimés après 24 h.</p>
    </div>
  );
}
