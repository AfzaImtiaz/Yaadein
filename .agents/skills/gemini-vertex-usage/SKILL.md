---
name: gemini-vertex-usage
description: Use when writing code that calls Gemini (vision or text) from the Yaadein backend so usage is billed to the Google Cloud project credits.
---
# Calling Gemini through Vertex AI (so hackathon credits are used and provable)

```python
import os
from google import genai
from google.genai import types
client = genai.Client(vertexai=True, project=os.environ["GOOGLE_CLOUD_PROJECT"],
                      location=os.getenv("GOOGLE_CLOUD_LOCATION", "us-central1"))
resp = client.models.generate_content(
    model=os.environ["MODEL_NAME"],
    contents=[types.Part.from_bytes(data=thumb_bytes, mime_type="image/jpeg"), PROMPT],
    config=types.GenerateContentConfig(response_mime_type="application/json", response_schema=CuratorOut),
)
```
- No API keys: Cloud Run service account credentials are used automatically. Locally run `gcloud auth application-default login`.
- Model name comes from env MODEL_NAME; confirm the current Flash model name in the Vertex AI console.
- Send 768px JPEG thumbnails, batch with limited concurrency (e.g. 5), cache results in Firestore, wrap calls in retry with backoff.
