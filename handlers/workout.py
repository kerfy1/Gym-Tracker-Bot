from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, InlineKeyboardButton, Message
from aiogram.utils.keyboard import InlineKeyboardBuilder
from sqlalchemy.ext.asyncio import AsyncSession

import db
import keyboards as kb
from db import AppUser
from handlers.common import show_home
from middlewares import Approved
from services import workout as W
from states import Comment, Sets, SetEdit

router = Router()


# --------------------------------------------------------------------------
# Вспомогательные утилиты (чистка чата / редактирование)
# --------------------------------------------------------------------------
async def _safe_delete(bot, chat_id, mid):
    try:
        await bot.delete_message(chat_id, mid)
    except Exception:
        pass


async def _safe_edit(bot, chat_id, mid, text, markup=None):
    try:
        await bot.edit_message_text(text, chat_id=chat_id, message_id=mid, reply_markup=markup)
    except Exception:
        pass


async def _preset_of_category(session, uid, key):
    """Пресет, которому принадлежит блок (чтобы «Добить» показывал соседние блоки)."""
    from sqlalchemy import select
    c = await session.scalar(select(db.Category).where(
        db.Category.user_id == uid, db.Category.key == key))
    return c.preset_id if c else None


async def _picker_content(session, user, category, is_extra: bool = False):
    exercises = await db.list_exercises(session, user.id, category)
    title = await db.category_title(session, user.id, category)
    if is_extra:
        text = f"🦾 Добиваем: <b>{title}</b>\n\nУпражнения запишутся в текущую тренировку."
    else:
        text = f"Выбери упражнение — <b>{title}</b>:"
    pid = await _preset_of_category(session, user.id, category)
    allow_extra = len(await db.list_categories(session, user.id, preset_id=pid)) > 1
    markup = kb.exercises_kb(exercises, category, allow_extra=allow_extra, is_extra=is_extra)
    return text, markup


async def _send_picker(event, session, user, category, state, edit=False, is_extra=False):
    await state.clear()
    text, markup = await _picker_content(session, user, category, is_extra=is_extra)
    if isinstance(event, CallbackQuery) and edit:
        await event.message.edit_text(text, reply_markup=markup)
    elif isinstance(event, CallbackQuery):
        await event.message.answer(text, reply_markup=markup)
    else:
        await event.answer(text, reply_markup=markup)


# --------------------------------------------------------------------------
# Старт тренировки
# --------------------------------------------------------------------------
@router.callback_query(F.data == "menu:start", Approved())
async def choose_category(callback: CallbackQuery, session: AsyncSession, user: AppUser,
                          state: FSMContext):
    active = await db.get_active_session(session, user.id)
    if active:
        cat = await db.category_title(session, user.id, active.category)
        await callback.message.edit_text(
            f"▶️ У тебя уже идёт тренировка: <b>{cat}</b>.\nПродолжить её или сначала закончить?",
            reply_markup=_resume_or_finish_kb())
        await callback.answer()
        return
    # если активных пресетов несколько — сначала спрашиваем, по какому тренируемся
    presets = await db.active_presets(session, user.id)
    if len(presets) > 1:
        await callback.message.edit_text(
            "🗂 По какой программе тренируемся сегодня?",
            reply_markup=kb.choose_preset_kb(presets))
        await callback.answer()
        return
    pid = presets[0].id if presets else None
    cats = await db.list_categories(session, user.id, preset_id=pid)
    await state.update_data(sel_preset=pid)
    await callback.message.edit_text("Какую группу тренируем сегодня?",
                                     reply_markup=kb.categories_kb("cat", cats))
    await callback.answer()


@router.callback_query(F.data.startswith("usepset:"), Approved())
async def choose_preset(callback: CallbackQuery, session: AsyncSession, user: AppUser,
                        state: FSMContext):
    """Выбран пресет на эту тренировку — показываем его блоки."""
    pid = int(callback.data.split(":", 1)[1])
    p = await session.get(db.Preset, pid)
    if not p or p.user_id != user.id:
        await callback.answer("Программа не найдена", show_alert=True)
        return
    await state.update_data(sel_preset=pid)
    cats = await db.list_categories(session, user.id, preset_id=pid)
    try:
        await callback.message.edit_text(
            f"🗂 <b>{p.name}</b>\n\nКакую группу тренируем сегодня?",
            reply_markup=kb.categories_kb("cat", cats))
    except Exception:
        pass
    await callback.answer()


