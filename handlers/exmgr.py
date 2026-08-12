import base64

from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message
from sqlalchemy.ext.asyncio import AsyncSession

import db
import keyboards as kb
from db import AppUser
from middlewares import Approved
from services import ai
from services import limits
from states import AddEx, CatMgr, EditEx, Import, PresetSt

router = Router()

MAX_IMG = 3


async def _safe_delete(bot, chat_id, mid):
    try:
        await bot.delete_message(chat_id, mid)
    except Exception:
        pass


async def _edit(msg_or_cb, text, markup=None):
    try:
        await msg_or_cb.message.edit_text(text, reply_markup=markup)
    except Exception:
        pass


# ==========================================================================
# Корень: «Мои упражнения»
# ==========================================================================
@router.callback_query(F.data == "menu:exmgr", Approved())
async def exmgr_home(callback: CallbackQuery, session: AsyncSession, user: AppUser, state: FSMContext):
    await state.set_state(None)
    cats = await db.list_categories(session, user.id)
    await _edit(callback,
                "🛠 <b>Мои упражнения</b>\n\nВыбери группу, чтобы править её список, "
                "или настрой сами группы мышц.",
                kb.exmgr_home_kb(cats))
    await callback.answer()


# ==========================================================================
# Список упражнений группы
# ==========================================================================
async def _show_list(callback, session, user, category, note: str = ""):
    exercises = await db.list_exercises(session, user.id, category)
    title = await db.category_title(session, user.id, category)
    has_active = await db.get_active_session(session, user.id) is not None
    text = (f"🛠 <b>Упражнения: {title}</b>\n\n" + (note + "\n\n" if note else "") +
            "Нажми на упражнение, чтобы переместить, переименовать, "
            "поставить ⭐️ или удалить.")
    await _edit(callback, text, kb.exmgr_list_kb(exercises, category, has_active))


@router.callback_query(F.data.startswith("exmgr:"), Approved())
async def exmgr_open(callback: CallbackQuery, session: AsyncSession, user: AppUser, state: FSMContext):
    await state.set_state(None)
    category = callback.data.split(":", 1)[1]
    await db.ensure_fork(session, user.id, category)
    await _show_list(callback, session, user, category)
    await callback.answer()


@router.callback_query(F.data.startswith("exi:"), Approved())
async def exmgr_item(callback: CallbackQuery, session: AsyncSession, user: AppUser):
    _, category, ex_id = callback.data.split(":")
    ex = await db.get_exercise(session, int(ex_id))
    if not ex:
        await callback.answer("Не найдено", show_alert=True)
        return
    star = "⭐️ базовое" if ex.is_base else "обычное"
    await _edit(callback, f"<b>{ex.name}</b>\nСтатус: {star}\n\nЧто сделать?",
                kb.exmgr_item_kb(ex, category))
    await callback.answer()


@router.callback_query(F.data.startswith("exmv:"), Approved())
async def exmgr_move(callback: CallbackQuery, session: AsyncSession, user: AppUser):
    _, category, ex_id, delta = callback.data.split(":")
    await db.move_exercise(session, user.id, category, int(ex_id), int(delta))
    await _show_list(callback, session, user, category)
    await callback.answer("Готово")


@router.callback_query(F.data.startswith("exstar:"), Approved())
async def exmgr_star(callback: CallbackQuery, session: AsyncSession, user: AppUser):
    _, category, ex_id = callback.data.split(":")
    new = await db.toggle_base(session, int(ex_id))
    ex = await db.get_exercise(session, int(ex_id))
    await _edit(callback,
                f"<b>{ex.name}</b>\nСтатус: {'⭐️ базовое' if new else 'обычное'}\n\nЧто сделать?",
                kb.exmgr_item_kb(ex, category))
    await callback.answer("⭐️ включено" if new else "звезда снята")


