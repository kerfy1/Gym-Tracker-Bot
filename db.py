from __future__ import annotations

import os
import re
from datetime import datetime, timedelta, timezone

from sqlalchemy import (BigInteger, Boolean, DateTime, Float, ForeignKey,
                        Integer, String, Text, delete, func, select, update)
from sqlalchemy.ext.asyncio import (AsyncSession, async_sessionmaker,
                                    create_async_engine)
from sqlalchemy.orm import (DeclarativeBase, Mapped, mapped_column, relationship)

from config import config
from seed_data import CATEGORIES as SEED_CATEGORIES
from seed_data import LEGACY_TITLES, SEED_EXERCISES, SEED_VERSION


def now() -> datetime:
    return datetime.now(timezone.utc)


def now_naive() -> datetime:
    """Наивный UTC — для полей/сравнений срока доступа (без tz, как хранит sqlite)."""
    return datetime.utcnow()


class Base(DeclarativeBase):
    pass


class AppUser(Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)  # telegram id
    status: Mapped[str] = mapped_column(String(16), default="pending")  # pending|approved
    is_admin: Mapped[bool] = mapped_column(Boolean, default=False)
    promo_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    username: Mapped[str | None] = mapped_column(String(64), nullable=True)     # @nick
    full_name: Mapped[str | None] = mapped_column(String(128), nullable=True)   # имя из Telegram
    access_until: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)  # None = бессрочно
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)


class Exercise(Base):
    __tablename__ = "exercises"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)  # None = глобальное
    category: Mapped[str] = mapped_column(String(16), index=True)
    name: Mapped[str] = mapped_column(String(128))
    slot: Mapped[str | None] = mapped_column(String(48), nullable=True)
    is_base: Mapped[bool] = mapped_column(Boolean, default=False)
    order_index: Mapped[int] = mapped_column(Integer, default=0)
    active: Mapped[bool] = mapped_column(Boolean, default=True)


class WorkoutSession(Base):
    __tablename__ = "sessions"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(BigInteger, index=True)
    category: Mapped[str] = mapped_column(String(16))
    status: Mapped[str] = mapped_column(String(16), default="active")  # active|finished
    started_at: Mapped[datetime] = mapped_column(DateTime, default=now)
    ended_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    comment: Mapped[str | None] = mapped_column(Text, nullable=True)
    sets: Mapped[list["SetLog"]] = relationship(back_populates="session")


class CatFork(Base):
    """Отметка, что пользователь «форкнул» библиотеку категории под себя
    (после этого список упражнений редактируется свободно и глобальные скрыты)."""
    __tablename__ = "cat_forks"
    user_id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    category: Mapped[str] = mapped_column(String(16), primary_key=True)


class Preset(Base):
    """Пресет = сохранённая программа тренировок (набор блоков). Максимум MAX_PRESETS."""
    __tablename__ = "presets"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(BigInteger, index=True)
    name: Mapped[str] = mapped_column(String(64))
    is_current: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)


class Category(Base):
    """Блок тренировки (напр. «Грудь + трицепс»). user_id NULL = глобальный сид."""
    __tablename__ = "categories"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, index=True)
    preset_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    key: Mapped[str] = mapped_column(String(32), index=True)
    title: Mapped[str] = mapped_column(String(64))
    order_index: Mapped[int] = mapped_column(Integer, default=0)
    active: Mapped[bool] = mapped_column(Boolean, default=True)


class SessionComment(Base):
    """Отдельный комментарий к тренировке (наслаиваются, сортируются по времени)."""
    __tablename__ = "session_comments"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    session_id: Mapped[int] = mapped_column(ForeignKey("sessions.id"), index=True)
    text: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)


class Recommendation(Base):
    """Кэш рекомендаций: перегенерируем только при новых данных / по лимиту."""
    __tablename__ = "recommendations"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(BigInteger, index=True)
    text: Mapped[str] = mapped_column(Text)
    fingerprint: Mapped[str] = mapped_column(String(64))  # отпечаток данных на момент генерации
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)


class LlmUsage(Base):
    """Лог обращений к LLM — для недельных лимитов (админ без лимитов)."""
    __tablename__ = "llm_usage"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(BigInteger, index=True)
    kind: Mapped[str] = mapped_column(String(24), index=True)  # rec | import | freetext | profile
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)


class Meta(Base):
    """Служебные значения (версия сида и т.п.)."""
    __tablename__ = "meta"
    key: Mapped[str] = mapped_column(String(32), primary_key=True)
    value: Mapped[str] = mapped_column(String(128))


class SetLog(Base):
    __tablename__ = "sets"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    session_id: Mapped[int] = mapped_column(ForeignKey("sessions.id"), index=True)
    exercise_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    exercise_name: Mapped[str] = mapped_column(String(128))
    slot: Mapped[str | None] = mapped_column(String(48), nullable=True)
    weight: Mapped[float | None] = mapped_column(Float, nullable=True)
    reps: Mapped[int | None] = mapped_column(Integer, nullable=True)
    set_index: Mapped[int] = mapped_column(Integer, default=1)
    note: Mapped[str | None] = mapped_column(String(64), nullable=True)  # напр. «Гантели по 27,5 кг»
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)
    session: Mapped[WorkoutSession] = relationship(back_populates="sets")


class PromoCode(Base):
    __tablename__ = "promos"
    code: Mapped[str] = mapped_column(String(64), primary_key=True)
    max_uses: Mapped[int] = mapped_column(Integer, default=0)  # 0 = безлимит
    used: Mapped[int] = mapped_column(Integer, default=0)
    trial_days: Mapped[int] = mapped_column(Integer, default=0)  # 0 = бессрочный доступ
    used_by: Mapped[str | None] = mapped_column(String(255), nullable=True)  # кто активировал
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_by: Mapped[int] = mapped_column(BigInteger)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)


# --------------------------------------------------------------------------
# Engine / init
# --------------------------------------------------------------------------
os.makedirs(os.path.dirname(config.db_path) or ".", exist_ok=True)
engine = create_async_engine(f"sqlite+aiosqlite:///{config.db_path}", echo=False)
Sessionmaker = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)


