from aiogram import F, Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message
from sqlalchemy.ext.asyncio import AsyncSession

import keyboards as kb
from db import AppUser
from handlers.common import HELP, show_home
from middlewares import Approved

router = Router()


@router.message(Command("menu"), Approved())
async def cmd_menu(message: Message, session: AsyncSession, user: AppUser, state: FSMContext):
    await show_home(message, session, user, state)


@router.callback_query(F.data == "menu:home", Approved())
async def cb_home(callback: CallbackQuery, session: AsyncSession, user: AppUser, state: FSMContext):
    await show_home(callback, session, user, state)


@router.callback_query(F.data == "menu:help", Approved())
async def cb_help(callback: CallbackQuery):
    await callback.message.edit_text(HELP, reply_markup=kb.back_home_kb())
    await callback.answer()


@router.message(Command("help"), Approved())
async def cmd_help(message: Message):
    await message.answer(HELP, reply_markup=kb.back_home_kb())
