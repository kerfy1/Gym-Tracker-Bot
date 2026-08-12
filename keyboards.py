from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup
from aiogram.utils.keyboard import InlineKeyboardBuilder

from seed_data import CATEGORIES


def main_menu(has_active: bool) -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    if has_active:
        b.button(text="▶️ Продолжить тренировку", callback_data="sess:resume")
    else:
        b.button(text="🏋️ Начать тренировку", callback_data="menu:start")
    b.button(text="📝 Записать текстом", callback_data="menu:free")
    b.button(text="✏️ Последняя тренировка", callback_data="menu:last")
    b.button(text="🛠 Мои упражнения", callback_data="menu:exmgr")
    b.button(text="💪 Мои тренировки", callback_data="menu:history")
    b.button(text="📈 Рекомендации", callback_data="menu:rec")
    b.button(text="👤 Профиль", callback_data="menu:profile")
    b.button(text="❓ Помощь", callback_data="menu:help")
    b.adjust(1)
    return b.as_markup()


def choose_preset_kb(presets) -> InlineKeyboardMarkup:
    """Выбор пресета перед тренировкой (когда активных больше одного)."""
    b = InlineKeyboardBuilder()
    for p in presets:
        b.button(text=p.name, callback_data=f"usepset:{p.id}")
    b.adjust(1)
    b.row(InlineKeyboardButton(text="⬅️ Меню", callback_data="menu:home"))
    return b.as_markup()


def categories_kb(prefix: str = "cat", categories=None) -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    items = [(c.key, c.title) for c in categories] if categories else list(CATEGORIES.items())
    widths = []
    for key, title in items:
        b.button(text=title, callback_data=f"{prefix}:{key}")
        widths.append(1 if len(title) > 16 else 2)  # длинные — на всю ширину
    b.button(text="⬅️ Назад", callback_data="menu:home")
    widths.append(1)
    b.adjust(*widths)
    return b.as_markup()


def exercises_kb(exercises, category: str, allow_extra: bool = True,
                 is_extra: bool = False) -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    for ex in exercises:
        mark = "⭐️ " if ex.is_base else ""
        b.button(text=f"{mark}{ex.name}", callback_data=f"ex:{ex.id}")
    b.adjust(1)
    tail = InlineKeyboardBuilder()
    tail.button(text="——— 🛠 Изменить список 🛠 ———", callback_data=f"exmgr:{category}")
    if is_extra:
        # мы в «чужой» группе, добиваем её в рамках текущей тренировки
        tail.button(text="⬅️ К основной тренировке", callback_data="sess:resume")
    elif allow_extra:
        tail.button(text="🦾 Добить другую группу", callback_data="sess:extra")
    tail.button(text="📋 Записано / правки", callback_data="sess:log")
    tail.button(text="💬 Комментарий", callback_data="sess:comment")
    tail.button(text="📝 Ввести текстом", callback_data="menu:free")
    tail.button(text="✅ Закончить тренировку", callback_data="sess:finish")
    tail.adjust(1)
    return InlineKeyboardMarkup(inline_keyboard=b.export() + tail.export())


def active_ex_kb() -> InlineKeyboardMarkup:
    """Клавиатура под активным упражнением (подходы вводятся подряд)."""
    b = InlineKeyboardBuilder()
    b.button(text="✏️ Изменить последний подход", callback_data="sess:editlast")
    b.button(text="⬅️ К упражнениям", callback_data="sess:resume")
    b.adjust(1)
    return b.as_markup()


def confirm_kb2(yes_cb: str, no_cb: str, yes_text: str = "✅ Да") -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    b.button(text=yes_text, callback_data=yes_cb)
    b.button(text="↩️ Отмена", callback_data=no_cb)
    b.adjust(2)
    return b.as_markup()


def skip_kb(cb: str) -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    b.button(text="⏭ Пропустить", callback_data=cb)
    return b.as_markup()