async def _ensure_columns() -> None:
    """Лёгкая миграция: добавить новые колонки в уже существующую БД."""
    migrations = [
        ("users", "access_until", "ALTER TABLE users ADD COLUMN access_until DATETIME"),
        ("promos", "trial_days", "ALTER TABLE promos ADD COLUMN trial_days INTEGER DEFAULT 0"),
        ("exercises", "order_index", "ALTER TABLE exercises ADD COLUMN order_index INTEGER DEFAULT 0"),
        ("sessions", "comment", "ALTER TABLE sessions ADD COLUMN comment TEXT"),
        ("categories", "preset_id", "ALTER TABLE categories ADD COLUMN preset_id INTEGER"),
        ("users", "username", "ALTER TABLE users ADD COLUMN username VARCHAR(64)"),
        ("users", "full_name", "ALTER TABLE users ADD COLUMN full_name VARCHAR(128)"),
        ("promos", "used_by", "ALTER TABLE promos ADD COLUMN used_by VARCHAR(255)"),
        ("sets", "note", "ALTER TABLE sets ADD COLUMN note VARCHAR(64)"),
    ]
    async with engine.begin() as conn:
        for table, col, ddl in migrations:
            rows = await conn.exec_driver_sql(f"PRAGMA table_info({table})")
            cols = [r[1] for r in rows.fetchall()]
            if col not in cols:
                await conn.exec_driver_sql(ddl)


async def init_db() -> None:
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    await _ensure_columns()
    async with Sessionmaker() as s:
        await _sync_global_seed(s)
        await _migrate_comments(s)


async def _sync_global_seed(s: AsyncSession) -> None:
    """Обновляет ГЛОБАЛЬНУЮ библиотеку (user_id IS NULL) до текущей версии сида.

    Личные списки пользователей (user_id != NULL) не трогаются вообще — у тех, кто
    уже правил свой список, всё остаётся как было. Старые глобальные записи не
    удаляются, а скрываются (active=False), чтобы не сломать ссылки в истории.
    """
    row = await s.get(Meta, "seed_version")
    current = int(row.value) if row and row.value.isdigit() else 0
    if current == SEED_VERSION:
        return

    # 1) ЗАЩИТА СУЩЕСТВУЮЩИХ ПОЛЬЗОВАТЕЛЕЙ.
    # У тех, кто уже пользовался ботом, но ещё не имеет личных категорий, восстанавливаем
    # их группы: из текущих глобальных, а если таблицы категорий ещё не было (старая БД) —
    # из ключей их собственных упражнений/тренировок. Иначе новый сид увёл бы их списки.
    old_titles = {c.key: c.title for c in await s.scalars(
        select(Category).where(Category.user_id.is_(None)))}

    uids: set[int] = set()
    for q in (select(Exercise.user_id).where(Exercise.user_id.is_not(None)).distinct(),
              select(CatFork.user_id).distinct(),
              select(WorkoutSession.user_id).distinct()):
        uids.update(x for x in await s.scalars(q) if x)

    for uid in uids:
        has_personal = await s.scalar(
            select(func.count()).select_from(Category).where(Category.user_id == uid))
        if has_personal:
            continue
        keys = [k for k in await s.scalars(
            select(Exercise.category).where(Exercise.user_id == uid).distinct())]
        if not keys:
            keys = [k for k in await s.scalars(
                select(WorkoutSession.category).where(WorkoutSession.user_id == uid).distinct())]
        if not keys:
            continue  # чистый пользователь -> получит новый сид
        order = list(LEGACY_TITLES.keys())
        keys.sort(key=lambda k: order.index(k) if k in order else 99)
        for i, k in enumerate(keys):
            title = old_titles.get(k) or LEGACY_TITLES.get(k) or k
            s.add(Category(user_id=uid, key=k, title=title, order_index=i, active=True))
    await s.flush()

    # 2) спрятать прошлую глобальную библиотеку
    await s.execute(update(Exercise).where(Exercise.user_id.is_(None)).values(active=False))
    await s.execute(update(Category).where(Category.user_id.is_(None)).values(active=False))

    # вписать новую (или переиспользовать существующие строки по ключу/названию)
    for i, (key, title) in enumerate(SEED_CATEGORIES.items()):
        c = await s.scalar(select(Category).where(Category.user_id.is_(None), Category.key == key))
        if c:
            c.title, c.order_index, c.active = title, i, True
        else:
            s.add(Category(user_id=None, key=key, title=title, order_index=i, active=True))

    for i, (cat, name, slot, is_base) in enumerate(SEED_EXERCISES):
        e = await s.scalar(select(Exercise).where(
            Exercise.user_id.is_(None), Exercise.category == cat, Exercise.name == name))
        if e:
            e.slot, e.is_base, e.order_index, e.active = slot, is_base, i, True
        else:
            s.add(Exercise(user_id=None, category=cat, name=name, slot=slot,
                           is_base=is_base, order_index=i, active=True))

    if row:
        row.value = str(SEED_VERSION)
    else:
        s.add(Meta(key="seed_version", value=str(SEED_VERSION)))
    await s.commit()


async def _migrate_comments(s: AsyncSession) -> None:
    """Переносит старое текстовое поле sessions.comment в таблицу session_comments.
    Идемпотентно: сессии, у которых уже есть строки-комментарии, пропускаются."""
    rows = list(await s.scalars(
        select(WorkoutSession).where(WorkoutSession.comment.is_not(None),
                                     WorkoutSession.comment != "")))
    if not rows:
        return
    changed = False
    for ws in rows:
        has = await s.scalar(select(func.count()).select_from(SessionComment)
                             .where(SessionComment.session_id == ws.id))
        if has:
            continue
        base = ws.started_at or now_naive()
        for i, line in enumerate([x for x in (ws.comment or "").split("\n") if x.strip()]):
            text = re.sub(r"^\[\d{2}\.\d{2} \d{2}:\d{2}\]\s*", "", line).strip()
            if text:
                s.add(SessionComment(session_id=ws.id, text=text,
                                     created_at=base + timedelta(seconds=i)))
                changed = True
    if changed:
        await s.commit()


