import secrets
import string

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message
from sqlalchemy.ext.asyncio import AsyncSession

import db
import keyboards as kb
from db import AppUser
from middlewares import IsAdmin
from states import Admin

router = Router()


def gen_code(n: int = 12) -> str:
    """Случайный код из n букв."""
    return "".join(secrets.choice(string.ascii_uppercase) for _ in range(n))


async def _edit(callback, text, markup=None):
    try:
        await callback.message.edit_text(text, reply_markup=markup)
    except Exception:
        pass


# ==========================================================================
# Главный экран
# ==========================================================================
async def _panel_text(session: AsyncSession) -> str:
    total, approved = await db.count_users(session)
    promos = await db.list_promos(session)
    live = sum(1 for p in promos if p.active and not (p.max_uses and p.used >= p.max_uses))
    return ("🛠 <b>Админ-панель</b>\n\n"
            f"👥 Пользователей: <b>{total}</b> · с доступом: <b>{approved}</b>\n"
            f"🎟 Промокодов активных: <b>{live}</b> из {len(promos)}")


@router.message(Command("admin"), IsAdmin())
async def admin_home(message: Message, session: AsyncSession, state: FSMContext):
    await state.clear()
    await message.answer(await _panel_text(session), reply_markup=kb.admin_kb())


@router.callback_query(F.data == "adm:home", IsAdmin())
async def admin_home_cb(callback: CallbackQuery, session: AsyncSession, state: FSMContext):
    await state.clear()
    await _edit(callback, await _panel_text(session), kb.admin_kb())
    await callback.answer()


# ==========================================================================
# Промокоды
# ==========================================================================
@router.callback_query(F.data == "adm:promos_menu", IsAdmin())
async def promos_menu(callback: CallbackQuery, session: AsyncSession, state: FSMContext):
    await state.clear()
    promos = await db.list_promos(session)
    live = [p for p in promos if not (p.max_uses and p.used >= p.max_uses)]
    await _edit(callback,
                "🎟 <b>Промокоды</b>\n\n"
                f"Доступны для активации: <b>{len(live)}</b>\n"
                f"Использованы (история): <b>{len(promos) - len(live)}</b>",
                kb.promos_menu_kb())
    await callback.answer()


# ---- конструктор на кнопках ----
def _draft_text(draft: dict) -> str:
    uses = draft.get("uses", 1)
    days = draft.get("days", 0)
    code = draft.get("code")
    code_s = f"<code>{code}</code>" if code else "<i>случайный (12 букв)</i>"
    uses_s = "без ограничений" if uses == 0 else str(uses)
    days_s = "бессрочный" if days == 0 else f"{days} дн."
    return ("➕ <b>Новый промокод</b>\n\n"
            f"🔑 Код: {code_s}\n"
            f"🔢 Активаций: <b>{uses_s}</b>   ← первый ряд кнопок\n"
            f"⏳ Доступ: <b>{days_s}</b>   ← второй ряд\n\n"
            "Настрой кнопками и нажми «Создать».")


@router.callback_query(F.data == "adm:promo", IsAdmin())
async def promo_new(callback: CallbackQuery, state: FSMContext):
    draft = {"code": None, "uses": 1, "days": 0}
    await state.update_data(promo_draft=draft)
    await _edit(callback, _draft_text(draft), kb.promo_builder_kb(draft))
    await callback.answer()


@router.callback_query(F.data.startswith("pb:uses:"), IsAdmin())
async def promo_set_uses(callback: CallbackQuery, state: FSMContext):
    data = await state.get_data()
    draft = data.get("promo_draft") or {"code": None, "uses": 1, "days": 0}
    draft["uses"] = int(callback.data.split(":")[2])
    await state.update_data(promo_draft=draft)
    await _edit(callback, _draft_text(draft), kb.promo_builder_kb(draft))
    await callback.answer()