def _resume_or_finish_kb():
    from aiogram.utils.keyboard import InlineKeyboardBuilder
    b = InlineKeyboardBuilder()
    b.button(text="▶️ Продолжить", callback_data="sess:resume")
    b.button(text="✅ Закончить", callback_data="sess:finish")
    b.button(text="⬅️ Меню", callback_data="menu:home")
    b.adjust(2, 1)
    return b.as_markup()


@router.callback_query(F.data.startswith("cat:"), Approved())
async def start_category(callback: CallbackQuery, session: AsyncSession, user: AppUser, state: FSMContext):
    key = callback.data.split(":", 1)[1]
    active = await db.get_active_session(session, user.id)
    if active and active.category != key:
        await callback.answer("Сначала заверши текущую тренировку", show_alert=True)
        return
    if not active:
        active = await db.start_session(session, user.id, key)

    reminder = await W.previous_reminder(session, user.id, key, exclude_id=active.id)
    hint = await W.rotation_hint(session, user.id, key)
    title = await db.category_title(session, user.id, key)
    header = f"🏋️ Тренировка: <b>{title}</b>\n\n{reminder}"
    if hint:
        header += "\n\n" + hint
    await callback.message.edit_text(header)
    await _send_picker(callback, session, user, key, state)
    await callback.answer()


@router.callback_query(F.data == "sess:resume", Approved())
async def resume(callback: CallbackQuery, session: AsyncSession, user: AppUser, state: FSMContext):
    active = await db.get_active_session(session, user.id)
    if not active:
        await callback.answer("Активной тренировки нет", show_alert=True)
        await show_home(callback, session, user, state)
        return
    await _send_picker(callback, session, user, active.category, state, edit=True)
    await callback.answer()


@router.callback_query(F.data == "sess:extra", Approved())
async def extra_choose(callback: CallbackQuery, session: AsyncSession, user: AppUser, state: FSMContext):
    """«Добить другую группу»: доп. упражнения из другой группы в ту же тренировку."""
    active = await db.get_active_session(session, user.id)
    if not active:
        await callback.answer("Тренировка не начата", show_alert=True)
        return
    pid = await _preset_of_category(session, user.id, active.category)
    cats = [c for c in await db.list_categories(session, user.id, preset_id=pid)
            if c.key != active.category]
    if not cats:
        await callback.answer("Других групп пока нет", show_alert=True)
        return
    b = InlineKeyboardBuilder()
    for c in cats:
        b.button(text=c.title, callback_data=f"extra:{c.key}")
    b.adjust(2)
    b.row(InlineKeyboardButton(text="⬅️ К тренировке", callback_data="sess:resume"))
    try:
        await callback.message.edit_text(
            "🦾 <b>Добить другую группу</b>\n\nВыбери, что хочешь доработать сегодня — "
            "упражнения запишутся в текущую тренировку.", reply_markup=b.as_markup())
    except Exception:
        pass
    await callback.answer()


@router.callback_query(F.data.startswith("extra:"), Approved())
async def extra_open(callback: CallbackQuery, session: AsyncSession, user: AppUser, state: FSMContext):
    key = callback.data.split(":", 1)[1]
    active = await db.get_active_session(session, user.id)
    if not active:
        await callback.answer("Тренировка не начата", show_alert=True)
        return
    await _send_picker(callback, session, user, key, state, edit=True, is_extra=True)
    await callback.answer()


# --------------------------------------------------------------------------
# Выбор упражнения -> активное упражнение (подходы вводятся подряд)
# --------------------------------------------------------------------------
@router.callback_query(F.data.startswith("ex:"), Approved())
async def pick_exercise(callback: CallbackQuery, session: AsyncSession, user: AppUser, state: FSMContext):
    active = await db.get_active_session(session, user.id)
    if not active:
        await callback.answer("Тренировка не начата", show_alert=True)
        return
    ex_id = int(callback.data.split(":", 1)[1])
    ex = await db.get_exercise(session, ex_id)
    if not ex:
        await callback.answer("Упражнение не найдено", show_alert=True)
        return
    prev_block = await W.last_result_block(session, user.id, ex.name, exclude_session_id=active.id)
    cur = await db.exercise_current_pairs(session, active.id, ex.name)
    await state.set_state(Sets.waiting)
    await state.update_data(ex_id=ex.id, ex_name=ex.name, slot=ex.slot, category=active.category,
                            prompt_mid=callback.message.message_id, prompt_chat=callback.message.chat.id,
                            prev_block=prev_block, target_sid=None, replace=False, replaced=False)
    await callback.message.edit_text(W.prompt_text(ex.name, prev_block, cur), reply_markup=kb.active_ex_kb())
    await callback.answer()


