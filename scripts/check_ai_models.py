"""Find out which Groq models YOUR key can use for pictures and voice notes.

Run from the project root. It only sends tiny test requests:

    python scripts/check_ai_models.py                       # list the models your key can see
    python scripts/check_ai_models.py --vision MODEL_NAME   # does this model accept pictures?
    python scripts/check_ai_models.py --stt whisper-large-v3-turbo   # does it accept audio?

When a model works, put its name in .env:
    GROQ_VISION_MODEL=MODEL_NAME        (pictures and stickers)
    GROQ_STT_MODEL=whisper-large-v3-turbo   (voice notes; this is the default)

The model names change over time, so always test instead of guessing.
"""

import argparse
import base64
import io
import sys
import wave
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# A 1x1 red PNG.
TINY_PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
)


def silent_wav() -> bytes:
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(16000)
        wav.writeframes(b"\x00\x00" * 16000)  # one second of silence
    return buffer.getvalue()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--vision", metavar="MODEL", help="test a picture model")
    parser.add_argument("--stt", metavar="MODEL", help="test a speech-to-text model")
    args = parser.parse_args()

    sys.path.insert(0, str(ROOT))
    import httpx

    from backend.agent.llm import GroqGateway, LLMError
    from backend.config import settings
    from backend.media.transcription import GroqTranscriber, TranscriptionError

    key = settings.groq_api_key.get_secret_value()
    if not key:
        print("GROQ_API_KEY is not set in .env")
        return 1

    if not args.vision and not args.stt:
        try:
            response = httpx.get(
                settings.groq_base_url.rstrip("/") + "/models",
                headers={"Authorization": f"Bearer {key}"},
                timeout=30,
            )
        except httpx.HTTPError as err:
            print(f"Could not reach Groq ({type(err).__name__}).")
            return 1
        if response.status_code != 200:
            print(f"Groq answered {response.status_code}.")
            return 1
        ids = sorted(m["id"] for m in response.json().get("data", []))
        print(f"Models your key can see ({len(ids)}):")
        for model_id in ids:
            note = "   <- speech-to-text" if "whisper" in model_id else ""
            print(f"  {model_id}{note}")
        print("\nTest a picture model with:  --vision MODEL_NAME")
        return 0

    status = 0
    if args.vision:
        gateway = GroqGateway(
            api_key=key, model=args.vision, base_url=settings.groq_base_url, timeout=60
        )
        url = "data:image/png;base64," + base64.b64encode(TINY_PNG).decode()
        content = [
            {"type": "text", "text": "What colour is this picture? Answer in one word."},
            {"type": "image_url", "image_url": {"url": url}},
        ]
        try:
            result = gateway.complete([{"role": "user", "content": content}], 50)
            print(f"VISION OK: {args.vision} accepted a picture and answered: {result.text!r}")
        except LLMError as err:
            print(f"VISION FAILED for {args.vision}: {err}")
            status = 1
    if args.stt:
        transcriber = GroqTranscriber(
            api_key=key, model=args.stt, base_url=settings.groq_base_url
        )
        try:
            text = transcriber.transcribe(silent_wav(), "test.wav", "audio/wav")
            print(f"SPEECH OK: {args.stt} accepted audio and returned: {text!r}")
        except TranscriptionError as err:
            if "no speech" in str(err):  # silence has no words: the audio was accepted
                print(f"SPEECH OK: {args.stt} accepted the audio (it was silent, so no text).")
            else:
                print(f"SPEECH FAILED for {args.stt}: {err}")
                status = 1
    return status


if __name__ == "__main__":
    raise SystemExit(main())