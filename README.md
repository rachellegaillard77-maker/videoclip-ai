# ClipStudio AI

Plateforme française de création de clips vidéo, en développement progressif. Le flux manuel FFmpeg fonctionne sans IA. L’analyse automatique, la transcription et les suggestions de clips sont également intégrées lorsqu’un endpoint Whisper compatible est configuré.

> **État du produit : MVP, pas prêt à être exposé publiquement.** Aucun serveur Whisper n’est fourni ni configuré par défaut. Le suivi des visages, les sous-titres intégrés à l’image, les styles et mots mis en évidence, ainsi que l’éditeur timeline restent à développer.

## Prérequis

- Node.js 22 et npm
- Python 3.12
- FFmpeg avec FFprobe (`ffmpeg` et `ffprobe` dans le PATH)
- Docker et Docker Compose (option conteneurisée)

## Développement local

```bash
cp .env.example .env
npm install
python -m venv backend/.venv
source backend/.venv/bin/activate
pip install -r backend/requirements.txt
```

Dans un premier terminal, lancer l’API :

```bash
cd backend
uvicorn app.main:app --reload --port 8000
```

Dans un second terminal, lancer l’interface :

```bash
npm run dev
```

Ouvrir http://localhost:3000. L’API est documentée à http://localhost:8000/docs.

## Tests et vérifications

```bash
cd backend && python -m pytest
cd .. && npm run lint
npm run build
```

Les tests couvrent les validations API, l’export FFmpeg des trois formats, l’appel multipart à un endpoint Whisper compatible, la sélection de passages, la génération/édition SRT et le flux de clips asynchrones. Le test du flux IA injecte une réponse Whisper déterministe : il vérifie le traitement, pas la qualité réelle d’un modèle.

## Exécution avec Docker

FFmpeg/FFprobe sont inclus dans l’image API.

```bash
cp .env.example .env
docker compose up --build
```

L’interface est disponible sur http://localhost:3000 et l’API sur http://localhost:8000. Le stockage de démonstration utilise un volume local. Pour une URL d’API différente de `http://localhost:8000`, renseignez `NEXT_PUBLIC_API_URL` avant de construire l’image web.

Pour démarrer aussi le serveur Whisper auto-hébergé (profil CPU, téléchargement de l’image et du modèle au premier usage), décommentez `WHISPER_API_URL` dans `.env`, puis lancez :

```bash
docker compose --profile ai up --build
```

Le modèle utilise le volume `whisper-model-cache`. Cette option consomme plusieurs Go de stockage et de RAM ; aucun fournisseur payant n’est configuré.

## Configuration

| Variable | Valeur par défaut | Description |
|---|---:|---|
| `NEXT_PUBLIC_API_URL` | `http://localhost:8000` | URL de l’API visible par le navigateur (valeur intégrée au build web). |
| `MEDIA_DIR` | `./media` | Répertoire de stockage temporaire. |
| `MAX_UPLOAD_MB` | `500` | Taille maximale d’un import. |
| `MAX_VIDEO_SECONDS` | `3600` | Durée maximale d’une source. |
| `MEDIA_TTL_HOURS` | `24` | Âge après lequel sources, rendus et tâches sont supprimés par le nettoyage périodique. |
| `ALLOWED_ORIGINS` | `http://localhost:3000` | Origines autorisées par CORS, séparées par des virgules. |
| `FFMPEG_BIN` / `FFPROBE_BIN` | `ffmpeg` / `ffprobe` | Exécutables vidéo installés sur le serveur. |
| `WHISPER_API_URL` | non configurée | Endpoint OpenAI-compatible ; active réellement les traitements Whisper. |
| `WHISPER_API_KEY` | non configurée | Clé facultative, si le serveur Whisper distant l’exige. |
| `WHISPER_MODEL` | `Systran/faster-whisper-small` | Modèle chargé par le service compatible. |
| `WHISPER_TIMEOUT_SECONDS` | `1800` | Durée maximale d’une requête de transcription. |

Le traitement FFmpeg est local et ne requiert aucune clé API payante.

## Analyse automatique et sous-titres

L’API accepte une URL HTTP(S) compatible avec l’API OpenAI de transcription. Aucun fournisseur hébergé ni clé n’est préconfiguré. Le profil Docker `ai` démarre [Speaches](https://github.com/speaches-ai/speaches), serveur open source basé sur faster-whisper. Vous pouvez aussi fournir un serveur distant. Configurez dans `.env` :

```dotenv
WHISPER_API_URL=http://whisper-server:8000/v1/audio/transcriptions
# WHISPER_API_KEY=  # facultatif, seulement si le serveur l’exige
WHISPER_MODEL=Systran/faster-whisper-small
WHISPER_TIMEOUT_SECONDS=1800
```

L’adresse doit être joignable **depuis le processus FastAPI**. Un modèle peut être téléchargé par le serveur Whisper au premier usage ; prévoyez mémoire, stockage et, selon le débit souhaité, un GPU. `GET /api/features` indique si l’analyse est activée. Sans URL configurée, l’interface désactive l’analyse et l’API renvoie une erreur explicite au lieu de simuler un résultat.

Le traitement asynchrone extrait l’audio avec FFmpeg, envoie un WAV mono 16 kHz à Whisper, puis fabrique les clips MP4 et des fichiers de sous-titres SRT synchronisés. La langue est automatique ou forcée en français/anglais. Les clips sont classés avec un score explicable (durée, densité de parole, repères lexicaux et ponctuation) ; les catégories humoristique/émotionnelle/informative sont des **indices lexicaux**, pas une compréhension sémantique fiable. Titres et descriptions sont extraits de la transcription, pas générés par un LLM. Les sous-titres SRT peuvent être corrigés dans l’interface et téléchargés séparément ; ils ne sont pas encore incrustés dans la vidéo.

Un seul traitement IA est accepté à la fois dans ce prototype. Les états et résultats de tâche sont en mémoire et disparaissent au redémarrage. Pour plusieurs instances ou traitements durables, il faudra une file de tâches et une base persistante.

## Sécurité et préparation à l’hébergement

Ce prototype ne comprend pas encore d’authentification, d’isolation des médias par compte, de limitation robuste du débit, de base PostgreSQL, ni de stockage objet privé. CORS ne remplace pas ces protections. **Ne l’exposez pas à Internet ni à des utilisateurs non fiables avant d’ajouter ces protections**, une file de tâches persistante, une configuration HTTPS/reverse-proxy et des tests de charge.

N’importez que des vidéos que vous êtes autorisé à traiter. Le projet ne télécharge pas de vidéos depuis les réseaux sociaux et ne publie pas automatiquement de contenu.