@router.message(Sets.waiting, F.text)
async def enter_sets(message: Message, session: AsyncSession, user: AppUser, state: FSMContext):
    data = await state.get_data()
    bot, chat = message.bot, message.chat.id
    await _safe_delete(bot, chat, message.message_id)  # убираем ввод, чтобы не засорять чат
    pairs = W.parse_sets(message.text)

    # --- режим правки конкретной (в т.ч. завершённой) тренировки ---
    target_sid = data.get("target_sid")
    if target_sid:
        if not pairs:
            return
        if data.get("replace") and not data.get("replaced"):
            await db.delete_sets_by_name(session, target_sid, data["ex_name"])
            await state.update_data(replaced=True)
        await db.add_sets(session, target_sid, data.get("ex_id"), data["ex_name"], data.get("slot"), pairs)
        await _render_log(bot, chat, data.get("log_mid"), session, user, state,
                          target_sid, bool(data.get("log_active")))
        return

    # --- обычный режим: упражнение остаётся активным ---
    active = await db.get_active_session(session, user.id)
    if not active:
        await _safe_edit(bot, chat, data.get("prompt_mid"), "Тренировка не активна. /menu")
        await state.clear()
        return
    name = data["ex_name"]
    prev_block = data.get("prev_block", "")
    if not pairs:
        cur = await db.exercise_current_pairs(session, active.id, name)
        warn = "⚠️ Не понял формат (пример: 80x8 или 80 8, 75 10)\n\n"
        await _safe_edit(bot, chat, data.get("prompt_mid"),
                         warn + W.prompt_text(name, prev_block, cur), kb.active_ex_kb())
        return
    await db.add_sets(session, active.id, data.get("ex_id"), name, data.get("slot"), pairs)
    cur = await db.exercise_current_pairs(session, active.id, name)
    await _safe_edit(bot, chat, data.get("prompt_mid"),
                     W.prompt_text(name, prev_block, cur), kb.active_ex_kb())


@router.callback_query(F.data == "sess:editlast", Approved())
async def edit_last_set(callback: CallbackQuery, session: AsyncSession, user: AppUser, state: FSMContext):
    data = await state.get_data()
    name = data.get("ex_name")
    active = await db.get_active_session(session, user.id)
    if not active or not name:
        await callback.answer("Нет активного упражнения", show_alert=True)
        return
    removed = await db.delete_last_set_of_exercise(session, active.id, name)
    cur = await db.exercise_current_pairs(session, active.id, name)
    prev_block = data.get("prev_block", "")
    await state.set_state(Sets.waiting)
    try:
        await callback.message.edit_text(W.prompt_text(name, prev_block, cur),
                                         reply_markup=kb.active_ex_kb())
    except Exception:
        pass
    await callback.answer("Последний подход убран — введи заново" if removed
                          else "Пока нечего изменять")


# --------------------------------------------------------------------------
# Просмотр и правки записанного (лог)
# --------------------------------------------------------------------------
async def _log_content(session, sid, is_active):
    ws = await session.get(db.WorkoutSession, sid)
    groups = await db.session_exercise_groups(session, sid)
    title = await db.category_title(session, ws.user_id, ws.category) if ws else "Тренировка"
    date = ws.started_at.strftime("%d.%m") if ws else None
    comment = await db.comments_text(session, sid) if ws else None
    text = W.edit_view_text(groups, title, date, comment)
    markup = kb.log_edit_kb(groups, is_active)
    return ws, groups, text, markup


