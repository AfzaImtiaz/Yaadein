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
```
# 📸 Yaadein

**A shared trip memory album.** Collect photos and moments from your trip in one place and relive them together.

🔗 **Live demo:** https://yaadein-gdg-ad475.web.app

<img width="1262" height="532" alt="home" src="https://github.com/user-attachments/assets/19f4cb7b-0dbf-4158-a009-6740408a1fe0" />


## ✨ Features

- Create an album for each trip
- Add photos and memories
- Share the album with friends and family
- Works on mobile and desktop

## 🚀 How to Use

1. **Open the app:** go to https://yaadein-gdg-ad475.web.app

   <img width="1262" height="532" alt="home" src="https://github.com/user-attachments/assets/02b42634-c5ce-41ac-a32d-719f7a157b40" />


2. **Create a trip:** give your trip a name.

   <img width="1257" height="551" alt="crete trip" src="https://github.com/user-attachments/assets/0868ef20-5951-4205-a9ce-b21806ed3e28" />

3. **Add memories:** upload photos and write captions.

   <img width="1279" height="537" alt="capture caption" src="https://github.com/user-attachments/assets/f2e3ec53-3fdc-41f7-af31-6c3fd9a1868d" />



4. **Relive the trip:** open the album and scroll through your memories.

<img width="1230" height="555" alt="profile" src="https://github.com/user-attachments/assets/9dc72a5f-3693-48ab-8876-a9fdeb6d36f7" />

## 🛠️ Tech Stack

- HTML, CSS, JavaScript
- Firebase (database, storage, hosting)

## 💻 Run Locally

```bash
git clone https://github.com/AfzaImtiaz/Yaadein.git
cd Yaadein
npm install
npm start
```

## ☁️ Deploy

```bash
npm install -g firebase-tools
firebase login
firebase deploy
```


npm run dev
```

**Local Photo Curation CLI:**
```powershell
python pipeline.py "C:\path\to\photos"
```
