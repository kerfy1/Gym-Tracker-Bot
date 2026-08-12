import json
import re

from openai import AsyncOpenAI

from config import config

_client = AsyncOpenAI(
    api_key=config.openrouter_api_key,
    base_url=config.openrouter_base_url,
    default_headers={"HTTP-Referer": config.app_url, "X-Title": config.app_title},
)


def _reasoning(level: str | None):
    if not level or level.lower() in ("off", "disabled", "false"):
        return {"enabled": False}
    return {"effort": level.lower()}  # none|low|medium|high


async def complete(messages, model: str, reasoning: str | None = "none",
                json_mode: bool = False, max_tokens: int = 1400,
                temperature: float = 0.2) -> str:
    """Один вызов чата. Устойчив к провайдерам, которые не принимают доп. поля."""
    kwargs = dict(model=model, messages=messages, temperature=temperature,
                max_tokens=max_tokens, extra_body={"reasoning": _reasoning(reasoning)})
    if json_mode:
        kwargs["response_format"] = {"type": "json_object"}
    try:
        resp = await _client.chat.completions.create(**kwargs)
    except Exception:
        kwargs.pop("response_format", None)
        kwargs["extra_body"] = {}
        resp = await _client.chat.completions.create(**kwargs)
    return (resp.choices[0].message.content or "").strip()


def vision_message(prompt: str, images_b64: list[tuple[str, str]]) -> dict:
    """Сообщение с картинками. images_b64: [(mime, base64), ...]"""
    content = [{"type": "text", "text": prompt}]
    for mime, b64 in images_b64:
        content.append({"type": "image_url",
                        "image_url": {"url": f"data:{mime};base64,{b64}"}})
    return {"role": "user", "content": content}


def extract_json(text: str):
    """Достаёт JSON даже если модель обернула его в ```json ... ``` или добавила текст."""
    t = text.strip()
    t = re.sub(r"^```(?:json)?", "", t).strip()
    t = re.sub(r"```$", "", t).strip()
    a, b = t.find("{"), t.rfind("}")
    if a != -1 and b != -1:
        t = t[a:b + 1]
    return json.loads(t)
