"""Недельные лимиты на обращения к LLM. Админы не ограничены.
В будущем сюда же ляжет проверка подписки."""
from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession

import db
from config import config
from db import AppUser

LIMITS = {
    "rec": config.limit_rec,
    "import": config.limit_import,
    "freetext": config.limit_freetext,
    "profile": config.limit_profile,
}

TITLES = {
    "rec": "рекомендации",
    "import": "импорт упражнений",
    "freetext": "запись텍텍текстом",
    "profile": "обновление профиля",
}
TITLES["freetext"] = "запись текстом"


async def check(s: AsyncSession, user: AppUser, kind: str) -> tuple[bool, str]:
    """(можно ли, текст-объяснение если нельзя)"""
    limit = LIMITS.get(kind, 0)
    if user.is_admin or not limit:
        return True, ""
    used = await db.llm_uses_since(s, user.id, kind, days=7)
    if used < limit:
        return True, ""
    nxt = await db.next_llm_slot(s, user.id, kind, days=7)
    when = f" Снова будет доступно {nxt.strftime('%d.%m в %H:%M')}." if nxt else ""
    return False, (f"⏳ Лимит исчерпан: {TITLES.get(kind, kind)} — "
                   f"{limit} раз(а) в неделю.{when}")


async def consume(s: AsyncSession, user: AppUser, kind: str) -> None:
    if user.is_admin:
        return
    await db.log_llm_use(s, user.id, kind)
