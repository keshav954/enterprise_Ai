import os
import sys
from pathlib import Path

from dotenv import load_dotenv
from google import genai

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app.config.settings import is_configured_gemini_key, settings  # noqa: E402

# Load .env file
load_dotenv()

api_key = settings.gemini_api_key or os.getenv("GEMINI_API_KEY", "")
if not is_configured_gemini_key(api_key):
    print("ERROR: GEMINI_API_KEY is missing or still set to a placeholder in .env.")
    sys.exit(1)

print("API Loaded: True | Model:", settings.gemini_model)

client = genai.Client(api_key=api_key)

try:
    response = client.models.generate_content(
        model=settings.gemini_model,
        contents="Say hello in one sentence."
    )
    print(response.text)
except Exception as exc:
    print(f"ERROR: Gemini API test call failed: {exc}", file=sys.stderr)
    sys.exit(1)