async def _store_log_state(state, session, sid, is_active, mid, chat, ws, groups):
    await state.set_state(None)
    await state.update_data(log_sid=sid, log_active=is_active, log_mid=mid, log_chat=chat,
                            log_names=[g["name"] for g in groups],
                            log_slots=[g["slot"] for g in groups],
                            log_exids=[g["exercise_id"] for g in groups],
                            log_cat=ws.category if ws else None,
                            target_sid=None, replace=False, replaced=False,
                            ex_id=None, ex_name=None, slot=None)


async def _render_log(bot, chat, mid, session, user, state, sid, is_active):
    ws, groups, text, markup = await _log_content(session, sid, is_active)
    await _store_log_state(state, session, sid, is_active, mid, chat, ws, groups)
    await _safe_edit(bot, chat, mid, text, markup)


async def _open_log(callback, session, user, state, sid, is_active):
    ws, groups, text, markup = await _log_content(session, sid, is_active)
    await _store_log_state(state, session, sid, is_active,
                           callback.message.message_id, callback.message.chat.id, ws, groups)
    try:
        await callback.message.edit_text(text, reply_markup=markup)
    except Exception:
        pass


@router.callback_query(F.data == "sess:log", Approved())
async def show_log(callback: CallbackQuery, session: AsyncSession, user: AppUser, state: FSMContext):
    active = await db.get_active_session(session, user.id)
    if not active:
        await callback.answer("Активной тренировки нет", show_alert=True)
        return
    await _open_log(callback, session, user, state, active.id, True)
    await callback.answer()


@router.callback_query(F.data == "menu:last", Approved())
async def show_last(callback: CallbackQuery, session: AsyncSession, user: AppUser, state: FSMContext):
    last = await db.last_finished_session_any(session, user.id)
    if not last:
        await callback.answer("Завершённых тренировок пока нет", show_alert=True)
        return
    await _open_log(callback, session, user, state, last.id, False)
    await callback.answer()


@router.callback_query(F.data.regexp(r"^hist:\d+$"), Approved())
async def open_from_history(callback: CallbackQuery, session: AsyncSession, user: AppUser, state: FSMContext):
    sid = int(callback.data.split(":", 1)[1])
    ws = await session.get(db.WorkoutSession, sid)
    if not ws or ws.user_id != user.id:
        await callback.answer("Тренировка не найдена", show_alert=True)
        return
    await _open_log(callback, session, user, state, sid, ws.status == "active")
    await callback.answer()


@router.callback_query(F.data == "log:back", Approved())
async def log_back(callback: CallbackQuery, session: AsyncSession, user: AppUser, state: FSMContext):
    data = await state.get_data()
    sid = data.get("log_sid")
    if sid is None:
        await show_home(callback, session, user, state)
        await callback.answer()
        return
    await _open_log(callback, session, user, state, sid, bool(data.get("log_active")))
    await callback.answer()


# ---- удаление упражнения из лога (с подтверждением) ----
@router.callback_query(F.data.startswith("logdel:"), Approved())
async def log_delete_ask(callback: CallbackQuery, state: FSMContext):
    idx = int(callback.data.split(":", 1)[1])
    data = await state.get_data()
    names = data.get("log_names") or []
    if idx >= len(names):
        await callback.answer("Список устарел, открой заново", show_alert=True)
        return
    await callback.message.edit_text(
        f"🗑 Удалить упражнение <b>{names[idx]}</b> из тренировки?",
        reply_markup=kb.confirm_kb2(f"logdelc:{idx}", "log:back"))
    await callback.answer()


@router.callback_query(F.data.startswith("logdelc:"), Approved())
async def log_delete_do(callback: CallbackQuery, session: AsyncSession, user: AppUser, state: FSMContext):
    idx = int(callback.data.split(":", 1)[1])
    data = await state.get_data()
    names, sid = data.get("log_names") or [], data.get("log_sid")
    if sid is None or idx >= len(names):
        await callback.answer("Список устарел", show_alert=True)
        return
    await db.delete_sets_by_name(session, sid, names[idx])
    await callback.answer("Удалено")
    await _open_log(callback, session, user, state, sid, bool(data.get("log_active")))


# ---- отмена последнего подхода (с подтверждением) ----
@router.callback_query(F.data == "logundo", Approved())
async def log_undo_ask(callback: CallbackQuery, state: FSMContext):
    await callback.message.edit_text(
        "↩️ Отменить последний записанный подход?",
        reply_markup=kb.confirm_kb2("logundoc", "log:back"))
    await callback.answer()


