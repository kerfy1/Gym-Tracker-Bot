"""Все обращения к LLM собраны здесь — три задачи:
    1) parse_freetext  — разобрать «большой текст» тренировки в структуру;
    2) update_profile  — вписать предпочтения пользователя в .md профиль;
    3) recommend       — дать рекомендации по прогрессу.

Контекст для каждой задачи максимально компактный (только нужные названия,
без описаний), reasoning на быстрых задачах выключен.
"""
from __future__ import annotations

from config import config
from llm import complete, extract_json, vision_message
from db import Exercise

# ---------------------------------------------------------------- парсинг
_PARSE_SYS = (
    "Ты парсер логов силовой тренировки. На входе: нумерованный список упражнений "
    "категории (id и название) и свободный текст пользователя на русском. "
    "Верни ТОЛЬКО JSON без пояснений и markdown в формате:\n"
    '{"items":[{"id":<int или null>,"name":<str, если id=null>,'
    '"sets":[{"weight":<число кг или null>,"reps":<целое или null>}]}],'
    '"note":<str или null>}\n'
    "Сопоставляй упражнения из текста с ближайшим по смыслу из списка и ставь его id. "
    "Если упражнения в списке нет — id=null и заполни name. "
    "Запись вида '80х8х3' значит вес 80, 8 повторов, 3 подхода (три одинаковых set). "
    "Если чего-то не хватает — ставь null, не выдумывай."
)


def _compact_list(exercises: list[Exercise]) -> str:
    return "\n".join(f"{e.id} {e.name}" for e in exercises)


async def parse_freetext(text: str, exercises: list[Exercise]) -> dict:
    messages = [
        {"role": "system", "content": _PARSE_SYS},
        {"role": "user", "content": f"Упражнения:\n{_compact_list(exercises)}\n\nТекст:\n{text}"},
    ]
    raw = await complete(messages, config.model_fast, reasoning=config.reasoning_fast,
                        json_mode=True, max_tokens=1500)
    data = extract_json(raw)
    if not isinstance(data, dict) or "items" not in data:
        raise ValueError("bad parse")
    return data


# ---------------------------------------------------------------- профиль
_PROFILE_SYS = (
    "Ты ведёшь профиль пользователя фитнес-бота в markdown. Дан текущий профиль и "
    "новая заметка от пользователя. Верни ТОЛЬКО обновлённый профиль целиком в markdown: "
    "сохрани структуру и заголовки, аккуратно впиши/обнови информацию из заметки в нужные "
    "разделы, убери плейсхолдеры '(не указано)' там, где появились данные. Пиши кратко, "
    "по делу, без воды и без пояснений вне markdown."
)


async def update_profile(current_md: str, note: str) -> str:
    messages = [
        {"role": "system", "content": _PROFILE_SYS},
        {"role": "user", "content": f"ТЕКУЩИЙ ПРОФИЛЬ:\n{current_md}\n\nНОВАЯ ЗАМЕТКА:\n{note}"},
    ]
    return await complete(messages, config.model_fast, reasoning=config.reasoning_fast,
                        max_tokens=1200, temperature=0.3)


# ---------------------------------------------------------------- рекомендации
_REC_SYS = (
    "Ты опытный, аккуратный фитнес-тренер. По краткому профилю и сводке последних "
    "тренировок дай практичные рекомендации на русском: что прогрессирует, где застой, "
    "что скорректировать по весам/объёму/чередованию и на что обратить внимание. "
    "Учитывай ограничения из профиля. Коротко, по пунктам, без общих банальностей. "
    "Ты не врач: при боли/травме советуй обратиться к специалисту."
)


async def recommend(profile_md: str, summary: str) -> str:
    messages = [
        {"role": "system", "content": _REC_SYS},
        {"role": "user", "content": f"ПРОФИЛЬ:\n{profile_md}\n\nПОСЛЕДНИЕ ТРЕНИРОВКИ:\n{summary}"},
    ]
    return await complete(messages, config.model_smart, reasoning=config.reasoning_smart,
                        max_tokens=1200, temperature=0.5)


