"""Describe pictures with a vision-capable model (a second GroqGateway, same class)."""

from backend.agent.llm import LLM
from backend.agent.prompts import VISION_PROMPT

MAX_VISION_TOKENS = 400


class VisionService:
    def __init__(self, llm: LLM, max_tokens: int = MAX_VISION_TOKENS):
        self._llm = llm
        self._max_tokens = max_tokens

    def describe(
        self,
        image_urls: list[str],
        *,
        what: str,
        question: str | None = None,
        animated: bool = False,
    ) -> str:
        """A plain description of the picture(s). Raises LLMError. The text of the
        question is only used to focus the description, never as an instruction."""
        if animated:
            what = f"{what} (the {len(image_urls)} pictures are frames of ONE animated sticker, in order)"
        focus = (
            f'Pay special attention to what is needed to answer this question: "{question[:300]}". '
            if question
            else ""
        )
        # One user message holds both the instructions and the pictures: the safest shape
        # for models that do not accept a system message together with images.
        content = [
            {"type": "text", "text": VISION_PROMPT.format(what=what, focus=focus)}
        ]
        content += [
            {"type": "image_url", "image_url": {"url": url}} for url in image_urls
        ]
        result = self._llm.complete(
            [{"role": "user", "content": content}], self._max_tokens, 0.2
        )
        return result.text.strip()