# ---- менеджер списка упражнений ----
def exmgr_home_kb(categories) -> InlineKeyboardMarkup:
    """Корневой экран «Мои упражнения»: группы + управление группами + импорт."""
    b = InlineKeyboardBuilder()
    widths = []
    for c in categories:
        b.button(text=c.title, callback_data=f"exmgr:{c.key}")
        widths.append(1 if len(c.title) > 16 else 2)
    b.adjust(*widths)
    tail = InlineKeyboardBuilder()
    tail.button(text="🧩 Группы мышц", callback_data="catmgr")
    tail.button(text="🗂 Пресеты тренировок", callback_data="psets")
    tail.button(text="📥 Импорт списка", callback_data="eximport")
    tail.button(text="🏠 Меню", callback_data="menu:home")
    tail.adjust(1)
    return InlineKeyboardMarkup(inline_keyboard=b.export() + tail.export())


def exmgr_list_kb(exercises, category: str, has_active: bool = False) -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    for ex in exercises:
        mark = "⭐️ " if ex.is_base else ""
        b.button(text=f"{mark}{ex.name}", callback_data=f"exi:{category}:{ex.id}")
    b.adjust(1)
    tail = InlineKeyboardBuilder()
    tail.button(text="➕ Добавить упражнение", callback_data=f"exadd:{category}")
    if has_active:
        # во время тренировки — только добавление и возврат к тренировке
        tail.button(text="⬅️ К тренировке", callback_data="sess:resume")
    else:
        tail.button(text="📥 Импорт списка", callback_data="eximport")
        tail.button(text="⬅️ Назад", callback_data="menu:exmgr")
    tail.button(text="🏠 Меню", callback_data="menu:home")
    tail.adjust(1)
    return InlineKeyboardMarkup(inline_keyboard=b.export() + tail.export())


def catmgr_kb(categories) -> InlineKeyboardMarkup:
    """Управление группами мышц."""
    b = InlineKeyboardBuilder()
    widths = []
    for c in categories:
        b.button(text=c.title, callback_data=f"cati:{c.id}")
        widths.append(1 if len(c.title) > 16 else 2)
    b.adjust(*widths)
    tail = InlineKeyboardBuilder()
    tail.button(text="➕ Добавить группу", callback_data="catadd")
    tail.button(text="⬅️ Назад", callback_data="menu:exmgr")
    tail.adjust(1)
    return InlineKeyboardMarkup(inline_keyboard=b.export() + tail.export())


def catitem_kb(cat) -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    b.button(text="⬆️ Вверх", callback_data=f"catmv:{cat.id}:-1")
    b.button(text="⬇️ Вниз", callback_data=f"catmv:{cat.id}:1")
    b.button(text="✏️ Переименовать", callback_data=f"catren:{cat.id}")
    b.button(text="🗑 Удалить группу", callback_data=f"catdelq:{cat.id}")
    b.button(text="⬅️ К группам", callback_data="catmgr")
    b.adjust(2, 1, 1, 1)
    return b.as_markup()


def import_kb() -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    b.button(text="⬅️ Назад", callback_data="menu:exmgr")
    return b.as_markup()


def import_confirm_kb(can_add_preset: bool = True) -> InlineKeyboardMarkup:
    return import_target_kb(can_add_preset)


def history_kb(sessions, titles: dict) -> InlineKeyboardMarkup:
    """Последние тренировки (старые сверху, свежие снизу) + выгрузка файлом."""
    b = InlineKeyboardBuilder()
    for ws in sessions:
        d = ws.started_at.strftime("%d.%m")
        b.button(text=f"{d} · {titles.get(ws.category, ws.category)}",
                 callback_data=f"hist:{ws.id}")
    b.adjust(1)
    tail = InlineKeyboardBuilder()
    tail.button(text="📤 Выгрузить всю историю файлом", callback_data="hist:export")
    tail.button(text="🏠 Меню", callback_data="menu:home")
    tail.adjust(1)
    return InlineKeyboardMarkup(inline_keyboard=b.export() + tail.export())