@router.callback_query(F.data == "logundoc", Approved())
async def log_undo_do(callback: CallbackQuery, session: AsyncSession, user: AppUser, state: FSMContext):
    data = await state.get_data()
    sid = data.get("log_sid")
    if sid is None:
        await callback.answer("Список устарел", show_alert=True)
        return
    removed = await db.delete_last_set(session, sid)
    await callback.answer(f"Отменено: {removed}" if removed else "Нечего отменять")
    await _open_log(callback, session, user, state, sid, bool(data.get("log_active")))


# ---- удалить всю тренировку (с подтверждением) ----
@router.callback_query(F.data == "logdelall", Approved())
async def log_delall_ask(callback: CallbackQuery, state: FSMContext):
    await callback.message.edit_text(
        "🗑 Удалить <b>всю</b> тренировку целиком? Это необратимо.",
        reply_markup=kb.confirm_kb2("logdelallc", "log:back", yes_text="🗑 Удалить всё"))
    await callback.answer()


@router.callback_query(F.data == "logdelallc", Approved())
async def log_delall_do(callback: CallbackQuery, session: AsyncSession, user: AppUser, state: FSMContext):
    data = await state.get_data()
    sid = data.get("log_sid")
    if sid is None:
        await callback.answer("Список устарел", show_alert=True)
        return
    await db.delete_session(session, sid)
    await callback.answer("Тренировка удалена")
    await show_home(callback, session, user, state)


# ---- правка упражнения: ввод заново (без удаления до подтверждения вводом) ----
@router.callback_query(F.data.startswith("logedit:"), Approved())
async def log_edit(callback: CallbackQuery, session: AsyncSession, user: AppUser, state: FSMContext):
    """Открыть пер-подходный редактор упражнения."""
    idx = int(callback.data.split(":", 1)[1])
    data = await state.get_data()
    names, sid = data.get("log_names") or [], data.get("log_sid")
    if sid is None or idx >= len(names):
        await callback.answer("Список устарел, открой заново", show_alert=True)
        return
    await _render_sets_editor(callback.bot, callback.message.chat.id,
                              callback.message.message_id, session, state, sid,
                              names[idx], bool(data.get("log_active")))
    await callback.answer()


async def _render_sets_editor(bot, chat, mid, session, state, sid, name, is_active):
    sets = await db.exercise_sets_list(session, sid, name)
    lines = [f"✏️ <b>{name}</b>", ""]
    for i, st in enumerate(sets, start=1):
        lines.append(f"#{i}: {W.fmt_sets([(st.weight, st.reps)])}")
    if not sets:
        lines.append("Подходов нет — добавь новый.")
    lines.append("\nНажми на подход, чтобы изменить, 🗑 — удалить.")
    await state.set_state(None)
    await state.update_data(se_sid=sid, se_name=name, se_mid=mid, se_active=is_active,
                            se_ids=[st.id for st in sets])
    await _safe_edit(bot, chat, mid, "\n".join(lines), kb.sets_editor_kb(sets, is_active))


@router.callback_query(F.data.startswith("setedit:"), Approved())
async def set_edit_start(callback: CallbackQuery, session: AsyncSession, user: AppUser, state: FSMContext):
    set_id = int(callback.data.split(":", 1)[1])
    st = await db.get_set(session, set_id)
    if not st:
        await callback.answer("Подход не найден", show_alert=True)
        return
    await state.set_state(SetEdit.one)
    await state.update_data(se_edit_id=set_id, se_mid=callback.message.message_id,
                            se_chat=callback.message.chat.id)
    await callback.message.edit_text(
        f"✏️ Текущий подход: <b>{W.fmt_sets([(st.weight, st.reps)])}</b>\n\n"
        "Пришли новое значение одним сообщением:\n"
        "<code>50х8 · 50/8 · 50:8 · 50-8</code>",
        reply_markup=kb.back_only_kb("se:back"))
    await callback.answer()


