from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery
from sqlalchemy.ext.asyncio import AsyncSession

import db
import keyboards as kb
from db import AppUser
from middlewares import Approved
from services import export as EX
from services import workout as W

router = Router()


@router.callback_query(F.data == "menu:history", Approved())
async def history(callback: CallbackQuery, session: AsyncSession, user: AppUser, state: FSMContext):
    await state.set_state(None)
    sessions = await db.last_sessions(session, user.id, limit=8)
    if not sessions:
        await callback.answer("Завершённых тренировок пока нет", show_alert=True)
        return
    sessions = list(reversed(sessions))  # последние даты — внизу
    titles = await db.categories_map(session, user.id)
    total = len(await db.all_finished_sessions(session, user.id))
    lines = ["💪 <b>Мои тренировки</b>", ""]
    for ws in sessions:
        wd = W.WEEKDAYS[ws.started_at.weekday()]
        n_sets = await db.session_set_count(session, ws.id)
        lines.append(f"• {ws.started_at.strftime('%d.%m')} {wd} — "
                     f"{titles.get(ws.category, ws.category)} ({n_sets} подх.)")
    lines += ["", f"Показаны последние {len(sessions)} из {total}. "
                  "Нажми на тренировку, чтобы открыть и отредактировать."]
    try:
        await callback.message.edit_text("\n".join(lines), reply_markup=kb.history_kb(sessions, titles))
    except Exception:
        pass
    await callback.answer()


@router.callback_query(F.data == "hist:export", Approved())
async def export_menu(callback: CallbackQuery):
    await callback.message.edit_text(
        "📤 <b>Выгрузка истории</b>\n\nВ каком виде прислать файл?\n\n"
        "📄 <b>Текст</b> — компактный, удобно вставить в чат с нейросетью.\n"
        "🗂 <b>JSON</b> — полная структура для программной обработки.",
        reply_markup=kb.export_format_kb())
    await callback.answer()


@router.callback_query(F.data.startswith("exp:"), Approved())
async def export_send(callback: CallbackQuery, session: AsyncSession, user: AppUser):
    fmt = callback.data.split(":", 1)[1]
    await callback.answer("Готовлю файл…")
    _data, json_text, txt_text = await EX.build_history(session, user.id)
    stamp = db.now().strftime("%Y-%m-%d")
    if fmt in ("txt", "both"):
        await callback.message.answer_document(
            EX.as_file(txt_text, f"workout_history_{stamp}.txt"),
            caption="📄 История тренировок — текстом (для нейросети).")
    if fmt in ("json", "both"):
        await callback.message.answer_document(
            EX.as_file(json_text, f"workout_history_{stamp}.json"),
            caption="🗂 История тренировок — JSON.")