# ---------------------------------------------------------------- импорт списка упражнений
_IMPORT_SYS = (
    "Ты извлекаешь программу силовых тренировок из данных пользователя "
    "(фото программы/таблицы, текст, CSV). Верни ТОЛЬКО JSON без markdown:\n"
    '{"items":[{"week":<название недели/цикла или null>,"block":<название блока>,'
    '"name":<название упражнения>,'
    '"slot":<строка-группа взаимозаменяемых или null>,"is_base":<true|false>}]}\n'
    "\nЧТО ТАКОЕ БЛОК:\n"
    "Блок — это одна тренировка (тренировочный день) целиком, как она задумана в источнике. "
    "Сплит вроде «День 1 (грудь, трицепс)» — это ОДИН блок, а не два. Все упражнения этого "
    "дня (и грудные, и трицепсовые, и пресс) идут в ОДИН И ТОТ ЖЕ блок. Не разноси их по "
    "разным блокам и не придумывай новых.\n"
    "\nЧТО ТАКОЕ НЕДЕЛЯ:\n"
    "Если программа разбита на недели или циклы («Неделя 1», «Неделя 2», «Week A», "
    "«Микроцикл 1», «Вариант A/B») — в week пиши название этой недели ровно так, как в "
    "источнике («Неделя 1»). Все упражнения внутри неё получают одинаковый week. "
    "Если деления на недели НЕТ — week=null у всех.\n"
    "ВАЖНО: неделя и день — разные уровни. «Неделя 1 → День 1 (грудь)» это "
    "week=«Неделя 1», block=«День 1 · Грудь». Не смешивай их в одну строку.\n"
    "\nПРАВИЛА:\n"
    "1) block — короткое название блока по тренируемым мышцам, напр. «Грудь + трицепс», "
    "«Спина + бицепс», «Ноги + плечи». Если в источнике есть номер дня — сохрани его: "
    "«День 1 · Грудь + трицепс». Одинаковый день — строго одинаковая строка block.\n"
    "2) Если источник НЕ разбит на дни (просто список по мышцам) — block = группа мышц "
    "(«Грудь», «Спина», «Руки», «Ноги», «Плечи», «Пресс»).\n"
    "3) Название «X или Y» (альтернативы) — это ДВА отдельных упражнения с ОДИНАКОВЫМ slot. "
    "Упражнения, которые явно чередуются (разные варианты жима/тяги/приседа), тоже получают "
    "общий slot. Если неясно — slot=null.\n"
    "4) name — чистое название без весов, повторов, эмодзи, нумерации и слов "
    "«Дополнительно»/«опционально».\n"
    "5) is_base=true только для основных тяжёлых движений (жим лёжа, присед, становая, тяга "
    "в наклоне, подтягивания, брусья) или помеченных как базовые/звездой.\n"
    "6) Не выдумывай упражнений, которых нет в данных. Ничего не пропускай."
)


async def import_exercises_from(text: str | None = None,
                                images: list[tuple[str, str]] | None = None) -> dict:
    """Извлекает программу из текста и/или фото -> {"items": [{block, name, slot, is_base}]}"""
    messages = [{"role": "system", "content": _IMPORT_SYS}]
    prompt = ("Извлеки все упражнения из данных, сохранив разбивку по неделям (если есть) "
              "и по тренировочным блокам.")
    if text:
        prompt += f"\n\nДанные:\n{text[:6000]}"
    if images:
        messages.append(vision_message(prompt, images))
        model = config.model_vision
    else:
        messages.append({"role": "user", "content": prompt})
        model = config.model_fast
    raw = await complete(messages, model, reasoning=config.reasoning_fast,
                         json_mode=True, max_tokens=3000)
    try:
        data = extract_json(raw)
    except Exception:
        return {"items": [], "weeks": []}
    items = []
    for i in (data.get("items") or []):
        if not isinstance(i, dict) or not str(i.get("name") or "").strip():
            continue
        week = i.get("week")
        week = str(week).strip() if week and str(week).strip().lower() not in ("null", "none") else None
        items.append({
            "week": week,
            "category": str(i.get("block") or i.get("muscle") or "Разное").strip(),
            "name": str(i["name"]).strip(),
            "slot": i.get("slot") or None,
            "is_base": bool(i.get("is_base")),
        })
    weeks = list(dict.fromkeys(i["week"] for i in items if i["week"]))
    return {"items": items, "weeks": weeks}