@router.message(SetEdit.one, F.text)
async def set_edit_save(message: Message, session: AsyncSession, user: AppUser, state: FSMContext):
    data = await state.get_data()
    bot, chat = message.bot, message.chat.id
    await _safe_delete(bot, chat, message.message_id)
    pairs = W.parse_sets(message.text)
    if pairs:
        first = pairs[0]
        note = first[2] if len(first) > 2 else None
        await db.update_set(session, data.get("se_edit_id"), first[0], first[1], note)
    await state.set_state(None)
    await _render_sets_editor(bot, chat, data.get("se_mid"), session, state,
                              data.get("se_sid"), data.get("se_name"), bool(data.get("se_active")))


@router.callback_query(F.data == "se:back", Approved())
async def set_edit_back(callback: CallbackQuery, session: AsyncSession, user: AppUser, state: FSMContext):
    data = await state.get_data()
    await state.set_state(None)
    await _render_sets_editor(callback.bot, callback.message.chat.id, callback.message.message_id,
                              session, state, data.get("se_sid"), data.get("se_name"),
                              bool(data.get("se_active")))
    await callback.answer()


@router.callback_query(F.data.startswith("setdel:"), Approved())
async def set_delete(callback: CallbackQuery, session: AsyncSession, user: AppUser, state: FSMContext):
    set_id = int(callback.data.split(":", 1)[1])
    data = await state.get_data()
    await db.delete_set(session, set_id)
    await _render_sets_editor(callback.bot, callback.message.chat.id, callback.message.message_id,
                              session, state, data.get("se_sid"), data.get("se_name"),
                              bool(data.get("se_active")))
    await callback.answer("Удалено")


@router.callback_query(F.data == "setadd", Approved())
async def set_add_start(callback: CallbackQuery, state: FSMContext):
    data = await state.get_data()
    if data.get("se_sid") is None:
        await callback.answer("Открой упражнение заново", show_alert=True)
        return
    await state.set_state(SetEdit.add)
    await state.update_data(se_mid=callback.message.message_id, se_chat=callback.message.chat.id)
    await callback.message.edit_text(
        "➕ Пришли новый подход:\n<code>50х8 · 50/8 · 50:8 · 50-8</code>",
        reply_markup=kb.back_only_kb("se:back"))
    await callback.answer()


@router.message(SetEdit.add, F.text)
async def set_add_save(message: Message, session: AsyncSession, user: AppUser, state: FSMContext):
    data = await state.get_data()
    bot, chat = message.bot, message.chat.id
    await _safe_delete(bot, chat, message.message_id)
    pairs = W.parse_sets(message.text)
    sid, name = data.get("se_sid"), data.get("se_name")
    if pairs and sid:
        ex_id = None
        slot = None
        for g in await db.session_exercise_groups(session, sid):
            if g["name"] == name:
                ex_id, slot = g["exercise_id"], g["slot"]
                break
        await db.add_sets(session, sid, ex_id, name, slot, pairs)
    await state.set_state(None)
    await _render_sets_editor(bot, chat, data.get("se_mid"), session, state,
                              sid, name, bool(data.get("se_active")))


# ---- редактор комментариев (в «Записано / правки») ----
async def _render_comments(callback, session, state, sid):
    comments = await db.list_session_comments(session, sid)
    if comments:
        lines = ["💬 <b>Комментарии тренировки</b>", ""]
        for c in comments:
            lines.append(f"<b>{c.created_at.strftime('%d.%m %H:%M')}</b>\n{c.text}\n")
        lines.append("✏️ — изменить, 🗑 — удалить.")
    else:
        lines = ["💬 <b>Комментарии тренировки</b>", "", "Пока пусто."]
    await state.update_data(cmt_log_sid=sid)
    try:
        await callback.message.edit_text("\n".join(lines), reply_markup=kb.comments_kb(comments))
    except Exception:
        pass


@router.callback_query(F.data == "log:comment", Approved())
async def log_comments(callback: CallbackQuery, session: AsyncSession, user: AppUser, state: FSMContext):
    data = await state.get_data()
    sid = data.get("log_sid")
    if sid is None:
        await callback.answer("Список устарел", show_alert=True)
        return
    await state.set_state(None)
    await _render_comments(callback, session, state, sid)
    await callback.answer()


