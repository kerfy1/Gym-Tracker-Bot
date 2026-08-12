from typing import Any, Awaitable, Callable

from aiogram import BaseMiddleware
from aiogram.filters import BaseFilter
from aiogram.types import TelegramObject

import db
from config import config
from db import AppUser


class DbSessionMiddleware(BaseMiddleware):
    async def __call__(self, handler: Callable[[TelegramObject, dict], Awaitable[Any]],
                    event: TelegramObject, data: dict[str, Any]) -> Any:
        async with db.Sessionmaker() as session:
            data["session"] = session
            try:
                result = await handler(event, data)
                await session.commit()
                return result
            except Exception:
                await session.rollback()
                raise


class AuthMiddleware(BaseMiddleware):
    """Загружает/создаёт пользователя, кладёт его в data['user']. Админы — авто-approved."""
    async def __call__(self, handler, event, data):
        tg_user = getattr(event, "from_user", None)
        if tg_user is None:
            return await handler(event, data)
        session = data["session"]
        user = await db.get_or_create_user(
            session, tg_user.id, is_admin=tg_user.id in config.admin_ids,
            username=tg_user.username, full_name=tg_user.full_name)
        # истёк срок триал-доступа -> снимаем доступ
        if user.status == "approved" and not user.is_admin and db.access_expired(user):
            user.status = "pending"
            user.access_until = None
        data["user"] = user
        return await handler(event, data)


class Approved(BaseFilter):
    """Фильтр по статусу доступа. Пользователь инжектится из middleware."""
    def __init__(self, approved: bool = True):
        self.approved = approved

    async def __call__(self, event: TelegramObject, user: AppUser) -> bool:
        return (user.status == "approved") == self.approved


class IsAdmin(BaseFilter):
    async def __call__(self, event: TelegramObject, user: AppUser) -> bool:
        return bool(user.is_admin)