@router.callback_query(F.data.startswith("pb:days:"), IsAdmin())
async def promo_set_days(callback: CallbackQuery, state: FSMContext):
    data = await state.get_data()
    draft = data.get("promo_draft") or {"code": None, "uses": 1, "days": 0}
    draft["days"] = int(callback.data.split(":")[2])
    await state.update_data(promo_draft=draft)
    await _edit(callback, _draft_text(draft), kb.promo_builder_kb(draft))
    await callback.answer()


@router.callback_query(F.data == "pb:code", IsAdmin())
async def promo_own_code(callback: CallbackQuery, state: FSMContext):
    await state.set_state(Admin.promo)
    await _edit(callback,
                "🔑 Пришли своё слово для промокода одним сообщением.\n\n"
                "Или вернись назад — код сгенерируется случайно.",
                kb.back_only_kb("adm:promo"))
    await callback.answer()


@router.message(Admin.promo, F.text)
async def promo_own_code_save(message: Message, session: AsyncSession, state: FSMContext):
    data = await state.get_data()
    draft = data.get("promo_draft") or {"code": None, "uses": 1, "days": 0}
    draft["code"] = message.text.strip().split()[0][:32].upper()
    await state.set_state(None)
    await state.update_data(promo_draft=draft)
    try:
        await message.delete()
    except Exception:
        pass
    await message.answer(_draft_text(draft), reply_markup=kb.promo_builder_kb(draft))


@router.callback_query(F.data == "pb:create", IsAdmin())
async def promo_create(callback: CallbackQuery, session: AsyncSession,
                       user: AppUser, state: FSMContext):
    data = await state.get_data()
    draft = data.get("promo_draft") or {"code": None, "uses": 1, "days": 0}
    code = draft.get("code") or gen_code()
    if await db.get_promo(session, code):
        await callback.answer("Такой код уже есть — задай другой", show_alert=True)
        return
    await db.create_promo(session, code, draft.get("uses", 1), user.id,
                          trial_days=draft.get("days", 0))
    await state.clear()
    uses = draft.get("uses", 1)
    days = draft.get("days", 0)
    await _edit(callback,
                "✅ <b>Промокод создан</b>\n\n"
                f"<code>{code}</code>\n\n"
                f"🔢 Активаций: <b>{'без ограничений' if uses == 0 else uses}</b>\n"
                f"⏳ Доступ: <b>{'бессрочный' if days == 0 else f'{days} дн.'}</b>\n\n"
                "Нажми на код, чтобы скопировать, и отправь пользователю.",
                kb.promo_created_kb())
    await callback.answer("Готово")


# ---- список кодов ----
async def _promo_view(session):
    promos = await db.list_promos(session)
    if not promos:
        return "🎟 <b>Промокоды</b>\n\nПока ни одного не создано.", kb.promos_menu_kb()

    live, spent = [], []
    for p in promos:
        (spent if (p.max_uses and p.used >= p.max_uses) else live).append(p)

    lines = ["🎟 <b>Промокоды</b>", ""]
    if live:
        lines.append("<b>Доступны для активации</b>")
        for p in live:
            lim = "∞" if p.max_uses == 0 else p.max_uses
            tr = f" · {p.trial_days} дн." if getattr(p, "trial_days", 0) else " · бессрочно"
            lines.append(f"  <code>{p.code}</code> — {p.used}/{lim}{tr}")
        lines.append("")
    if spent:
        lines.append("<b>История (уже использованы)</b>")
        for p in spent:
            who = f" → {p.used_by}" if getattr(p, "used_by", None) else ""
            tr = f" · {p.trial_days} дн." if getattr(p, "trial_days", 0) else ""
            lines.append(f"  <s>{p.code}</s>{tr}{who}")
        lines.append("")
    lines.append("🗑 — удалить неиспользованный код")
    return "\n".join(lines), kb.promos_kb(promos)