@router.callback_query(F.data == "cadd", Approved())
async def comment_add_start(callback: CallbackQuery, state: FSMContext):
    data = await state.get_data()
    sid = data.get("cmt_log_sid") or data.get("log_sid")
    if sid is None:
        await callback.answer("Открой тренировку заново", show_alert=True)
        return
    await state.set_state(Comment.text)
    await state.update_data(cmt_sid=sid, cmt_return="comments",
                            cmt_mid=callback.message.message_id, cmt_chat=callback.message.chat.id)
    try:
        await callback.message.edit_text(
            "💬 Напиши новый комментарий (добавится к остальным по времени):",
            reply_markup=kb.skip_kb("cmt:skip"))
    except Exception:
        pass
    await callback.answer()


@router.callback_query(F.data.startswith("cedit:"), Approved())
async def comment_edit_start(callback: CallbackQuery, session: AsyncSession, user: AppUser, state: FSMContext):
    cid = int(callback.data.split(":", 1)[1])
    c = await db.get_comment(session, cid)
    if not c:
        await callback.answer("Комментарий не найден", show_alert=True)
        return
    await state.set_state(Comment.edit)
    await state.update_data(cmt_edit_id=cid, cmt_mid=callback.message.message_id,
                            cmt_chat=callback.message.chat.id)
    # старый текст отдельным сообщением: его можно скопировать в один тап и отредактировать
    old = await callback.message.answer(
        f"<code>{c.text}</code>\n\n👆 Нажми на текст, чтобы скопировать, "
        "поправь и пришли новый вариант сообщением.")
    await state.update_data(cmt_old_mid=old.message_id)
    try:
        await callback.message.edit_text(
            f"✏️ <b>Изменяю комментарий</b> от {c.created_at.strftime('%d.%m %H:%M')}\n\n"
            "Пришли новый текст сообщением (время создания сохранится).",
            reply_markup=kb.comment_edit_kb(cid))
    except Exception:
        pass
    await callback.answer()


@router.message(Comment.edit, F.text)
async def comment_edit_save(message: Message, session: AsyncSession, user: AppUser, state: FSMContext):
    data = await state.get_data()
    bot, chat = message.bot, message.chat.id
    await _safe_delete(bot, chat, message.message_id)
    await _safe_delete(bot, chat, data.get("cmt_old_mid"))
    await db.update_comment(session, data.get("cmt_edit_id"), message.text)
    await state.set_state(None)
    sid = data.get("cmt_log_sid") or data.get("log_sid")
    comments = await db.list_session_comments(session, sid)
    lines = ["💬 <b>Комментарии тренировки</b>", "", "✅ Изменено.", ""]
    for c in comments:
        lines.append(f"<b>{c.created_at.strftime('%d.%m %H:%M')}</b>\n{c.text}\n")
    await _safe_edit(bot, chat, data.get("cmt_mid"), "\n".join(lines), kb.comments_kb(comments))


@router.callback_query(F.data.startswith("cdelq:"), Approved())
async def comment_del_ask(callback: CallbackQuery, session: AsyncSession, user: AppUser):
    cid = int(callback.data.split(":", 1)[1])
    c = await db.get_comment(session, cid)
    if not c:
        await callback.answer("Не найдено", show_alert=True)
        return
    try:
        await callback.message.edit_text(
            f"🗑 Удалить комментарий от {c.created_at.strftime('%d.%m %H:%M')}?\n\n{c.text}",
            reply_markup=kb.confirm_kb2(f"cdelc:{cid}", "log:comment"))
    except Exception:
        pass
    await callback.answer()


@router.callback_query(F.data.startswith("cdelc:"), Approved())
async def comment_del_do(callback: CallbackQuery, session: AsyncSession, user: AppUser, state: FSMContext):
    cid = int(callback.data.split(":", 1)[1])
    data = await state.get_data()
    await db.delete_comment(session, cid)
    sid = data.get("cmt_log_sid") or data.get("log_sid")
    await _render_comments(callback, session, state, sid)
    await callback.answer("Удалено")


# --------------------------------------------------------------------------
# Комментарий к тренировке (во время / после)
# --------------------------------------------------------------------------
@router.callback_query(F.data == "sess:comment", Approved())
async def comment_start(callback: CallbackQuery, session: AsyncSession, user: AppUser, state: FSMContext):
    active = await db.get_active_session(session, user.id)
    if not active:
        await callback.answer("Активной тренировки нет", show_alert=True)
        return
    await state.set_state(Comment.text)
    await state.update_data(cmt_sid=active.id, cmt_return="picker",
                            cmt_mid=callback.message.message_id, cmt_chat=callback.message.chat.id,
                            cmt_cat=active.category)
    await callback.message.edit_text(
        "💬 Напиши комментарий к тренировке (самочувствие, заметки — всё сохранится для анализа):",
        reply_markup=kb.skip_kb("cmt:skip"))
    await callback.answer()


