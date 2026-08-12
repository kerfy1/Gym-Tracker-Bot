import asyncio
import logging

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import BotCommand

import db
from config import config
from handlers import (admin, exmgr, fallback, freetext, history, menu, profile,
                      start, workout)
from middlewares import AuthMiddleware, DbSessionMiddleware
from services import workout as W

AUTO_FINISH_MINUTES = config.auto_finish_minutes   # по умолчанию 3 часа (AUTO_FINISH_MINUTES в .env)
AUTO_FINISH_POLL_SEC = 300     # проверять каждые 5 минут

logging.basicConfig(level=logging.INFO,
                    format="%(asctime)s %(levelname)s %(name)s %(message)s")


async def auto_finish_loop(bot: Bot) -> None:
    """Периодически завершает «зависшие» тренировки и уведомляет пользователя."""
    while True:
        await asyncio.sleep(AUTO_FINISH_POLL_SEC)
        try:
            async with db.Sessionmaker() as s:
                stale = await db.stale_active_sessions(s, AUTO_FINISH_MINUTES)
                for ws in stale:
                    if await db.session_set_count(s, ws.id) == 0:
                        await db.delete_session(s, ws.id)  # пустую не сохраняем и не уведомляем
                        await s.commit()
                        continue
                    summary = await W.session_summary(s, ws.id)
                    uid, cat = ws.user_id, ws.category
                    await db.finish_session(s, ws)
                    await s.commit()
                    title = await db.category_title(s, uid, cat)
                    try:
                        await bot.send_message(
                            uid,
                            f"⏱ Тренировка <b>{title}</b> автоматически завершена "
                            f"(прошло больше {AUTO_FINISH_MINUTES // 60} ч с начала). "
                            f"Результаты сохранены.\n\n{summary}\n\n"
                            "💬 Добавить комментарий можно в «💪 Мои тренировки».")
                    except Exception:
                        pass
        except Exception:
            logging.exception("auto_finish_loop error")


async def set_commands(bot: Bot) -> None:
    await bot.set_my_commands([
        BotCommand(command="start", description="Старт / доступ"),
        BotCommand(command="menu", description="Главное меню"),
        BotCommand(command="help", description="Как пользоваться"),
        BotCommand(command="admin", description="Админ-панель"),
    ])


async def main() -> None:
    if not config.bot_token:
        raise SystemExit("BOT_TOKEN не задан в .env")

    await db.init_db()

    bot = Bot(token=config.bot_token, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
    dp = Dispatcher(storage=MemoryStorage())

    # middlewares (outer -> до фильтров, чтобы фильтр Approved видел user)
    session_mw, auth_mw = DbSessionMiddleware(), AuthMiddleware()
    for observer in (dp.message, dp.callback_query):
        observer.outer_middleware(session_mw)
        observer.outer_middleware(auth_mw)

    # routers (порядок важен: state-хендлеры раньше fallback)
    dp.include_router(admin.router)
    dp.include_router(start.router)
    dp.include_router(menu.router)
    dp.include_router(workout.router)
    dp.include_router(exmgr.router)
    dp.include_router(history.router)
    dp.include_router(freetext.router)
    dp.include_router(profile.router)
    dp.include_router(fallback.router)

    await set_commands(bot)
    asyncio.create_task(auto_finish_loop(bot))
    logging.info("Bot started")
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