@router.callback_query(F.data.startswith("exdelq:"), Approved())
async def exmgr_del_ask(callback: CallbackQuery, session: AsyncSession, user: AppUser):
    _, category, ex_id = callback.data.split(":")
    ex = await db.get_exercise(session, int(ex_id))
    if not ex:
        await callback.answer("Не найдено", show_alert=True)
        return
    await _edit(callback, f"🗑 Удалить <b>{ex.name}</b> из списка?",
                kb.confirm_kb2(f"exdelc:{category}:{ex_id}", f"exmgr:{category}"))
    await callback.answer()


@router.callback_query(F.data.startswith("exdelc:"), Approved())
async def exmgr_del_do(callback: CallbackQuery, session: AsyncSession, user: AppUser):
    _, category, ex_id = callback.data.split(":")
    await db.soft_delete_exercise(session, int(ex_id))
    await _show_list(callback, session, user, category)
    await callback.answer("Удалено")


# ---- переименование упражнения ----
@router.callback_query(F.data.startswith("exren:"), Approved())
async def exmgr_rename_start(callback: CallbackQuery, session: AsyncSession, state: FSMContext):
    _, category, ex_id = callback.data.split(":")
    ex = await db.get_exercise(session, int(ex_id))
    if not ex:
        await callback.answer("Упражнение не найдено", show_alert=True)
        return
    await state.set_state(EditEx.rename)
    await state.update_data(ren_cat=category, ren_exid=int(ex_id),
                            ren_mid=callback.message.message_id, ren_chat=callback.message.chat.id)
    await _edit(callback,
                "✏️ <b>Переименование упражнения</b>\n\n"
                f"<code>{ex.name}</code>\n\n"
                "👆 Нажми на текст, чтобы скопировать, поправь и пришли новое название.",
                kb.back_only_kb(f"exi:{category}:{ex_id}"))
    await callback.answer()


@router.message(EditEx.rename, F.text)
async def exmgr_rename_save(message: Message, session: AsyncSession, user: AppUser, state: FSMContext):
    data = await state.get_data()
    await _safe_delete(message.bot, message.chat.id, message.message_id)
    category = data.get("ren_cat") or await db.default_category(session, user.id)
    await db.rename_exercise(session, data.get("ren_exid"), message.text)
    await state.set_state(None)
    await _rerender(message, session, user, data.get("ren_mid"), category, "✅ Переименовано.")


async def _rerender(message, session, user, mid, category, note):
    exercises = await db.list_exercises(session, user.id, category)
    title = await db.category_title(session, user.id, category)
    has_active = await db.get_active_session(session, user.id) is not None
    text = (f"🛠 <b>Упражнения: {title}</b>\n\n{note}\n"
            "Нажми на упражнение, чтобы переместить, переименовать, "
            "поставить ⭐️ или удалить.")
    markup = kb.exmgr_list_kb(exercises, category, has_active)
    try:
        await message.bot.edit_message_text(text, chat_id=message.chat.id, message_id=mid,
                                            reply_markup=markup)
    except Exception:
        await message.answer(text, reply_markup=markup)


# ---- добавить своё упражнение (переехало сюда из тренировки) ----
@router.callback_query(F.data.startswith("exadd:"), Approved())
async def exadd_start(callback: CallbackQuery, state: FSMContext):
    category = callback.data.split(":", 1)[1]
    await state.set_state(AddEx.name)
    await state.update_data(category=category, add_mid=callback.message.message_id)
    await _edit(callback, "➕ Название нового упражнения (одним сообщением):")
    await callback.answer()


@router.message(AddEx.name, F.text)
async def exadd_save(message: Message, session: AsyncSession, user: AppUser, state: FSMContext):
    data = await state.get_data()
    await _safe_delete(message.bot, message.chat.id, message.message_id)
    category = data.get("category") or await db.default_category(session, user.id)
    await db.ensure_fork(session, user.id, category)
    ex = await db.add_custom_exercise(session, user.id, category, message.text)
    await state.set_state(None)
    await _rerender(message, session, user, data.get("add_mid"), category,
                    f"✅ Добавлено: <b>{ex.name}</b>")


