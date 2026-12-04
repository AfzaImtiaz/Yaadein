# Yaadein (یادیں)

Yaadein is a multi-agent AI web app (PWA) that turns a group trip's scattered photos into one shared, accessible memory album. Agents tag and caption every photo in English, Roman Urdu, and Urdu script, collapse near-duplicates across all members, hold sensitive items (CNICs, passports, receipts, screenshots) for human-in-the-loop approval, organize narrative chapters, answer natural-language album queries, and draft friendly WhatsApp nudges.

## Architecture

```
React PWA (Firebase Hosting)
   │  EXIF + 768px thumbnail + 64-bit dHash in browser
   │  Firebase Anonymous Auth (Bearer ID token)
   ▼
FastAPI Backend (Cloud Run, --no-cpu-throttling)
   ├── POST /trips, /trips/join, /trips/{id}/photos/register
   ├── POST /trips/{id}/process  ──▶ Trip Concierge Orchestrator
   │       ├── Curator Agent     ──▶ Gemini Vision (Vertex AI) + privacy holds + EN/UR/alt-text
   │       ├── Dedup Agent       ──▶ dHash clustering + Gemini keeper selection
   │       └── Storyteller Agent ──▶ Chapters, cover photo, highlight reel, trip summary
   ├── POST /trips/{id}/review   ──▶ Owner Approve / Restore (Human-in-the-loop)
   ├── POST /trips/{id}/ask      ──▶ Librarian Agent (natural-language search)
   ├── POST /trips/{id}/nudges   ──▶ Chaser Agent (Roman Urdu / EN WhatsApp drafts)
   └── GET  /trips/{id}/export   ──▶ ZIP export with trip story
   ▼
Firestore (trips, members, photos, chapters, agentLog) + Vertex AI (Gemini 2.5 Flash)
```

## Using Your $5 Google Cloud Credits (Mandatory for Hackathon)

Your $5 Google Cloud credits are billed when:
1. **Gemini runs through Vertex AI** (`USE_VERTEXAI=true`, `GOOGLE_CLOUD_PROJECT=yaadein-gdg-ad475`) instead of a free AI Studio key.
2. **The FastAPI backend runs on Cloud Run** (`yaadein-api`).
3. **Album state & logs are stored in Firestore** under project `yaadein-gdg-ad475`.

### Deploy Backend to Cloud Run & Rules to Firebase

```powershell
$PROJECT_ID = "yaadein-gdg-ad475"
$REGION = "asia-south1"

gcloud config set project $PROJECT_ID

# Enable required APIs (once)
gcloud services enable run.googleapis.com aiplatform.googleapis.com firestore.googleapis.com cloudbuild.googleapis.com

# Deploy FastAPI + multi-agent pipeline to Cloud Run
gcloud run deploy yaadein-api --source ./api --region $REGION --allow-unauthenticated `
  --no-cpu-throttling --timeout 900 --max-instances 3 --memory 1Gi `
  --set-env-vars "^@^GOOGLE_CLOUD_PROJECT=$PROJECT_ID@GOOGLE_CLOUD_LOCATION=global@USE_VERTEXAI=true@MODEL_NAME=gemini-3-flash-preview@ALLOWED_ORIGINS=https://$PROJECT_ID.web.app,https://$PROJECT_ID.firebaseapp.com,http://localhost:5173"
```

Then set `VITE_API_URL` (the Cloud Run URL) and your Firebase Web config in `web/.env`, build, and deploy hosting + rules:

```powershell
cd web
npm install
npm run build
cd ..
firebase deploy --only hosting,firestore:rules
```

## Local Development

**Backend (`api/`):**
```powershell
cd api
.\.venv\Scripts\Activate.ps1
$env:GOOGLE_CLOUD_PROJECT="yaadein-gdg-ad475"
$env:ALLOW_DEV_AUTH="true"   # optional for local testing without Firebase Web config
uvicorn app.main:app --reload --port 8080
```

**Frontend (`web/`):**
```powershell
cd web
npm install
npm run dev
```

**Local Photo Curation CLI:**
```powershell
python pipeline.py "C:\path\to\photos"
```
