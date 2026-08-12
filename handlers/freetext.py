from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message
from sqlalchemy.ext.asyncio import AsyncSession

import db
import keyboards as kb
from db import AppUser
from handlers.common import show_home
from handlers.workout import _send_picker
from middlewares import Approved
from services import ai
from services import limits
from services import workout as W
from states import Free

router = Router()


@router.callback_query(F.data == "menu:free", Approved())
async def free_entry(callback: CallbackQuery, session: AsyncSession, user: AppUser, state: FSMContext):
    ok, msg = await limits.check(session, user, "freetext")
    if not ok:
        await callback.answer(msg, show_alert=True)
        return
    active = await db.get_active_session(session, user.id)
    if active:
        cat = await db.category_title(session, user.id, active.category)
        await state.set_state(Free.input)
        # сообщение редактируем на месте и запоминаем id — чтобы убрать его при выходе
        try:
            await callback.message.edit_text(
                f"📝 Пришли всю тренировку (<b>{cat}</b>) одним сообщением — разберу сам.\n\n"
                "Пример: <i>жим лёжа 80 на 8 три подхода, потом наклонный гантели 30х10х3, "
                "разводки 14 по 12 три раза</i>", reply_markup=kb.freetext_kb())
        except Exception:
            pass
        await state.update_data(category=active.category,
                                free_mid=callback.message.message_id,
                                free_chat=callback.message.chat.id)
    else:
        cats = await db.list_categories(session, user.id)
        try:
            await callback.message.edit_text("Для какой группы записать тренировку?",
                                             reply_markup=kb.categories_kb("catf", cats))
        except Exception:
            pass
    await callback.answer()


@router.callback_query(Free.input, F.data == "free:cancel", Approved())
async def free_back(callback: CallbackQuery, session: AsyncSession, user: AppUser, state: FSMContext):
    """Выход из режима текста: сообщение не висит зря."""
    await state.set_state(None)
    active = await db.get_active_session(session, user.id)
    if active:
        await _send_picker(callback, session, user, active.category, state, edit=True)
    else:
        await show_home(callback, session, user, state)
    await callback.answer()


@router.callback_query(F.data.startswith("catf:"), Approved())
async def free_pick_cat(callback: CallbackQuery, session: AsyncSession, user: AppUser, state: FSMContext):
    key = callback.data.split(":", 1)[1]
    active = await db.get_active_session(session, user.id)
    if not active:
        active = await db.start_session(session, user.id, key)
    await state.set_state(Free.input)
    cat = await db.category_title(session, user.id, active.category)
    try:
        await callback.message.edit_text(
            f"📝 Пришли всю тренировку (<b>{cat}</b>) одним сообщением — разберу сам.",
            reply_markup=kb.freetext_kb())
    except Exception:
        pass
    await state.update_data(category=active.category,
                            free_mid=callback.message.message_id,
                            free_chat=callback.message.chat.id)
    await callback.answer()


@router.message(Free.input, F.text)
async def free_parse(message: Message, session: AsyncSession, user: AppUser, state: FSMContext):
    data = await state.get_data()
    ok, msg = await limits.check(session, user, "freetext")
    if not ok:
        await message.answer(msg)
        await state.set_state(None)
        return
    try:
        await message.bot.delete_message(message.chat.id, data.get("free_mid"))
    except Exception:
        pass
    category = data.get("category") or await db.default_category(session, user.id)
    exercises = await db.list_exercises(session, user.id, category)
    # добавляем упражнения остальных групп: в сплите можно «добить» другую группу,
    # список названий короткий, так что на токенах это почти не сказывается
    seen = {e.id for e in exercises}
    for c in await db.list_categories(session, user.id):
        if c.key == category:
            continue
        for e in await db.list_exercises(session, user.id, c.key):
            if e.id not in seen:
                exercises.append(e)
                seen.add(e.id)
    by_id = {e.id: e for e in exercises}

    await message.answer("⏳ Разбираю…")
    try:
        parsed = await ai.parse_freetext(message.text, exercises)
        await limits.consume(session, user, "freetext")
    except Exception:
        await message.answer("Не получилось разобрать 😕 Попробуй переформулировать или введи по кнопкам.")
        return

    items, preview, warnings = [], [], []
    for it in parsed.get("items", []):
        ex_id = it.get("id")
        ex = by_id.get(ex_id) if ex_id else None
        name = ex.name if ex else (it.get("name") or "Без названия")
        slot = ex.slot if ex else None
        pairs = [(sd.get("weight"), sd.get("reps")) for sd in it.get("sets", []) or []]
        if not pairs:
            warnings.append(f"«{name}» — не понял подходы")
            continue
        items.append({"ex_id": ex.id if ex else None, "name": name, "slot": slot,
                    "pairs": [[x[0], x[1], (x[2] if len(x) > 2 else None)] for x in pairs],
                    "is_new": ex is None})
        tag = " 🆕" if ex is None else ""
        preview.append(f"• {name}{tag}: {W.fmt_sets(pairs)}")

    if not items:
        await message.answer("Не нашёл упражнений в тексте. Попробуй ещё раз.")
        return

    await state.update_data(parsed_items=items)
    await state.set_state(Free.confirm)
    text = "Проверь, всё верно?\n\n" + "\n".join(preview)
    if parsed.get("note"):
        text += f"\n\nℹ️ {parsed['note']}"
    if warnings:
        text += "\n\n⚠️ " + "; ".join(warnings)
    await message.answer(text, reply_markup=kb.confirm_kb())


@router.callback_query(Free.confirm, F.data == "free:confirm")
async def free_confirm(callback: CallbackQuery, session: AsyncSession, user: AppUser, state: FSMContext):
    data = await state.get_data()
    items = data.get("parsed_items", [])
    active = await db.get_active_session(session, user.id)
    if not active:
        cat = data.get("category") or await db.default_category(session, user.id)
        active = await db.start_session(session, user.id, cat)
    for it in items:
        ex_id = it["ex_id"]
        if it["is_new"]:
            ex = await db.add_custom_exercise(session, user.id, active.category, it["name"])
            ex_id = ex.id
        pairs = [(p[0], p[1], p[2] if len(p) > 2 else None) for p in it["pairs"]]
        await db.add_sets(session, active.id, ex_id, it["name"], it.get("slot"), pairs)
    await callback.message.edit_text(f"✅ Записал {len(items)} упражнений.")
    await _send_picker(callback, session, user, active.category, state)
    await callback.answer("Готово")


@router.callback_query(Free.confirm, F.data == "free:cancel")
async def free_cancel(callback: CallbackQuery, session: AsyncSession, user: AppUser, state: FSMContext):
    data = await state.get_data()
    await state.set_state(Free.input)
    await state.update_data(category=data.get("category") or await db.default_category(session, user.id))
    await callback.message.edit_text("Ок, пришли текст заново одним сообщением.")
    await callback.answer()