# ==========================================================================
# Группы мышц (редактируемые)
# ==========================================================================
@router.callback_query(F.data == "catmgr", Approved())
async def catmgr(callback: CallbackQuery, session: AsyncSession, user: AppUser, state: FSMContext):
    await state.set_state(None)
    cats = await db.list_categories(session, user.id)
    await _edit(callback,
                "🧩 <b>Группы мышц</b>\n\nЭто твой список тренировок. Нажми на группу, "
                "чтобы переместить, переименовать или удалить.",
                kb.catmgr_kb(cats))
    await callback.answer()


@router.callback_query(F.data.startswith("cati:"), Approved())
async def catitem(callback: CallbackQuery, session: AsyncSession, user: AppUser):
    c = await db.get_category(session, int(callback.data.split(":", 1)[1]))
    if not c:
        await callback.answer("Не найдено", show_alert=True)
        return
    await _edit(callback, f"🧩 <b>{c.title}</b>\n\nЧто сделать?", kb.catitem_kb(c))
    await callback.answer()


@router.callback_query(F.data.startswith("catmv:"), Approved())
async def catmove(callback: CallbackQuery, session: AsyncSession, user: AppUser, state: FSMContext):
    _, cid, delta = callback.data.split(":")
    await db.move_category(session, user.id, int(cid), int(delta))
    cats = await db.list_categories(session, user.id)
    await _edit(callback, "🧩 <b>Группы мышц</b>\n\nПорядок обновлён.", kb.catmgr_kb(cats))
    await callback.answer("Готово")


@router.callback_query(F.data == "catadd", Approved())
async def catadd_start(callback: CallbackQuery, state: FSMContext):
    await state.set_state(CatMgr.add)
    await state.update_data(cat_mid=callback.message.message_id)
    await _edit(callback, "➕ Название новой группы (например «Пресс»):")
    await callback.answer()


@router.message(CatMgr.add, F.text)
async def catadd_save(message: Message, session: AsyncSession, user: AppUser, state: FSMContext):
    data = await state.get_data()
    await _safe_delete(message.bot, message.chat.id, message.message_id)
    c = await db.add_category(session, user.id, message.text)
    await state.set_state(None)
    cats = await db.list_categories(session, user.id)
    try:
        await message.bot.edit_message_text(
            f"🧩 <b>Группы мышц</b>\n\n✅ Добавлена: <b>{c.title}</b>",
            chat_id=message.chat.id, message_id=data.get("cat_mid"),
            reply_markup=kb.catmgr_kb(cats))
    except Exception:
        await message.answer("✅ Группа добавлена", reply_markup=kb.catmgr_kb(cats))


@router.callback_query(F.data.startswith("catren:"), Approved())
async def catren_start(callback: CallbackQuery, session: AsyncSession, state: FSMContext):
    cid = int(callback.data.split(":", 1)[1])
    c = await db.get_category(session, cid)
    if not c:
        await callback.answer("Не найдено", show_alert=True)
        return
    await state.set_state(CatMgr.rename)
    await state.update_data(cat_id=cid, cat_mid=callback.message.message_id)
    await _edit(callback,
                "✏️ <b>Переименование блока</b>\n\n"
                f"<code>{c.title}</code>\n\n"
                "👆 Нажми на текст, чтобы скопировать, поправь и пришли новое название.",
                kb.back_only_kb(f"cati:{cid}"))
    await callback.answer()


