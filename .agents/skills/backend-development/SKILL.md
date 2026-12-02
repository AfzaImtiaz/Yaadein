---
name: yaadein-backend
description: Use when creating or editing the Yaadein FastAPI backend in /api - endpoints, Firestore schema, auth checks, security rules, or the background agent pipeline.
---
# Yaadein backend

Stack: FastAPI (api/app/main.py), Firestore via firebase-admin (api/app/db.py), pipeline stub (api/app/pipeline.py).
Auth: client sends `Authorization: Bearer <Firebase ID token>` (anonymous auth). Use `current_uid` dependency. Check membership with `require_member`.

## Firestore schema (do not rename fields)
- trips/{tripId}: name, startDate, endDate, ownerUid, joinCode, status (uploading|processing|ready|error), summary, coverPhotoId, createdAt
- trips/{tripId}/members/{uid}: name, joinedAt, photoCount
- trips/{tripId}/photos/{photoId}: uploaderUid, storagePath, thumbPath, takenAt, lat, lng, hash, tags[], captionEn, captionUr, altText, quality, flags{sensitive,sensitiveType,duplicateOf,hidden}, chapterId, reviewStatus (none|pending|approved|restored), createdAt
- trips/{tripId}/chapters/{id}: title, order, startAt, endAt, photoIds[]
- trips/{tripId}/agentLog/{id}: agent, message, ts

## Endpoints
POST /trips | POST /trips/{id}/join | POST /trips/{id}/photos/register | POST /trips/{id}/process | POST /trips/{id}/review | GET /health
Planned: /ask (Librarian), /nudges (Chaser), /export.

## Rules
- Clients never write Firestore directly; only this API writes (security rules enforce it).
- Pipeline runs in a FastAPI BackgroundTask, writes progress to agentLog, sets trip status.
- Cost caps: max 200 photos per trip, thumbnails (768px) go to Gemini, never originals.
- Member C owns agent logic in api/app/agents/; call them from pipeline.run_pipeline.
