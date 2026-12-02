---
name: cloud-run-deploy
description: Use when deploying, redeploying or debugging the Yaadein API on Cloud Run, or deploying Firestore/Storage rules, IAM roles, or checking logs.
---
# Deploy to Cloud Run (project values come from env, never hardcode)

```
export PROJECT_ID=<id> REGION=asia-south1
gcloud config set project $PROJECT_ID
gcloud run deploy yaadein-api --source ./api --region $REGION --allow-unauthenticated \
  --no-cpu-throttling --timeout 900 --max-instances 3 --memory 1Gi \
  --set-env-vars "^@^GOOGLE_CLOUD_PROJECT=$PROJECT_ID@ALLOWED_ORIGINS=https://$PROJECT_ID.web.app,https://$PROJECT_ID.firebaseapp.com@MODEL_NAME=<gemini-model>"
```
The ^@^ prefix makes @ the separator, so commas inside ALLOWED_ORIGINS are safe.
Why --no-cpu-throttling: the background pipeline keeps running after the HTTP response; otherwise CPU is throttled and agents stall.

IAM (once): grant the Cloud Run runtime service account roles/datastore.user, roles/storage.objectAdmin, roles/aiplatform.user.
Rules: `firebase deploy --only firestore:rules,storage` from repo root (needs firebase.json entries).
Logs: `gcloud run services logs read yaadein-api --region $REGION --limit 50`
Smoke test: GET <service-url>/health must return {"ok":true}.
Common failures: 403 on call -> missing --allow-unauthenticated or org policy; CORS error -> fix ALLOWED_ORIGINS; 401 -> missing/expired Firebase token; Gemini 403 -> aiplatform.user role or Vertex AI API not enabled.