@router.message(CatMgr.rename, F.text)
async def catren_save(message: Message, session: AsyncSession, user: AppUser, state: FSMContext):
    data = await state.get_data()
    await _safe_delete(message.bot, message.chat.id, message.message_id)
    await db.rename_category(session, user.id, data.get("cat_id"), message.text)
    await state.set_state(None)
    cats = await db.list_categories(session, user.id)
    try:
        await message.bot.edit_message_text(
            "🧩 <b>Группы мышц</b>\n\n✅ Переименовано.",
            chat_id=message.chat.id, message_id=data.get("cat_mid"),
            reply_markup=kb.catmgr_kb(cats))
    except Exception:
        await message.answer("✅ Переименовано", reply_markup=kb.catmgr_kb(cats))


@router.callback_query(F.data.startswith("catdelq:"), Approved())
async def catdel_ask(callback: CallbackQuery, session: AsyncSession, user: AppUser):
    cid = int(callback.data.split(":", 1)[1])
    c = await db.get_category(session, cid)
    if not c:
        await callback.answer("Не найдено", show_alert=True)
        return
    await _edit(callback,
                f"🗑 Убрать группу <b>{c.title}</b> из списка?\n\n"
                "История прошлых тренировок сохранится.",
                kb.confirm_kb2(f"catdelc:{cid}", "catmgr"))
    await callback.answer()


@router.callback_query(F.data.startswith("catdelc:"), Approved())
async def catdel_do(callback: CallbackQuery, session: AsyncSession, user: AppUser):
    cid = int(callback.data.split(":", 1)[1])
    await db.delete_category(session, user.id, cid)
    cats = await db.list_categories(session, user.id)
    await _edit(callback, "🧩 <b>Группы мышц</b>\n\nГруппа убрана.", kb.catmgr_kb(cats))
    await callback.answer("Удалено")


# ==========================================================================
# Импорт списка упражнений (фото / файл / текст)
# ==========================================================================
@router.callback_query(F.data == "eximport", Approved())
async def import_start(callback: CallbackQuery, session: AsyncSession, user: AppUser, state: FSMContext):
    ok, msg = await limits.check(session, user, "import")
    if not ok:
        await callback.answer(msg, show_alert=True)
        return
    await state.set_state(Import.waiting)
    await state.update_data(imp_mid=callback.message.message_id, imp_images=[], imp_text=None)
    await _edit(callback,
                "📥 <b>Импорт списка упражнений</b>\n\n"
                "Пришли одним сообщением:\n"
                "• 📷 <b>фото</b> списка/таблицы (можно альбомом до 3 фото)\n"
                "• 📎 <b>файл</b> .txt / .csv / .md\n"
                "• ✍️ просто <b>текст</b> списком\n\n"
                "Бот распознает упражнения, сам разложит по группам и настроит кнопки. "
                "Перед сохранением покажу, что получилось.",
                kb.import_kb())
    await callback.answer()


async def _download_b64(bot, file_id: str) -> tuple[str, str]:
    f = await bot.get_file(file_id)
    buf = await bot.download_file(f.file_path)
    raw = buf.read()
    return "image/jpeg", base64.b64encode(raw).decode()


