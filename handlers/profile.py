from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message
from sqlalchemy.ext.asyncio import AsyncSession

import db
import keyboards as kb
from db import AppUser
from middlewares import Approved
from services import ai, limits, profile
from services import workout as W
from states import Prof

router = Router()


def _fmt_profile(md: str) -> str:
    return "👤 <b>Твой профиль</b>\n\n<pre>" + md.strip() + "</pre>"


@router.callback_query(F.data == "menu:profile", Approved())
async def show_profile(callback: CallbackQuery, user: AppUser, state: FSMContext):
    await state.set_state(None)   # сбрасываем «висящий» ввод (комментарий/импорт и т.п.)
    md = profile.read(user.id)
    await callback.message.edit_text(_fmt_profile(md), reply_markup=kb.profile_kb())
    await callback.answer()


@router.callback_query(F.data == "prof:edit", Approved())
async def edit_profile(callback: CallbackQuery, state: FSMContext):
    await state.set_state(Prof.text)
    await state.update_data(prof_mid=callback.message.message_id)
    try:
        await callback.message.edit_text(
            "Напиши, что добавить или изменить (свободным текстом) — впишу в нужные разделы.\n"
            "Например: <i>цель — набрать массу; болит поясница, без осевой нагрузки; "
            "люблю гантельные жимы</i>.",
            reply_markup=kb.back_only_kb("prof:back"))
    except Exception:
        pass
    await callback.answer()


@router.callback_query(F.data == "prof:back", Approved())
async def profile_back(callback: CallbackQuery, user: AppUser, state: FSMContext):
    await state.set_state(None)
    try:
        await callback.message.edit_text(_fmt_profile(profile.read(user.id)),
                                         reply_markup=kb.profile_kb())
    except Exception:
        pass
    await callback.answer()


@router.message(Prof.text, F.text)
async def apply_profile(message: Message, session: AsyncSession, user: AppUser, state: FSMContext):
    ok, msg = await limits.check(session, user, "profile")
    if not ok:
        await message.answer(msg)
        await state.clear()
        return
    await message.answer("⏳ Обновляю профиль…")
    current = profile.read(user.id)
    try:
        updated = await ai.update_profile(current, message.text)
        profile.write(user.id, updated)
    except Exception:
        profile.write(user.id, current.rstrip() + "\n" + message.text.strip())
        updated = profile.read(user.id)
    await limits.consume(session, user, "profile")
    await state.clear()
    await message.answer(_fmt_profile(profile.read(user.id)), reply_markup=kb.profile_kb())


@router.callback_query(F.data == "menu:rec", Approved())
async def recommendations(callback: CallbackQuery, session: AsyncSession, user: AppUser,
                          state: FSMContext):
    """Рекомендации кэшируются: пересчёт только при новых данных и в рамках лимита."""
    await state.set_state(None)
    cached = await db.get_recommendation(session, user.id)
    fp = await db.data_fingerprint(session, user.id)

    # данные не изменились -> отдаём сохранённое заключение, токены не тратим
    if cached and cached.fingerprint == fp:
        await callback.message.edit_text(
            "📈 <b>Рекомендации</b>\n\n" + cached.text +
            f"\n\n🗓 Заключение от {cached.created_at.strftime('%d.%m %H:%M')}. "
            "Обновится автоматически, когда появятся новые тренировки.",
            reply_markup=kb.back_home_kb())
        await callback.answer()
        return

    ok, msg = await limits.check(session, user, "rec")
    if not ok:
        text = "📈 <b>Рекомендации</b>\n\n" + msg
        if cached:
            text += ("\n\nПоказываю прошлое заключение от "
                     f"{cached.created_at.strftime('%d.%m %H:%M')}:\n\n" + cached.text)
        await callback.message.edit_text(text, reply_markup=kb.back_home_kb())
        await callback.answer()
        return

    await callback.message.edit_text("⏳ Анализирую тренировки…")
    summary = await W.history_summary(session, user.id, limit=10)
    if summary == "(истории пока нет)":
        await callback.message.edit_text(
            "Пока нет завершённых тренировок для анализа. Запиши хотя бы одну 💪",
            reply_markup=kb.back_home_kb())
        await callback.answer()
        return

    md = profile.read(user.id)
    try:
        text = await ai.recommend(md, summary)
    except Exception:
        await callback.message.edit_text("Не удалось получить рекомендации, попробуй позже.",
                                         reply_markup=kb.back_home_kb())
        await callback.answer()
        return

    await db.save_recommendation(session, user.id, text, fp)
    await limits.consume(session, user, "rec")
    await callback.message.edit_text(
        "📈 <b>Рекомендации</b>\n\n" + text +
        "\n\n🗓 Новое заключение. Обновится, когда появятся новые данные.",
        reply_markup=kb.back_home_kb())
    await callback.answer()