# --------------------------------------------------------------------------
# Users
# --------------------------------------------------------------------------
async def get_or_create_user(s: AsyncSession, uid: int, is_admin: bool = False,
                             username: str | None = None,
                             full_name: str | None = None) -> AppUser:
    user = await s.get(AppUser, uid)
    if user is None:
        user = AppUser(id=uid, status="approved" if is_admin else "pending", is_admin=is_admin,
                       username=username, full_name=full_name)
        s.add(user)
        await s.flush()
        return user
    if is_admin and not user.is_admin:
        user.is_admin = True
        user.status = "approved"
    # ник мог поменяться — обновляем
    if username and user.username != username:
        user.username = username
    if full_name and user.full_name != full_name:
        user.full_name = full_name
    return user


def user_label(u: AppUser) -> str:
    """Читаемое имя пользователя для админки: @nick · Имя (id)."""
    parts = []
    if u.username:
        parts.append(f"@{u.username}")
    if u.full_name and u.full_name != u.username:
        parts.append(u.full_name)
    name = " · ".join(parts) if parts else "без ника"
    return f"{name} ({u.id})"


async def set_status(s: AsyncSession, uid: int, status: str) -> None:
    user = await s.get(AppUser, uid)
    if user:
        user.status = status


async def set_access_until(s: AsyncSession, uid: int, until: datetime | None) -> None:
    user = await s.get(AppUser, uid)
    if user:
        user.access_until = until


def access_expired(user: AppUser) -> bool:
    """True, если у пользователя был срочный доступ и он истёк."""
    return bool(user.access_until) and user.access_until < now_naive()


async def list_users(s: AsyncSession, limit: int = 30) -> list[AppUser]:
    return list(await s.scalars(select(AppUser).order_by(AppUser.created_at.desc()).limit(limit)))


async def count_users(s: AsyncSession) -> tuple[int, int]:
    total = await s.scalar(select(func.count()).select_from(AppUser)) or 0
    approved = await s.scalar(select(func.count()).select_from(AppUser).where(AppUser.status == "approved")) or 0
    return total, approved


# --------------------------------------------------------------------------
# Exercises
# --------------------------------------------------------------------------
# --------------------------------------------------------------------------
# Категории (группы мышц) — редактируемые пользователем
# --------------------------------------------------------------------------
MAX_PRESETS = 3


# --------------------------------------------------------------------------
# Пресеты (сохранённые программы)
# --------------------------------------------------------------------------
async def list_presets(s: AsyncSession, uid: int) -> list[Preset]:
    return list(await s.scalars(
        select(Preset).where(Preset.user_id == uid).order_by(Preset.created_at, Preset.id)))


async def active_presets(s: AsyncSession, uid: int) -> list[Preset]:
    """Все отмеченные пресеты. Их может быть несколько — тогда бот спросит,
    по какому тренируемся сегодня."""
    rows = list(await s.scalars(
        select(Preset).where(Preset.user_id == uid, Preset.is_current == True)  # noqa: E712
        .order_by(Preset.created_at, Preset.id)))
    if rows:
        return rows
    presets = await list_presets(s, uid)
    if presets:
        presets[0].is_current = True
        return [presets[0]]
    return []


async def current_preset(s: AsyncSession, uid: int) -> Preset | None:
    """Пресет «по умолчанию»: единственный активный или первый из отмеченных."""
    rows = await active_presets(s, uid)
    return rows[0] if rows else None


async def toggle_preset(s: AsyncSession, uid: int, pid: int) -> bool:
    """Ставит/снимает галочку. Последнюю снять нельзя. -> новое состояние."""
    p = await s.get(Preset, pid)
    if not p or p.user_id != uid:
        return False
    if p.is_current:
        others = [x for x in await active_presets(s, uid) if x.id != pid]
        if not others:
            return True          # единственный активный — оставляем
        p.is_current = False
        return False
    p.is_current = True
    return True


async def ensure_preset(s: AsyncSession, uid: int) -> Preset:
    """Гарантирует наличие пресета с содержимым.
    - есть пресет -> вернуть его;
    - есть личные блоки без пресета (старая схема) -> завернуть их в «Моя программа»;
    - нет ничего -> скопировать стандартную программу (как у нового пользователя).
    """
    cur = await current_preset(s, uid)
    if cur:
        return cur
    orphan = list(await s.scalars(
        select(Category).where(Category.user_id == uid, Category.preset_id.is_(None),
                               Category.active == True)))  # noqa: E712
    if not orphan:
        return await seed_personal(s, uid)
    p = Preset(user_id=uid, name="Моя программа", is_current=True)
    s.add(p)
    await s.flush()
    for c in orphan:
        c.preset_id = p.id
    await s.flush()
    return p


async def create_preset(s: AsyncSession, uid: int, name: str,
                        exclusive: bool = True) -> Preset:
    """exclusive=True — новый пресет становится единственным активным
    (обычный импорт «как новый пресет»); False — просто добавляется к отмеченным."""
    await ensure_preset(s, uid)
    if exclusive:
        await s.execute(update(Preset).where(Preset.user_id == uid).values(is_current=False))
    p = Preset(user_id=uid, name=name.strip()[:64] or "Программа", is_current=True)
    s.add(p)
    await s.flush()
    return p


async def switch_preset(s: AsyncSession, uid: int, pid: int) -> None:
    await s.execute(update(Preset).where(Preset.user_id == uid).values(is_current=False))
    p = await s.get(Preset, pid)
    if p and p.user_id == uid:
        p.is_current = True


async def rename_preset(s: AsyncSession, uid: int, pid: int, name: str) -> None:
    p = await s.get(Preset, pid)
    if p and p.user_id == uid:
        p.name = name.strip()[:64]


