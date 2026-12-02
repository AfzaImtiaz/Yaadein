# Yaadein API (Member B)
Local run:
```
cd api && python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
gcloud auth application-default login
export GOOGLE_CLOUD_PROJECT=<project-id>      # PowerShell: $env:GOOGLE_CLOUD_PROJECT="<project-id>"
uvicorn app.main:app --reload --port 8080
```
Open http://localhost:8080/docs. Deploy steps: .agents/skills/cloud-run-deploy/SKILL.md