@router.message(Import.waiting, F.photo | F.document | F.text)
async def import_receive(message: Message, session: AsyncSession, user: AppUser, state: FSMContext):
    data = await state.get_data()
    mid = data.get("imp_mid")
    bot, chat = message.bot, message.chat.id
    await _safe_delete(bot, chat, message.message_id)

    images: list[tuple[str, str]] = []
    text = None
    try:
        if message.photo:
            images.append(await _download_b64(bot, message.photo[-1].file_id))
        elif message.document:
            doc = message.document
            if (doc.mime_type or "").startswith("image/"):
                images.append(await _download_b64(bot, doc.file_id))
            else:
                f = await bot.get_file(doc.file_id)
                buf = await bot.download_file(f.file_path)
                text = buf.read().decode("utf-8", errors="replace")[:8000]
        elif message.text:
            text = message.text
    except Exception:
        await bot.edit_message_text("⚠️ Не смог прочитать файл. Попробуй другой формат.",
                                    chat_id=chat, message_id=mid, reply_markup=kb.import_kb())
        return

    # накапливаем фото из альбома
    prev_imgs = data.get("imp_images") or []
    images = (prev_imgs + images)[:MAX_IMG]
    await state.update_data(imp_images=images, imp_text=text or data.get("imp_text"))

    try:
        await bot.edit_message_text("🧠 Распознаю список…", chat_id=chat, message_id=mid)
    except Exception:
        pass

    try:
        result = await ai.import_exercises_from(text=text or data.get("imp_text"),
                                                images=images or None)
    except Exception:
        await bot.edit_message_text("⚠️ Ошибка распознавания. Попробуй ещё раз позже.",
                                    chat_id=chat, message_id=mid, reply_markup=kb.import_kb())
        await state.set_state(None)
        return

    items = result.get("items") or []
    weeks = result.get("weeks") or []
    if not items:
        await bot.edit_message_text(
            "🤷 Не нашёл упражнений. Пришли фото почётче или текст списком.",
            chat_id=chat, message_id=mid, reply_markup=kb.import_kb())
        return

    await limits.consume(session, user, "import")

    groups: dict[str, list[str]] = {}
    for it in items:
        label = ("⭐️ " if it.get("is_base") else "") + it["name"]
        head = f"{it['week']} · {it['category']}" if it.get("week") else it["category"]
        groups.setdefault(head, []).append(label)

    preview = [f"📥 Распознано упражнений: <b>{len(items)}</b>"]
    if weeks:
        preview.append(f"📅 Найдено недель: <b>{len(weeks)}</b> ({', '.join(weeks)})")
    preview.append("")
    for head, names in groups.items():
        preview.append(f"<b>{head}</b>")
        preview += [f"  • {n}" for n in names[:12]]
        if len(names) > 12:
            preview.append(f"  … и ещё {len(names) - 12}")
        preview.append("")

    if weeks and len(weeks) > 1:
        free = db.MAX_PRESETS - len(await db.list_presets(session, user.id))
        preview.append(
            f"🆕 <b>Новый пресет</b> создаст по программе на каждую неделю: "
            f"{', '.join(weeks)}.\n"
            + (f"⚠️ Свободных слотов: {free} из {db.MAX_PRESETS} — "
               "лишние недели не поместятся, удали ненужные пресеты.\n"
               if free < len(weeks) else "")
            + "➕ <b>В текущий</b> / ♻️ <b>Заменить</b> — недели станут отдельными блоками "
              "внутри одной программы.")
    else:
        preview.append("Куда сохранить?\n"
                       "🆕 <b>Новый пресет</b> — старая программа останется на месте.\n"
                       "➕ <b>В текущий</b> — блоки добавятся к активному пресету.\n"
                       "♻️ <b>Заменить</b> — активный пресет будет перезаписан.")

    await state.set_state(Import.confirm)
    await state.update_data(imp_items=items, imp_weeks=weeks)
    await bot.edit_message_text("\n".join(preview), chat_id=chat, message_id=mid,
                                reply_markup=kb.import_confirm_kb())


