from datetime import timedelta

from aiogram import F, Router
from aiogram.filters import Command, CommandStart, StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message
from sqlalchemy.ext.asyncio import AsyncSession

import db
import keyboards as kb
from db import AppUser
from handlers.common import show_home
from middlewares import Approved
from services import ai, profile
from states import Onboard, Reg

router = Router()


@router.message(CommandStart())
async def cmd_start(message: Message, session: AsyncSession, user: AppUser, state: FSMContext):
    await state.clear()
    if user.status != "approved":
        await state.set_state(Reg.promo)
        await message.answer(
            "👋 Привет! Это твой личный тренер-ассистент.\n\n"
            "Доступ по промокоду. Пришли промокод одним сообщением."
        )
        return
    if not profile.exists(user.id):
        await state.set_state(Onboard.profile)
        await message.answer(
            "👋 Доступ открыт!\n\nДавай заполним профиль. Напиши одним сообщением про "
            "свои <b>цели</b>, <b>опыт</b>, <b>ограничения/травмы</b> и <b>предпочтения</b>.\n\n"
            "Или отправь /skip, чтобы пропустить."
        )
        return
    await show_home(message, session, user)


# --- ввод промокода (любой текст от неодобренного пользователя) ---
@router.message(Approved(False), F.text, ~F.text.startswith("/"))
async def enter_promo(message: Message, session: AsyncSession, user: AppUser, state: FSMContext):
    code = message.text.strip()
    promo = await db.redeem_promo(session, code)
    if not promo:
        await message.answer("❌ Неверный или неактивный промокод. Попробуй ещё раз.")
        return
    await db.set_status(session, user.id, "approved")
    user.status = "approved"
    user.promo_code = code
    await db.mark_promo_used_by(session, code, db.user_label(user))
    if promo.trial_days:
        until = db.now_naive() + timedelta(days=promo.trial_days)
        await db.set_access_until(session, user.id, until)
        user.access_until = until
        access_line = (f"⏳ Это триал-доступ на <b>{promo.trial_days} дн.</b> "
                       f"(до {until.strftime('%d.%m.%Y')}).\n\n")
    else:
        await db.set_access_until(session, user.id, None)
        user.access_until = None
        access_line = ""
    await state.set_state(Onboard.profile)
    await message.answer(
        "✅ Готово, доступ открыт!\n\n" + access_line +
        "Заполним профиль: напиши про <b>цели</b>, <b>опыт</b>, "
        "<b>ограничения/травмы</b> и <b>предпочтения</b> одним сообщением.\n\n"
        "Или /skip, чтобы пропустить."
    )


@router.callback_query(Approved(False))
async def blocked_cb(callback: CallbackQuery):
    await callback.answer("Сначала введи промокод через /start", show_alert=True)


# --- онбординг профиля ---
@router.message(StateFilter(Onboard.profile), Command("skip"))
async def skip_onboarding(message: Message, session: AsyncSession, user: AppUser, state: FSMContext):
    profile.write(user.id, profile.TEMPLATE)
    await show_home(message, session, user, state)


@router.message(StateFilter(Onboard.profile), F.text)
async def do_onboarding(message: Message, session: AsyncSession, user: AppUser, state: FSMContext):
    await message.answer("⏳ Записываю профиль…")
    try:
        updated = await ai.update_profile(profile.TEMPLATE, message.text)
        profile.write(user.id, updated)
    except Exception:
        profile.write(user.id, profile.TEMPLATE + "\n" + message.text.strip())
    await message.answer("✅ Профиль сохранён.", reply_markup=kb.back_home_kb())
    await state.clear()