async def seed_personal(s: AsyncSession, uid: int, preset_name: str = "Моя программа") -> Preset:
    """Создаёт пользователю ОДИН пресет и копирует в него стандартную программу
    (глобальные блоки + упражнения). Именно так выглядит бот «из коробки»."""
    p = Preset(user_id=uid, name=preset_name, is_current=True)
    s.add(p)
    await s.flush()

    g_cats = list(await s.scalars(
        select(Category).where(Category.user_id.is_(None), Category.active == True)  # noqa: E712
        .order_by(Category.order_index, Category.id)))
    for i, g in enumerate(g_cats):
        s.add(Category(user_id=uid, preset_id=p.id, key=g.key, title=g.title,
                       order_index=i, active=True))
        g_ex = list(await s.scalars(
            select(Exercise).where(Exercise.user_id.is_(None), Exercise.category == g.key,
                                   Exercise.active == True)  # noqa: E712
            .order_by(Exercise.order_index, Exercise.id)))
        for j, e in enumerate(g_ex):
            s.add(Exercise(user_id=uid, category=g.key, name=e.name, slot=e.slot,
                           is_base=e.is_base, order_index=j, active=True))
        s.add(CatFork(user_id=uid, category=g.key))
    await s.flush()
    return p


async def reset_to_defaults(s: AsyncSession, uid: int, wipe_history: bool = False) -> dict:
    """Сброс настроек пользователя к состоянию «как у нового».

    Всегда: удаляет личные блоки, упражнения, пресеты и форки — после этого
    пользователь снова видит актуальную библиотеку по умолчанию.
    wipe_history=True — дополнительно стирает тренировки, подходы, комментарии,
    рекомендации и профиль целей.
    """
    stats = {"exercises": 0, "categories": 0, "presets": 0, "sessions": 0}

    # активная тренировка мешает — закрываем
    active = await get_active_session(s, uid)
    if active:
        await s.delete(active)
        await s.flush()

    if wipe_history:
        sessions = list(await s.scalars(
            select(WorkoutSession).where(WorkoutSession.user_id == uid)))
        for ws in sessions:
            await s.execute(delete(SetLog).where(SetLog.session_id == ws.id))
            await s.execute(delete(SessionComment).where(SessionComment.session_id == ws.id))
            await s.delete(ws)
        stats["sessions"] = len(sessions)
        await s.execute(delete(Recommendation).where(Recommendation.user_id == uid))
        try:
            path = os.path.join(config.profiles_dir, f"{uid}.md")
            if os.path.exists(path):
                os.remove(path)
        except Exception:
            pass

    res = await s.execute(delete(Exercise).where(Exercise.user_id == uid))
    stats["exercises"] = res.rowcount or 0
    res = await s.execute(delete(Category).where(Category.user_id == uid))
    stats["categories"] = res.rowcount or 0
    res = await s.execute(delete(Preset).where(Preset.user_id == uid))
    stats["presets"] = res.rowcount or 0
    await s.execute(delete(CatFork).where(CatFork.user_id == uid))
    await s.flush()
    # ставим стандартную программу: ОДИН пресет со всеми блоками внутри
    await seed_personal(s, uid)
    return stats


async def delete_preset(s: AsyncSession, uid: int, pid: int) -> None:
    """Удаляет пресет: блоки и упражнения скрываются (история тренировок не трогается)."""
    p = await s.get(Preset, pid)
    if not p or p.user_id != uid:
        return
    cats = list(await s.scalars(
        select(Category).where(Category.user_id == uid, Category.preset_id == pid)))
    for c in cats:
        c.active = False
        await s.execute(update(Exercise)
                        .where(Exercise.user_id == uid, Exercise.category == c.key)
                        .values(active=False))
    was_current = p.is_current
    await s.delete(p)
    await s.flush()
    if was_current:
        rest = await list_presets(s, uid)
        if rest:
            rest[0].is_current = True


async def preset_stats(s: AsyncSession, uid: int, pid: int) -> tuple[int, int]:
    """(блоков, упражнений) в пресете."""
    cats = list(await s.scalars(
        select(Category).where(Category.user_id == uid, Category.preset_id == pid,
                               Category.active == True)))  # noqa: E712
    n_ex = 0
    for c in cats:
        n_ex += await s.scalar(
            select(func.count()).select_from(Exercise)
            .where(Exercise.user_id == uid, Exercise.category == c.key,
                   Exercise.active == True)) or 0  # noqa: E712
    return len(cats), n_ex


# --------------------------------------------------------------------------
# Блоки тренировок (категории)
# --------------------------------------------------------------------------
async def list_categories(s: AsyncSession, uid: int,
                          preset_id: int | None = None) -> list[Category]:
    """Блоки пользователя. preset_id — конкретный пресет; иначе текущий (первый активный)."""
    if preset_id is None:
        cur = await current_preset(s, uid)
        preset_id = cur.id if cur else None
    if preset_id:
        return list(await s.scalars(
            select(Category).where(Category.user_id == uid, Category.preset_id == preset_id,
                                   Category.active == True)  # noqa: E712
            .order_by(Category.order_index, Category.id)))
    personal = list(await s.scalars(
        select(Category).where(Category.user_id == uid, Category.active == True)  # noqa: E712
        .order_by(Category.order_index, Category.id)))
    if personal:
        return personal
    return list(await s.scalars(
        select(Category).where(Category.user_id.is_(None), Category.active == True)  # noqa: E712
        .order_by(Category.order_index, Category.id)))


async def categories_map(s: AsyncSession, uid: int) -> dict[str, str]:
    """Ключ -> название. Берём все личные блоки (в т.ч. из неактивных пресетов),
    чтобы история старых тренировок показывалась с правильными названиями."""
    rows = list(await s.scalars(select(Category).where(Category.user_id == uid)))
    out = {c.key: c.title for c in rows}
    for c in await s.scalars(select(Category).where(Category.user_id.is_(None))):
        out.setdefault(c.key, c.title)
    return out


async def category_title(s: AsyncSession, uid: int, key: str) -> str:
    c = await s.scalar(select(Category).where(Category.user_id == uid, Category.key == key))
    if c is None:
        c = await s.scalar(select(Category).where(Category.user_id.is_(None), Category.key == key))
    return c.title if c else SEED_CATEGORIES.get(key, key)


async def ensure_cat_fork(s: AsyncSession, uid: int) -> None:
    """Гарантирует, что у пользователя есть личный пресет с блоками.
    Наполнением занимается ensure_preset/seed_personal — здесь ничего не дублируем."""
    await ensure_preset(s, uid)