@router.message(Comment.text, F.text)
async def comment_save(message: Message, session: AsyncSession, user: AppUser, state: FSMContext):
    data = await state.get_data()
    bot, chat = message.bot, message.chat.id
    await _safe_delete(bot, chat, message.message_id)
    sid = data.get("cmt_sid")
    if sid:
        await db.add_session_comment(session, sid, message.text)
    await _after_comment(bot, chat, session, user, state, data)


@router.callback_query(F.data == "cmt:skip", Approved())
async def comment_skip(callback: CallbackQuery, session: AsyncSession, user: AppUser, state: FSMContext):
    data = await state.get_data()
    await _after_comment(callback.bot, callback.message.chat.id, session, user, state, data,
                         mid=callback.message.message_id)
    await callback.answer()


async def _after_comment(bot, chat, session, user, state, data, mid=None):
    ret = data.get("cmt_return", "home")
    cmt_mid = mid or data.get("cmt_mid")
    if ret == "picker":
        cat = data.get("cmt_cat") or await db.default_category(session, user.id)
        text, markup = await _picker_content(session, user, cat)
        await state.clear()
        await _safe_edit(bot, chat, cmt_mid, text, markup)
    elif ret == "comments":
        sid = data.get("cmt_log_sid") or data.get("cmt_sid")
        comments = await db.list_session_comments(session, sid)
        lines = ["💬 <b>Комментарии тренировки</b>", ""]
        for c in comments:
            lines.append(f"<b>{c.created_at.strftime('%d.%m %H:%M')}</b>\n{c.text}\n")
        if not comments:
            lines.append("Пока пусто.")
        await state.set_state(None)
        await state.update_data(cmt_log_sid=sid)
        await _safe_edit(bot, chat, cmt_mid, "\n".join(lines), kb.comments_kb(comments))
    elif ret == "log":
        sid = data.get("cmt_log_sid")
        is_active = bool(data.get("cmt_log_active"))
        _ws, groups, text, markup = await _log_content(session, sid, is_active)
        await _store_log_state(state, session, sid, is_active, cmt_mid, chat, _ws, groups)
        await _safe_edit(bot, chat, cmt_mid, text, markup)
    else:
        await state.clear()
        await _safe_edit(bot, chat, cmt_mid, "✅ Комментарий сохранён.")
        text, markup = await _home_content(session, user)
        await bot.send_message(chat, text, reply_markup=markup)


async def _home_content(session, user):
    from handlers.common import home_markup
    return await home_markup(session, user)


# --------------------------------------------------------------------------
# Завершить тренировку -> предложить комментарий
# --------------------------------------------------------------------------
@router.callback_query(F.data == "sess:finish", Approved())
async def finish(callback: CallbackQuery, session: AsyncSession, user: AppUser, state: FSMContext):
    active = await db.get_active_session(session, user.id)
    if not active:
        await callback.answer("Активной тренировки нет", show_alert=True)
        await show_home(callback, session, user, state)
        return
    if await db.session_set_count(session, active.id) == 0:
        await db.delete_session(session, active.id)
        await callback.answer("Тренировка была пустой — не сохранил")
        await show_home(callback, session, user, state)
        return
    summary = await W.session_summary(session, active.id)
    title = await db.category_title(session, user.id, active.category)
    await db.finish_session(session, active)
    await callback.message.edit_text(f"✅ Тренировка завершена — <b>{title}</b>\n\n{summary}")
    prompt = await callback.message.answer(
        "💬 Добавить комментарий к тренировке? Напиши сообщением или пропусти.",
        reply_markup=kb.skip_kb("cmt:skip"))
    await state.set_state(Comment.text)
    await state.update_data(cmt_sid=active.id, cmt_return="home",
                            cmt_mid=prompt.message_id, cmt_chat=callback.message.chat.id)
    await callback.answer("Готово 💪")
