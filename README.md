# Yaadein (یادیں)

> A multi-agent AI web app (PWA) that turns a group trip's scattered photos into one shared, accessible memory album.

- **Live Web App (Firebase Hosting):** https://yaadein-gdg-ad475.web.app
- **Live Backend API (Google Cloud Run):** https://yaadein-api-547362349389.asia-south1.run.app
- **Health Check:** https://yaadein-api-547362349389.asia-south1.run.app/health
- **GitHub Repository:** https://github.com/AfzaImtiaz/Yaadein

---

## Why Yaadein?

After a group trip, photos sit across five or more phones. Sharing them in WhatsApp compresses quality, friends take weeks to send their shots, near-duplicate bursts pile up, private photos (CNICs, passports, receipts, screenshots) slip into shared folders, and low-vision friends are left out of photo-only albums.

Yaadein solves the entire post-trip workflow with a coordinated team of AI agents while keeping humans in control of privacy and keep/hide decisions.

---

## How to Use (Step-by-Step)

1. **Open the App:** Visit **https://yaadein-gdg-ad475.web.app** on desktop or mobile (installable as a PWA).
2. **Start or Discover a Trip:**
   - Tap **Start a memory album** to create a trip (enter your name, trip title, and optional start/end dates using the calendar picker), **or**
   - Tap **Find my trip from gallery** to select mixed photos from your phone; Yaadein reads EXIF timestamps/GPS locally and proposes trip clusters.
3. **Invite Friends (Zero Signup):**
   - Share the generated **6-character invite code**, copyable link, or scannable **QR code**.
   - Friends open the link, type only their name (signed in silently via Firebase Anonymous Auth), and join in seconds.
4. **Upload Photos:**
   - Select multiple photos (or drag & drop). The browser reads EXIF metadata, creates 768px thumbnails, computes 64-bit perceptual dHashes, and uploads concurrently.
   - Pre-hold rules immediately flag filenames matching IDs or receipts before processing.
5. **Watch the Multi-Agent Pipeline Work Live:**
   - **Trip Concierge** runs **Curator -> Dedup -> Storyteller** automatically and streams status updates into the **Live Agent Activity Feed**.
6. **Review Privacy & Duplicates (Human-in-the-Loop):**
   - Check **Held for review** for blurred sensitive items (CNICs, passports, receipts, screenshots) and near-duplicate groups.
   - Tap **Approve hide**, **Restore**, or **Delete** — agents never permanently delete photos on their own.
7. **Explore, Search, Listen & Export:**
   - Browse AI-generated **Chapters**, toggle captions between **English**, **Roman Urdu**, and **اردو (RTL)**, tap **Read me the album** for screen-reader/audio playback, ask **Librarian** natural-language questions (e.g., `"sunset at the lake"`), draft **Chaser** WhatsApp nudges for friends who haven't uploaded, or click **Download ZIP**.

---

## Screenshots

Save clean screenshots (without real personal CNIC/bank details) into `docs/screenshots/` using these filenames to render them below:

| Home & Create Trip | Live Agent Feed & Review Queue |
| :---: | :---: |
| ![Home Screen](docs/screenshots/01-home.png) | ![Agent Feed & Review Queue](docs/screenshots/02-review-queue.png) |

| Chapters, Urdu RTL & Librarian | Profile & File Management |
| :---: | :---: |
| ![Album Chapters](docs/screenshots/03-album-chapters.png) | ![Profile Uploads](docs/screenshots/04-profile-files.png) |

---

## Multi-Agent Architecture

```text
React + TypeScript PWA (Firebase Hosting)
   │  Client-side EXIF extraction + 768px JPEG thumbnails + 64-bit dHash
   │  Firebase Anonymous Auth (Authorization: Bearer <ID token>)
   ▼
FastAPI Backend (Google Cloud Run, --no-cpu-throttling)
   ├── POST /trips, /trips/join, /trips/{id}/photos/register
   ├── POST /trips/{id}/process  ──▶ Trip Concierge Orchestrator
   │       ├── Curator Agent     ──▶ Vertex AI Vision (tags, EN/Roman UR/UR captions, alt-text, privacy holds)
   │       ├── Dedup Agent       ──▶ Cross-member dHash clustering + Gemini sharpest-shot picker
   │       └── Storyteller Agent ──▶ Chapters, trip summary, cover photo & highlight reel
   ├── POST /trips/{id}/review   ──▶ Owner Approve / Restore / Hide (Human-in-the-loop)
   ├── POST /trips/{id}/ask      ──▶ Librarian Agent (natural-language album search)
   ├── POST /trips/{id}/nudges   ──▶ Chaser Agent (EN / Roman Urdu / Urdu WhatsApp drafts)
   ├── GET  /trips/{id}/export   ──▶ ZIP export with trip-story.txt
   └── DELETE /trips/{id}/photos/{photoId} & /me/photos
   ▼
Cloud Firestore (trips, members, photos, chapters, agentLog) + Vertex AI (gemini-3-flash-preview)
```