async def get_category(s: AsyncSession, cat_id: int) -> Category | None:
    return await s.get(Category, cat_id)


async def has_category(s: AsyncSession, uid: int, key: str) -> bool:
    return any(c.key == key for c in await list_categories(s, uid))


async def default_category(s: AsyncSession, uid: int) -> str:
    cats = await list_categories(s, uid)
    return cats[0].key if cats else "day1"


_TRANSLIT = {
    "а": "a", "б": "b", "в": "v", "г": "g", "д": "d", "е": "e", "ё": "e", "ж": "zh",
    "з": "z", "и": "i", "й": "y", "к": "k", "л": "l", "м": "m", "н": "n", "о": "o",
    "п": "p", "р": "r", "с": "s", "т": "t", "у": "u", "ф": "f", "х": "h", "ц": "c",
    "ч": "ch", "ш": "sh", "щ": "sch", "ъ": "", "ы": "y", "ь": "", "э": "e",
    "ю": "yu", "я": "ya",
}


def _slug(title: str) -> str:
    s = "".join(_TRANSLIT.get(ch, ch) for ch in title.lower())
    s = re.sub(r"[^a-z0-9]+", "_", s).strip("_")
    return s[:24] or "cat"


async def add_category(s: AsyncSession, uid: int, title: str,
                       preset_id: int | None = None) -> Category:
    await ensure_cat_fork(s, uid)
    title = title.strip()[:64]
    base = _slug(title)
    key, i = base, 1
    existing = {k for k in await s.scalars(
        select(Category.key).where(Category.user_id == uid))}
    while key in existing:
        i += 1
        key = f"{base}_{i}"
    if preset_id is None:
        p = await ensure_preset(s, uid)
        preset_id = p.id
    max_ord = await s.scalar(select(func.max(Category.order_index))
                             .where(Category.user_id == uid,
                                    Category.preset_id == preset_id)) or 0
    c = Category(user_id=uid, preset_id=preset_id, key=key, title=title,
                 order_index=max_ord + 1)
    s.add(c)
    await s.flush()
    return c


async def rename_category(s: AsyncSession, uid: int, cat_id: int, title: str) -> None:
    await ensure_cat_fork(s, uid)
    c = await s.get(Category, cat_id)
    if c and c.user_id == uid:
        c.title = title.strip()[:64]


async def delete_category(s: AsyncSession, uid: int, cat_id: int) -> None:
    """Скрывает группу (история и упражнения сохраняются)."""
    await ensure_cat_fork(s, uid)
    c = await s.get(Category, cat_id)
    if c and c.user_id == uid:
        c.active = False


async def move_category(s: AsyncSession, uid: int, cat_id: int, delta: int) -> None:
    await ensure_cat_fork(s, uid)
    items = await list_categories(s, uid)
    ids = [c.id for c in items]
    if cat_id not in ids:
        return
    i = ids.index(cat_id)
    j = i + delta
    if j < 0 or j >= len(items):
        return
    items[i].order_index, items[j].order_index = items[j].order_index, items[i].order_index


# --------------------------------------------------------------------------
# Exercises
# --------------------------------------------------------------------------
async def list_exercises(s: AsyncSession, uid: int, category: str) -> list[Exercise]:
    if await is_forked(s, uid, category):
        q = (select(Exercise)
             .where(Exercise.category == category, Exercise.active == True,  # noqa: E712
                    Exercise.user_id == uid)
             .order_by(Exercise.order_index, Exercise.id))
        return list(await s.scalars(q))
    q = (select(Exercise)
        .where(Exercise.category == category, Exercise.active == True,  # noqa: E712
                ((Exercise.user_id == uid) | (Exercise.user_id.is_(None))))
        .order_by(Exercise.is_base.desc(), Exercise.order_index, Exercise.id))
    return list(await s.scalars(q))


async def get_exercise(s: AsyncSession, ex_id: int) -> Exercise | None:
    return await s.get(Exercise, ex_id)


async def add_custom_exercise(s: AsyncSession, uid: int, category: str, name: str,
                            slot: str | None = None) -> Exercise:
    max_ord = await s.scalar(
        select(func.max(Exercise.order_index)).where(
            Exercise.user_id == uid, Exercise.category == category)) or 0
    ex = Exercise(user_id=uid, category=category, name=name.strip()[:128], slot=slot,
                  order_index=max_ord + 1)
    s.add(ex)
    await s.flush()
    return ex


# ---- управление списком (форк под пользователя) ----
async def is_forked(s: AsyncSession, uid: int, category: str) -> bool:
    return await s.get(CatFork, (uid, category)) is not None


async def ensure_fork(s: AsyncSession, uid: int, category: str) -> None:
    """Копирует глобальные упражнения категории в личные, чтобы их можно было
    свободно править/сортировать/удалять, не затрагивая других пользователей."""
    if await is_forked(s, uid, category):
        return
    globals_ = list(await s.scalars(
        select(Exercise).where(Exercise.category == category, Exercise.user_id.is_(None),
                               Exercise.active == True)  # noqa: E712
        .order_by(Exercise.is_base.desc(), Exercise.order_index, Exercise.id)))
    idx = 0
    for g in globals_:
        s.add(Exercise(user_id=uid, category=category, name=g.name, slot=g.slot,
                       is_base=g.is_base, order_index=idx))
        idx += 1
    customs = list(await s.scalars(
        select(Exercise).where(Exercise.category == category, Exercise.user_id == uid,
                               Exercise.active == True)  # noqa: E712
        .order_by(Exercise.order_index, Exercise.id)))
    for c in customs:
        c.order_index = idx
        idx += 1
    s.add(CatFork(user_id=uid, category=category))
    await s.flush()


async def rename_exercise(s: AsyncSession, ex_id: int, name: str) -> None:
    ex = await s.get(Exercise, ex_id)
    if not ex:
        return
    new = name.strip()[:128]
    old = ex.name
    ex.name = new
    if old == new or ex.user_id is None:
        return
    # переименовать и в истории тренировок этого пользователя (денормализованное имя в sets)
    sess_ids = select(WorkoutSession.id).where(WorkoutSession.user_id == ex.user_id)
    await s.execute(
        update(SetLog)
        .where(SetLog.session_id.in_(sess_ids), SetLog.exercise_name == old)
        .values(exercise_name=new, exercise_id=ex_id))