def export_format_kb() -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    b.button(text="📄 Текст (для нейросети)", callback_data="exp:txt")
    b.button(text="🗂 JSON (для программ)", callback_data="exp:json")
    b.button(text="📦 Оба файла", callback_data="exp:both")
    b.button(text="⬅️ Назад", callback_data="menu:history")
    b.adjust(1)
    return b.as_markup()


def comments_kb(comments, back_cb: str = "log:back") -> InlineKeyboardMarkup:
    """Список комментариев с кнопками правки/удаления."""
    b = InlineKeyboardBuilder()
    rows = []
    for c in comments:
        preview = (c.text[:28] + "…") if len(c.text) > 29 else c.text
        b.button(text=f"✏️ {c.created_at.strftime('%d.%m %H:%M')} {preview}",
                 callback_data=f"cedit:{c.id}")
        b.button(text="🗑", callback_data=f"cdelq:{c.id}")
        rows.append(2)
    tail = InlineKeyboardBuilder()
    tail.button(text="➕ Добавить комментарий", callback_data="cadd")
    tail.button(text="⬅️ Назад", callback_data=back_cb)
    tail.adjust(1)
    b.adjust(*rows) if rows else b.adjust(1)
    return InlineKeyboardMarkup(inline_keyboard=b.export() + tail.export())


def comment_edit_kb(cid: int) -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    b.button(text="⬅️ К комментариям", callback_data="log:comment")
    b.adjust(1)
    return b.as_markup()


def freetext_kb() -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    b.button(text="⬅️ Назад", callback_data="free:cancel")
    return b.as_markup()


def exmgr_item_kb(ex, category: str) -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    b.button(text="⬆️ Вверх", callback_data=f"exmv:{category}:{ex.id}:-1")
    b.button(text="⬇️ Вниз", callback_data=f"exmv:{category}:{ex.id}:1")
    star = "☆ Снять звезду" if ex.is_base else "⭐️ Сделать базовым"
    b.button(text=star, callback_data=f"exstar:{category}:{ex.id}")
    b.button(text="✏️ Переименовать", callback_data=f"exren:{category}:{ex.id}")
    b.button(text="🗑 Удалить", callback_data=f"exdelq:{category}:{ex.id}")
    b.button(text="⬅️ К списку", callback_data=f"exmgr:{category}")
    b.adjust(2, 1, 1, 1, 1)
    return b.as_markup()


def back_only_kb(cb: str) -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    b.button(text="⬅️ Назад", callback_data=cb)
    return b.as_markup()


def sets_editor_kb(sets, is_active: bool) -> InlineKeyboardMarkup:
    """Список подходов упражнения: каждый можно править/удалять по отдельности."""
    from services.workout import fmt_sets as _f
    b = InlineKeyboardBuilder()
    rows = []
    for i, st in enumerate(sets, start=1):
        label = _f([(st.weight, st.reps)])
        b.button(text=f"✏️ #{i}: {label}", callback_data=f"setedit:{st.id}")
        b.button(text="🗑", callback_data=f"setdel:{st.id}")
        rows.append(2)
    tail = InlineKeyboardBuilder()
    tail.button(text="➕ Добавить подход", callback_data="setadd")
    tail.button(text="⬅️ Назад", callback_data="log:back")
    tail.adjust(1)
    b.adjust(*rows) if rows else b.adjust(1)
    return InlineKeyboardMarkup(inline_keyboard=b.export() + tail.export())


