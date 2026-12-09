"""Turn a voice note into text with Groq's speech-to-text (Whisper)."""

import time

import httpx

RETRY_STATUS = {429, 500, 502, 503, 504}


class TranscriptionError(Exception):
    """The audio could not be transcribed. The message never contains the API key."""


class GroqTranscriber:
    def __init__(
        self,
        api_key: str,
        model: str,
        base_url: str,
        timeout: float = 60,
        language: str = "",
        max_retries: int = 1,
        sleep=time.sleep,
    ):
        self._api_key = api_key
        self._model = model
        self._url = base_url.rstrip("/") + "/audio/transcriptions"
        self._timeout = timeout
        self._language = language
        self._max_retries = max_retries
        self._sleep = sleep

    def transcribe(
        self, data: bytes, filename: str = "voice.ogg", mimetype: str = "audio/ogg"
    ) -> str:
        """The spoken words, as text. WhatsApp voice notes are OGG (Opus), which Groq
        accepts directly. Urdu comes back in Urdu script. Accuracy is not perfect,
        especially for mixed Urdu and English."""
        if not self._api_key:
            raise TranscriptionError("GROQ_API_KEY is not set")
        if not data:
            raise TranscriptionError("empty audio")
        fields = {"model": self._model, "response_format": "json", "temperature": "0"}
        if self._language:
            fields["language"] = self._language
        problem = "unknown problem"
        for attempt in range(self._max_retries + 1):
            try:
                response = httpx.post(
                    self._url,
                    headers={"Authorization": f"Bearer {self._api_key}"},
                    data=fields,
                    files={"file": (filename, data, mimetype.split(";")[0])},
                    timeout=self._timeout,
                )
            except httpx.HTTPError as err:
                problem = f"network problem ({type(err).__name__})"
            else:
                if response.status_code == 200:
                    text = str(response.json().get("text", "")).strip()
                    if not text:
                        raise TranscriptionError("no speech was recognised")
                    return text
                problem = f"Groq answered {response.status_code}"
                if response.status_code not in RETRY_STATUS:
                    raise TranscriptionError(problem)
            if attempt < self._max_retries:
                self._sleep(1.0)
        raise TranscriptionError(problem)