async def toggle_base(s: AsyncSession, ex_id: int) -> bool:
    ex = await s.get(Exercise, ex_id)
    if not ex:
        return False
    ex.is_base = not ex.is_base
    return ex.is_base


async def soft_delete_exercise(s: AsyncSession, ex_id: int) -> None:
    ex = await s.get(Exercise, ex_id)
    if ex:
        ex.active = False


async def move_exercise(s: AsyncSession, uid: int, category: str, ex_id: int, delta: int) -> None:
    """Сдвиг упражнения вверх(-1)/вниз(+1) в личном списке (меняет order_index)."""
    items = await list_exercises(s, uid, category)
    ids = [e.id for e in items]
    if ex_id not in ids:
        return
    i = ids.index(ex_id)
    j = i + delta
    if j < 0 or j >= len(items):
        return
    items[i].order_index, items[j].order_index = items[j].order_index, items[i].order_index


# --------------------------------------------------------------------------
# Sessions & sets
# --------------------------------------------------------------------------
async def import_exercises(s: AsyncSession, uid: int, items: list[dict],
                           replace: bool = False, new_preset: str | None = None,
                           exclusive: bool = True) -> dict:
    """Импорт программы. items: [{category(title), name, slot, is_base}]
    new_preset — создать новый пресет и импортировать в него (старые не трогаются).
    replace=True — заменить содержимое текущего пресета."""
    await ensure_cat_fork(s, uid)
    created = None
    if new_preset:
        created = await create_preset(s, uid, new_preset, exclusive=exclusive)
        replace = False
    # ВАЖНО: блоки ищем только внутри целевого пресета, иначе программы
    # с одинаковыми названиями дней («Неделя 1/2 → День 1») слипнутся в один блок
    target = created or await current_preset(s, uid)
    target_id = target.id if target else None
    scoped = await list_categories(s, uid, preset_id=target_id)
    cats = {c.title.lower(): c for c in scoped}
    keys = {c.key: c for c in scoped}
    stats = {"added": 0, "categories": 0, "skipped": 0}

    # сгруппировать по категории, создать недостающие
    resolved: dict[str, list[dict]] = {}
    for it in items:
        raw = str(it.get("category") or "").strip()
        if not raw:
            stats["skipped"] += 1
            continue
        c = keys.get(raw) or cats.get(raw.lower())
        if c is None:
            c = await add_category(s, uid, raw, preset_id=target_id)
            keys[c.key] = c
            cats[c.title.lower()] = c
            stats["categories"] += 1
        resolved.setdefault(c.key, []).append(it)

    for cat_key, group in resolved.items():
        await ensure_fork(s, uid, cat_key)
        if replace:
            await s.execute(update(Exercise)
                            .where(Exercise.user_id == uid, Exercise.category == cat_key)
                            .values(active=False))
            start = 0
        else:
            start = await s.scalar(select(func.max(Exercise.order_index)).where(
                Exercise.user_id == uid, Exercise.category == cat_key)) or 0
            start += 1
        existing = {e.name.lower() for e in await list_exercises(s, uid, cat_key)}
        for i, it in enumerate(group):
            name = str(it.get("name") or "").strip()[:128]
            if not name or name.lower() in existing:
                stats["skipped"] += 1
                continue
            s.add(Exercise(user_id=uid, category=cat_key, name=name,
                           slot=(it.get("slot") or None),
                           is_base=bool(it.get("is_base")), order_index=start + i))
            existing.add(name.lower())
            stats["added"] += 1

    if replace and resolved:
        # убрать «лишние» группы, которых нет в импорте — но только те, по которым
        # ещё не было тренировок (историю никогда не трогаем)
        for c in await list_categories(s, uid):
            if c.key in resolved or c.user_id != uid:
                continue
            used = await s.scalar(
                select(func.count()).select_from(WorkoutSession)
                .where(WorkoutSession.user_id == uid, WorkoutSession.category == c.key))
            if not used:
                c.active = False
                await s.execute(update(Exercise)
                                .where(Exercise.user_id == uid, Exercise.category == c.key)
                                .values(active=False))
    await s.flush()
    return stats


# --------------------------------------------------------------------------
# Sessions
# --------------------------------------------------------------------------
async def get_active_session(s: AsyncSession, uid: int) -> WorkoutSession | None:
    return await s.scalar(select(WorkoutSession)
                        .where(WorkoutSession.user_id == uid, WorkoutSession.status == "active")
                        .order_by(WorkoutSession.started_at.desc()))


async def start_session(s: AsyncSession, uid: int, category: str) -> WorkoutSession:
    ws = WorkoutSession(user_id=uid, category=category, status="active")
    s.add(ws)
    await s.flush()
    return ws


async def finish_session(s: AsyncSession, ws: WorkoutSession) -> None:
    ws.status = "finished"
    ws.ended_at = now()


async def add_sets(s: AsyncSession, session_id: int, exercise_id: int | None,
                exercise_name: str, slot: str | None, pairs: list[tuple[float | None, int | None]]) -> int:
    start_idx = await s.scalar(
        select(func.count()).select_from(SetLog)
        .where(SetLog.session_id == session_id, SetLog.exercise_name == exercise_name)
    ) or 0
    for i, item in enumerate(pairs, start=1):
        w, r = item[0], item[1]
        note = item[2] if len(item) > 2 else None
        s.add(SetLog(session_id=session_id, exercise_id=exercise_id, exercise_name=exercise_name,
                    slot=slot, weight=w, reps=r, note=note, set_index=start_idx + i))
    return len(pairs)


async def session_sets(s: AsyncSession, session_id: int) -> list[SetLog]:
    return list(await s.scalars(
        select(SetLog).where(SetLog.session_id == session_id).order_by(SetLog.created_at, SetLog.id)))