@router.callback_query(F.data.startswith("imp:"), Import.confirm, Approved())
async def import_apply(callback: CallbackQuery, session: AsyncSession, user: AppUser, state: FSMContext):
    action = callback.data.split(":", 1)[1]
    data = await state.get_data()
    items = data.get("imp_items") or []
    weeks = data.get("imp_weeks") or []

    # --- программа с неделями -> отдельный пресет на каждую неделю ---
    if action == "new" and len(weeks) > 1:
        existing = await db.list_presets(session, user.id)
        free = db.MAX_PRESETS - len(existing)
        if free <= 0:
            await _edit(callback,
                        f"🗂 Достигнут лимит: <b>{db.MAX_PRESETS}</b> пресета.\n\n"
                        "Удали один, чтобы сохранить импорт как новые программы.",
                        kb.preset_full_kb(existing))
            await callback.answer()
            return

        made, skipped_weeks = [], []
        total = {"added": 0, "categories": 0, "skipped": 0}
        for i, w in enumerate(weeks):
            if i >= free:
                skipped_weeks.append(w)
                continue
            w_items = [dict(it) for it in items if it.get("week") == w]
            if not w_items:
                continue
            # первый пресет делаем единственным активным, остальные — тоже отмечаем
            st = await db.import_exercises(session, user.id, w_items,
                                           new_preset=w, exclusive=(i == 0))
            for k in total:
                total[k] += st[k]
            made.append(w)

        await state.set_state(None)
        cats = await db.list_categories(session, user.id)
        tail = (f"\n\n⚠️ Не поместились: {', '.join(skipped_weeks)} — "
                "освободи слоты и повтори импорт." if skipped_weeks else "")
        await _edit(callback,
                    f"✅ <b>Импорт завершён</b>\n\n"
                    f"Создано программ: <b>{len(made)}</b> ({', '.join(made)})\n"
                    f"Упражнений: <b>{total['added']}</b>, блоков: <b>{total['categories']}</b>\n"
                    f"Пропущено (дубли/пустые): {total['skipped']}\n\n"
                    "Все недели отмечены ✅ — перед тренировкой бот спросит, "
                    "по какой сегодня занимаешься." + tail,
                    kb.exmgr_home_kb(cats))
        await callback.answer("Готово")
        return

    # --- обычный импорт ---
    new_name = None
    if action == "new":
        presets = await db.list_presets(session, user.id)
        if len(presets) >= db.MAX_PRESETS:
            await _edit(callback,
                        f"🗂 Достигнут лимит: <b>{db.MAX_PRESETS}</b> пресета.\n\n"
                        "Чтобы сохранить импорт как новый пресет, сначала удали один "
                        "из существующих — распознанный список сохранён, вернёшься сюда позже.",
                        kb.preset_full_kb(presets))
            await callback.answer()
            return
        if weeks:
            new_name = weeks[0]
        else:
            blocks = list(dict.fromkeys(i["category"] for i in items))
            new_name = blocks[0] if len(blocks) == 1 else f"Программа ({len(blocks)} блока)"

    # при добавлении в существующий пресет неделя уходит в название блока
    payload = []
    for it in items:
        cat = it["category"]
        if it.get("week") and action != "new":
            cat = f"{it['week']} · {cat}"
        payload.append({"category": cat, "name": it["name"],
                        "slot": it.get("slot"), "is_base": it.get("is_base")})

    stats = await db.import_exercises(session, user.id, payload,
                                      replace=(action == "replace"), new_preset=new_name)
    await state.set_state(None)
    cur = await db.current_preset(session, user.id)
    cats = await db.list_categories(session, user.id)
    where = f"\nПрограмма: <b>{cur.name}</b>" if cur else ""
    await _edit(callback,
                f"✅ <b>Импорт завершён</b>{where}\n\n"
                f"Добавлено упражнений: <b>{stats['added']}</b>\n"
                f"Новых блоков: <b>{stats['categories']}</b>\n"
                f"Пропущено (дубли/пустые): {stats['skipped']}",
                kb.exmgr_home_kb(cats))
    await callback.answer("Готово")



# ==========================================================================
# Пресеты тренировок (сохранённые программы, максимум db.MAX_PRESETS)
# ==========================================================================
async def _presets_view(session, user):
    await db.ensure_preset(session, user.id)
    presets = await db.list_presets(session, user.id)
    active = await db.active_presets(session, user.id)
    active_ids = {p.id for p in active}
    lines = ["🗂 <b>Пресеты тренировок</b>", ""]
    for p in presets:
        n_cat, n_ex = await db.preset_stats(session, user.id, p.id)
        mark = "✅ " if p.id in active_ids else "☐ "
        lines.append(f"{mark}<b>{p.name}</b> — блоков: {n_cat}, упражнений: {n_ex}")
    lines.append("")
    if len(active_ids) > 1:
        lines.append("Активны несколько программ — перед тренировкой бот спросит, "
                     "по какой сегодня занимаешься.")
    else:
        lines.append("Отметь несколько программ, если чередуешь их — тогда бот будет "
                     "спрашивать выбор перед тренировкой.")
    lines.append(f"Максимум пресетов: {db.MAX_PRESETS}.")
    return "\n".join(lines), kb.presets_kb(presets, active_ids, db.MAX_PRESETS)