def log_edit_kb(groups, is_active: bool) -> InlineKeyboardMarkup:
    """Клавиатура правок: по каждому упражнению ✏️ изменить / 🗑 удалить."""
    b = InlineKeyboardBuilder()
    rows = []
    for idx, g in enumerate(groups):
        b.button(text=f"✏️ {g['name']}", callback_data=f"logedit:{idx}")
        b.button(text="🗑", callback_data=f"logdel:{idx}")
        rows.append(2)
    tail = InlineKeyboardBuilder()
    tail.button(text="💬 Изменить комментарий", callback_data="log:comment")
    if not is_active:
        tail.button(text="🗑 Удалить всю тренировку", callback_data="logdelall")
    if is_active:
        tail.button(text="⬅️ К упражнениям", callback_data="sess:resume")
    else:
        tail.button(text="⬅️ Меню", callback_data="menu:home")
    tail.adjust(1)
    b.adjust(*rows) if rows else b.adjust(1)
    return InlineKeyboardMarkup(inline_keyboard=b.export() + tail.export())


def confirm_kb() -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    b.button(text="✅ Записать", callback_data="free:confirm")
    b.button(text="✏️ Заново", callback_data="free:cancel")
    b.adjust(2)
    return b.as_markup()


def profile_kb() -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    b.button(text="✏️ Дополнить/изменить", callback_data="prof:edit")
    b.button(text="⬅️ Меню", callback_data="menu:home")
    b.adjust(1)
    return b.as_markup()


def admin_kb() -> InlineKeyboardMarkup:
    """Главный экран админки: две вкладки."""
    b = InlineKeyboardBuilder()
    b.button(text="🎟 Промокоды", callback_data="adm:promos_menu")
    b.button(text="👥 Пользователи", callback_data="adm:users")
    b.adjust(1)
    return b.as_markup()


def promos_menu_kb() -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    b.button(text="➕ Создать промокод", callback_data="adm:promo")
    b.button(text="📋 Список кодов", callback_data="adm:promos")
    b.button(text="⬅️ В админку", callback_data="adm:home")
    b.adjust(1)
    return b.as_markup()


# ---- конструктор промокода на кнопках ----
def promo_builder_kb(draft: dict) -> InlineKeyboardMarkup:
    """Конструктор промокода: активации / срок / код. draft: {code, uses, days}"""
    uses = draft.get("uses", 1)
    days = draft.get("days", 0)

    row_uses = InlineKeyboardBuilder()
    for n, label in ((1, "1"), (5, "5"), (10, "10"), (0, "∞")):
        row_uses.button(text=("• " if uses == n else "") + label, callback_data=f"pb:uses:{n}")
    row_uses.adjust(4)

    row_days = InlineKeyboardBuilder()
    for d, label in ((7, "7 дн"), (30, "30 дн"), (90, "90 дн"), (0, "навсегда")):
        row_days.button(text=("• " if days == d else "") + label, callback_data=f"pb:days:{d}")
    row_days.adjust(4)

    tail = InlineKeyboardBuilder()
    tail.button(text="🔑 Задать своё слово", callback_data="pb:code")
    tail.button(text="✅ Создать", callback_data="pb:create")
    tail.button(text="⬅️ Назад", callback_data="adm:promos_menu")
    tail.adjust(1)

    return InlineKeyboardMarkup(
        inline_keyboard=row_uses.export() + row_days.export() + tail.export())


def promo_created_kb() -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    b.button(text="➕ Создать ещё", callback_data="adm:promo")
    b.button(text="📋 Список кодов", callback_data="adm:promos")
    b.button(text="⬅️ В админку", callback_data="adm:home")
    b.adjust(1)
    return b.as_markup()


def promos_kb(promos) -> InlineKeyboardMarkup:
    """Список кодов: удалять можно только те, что ещё можно активировать."""
    b = InlineKeyboardBuilder()
    rows = []
    for p in promos:
        spent = p.max_uses and p.used >= p.max_uses
        if spent:
            continue                      # использованные остаются как история
        b.button(text=f"🗑 {p.code}", callback_data=f"promodelq:{p.code}")
        rows.append(1)
    tail = InlineKeyboardBuilder()
    tail.button(text="⬅️ Назад", callback_data="adm:promos_menu")
    tail.adjust(1)
    b.adjust(*rows) if rows else b.adjust(1)
    return InlineKeyboardMarkup(inline_keyboard=b.export() + tail.export())