async def session_exercise_groups(s: AsyncSession, session_id: int) -> list[dict]:
    """Список упражнений сессии (в порядке появления) c подходами — для правок."""
    sets = await session_sets(s, session_id)
    groups: dict[str, dict] = {}
    order: list[str] = []
    for st in sets:
        g = groups.get(st.exercise_name)
        if g is None:
            g = {"name": st.exercise_name, "exercise_id": st.exercise_id,
                 "slot": st.slot, "pairs": []}
            groups[st.exercise_name] = g
            order.append(st.exercise_name)
        g["pairs"].append((st.weight, st.reps, st.note))
    return [groups[n] for n in order]


async def exercise_sets_list(s: AsyncSession, session_id: int, exercise_name: str) -> list[SetLog]:
    """Отдельные подходы упражнения (для пер-подходного редактора)."""
    return list(await s.scalars(
        select(SetLog).where(SetLog.session_id == session_id,
                             SetLog.exercise_name == exercise_name)
        .order_by(SetLog.set_index, SetLog.id)))


async def get_set(s: AsyncSession, set_id: int) -> SetLog | None:
    return await s.get(SetLog, set_id)


async def update_set(s: AsyncSession, set_id: int, weight: float | None, reps: int | None,
                     note: str | None = None) -> None:
    st = await s.get(SetLog, set_id)
    if st:
        st.weight = weight
        st.reps = reps
        st.note = note


async def delete_set(s: AsyncSession, set_id: int) -> None:
    st = await s.get(SetLog, set_id)
    if st:
        await s.delete(st)


async def delete_sets_by_name(s: AsyncSession, session_id: int, exercise_name: str) -> int:
    res = await s.execute(delete(SetLog).where(
        SetLog.session_id == session_id, SetLog.exercise_name == exercise_name))
    return res.rowcount or 0


async def delete_last_set(s: AsyncSession, session_id: int) -> str | None:
    last = await s.scalar(select(SetLog).where(SetLog.session_id == session_id)
                          .order_by(SetLog.created_at.desc(), SetLog.id.desc()).limit(1))
    if not last:
        return None
    name = last.exercise_name
    await s.delete(last)
    return name


async def delete_last_set_of_exercise(s: AsyncSession, session_id: int, exercise_name: str) -> bool:
    """Удаляет последний записанный подход конкретного упражнения в сессии."""
    last = await s.scalar(
        select(SetLog).where(SetLog.session_id == session_id,
                             SetLog.exercise_name == exercise_name)
        .order_by(SetLog.created_at.desc(), SetLog.id.desc()).limit(1))
    if not last:
        return False
    await s.delete(last)
    return True


async def delete_session(s: AsyncSession, session_id: int) -> None:
    await s.execute(delete(SetLog).where(SetLog.session_id == session_id))
    await s.execute(delete(SessionComment).where(SessionComment.session_id == session_id))
    ws = await s.get(WorkoutSession, session_id)
    if ws:
        await s.delete(ws)


async def last_sessions(s: AsyncSession, uid: int, limit: int = 10) -> list[WorkoutSession]:
    """Последние завершённые тренировки — для раздела «Мои тренировки»."""
    return list(await s.scalars(
        select(WorkoutSession)
        .where(WorkoutSession.user_id == uid, WorkoutSession.status == "finished")
        .order_by(WorkoutSession.started_at.desc()).limit(limit)))


async def all_finished_sessions(s: AsyncSession, uid: int) -> list[WorkoutSession]:
    return list(await s.scalars(
        select(WorkoutSession)
        .where(WorkoutSession.user_id == uid, WorkoutSession.status == "finished")
        .order_by(WorkoutSession.started_at)))


async def exercise_current_pairs(s: AsyncSession, session_id: int, exercise_name: str):
    rows = await s.scalars(select(SetLog)
                           .where(SetLog.session_id == session_id, SetLog.exercise_name == exercise_name)
                           .order_by(SetLog.set_index, SetLog.id))
    return [(r.weight, r.reps, r.note) for r in rows]


async def add_session_comment(s: AsyncSession, session_id: int, text: str) -> SessionComment:
    c = SessionComment(session_id=session_id, text=text.strip())
    s.add(c)
    await s.flush()
    return c


async def list_session_comments(s: AsyncSession, session_id: int) -> list[SessionComment]:
    return list(await s.scalars(
        select(SessionComment).where(SessionComment.session_id == session_id)
        .order_by(SessionComment.created_at, SessionComment.id)))


async def get_comment(s: AsyncSession, cid: int) -> SessionComment | None:
    return await s.get(SessionComment, cid)


async def update_comment(s: AsyncSession, cid: int, text: str) -> None:
    c = await s.get(SessionComment, cid)
    if c:
        c.text = text.strip()


async def delete_comment(s: AsyncSession, cid: int) -> None:
    c = await s.get(SessionComment, cid)
    if c:
        await s.delete(c)


async def comments_text(s: AsyncSession, session_id: int) -> str:
    rows = await list_session_comments(s, session_id)
    return "\n".join(f"[{c.created_at.strftime('%d.%m %H:%M')}] {c.text}" for c in rows)


# --------------------------------------------------------------------------
# Лимиты LLM и кэш рекомендаций
# --------------------------------------------------------------------------
async def llm_uses_since(s: AsyncSession, uid: int, kind: str, days: int = 7) -> int:
    cutoff = now() - timedelta(days=days)
    return await s.scalar(
        select(func.count()).select_from(LlmUsage)
        .where(LlmUsage.user_id == uid, LlmUsage.kind == kind,
               LlmUsage.created_at >= cutoff)) or 0


async def log_llm_use(s: AsyncSession, uid: int, kind: str) -> None:
    s.add(LlmUsage(user_id=uid, kind=kind))
    await s.flush()


async def next_llm_slot(s: AsyncSession, uid: int, kind: str, days: int = 7) -> datetime | None:
    """Когда освободится лимит (по самому старому использованию в окне)."""
    cutoff = now() - timedelta(days=days)
    oldest = await s.scalar(
        select(func.min(LlmUsage.created_at))
        .where(LlmUsage.user_id == uid, LlmUsage.kind == kind, LlmUsage.created_at >= cutoff))
    return (oldest + timedelta(days=days)) if oldest else None


