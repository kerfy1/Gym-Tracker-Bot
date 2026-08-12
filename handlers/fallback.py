from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import Message
from sqlalchemy.ext.asyncio import AsyncSession

from db import AppUser
from handlers.common import show_home
from middlewares import Approved

router = Router()


@router.message(Approved(), F.text)
async def stray_text(message: Message, session: AsyncSession, user: AppUser, state: FSMContext):
    await message.answer("Не понял 🤔 Открываю меню.")
    await show_home(message, session, user, state)