@router.callback_query(F.data == "adm:promos", IsAdmin())
async def promo_list(callback: CallbackQuery, session: AsyncSession, state: FSMContext):
    await state.clear()
    text, markup = await _promo_view(session)
    await _edit(callback, text, markup)
    await callback.answer()


@router.callback_query(F.data.startswith("promodelq:"), IsAdmin())
async def promo_del_ask(callback: CallbackQuery):
    code = callback.data.split(":", 1)[1]
    await _edit(callback,
                f"🗑 Удалить промокод <code>{code}</code>?\n\n"
                "Он ещё не активирован — после удаления им нельзя будет воспользоваться.",
                kb.confirm_kb2(f"promodelc:{code}", "adm:promos"))
    await callback.answer()


@router.callback_query(F.data.startswith("promodelc:"), IsAdmin())
async def promo_del_do(callback: CallbackQuery, session: AsyncSession):
    code = callback.data.split(":", 1)[1]
    p = await db.get_promo(session, code)
    if p and p.max_uses and p.used >= p.max_uses:
        await callback.answer("Код уже использован — остаётся в истории", show_alert=True)
        return
    ok = await db.delete_promo(session, code)
    text, markup = await _promo_view(session)
    await _edit(callback, text, markup)
    await callback.answer("Удалён" if ok else "Не найден")


# ==========================================================================
# Пользователи
# ==========================================================================
@router.callback_query(F.data == "adm:users", IsAdmin())
async def users_list(callback: CallbackQuery, session: AsyncSession, state: FSMContext):
    await state.clear()
    users = await db.list_users(session, limit=50)
    total, approved = await db.count_users(session)
    await _edit(callback,
                f"👥 <b>Пользователи</b>\n\n"
                f"Всего: <b>{total}</b> · с доступом: <b>{approved}</b>\n\n"
                "✅ — доступ есть, ⛔️ — нет. Нажми, чтобы открыть карточку.",
                kb.users_kb(users))
    await callback.answer()


@router.callback_query(F.data.startswith("adm:user:"), IsAdmin())
async def user_card(callback: CallbackQuery, session: AsyncSession):
    uid = int(callback.data.split(":")[2])
    u = await session.get(db.AppUser, uid)
    if not u:
        await callback.answer("Не найден", show_alert=True)
        return
    status = "✅ доступ открыт" if u.status == "approved" else "⛔️ доступа нет"
    until = ""
    if u.access_until:
        until = f"\n⏳ Доступ до: <b>{u.access_until.strftime('%d.%m.%Y')}</b>"
    promo = f"\n🎟 Промокод: <code>{u.promo_code}</code>" if u.promo_code else ""
    n_sess = len(await db.all_finished_sessions(session, uid))
    await _edit(callback,
                f"👤 <b>{u.full_name or 'Без имени'}</b>\n"
                f"{('@' + u.username) if u.username else 'ник не указан'}\n"
                f"ID: <code>{u.id}</code>\n\n"
                f"Статус: {status}{until}{promo}\n"
                f"🏋️ Тренировок: <b>{n_sess}</b>\n"
                f"📅 С нами с: {u.created_at.strftime('%d.%m.%Y')}",
                kb.user_card_kb(u))
    await callback.answer()


@router.callback_query(F.data.startswith("adm:approve:"), IsAdmin())
async def user_approve(callback: CallbackQuery, session: AsyncSession):
    uid = int(callback.data.split(":")[2])
    await db.set_status(session, uid, "approved")
    await db.set_access_until(session, uid, None)
    u = await session.get(db.AppUser, uid)
    await callback.answer("Доступ выдан")
    await user_card(callback, session)


@router.callback_query(F.data.startswith("adm:revoke:"), IsAdmin())
async def user_revoke(callback: CallbackQuery, session: AsyncSession):
    uid = int(callback.data.split(":")[2])
    await db.set_status(session, uid, "pending")
    await callback.answer("Доступ забран")
    await user_card(callback, session)