async def get_recommendation(s: AsyncSession, uid: int) -> Recommendation | None:
    return await s.scalar(select(Recommendation).where(Recommendation.user_id == uid)
                          .order_by(Recommendation.created_at.desc()).limit(1))


async def save_recommendation(s: AsyncSession, uid: int, text: str, fingerprint: str) -> None:
    s.add(Recommendation(user_id=uid, text=text, fingerprint=fingerprint))
    await s.flush()


async def data_fingerprint(s: AsyncSession, uid: int) -> str:
    """Отпечаток данных: меняется при новых тренировках/подходах/комментариях/профиле."""
    n_sess = await s.scalar(
        select(func.count()).select_from(WorkoutSession)
        .where(WorkoutSession.user_id == uid, WorkoutSession.status == "finished")) or 0
    last = await s.scalar(
        select(func.max(WorkoutSession.ended_at)).where(WorkoutSession.user_id == uid)) or ""
    sess_ids = select(WorkoutSession.id).where(WorkoutSession.user_id == uid)
    n_sets = await s.scalar(
        select(func.count()).select_from(SetLog).where(SetLog.session_id.in_(sess_ids))) or 0
    n_cmt = await s.scalar(
        select(func.count()).select_from(SessionComment)
        .where(SessionComment.session_id.in_(sess_ids))) or 0
    return f"{n_sess}:{n_sets}:{n_cmt}:{last}"


async def stale_active_sessions(s: AsyncSession, minutes: int) -> list[WorkoutSession]:
    cutoff = now() - timedelta(minutes=minutes)
    return list(await s.scalars(
        select(WorkoutSession).where(WorkoutSession.status == "active",
                                     WorkoutSession.started_at < cutoff)))


async def session_set_count(s: AsyncSession, session_id: int) -> int:
    return await s.scalar(
        select(func.count()).select_from(SetLog).where(SetLog.session_id == session_id)) or 0


async def discard_empty_active(s: AsyncSession, uid: int) -> bool:
    """Удаляет активную тренировку, если в неё ничего не записано (не сохраняем пустую)."""
    active = await get_active_session(s, uid)
    if not active:
        return False
    if await session_set_count(s, active.id) > 0:
        return False
    await s.delete(active)
    return True


async def last_finished_session_any(s: AsyncSession, uid: int) -> WorkoutSession | None:
    return await s.scalar(select(WorkoutSession)
                          .where(WorkoutSession.user_id == uid, WorkoutSession.status == "finished")
                          .order_by(WorkoutSession.started_at.desc()))


async def last_exercise_result(s: AsyncSession, uid: int, exercise_name: str,
                               exclude_session_id: int | None = None):
    """Последняя завершённая тренировка, где делали это упражнение -> (session, pairs)."""
    q = (select(WorkoutSession)
         .join(SetLog, SetLog.session_id == WorkoutSession.id)
         .where(WorkoutSession.user_id == uid, WorkoutSession.status == "finished",
                SetLog.exercise_name == exercise_name)
         .order_by(WorkoutSession.started_at.desc()).limit(1))
    if exclude_session_id:
        q = q.where(WorkoutSession.id != exclude_session_id)
    ws = await s.scalar(q)
    if not ws:
        return None
    rows = await s.scalars(select(SetLog)
                           .where(SetLog.session_id == ws.id, SetLog.exercise_name == exercise_name)
                           .order_by(SetLog.set_index, SetLog.id))
    pairs = [(r.weight, r.reps, r.note) for r in rows]
    return ws, pairs


async def previous_finished_session(s: AsyncSession, uid: int, category: str,
                                    exclude_id: int | None = None) -> WorkoutSession | None:
    q = (select(WorkoutSession)
        .where(WorkoutSession.user_id == uid, WorkoutSession.category == category,
                WorkoutSession.status == "finished")
        .order_by(WorkoutSession.started_at.desc()))
    if exclude_id:
        q = q.where(WorkoutSession.id != exclude_id)
    return await s.scalar(q)


async def finished_sessions(s: AsyncSession, uid: int, category: str, limit: int = 12) -> list[WorkoutSession]:
    return list(await s.scalars(
        select(WorkoutSession)
        .where(WorkoutSession.user_id == uid, WorkoutSession.category == category,
                WorkoutSession.status == "finished")
        .order_by(WorkoutSession.started_at.desc())
        .limit(limit)))


async def recent_sessions_all(s: AsyncSession, uid: int, limit: int = 8) -> list[WorkoutSession]:
    return list(await s.scalars(
        select(WorkoutSession)
        .where(WorkoutSession.user_id == uid, WorkoutSession.status == "finished")
        .order_by(WorkoutSession.started_at.desc())
        .limit(limit)))


# --------------------------------------------------------------------------
# Promo codes
# --------------------------------------------------------------------------
async def create_promo(s: AsyncSession, code: str, max_uses: int, created_by: int,
                       trial_days: int = 0) -> PromoCode:
    p = PromoCode(code=code.strip(), max_uses=max_uses, created_by=created_by, trial_days=trial_days)
    s.add(p)
    await s.flush()
    return p


async def get_promo(s: AsyncSession, code: str) -> PromoCode | None:
    return await s.get(PromoCode, code.strip())


async def redeem_promo(s: AsyncSession, code: str) -> PromoCode | None:
    """Погашает промокод. Возвращает сам промокод (для срока действия) или None."""
    p = await get_promo(s, code)
    if not p or not p.active:
        return None
    if p.max_uses and p.used >= p.max_uses:
        return None
    p.used += 1
    return p


async def mark_promo_used_by(s: AsyncSession, code: str, label: str) -> None:
    p = await get_promo(s, code)
    if not p:
        return
    prev = (p.used_by or "").strip()
    p.used_by = f"{prev}, {label}"[:255] if prev else label[:255]


async def delete_promo(s: AsyncSession, code: str) -> bool:
    p = await get_promo(s, code)
    if not p:
        return False
    await s.delete(p)
    return True


async def list_promos(s: AsyncSession) -> list[PromoCode]:
    return list(await s.scalars(select(PromoCode).order_by(PromoCode.created_at.desc())))
