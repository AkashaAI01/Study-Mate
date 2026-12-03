"""Check that your GROQ_API_KEY and model work, with one tiny question.

    python scripts/test_llm.py

It prints the answer and how many tokens were used. It never prints your key.
"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def main() -> int:
    sys.path.insert(0, str(ROOT))
    from backend.agent.llm import GroqGateway, LLMError
    from backend.config import settings

    gateway = GroqGateway(
        api_key=settings.groq_api_key.get_secret_value(),
        model=settings.groq_model,
        base_url=settings.groq_base_url,
        timeout=settings.llm_timeout_seconds,
    )
    print(f"Model: {settings.groq_model}")
    try:
        result = gateway.complete(
            [{"role": "user", "content": "Reply with the single word: ready"}],
            max_tokens=200,
        )
    except LLMError as err:
        print(f"FAILED: {err}")
        return 1
    print(
        f"OK: {result.text!r} (prompt tokens: {result.prompt_tokens}, answer tokens: {result.completion_tokens})"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())