@router.callback_query(F.data == "psets", Approved())
async def presets_home(callback: CallbackQuery, session: AsyncSession, user: AppUser, state: FSMContext):
    await state.set_state(None)
    text, markup = await _presets_view(session, user)
    await _edit(callback, text, markup)
    await callback.answer()


@router.callback_query(F.data.startswith("pset:"), Approved())
async def preset_item(callback: CallbackQuery, session: AsyncSession, user: AppUser):
    pid = int(callback.data.split(":", 1)[1])
    p = await session.get(db.Preset, pid)
    if not p or p.user_id != user.id:
        await callback.answer("Не найден", show_alert=True)
        return
    active_ids = {x.id for x in await db.active_presets(session, user.id)}
    n_cat, n_ex = await db.preset_stats(session, user.id, pid)
    is_active = pid in active_ids
    await _edit(callback,
                f"🗂 <b>{p.name}</b>\n\nБлоков: {n_cat}\nУпражнений: {n_ex}\n"
                + ("✅ Активна — участвует в выборе перед тренировкой."
                   if is_active else "☐ Не активна."),
                kb.preset_item_kb(p, is_active))
    await callback.answer()


@router.callback_query(F.data.startswith("psetuse:"), Approved())
async def preset_use(callback: CallbackQuery, session: AsyncSession, user: AppUser):
    pid = int(callback.data.split(":", 1)[1])
    now_active = await db.toggle_preset(session, user.id, pid)
    text, markup = await _presets_view(session, user)
    await _edit(callback, text, markup)
    await callback.answer("Отмечена ✅" if now_active else "Снята с активных")


@router.callback_query(F.data == "psetadd", Approved())
async def preset_add_start(callback: CallbackQuery, session: AsyncSession, user: AppUser, state: FSMContext):
    presets = await db.list_presets(session, user.id)
    if len(presets) >= db.MAX_PRESETS:
        await _edit(callback,
                    f"🗂 Достигнут лимит: <b>{db.MAX_PRESETS}</b> пресета.\n\n"
                    "Чтобы добавить новый, сначала удали один из существующих:",
                    kb.preset_full_kb(presets))
        await callback.answer()
        return
    await state.set_state(PresetSt.add)
    await state.update_data(pset_mid=callback.message.message_id)
    await _edit(callback, "➕ Название новой программы (например «Сплит 3 дня»):",
                kb.back_only_kb("psets"))
    await callback.answer()


@router.message(PresetSt.add, F.text)
async def preset_add_save(message: Message, session: AsyncSession, user: AppUser, state: FSMContext):
    data = await state.get_data()
    await _safe_delete(message.bot, message.chat.id, message.message_id)
    await db.create_preset(session, user.id, message.text)
    await state.set_state(None)
    text, markup = await _presets_view(session, user)
    try:
        await message.bot.edit_message_text(text, chat_id=message.chat.id,
                                            message_id=data.get("pset_mid"), reply_markup=markup)
    except Exception:
        await message.answer(text, reply_markup=markup)


@router.callback_query(F.data.startswith("psetren:"), Approved())
async def preset_ren_start(callback: CallbackQuery, session: AsyncSession, state: FSMContext):
    pid = int(callback.data.split(":", 1)[1])
    p = await session.get(db.Preset, pid)
    if not p:
        await callback.answer("Не найден", show_alert=True)
        return
    await state.set_state(PresetSt.rename)
    await state.update_data(pset_id=pid, pset_mid=callback.message.message_id)
    await _edit(callback,
                "✏️ <b>Переименование программы</b>\n\n"
                f"<code>{p.name}</code>\n\n"
                "👆 Нажми на текст, чтобы скопировать, поправь и пришли новое название.",
                kb.back_only_kb(f"pset:{pid}"))
    await callback.answer()