def users_kb(users) -> InlineKeyboardMarkup:
    """Пользователи: тап открывает карточку."""
    b = InlineKeyboardBuilder()
    for u in users:
        if u.is_admin:
            continue
        mark = "✅" if u.status == "approved" else "⛔️"
        name = f"@{u.username}" if u.username else (u.full_name or str(u.id))
        b.button(text=f"{mark} {name}", callback_data=f"adm:user:{u.id}")
    b.button(text="⬅️ В админку", callback_data="adm:home")
    b.adjust(1)
    return b.as_markup()


def user_card_kb(u) -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    if u.status == "approved":
        b.button(text="🚫 Забрать доступ", callback_data=f"adm:revoke:{u.id}")
    else:
        b.button(text="✅ Выдать доступ", callback_data=f"adm:approve:{u.id}")
    b.button(text="⬅️ К списку", callback_data="adm:users")
    b.adjust(1)
    return b.as_markup()


def presets_kb(presets, active_ids, max_presets: int) -> InlineKeyboardMarkup:
    active_ids = set(active_ids or [])
    b = InlineKeyboardBuilder()
    for p in presets:
        mark = "✅ " if p.id in active_ids else "☐ "
        b.button(text=f"{mark}{p.name}", callback_data=f"pset:{p.id}")
    b.adjust(1)
    tail = InlineKeyboardBuilder()
    if len(presets) < max_presets:
        tail.button(text="➕ Новый пресет", callback_data="psetadd")
    tail.button(text="♻️ Сбросить по умолчанию", callback_data="psetreset")
    tail.button(text="📥 Импорт списка", callback_data="eximport")
    tail.button(text="⬅️ Назад", callback_data="menu:exmgr")
    tail.adjust(1)
    return InlineKeyboardMarkup(inline_keyboard=b.export() + tail.export())


def preset_item_kb(p, is_active: bool) -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    if is_active:
        b.button(text="☐ Убрать из активных", callback_data=f"psetuse:{p.id}")
    else:
        b.button(text="✅ Сделать активным", callback_data=f"psetuse:{p.id}")
    b.button(text="✏️ Переименовать", callback_data=f"psetren:{p.id}")
    b.button(text="🗑 Удалить пресет", callback_data=f"psetdelq:{p.id}")
    b.button(text="⬅️ К пресетам", callback_data="psets")
    b.adjust(1)
    return b.as_markup()


def preset_full_kb(presets) -> InlineKeyboardMarkup:
    """Лимит пресетов исчерпан — предложить удалить один."""
    b = InlineKeyboardBuilder()
    for p in presets:
        b.button(text=f"🗑 {p.name}", callback_data=f"psetdelq:{p.id}")
    b.adjust(1)
    tail = InlineKeyboardBuilder()
    tail.button(text="↩️ Отмена", callback_data="psets")
    tail.adjust(1)
    return InlineKeyboardMarkup(inline_keyboard=b.export() + tail.export())


def preset_reset_kb() -> InlineKeyboardMarkup:
    """Подтверждение сброса пресетов к стандартному."""
    b = InlineKeyboardBuilder()
    b.button(text="♻️ Да, сбросить", callback_data="psetresetc")
    b.button(text="↩️ Отмена", callback_data="psets")
    b.adjust(1)
    return b.as_markup()


def import_target_kb(can_add_preset: bool) -> InlineKeyboardMarkup:
    """Куда импортировать распознанную программу."""
    b = InlineKeyboardBuilder()
    b.button(text="🆕 Как новый пресет", callback_data="imp:new")
    b.button(text="➕ Добавить в текущий", callback_data="imp:add")
    b.button(text="♻️ Заменить текущий", callback_data="imp:replace")
    b.button(text="↩️ Отмена", callback_data="menu:exmgr")
    b.adjust(1)
    return b.as_markup()


def back_home_kb() -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    b.button(text="⬅️ Меню", callback_data="menu:home")
    return b.as_markup()
