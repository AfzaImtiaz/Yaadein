# Yaadein
Yaadein (یادیں): a multi-agent AI that turns a group trip's scattered photos into one shared album. Agents tag and caption every photo, collapse duplicates across members, hold sensitive images (CNIC, receipts) for approval, and write the trip's story in English, Urdu and Roman Urdu, with alt-text for accessibility.

Local photo curation (from the repository root):
```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r api\requirements.txt
python pipeline.py "C:\path\to\photos"
```
The CLI loads a repository-root `.env` file or existing environment variables; use dotenv `KEY=value` syntax and set `GEMINI_MODEL` to one model ID (not a comma-separated list). Keep API keys in `.env`, which is git-ignored, or configure Google Gen AI authentication in the environment. The CLI outputs one JSON record per photo, resizes images to 768px before sending them to Gemini, and processes at most 200 photos per run.