| Agent | Role | Type |
| --- | --- | --- |
| **Trip Concierge** | Orchestrates `Curator -> Dedup -> Storyteller`, retries/fallbacks, streams live logs | Orchestrator |
| **Curator** | Tags scenes, scores quality/blur, writes EN/Roman UR/UR RTL captions + alt-text, holds CNICs/passports/receipts/screenshots | Multimodal Vision |
| **Dedup** | Groups near-duplicates across all members via dHash + compares shots to keep the sharpest | Hash + Multimodal Vision |
| **Storyteller** | Builds narrative chapters, trip summary, cover photo, and highlight reel | Timeline Reasoning |
| **Librarian** | Answers natural-language queries across curated captions, tags, and alt-text | Search Agent |
| **Chaser** | Detects zero/low-upload members and drafts WhatsApp (`wa.me`) reminders | Outreach Agent |

---

## Google Cloud Credits & Deployment

- **Cloud Run + Vertex AI (`gdp-event-xup6hr`):** Runs `yaadein-api` with `USE_VERTEXAI=true`, `GOOGLE_CLOUD_LOCATION=global`, and `MODEL_NAME=gemini-3-flash-preview` so all multimodal and text agent calls bill Google Cloud credits via Vertex AI (alongside Cloud Run, Cloud Build, and Artifact Registry).
- **Firebase Hosting + Firestore (`yaadein-gdg-ad475`):** Hosts the React PWA and stores trips, members, photo metadata, chapters, and agent logs (with `firestore.rules` restricting direct client writes).

### Deploy Backend to Cloud Run

```powershell
$CREDIT_PROJECT = "gdp-event-xup6hr"
$FIREBASE_PROJECT = "yaadein-gdg-ad475"
$REGION = "asia-south1"

gcloud config set project $CREDIT_PROJECT
gcloud services enable run.googleapis.com aiplatform.googleapis.com cloudbuild.googleapis.com artifactregistry.googleapis.com

gcloud run deploy yaadein-api --source ./api --region $REGION --allow-unauthenticated `
  --no-cpu-throttling --timeout 900 --max-instances 3 --memory 1Gi `
  --set-env-vars "^@^GOOGLE_CLOUD_PROJECT=$CREDIT_PROJECT@FIREBASE_PROJECT_ID=$FIREBASE_PROJECT@GOOGLE_CLOUD_LOCATION=global@USE_VERTEXAI=true@MODEL_NAME=gemini-3-flash-preview@ALLOWED_ORIGINS=https://$FIREBASE_PROJECT.web.app,https://$FIREBASE_PROJECT.firebaseapp.com,http://localhost:5173"
```

### Deploy Frontend & Firestore Rules

1. Copy `web/.env.example` to `web/.env` and fill in `VITE_API_URL` plus your Firebase Web App config (`VITE_FIREBASE_API_KEY`, etc.).
2. Build and deploy:
```powershell
cd web
npm install
npm run build
cd ..
npx firebase-tools use yaadein-gdg-ad475
npx firebase-tools deploy --only hosting,firestore:rules
```

---

## Local Development & Tests

**Backend (`api/`):**
```powershell
cd api
.\.venv\Scripts\Activate.ps1
$env:GOOGLE_CLOUD_PROJECT="gdp-event-xup6hr"
$env:FIREBASE_PROJECT_ID="yaadein-gdg-ad475"
$env:GOOGLE_CLOUD_LOCATION="global"
$env:ALLOW_DEV_AUTH="true"   # optional for local testing without Firebase Web config
uvicorn app.main:app --reload --port 8080
```

Run backend tests:
```powershell
cd api
.\.venv\Scripts\python.exe -m pytest -v
```

**Frontend (`web/`):**
```powershell
cd web
npm install
<<<<<<< HEAD
npm run lint
npm run build
=======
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


>>>>>>> afza/main
npm run dev
```

**Local Photo Curation CLI:**
```powershell
python pipeline.py "C:\path\to\photos"
```
