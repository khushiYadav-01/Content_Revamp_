"""
app/llm_client.py
──────────────────
Single Gemini 2.5 Flash client via Vertex AI — service account credentials.

  chat / prep / fallback / feedback  →  Gemini 2.5 Flash  (google-genai SDK, Vertex AI)
  ASR (transcription)                →  Gemini 2.5 Flash  (inline audio, Vertex AI)
  embeddings                         →  sentence-transformers (local, no API key)

Auth: service account JSON key at GOOGLE_APPLICATION_CREDENTIALS.
No API key required — uses the same credentials file as Google Sheets ingestion.

IMPORT RULES (unchanged from before):
  from app.llm_client import gemini_model, GEMINI_MODEL
  from app.llm_client import embed_model, EMBEDDING_DIMS
"""

import os
import warnings

warnings.filterwarnings("ignore")
os.environ.setdefault("TOKENIZERS_PARALLELISM", "false")

from dotenv import load_dotenv
load_dotenv()

# ── Vertex AI / Gemini configuration ─────────────────────────────────────────
VERTEX_PROJECT   = os.getenv("VERTEX_PROJECT_ID", "pw-ai-teaching-assistant")
VERTEX_LOCATION  = os.getenv("VERTEX_LOCATION",   "us-central1")
GEMINI_MODEL     = os.getenv("GEMINI_MODEL",       "gemini-2.5-flash")
GEMINI_ASR_MODEL = os.getenv("GEMINI_ASR_MODEL",   "gemini-2.5-flash")

# GOOGLE_APPLICATION_CREDENTIALS is read automatically by google-auth.
# We resolve it relative to the backend/ directory so it works regardless
# of where the process is launched from.
_sa_path = os.getenv("GOOGLE_APPLICATION_CREDENTIALS", "credentials/service-account-key.json")
if not os.path.isabs(_sa_path):
    _sa_path = os.path.join(os.path.dirname(__file__), "..", _sa_path)
    _sa_path = os.path.normpath(_sa_path)
if os.path.exists(_sa_path):
    os.environ["GOOGLE_APPLICATION_CREDENTIALS"] = _sa_path

# ── Legacy model name aliases ─────────────────────────────────────────────────
HEAVY_MODEL = GEMINI_MODEL
FAST_MODEL  = GEMINI_MODEL
ASR_MODEL   = GEMINI_ASR_MODEL

# ── Lazy Vertex AI client singleton ──────────────────────────────────────────
_genai_client = None


def _get_client():
    """
    Return a singleton google.genai.Client configured for Vertex AI.
    Authenticated via the service account in GOOGLE_APPLICATION_CREDENTIALS.
    """
    global _genai_client
    if _genai_client is None:
        from google import genai
        from google.auth import default as google_auth_default
        from google.auth.transport.requests import Request

        # Load service account credentials with the Vertex AI scope
        creds, _ = google_auth_default(
            scopes=["https://www.googleapis.com/auth/cloud-platform"]
        )
        # Refresh so we have a valid access token right away
        if not creds.valid:
            creds.refresh(Request())

        _genai_client = genai.Client(
            vertexai=True,
            project=VERTEX_PROJECT,
            location=VERTEX_LOCATION,
            credentials=creds,
        )
    return _genai_client


# ── Proxy class — same interface as before ────────────────────────────────────

class _GeminiProxy:
    """
    Thin proxy over google.genai.Client for Vertex AI.

    Public surface (identical to the previous google-generativeai proxy):
      gemini_model.generate_content(prompt)          → response with .text
      gemini_model.generate_content(prompt, config)  → response with .text
      gemini_model.model                             → the underlying client (for asr_stream)
      gemini_model.chat(system, user, temperature)   → str
    """

    def generate_content(self, prompt, *, config=None, **_kwargs):
        """
        Call Gemini on Vertex AI.

        Accepts either:
          generate_content("text prompt")
          generate_content(["text", Part(...)])       ← used by asr_stream
          generate_content(prompt, config=GenerateContentConfig(...))
        """
        from google.genai import types as gtypes
        client = _get_client()

        cfg = config
        # Accept legacy google.generativeai GenerationConfig kwarg
        if cfg is None and "generation_config" in _kwargs:
            old = _kwargs.pop("generation_config")
            cfg = gtypes.GenerateContentConfig(
                temperature=getattr(old, "temperature", 0.3),
                max_output_tokens=getattr(old, "max_output_tokens", None),
            )

        kwargs = {}
        if cfg is not None:
            kwargs["config"] = cfg

        return client.models.generate_content(
            model=GEMINI_MODEL,
            contents=prompt,
            **kwargs,
        )

    def chat(self, system: str, user: str, temperature: float = 0.3) -> str:
        """Convenience wrapper: send system+user, return text."""
        from google.genai import types as gtypes
        prompt = f"{system}\n\n{user}" if system else user
        cfg    = gtypes.GenerateContentConfig(temperature=temperature)
        resp   = self.generate_content(prompt, config=cfg)
        return resp.text or ""

    @property
    def model(self):
        """Return the underlying google.genai.Client (needed by asr_stream)."""
        return _get_client()


gemini_model = _GeminiProxy()

# Legacy aliases so all existing import lines keep working unchanged
client        = gemini_model
chat_client   = gemini_model
gemini_client = gemini_model

# ── Local embedding model (sentence-transformers, no API key) ─────────────────
_EMBEDDING_MODEL_NAME = os.getenv("LOCAL_EMBEDDING_MODEL", "all-MiniLM-L6-v2")
EMBEDDING_DIMS        = 384
_embed_instance       = None


def _get_embed_model():
    global _embed_instance
    if _embed_instance is None:
        from sentence_transformers import SentenceTransformer
        _embed_instance = SentenceTransformer(_EMBEDDING_MODEL_NAME)
    return _embed_instance


class _EmbedModelProxy:
    def encode(self, text, **kwargs):
        return _get_embed_model().encode(text, **kwargs)

    def encode_batch(self, texts, **kwargs):
        return _get_embed_model().encode(texts, **kwargs)


embed_model     = _EmbedModelProxy()
EMBEDDING_MODEL = _EMBEDDING_MODEL_NAME