@router.message(PresetSt.rename, F.text)
async def preset_ren_save(message: Message, session: AsyncSession, user: AppUser, state: FSMContext):
    data = await state.get_data()
    await _safe_delete(message.bot, message.chat.id, message.message_id)
    await db.rename_preset(session, user.id, data.get("pset_id"), message.text)
    await state.set_state(None)
    text, markup = await _presets_view(session, user)
    try:
        await message.bot.edit_message_text(text, chat_id=message.chat.id,
                                            message_id=data.get("pset_mid"), reply_markup=markup)
    except Exception:
        await message.answer(text, reply_markup=markup)


@router.callback_query(F.data.startswith("psetdelq:"), Approved())
async def preset_del_ask(callback: CallbackQuery, session: AsyncSession, user: AppUser):
    pid = int(callback.data.split(":", 1)[1])
    p = await session.get(db.Preset, pid)
    if not p or p.user_id != user.id:
        await callback.answer("Не найден", show_alert=True)
        return
    await _edit(callback,
                f"🗑 Удалить программу <b>{p.name}</b>?\n\n"
                "Её блоки и упражнения пропадут из меню. "
                "История уже записанных тренировок сохранится.",
                kb.confirm_kb2(f"psetdelc:{pid}", "psets"))
    await callback.answer()


@router.callback_query(F.data.startswith("psetdelc:"), Approved())
async def preset_del_do(callback: CallbackQuery, session: AsyncSession, user: AppUser):
    pid = int(callback.data.split(":", 1)[1])
    await db.delete_preset(session, user.id, pid)
    text, markup = await _presets_view(session, user)
    await _edit(callback, text, markup)
    await callback.answer("Программа удалена")


@router.callback_query(F.data == "psetreset", Approved())
async def preset_reset_ask(callback: CallbackQuery, session: AsyncSession, user: AppUser):
    presets = await db.list_presets(session, user.id)
    cats = await db.list_categories(session, user.id)
    n_ex = 0
    for c in cats:
        n_ex += len(await db.list_exercises(session, user.id, c.key))
    await _edit(callback,
                "⚠️ <b>Сброс к стандартной программе</b>\n\n"
                f"Будет удалено:\n"
                f"  • пресетов: <b>{len(presets)}</b>\n"
                f"  • блоков тренировок: <b>{len(cats)}</b>\n"
                f"  • упражнений в списках: <b>{n_ex}</b>\n\n"
                "Вместо них появится стандартная программа "
                "(День 1 · Грудь+трицепс, День 2 · Спина+бицепс, День 3 · Ноги+дельты).\n\n"
                "✅ <b>История тренировок сохранится</b> — записи, подходы и комментарии "
                "останутся в «💪 Мои тренировки».\n"
                "❌ Отменить сброс будет нельзя.",
                kb.preset_reset_kb())
    await callback.answer()


@router.callback_query(F.data == "psetresetc", Approved())
async def preset_reset_do(callback: CallbackQuery, session: AsyncSession, user: AppUser, state: FSMContext):
    stats = await db.reset_to_defaults(session, user.id, wipe_history=False)
    await session.commit()
    await state.set_state(None)
    text, markup = await _presets_view(session, user)
    await _edit(callback,
                "✅ <b>Сброшено к стандартной программе</b>\n\n"
                f"Удалено: пресетов {stats['presets']}, блоков {stats['categories']}, "
                f"упражнений {stats['exercises']}.\n"
                "История тренировок сохранена.\n\n" + text.split("\n", 1)[1].lstrip("\n"),
                markup)
    await callback.answer("Готово")
