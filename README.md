# ClipStudio AI

Première version d’une plateforme française de création de clips vidéo. Le flux disponible est réel : import vidéo, choix manuel d’un passage, recadrage FFmpeg vers 9:16 / 1:1 / 16:9 et téléchargement MP4.

> **État du produit : prototype fonctionnel, pas encore prêt à être exposé publiquement.** La détection de passages par IA, Whisper, suivi de visages, sous-titres, éditeur avec timeline, comptes, bibliothèque persistante et administration ne sont pas implémentés. Aucun bouton ne prétend activer ces fonctions.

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

Les tests API vérifient l’état du service, le rejet d’un type de fichier invalide, la limite de taille et les sources de clip manquantes.

## Exécution avec Docker

FFmpeg/FFprobe sont inclus dans l’image API.

```bash
cp .env.example .env
docker compose up --build
```

L’interface est disponible sur http://localhost:3000 et l’API sur http://localhost:8000. Le stockage de démonstration utilise un volume local. Pour une URL d’API différente de `http://localhost:8000`, renseignez `NEXT_PUBLIC_API_URL` avant de construire l’image web.

## Configuration

| Variable | Valeur par défaut | Description |
|---|---:|---|
| `NEXT_PUBLIC_API_URL` | `http://localhost:8000` | URL de l’API visible par le navigateur (valeur intégrée au build web). |
| `MEDIA_DIR` | `./media` | Répertoire de stockage temporaire. |
| `MAX_UPLOAD_MB` | `500` | Taille maximale d’un import. |
| `MAX_VIDEO_SECONDS` | `3600` | Durée maximale d’une source. |
| `MEDIA_TTL_HOURS` | `24` | Âge après lequel les sources et rendus sont supprimés lors d’un import ou traitement. |
| `ALLOWED_ORIGINS` | `http://localhost:3000` | Origines autorisées par CORS, séparées par des virgules. |
| `FFMPEG_BIN` / `FFPROBE_BIN` | `ffmpeg` / `ffprobe` | Exécutables vidéo installés sur le serveur. |

Le traitement FFmpeg est local et ne requiert aucune clé API payante. Les fonctions IA ne sont pas encore branchées et ne sont pas annoncées comme disponibles.

## Sécurité et préparation à l’hébergement

Ce prototype ne comprend pas encore d’authentification, d’isolation des médias par compte, de limitation robuste du débit, de base PostgreSQL, ni de stockage objet privé. CORS ne remplace pas ces protections. **Ne l’exposez pas à Internet ni à des utilisateurs non fiables avant d’ajouter ces protections**, le suivi de tâches persistant, une configuration HTTPS/reverse-proxy et des tests de charge. Les fichiers temporaires ne sont supprimés qu’au début des appels d’import ou de traitement; une tâche planifiée de nettoyage sera nécessaire pour une instance inactive de longue durée.

N’importez que des vidéos que vous êtes autorisé à traiter. Le projet ne télécharge pas de vidéos depuis les réseaux sociaux et ne publie pas automatiquement de contenu.
