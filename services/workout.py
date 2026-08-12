"""Логика тренировок БЕЗ обращения к LLM (0 токенов).
Разбор подходов, напоминание прошлой тренировки и подсказки по чередованию —
всё считается из БД обычным кодом.
"""
from __future__ import annotations

import re

from sqlalchemy.ext.asyncio import AsyncSession

import db

_SEP = re.compile(r"[xхХX*×/:\-]")
_NUM = re.compile(r"\d+(?:[.,]\d+)?")

WEEKDAYS = ["Понедельник", "Вторник", "Среда", "Четверг", "Пятница", "Суббота", "Воскресенье"]
_EMOJI_DIGITS = {str(d): f"{d}\uFE0F\u20E3" for d in range(10)}


def emoji_num(value) -> str:
    """Число эмодзи-цифрами: 10 -> 1️⃣0️⃣, 82.5 -> 8️⃣2️⃣.5"""
    if value is None:
        return "❓"
    s = ("%g" % value) if isinstance(value, float) else str(value)
    return "".join(_EMOJI_DIGITS.get(ch, ch) for ch in s)


def fmt_set_lines(pairs) -> list[str]:
    """Каждый подход отдельной строкой: 1️⃣0️⃣х15, с пометкой про гантели."""
    lines = []
    for item in pairs:
        w, r = item[0], item[1]
        note = item[2] if len(item) > 2 else None
        r_s = str(r) if r is not None else "?"
        suffix = f"  <i>({note})</i>" if note else ""
        lines.append(f"{emoji_num(w)}х{r_s}{suffix}")
    return lines


_PAIRED_RE = re.compile(r"\(\s*(\d+(?:[.,]\d+)?)\s*\)")


def _fmt_kg(v: float) -> str:
    """27.5 -> «27,5», 30.0 -> «30» (по-русски, с запятой)."""
    return ("%g" % v).replace(".", ",")


def parse_sets(text: str) -> list[tuple[float | None, int | None, str | None]]:
    """Гибкий разбор строки подходов. Поддерживает:
        '80x8'              -> [(80, 8, None)]
        '80x8x3'            -> три одинаковых подхода (вес x повторы x подходы)
        '80 8, 80 8, 75 10'
        '(27,5)x5'          -> [(55, 5, 'Гантели по 27,5 кг')]  — вес пары гантелей
    Возвращает список троек (вес, повторы, пометка).
    """
    text = (text or "").strip().replace("кг", " ").replace("kg", " ")
    if not text:
        return []
    # десятичная запятая между цифрами (12,5) -> точка, чтобы не спутать с разделителем подходов
    text = re.sub(r"(?<=\d),(?=\d)", ".", text)
    chunks = re.split(r"[,\n;]+", text)
    result: list[tuple[float | None, int | None, str | None]] = []

    for chunk in chunks:
        chunk = chunk.strip()
        if not chunk:
            continue

        # вес в скобках = вес ОДНОЙ гантели, суммарный считаем сами
        note = None
        m = _PAIRED_RE.search(chunk)
        if m:
            one = float(m.group(1))
            note = f"Гантели по {_fmt_kg(one)} кг"
            chunk = _PAIRED_RE.sub(str(one * 2), chunk, count=1)

        if _SEP.search(chunk):
            parts = [p for p in _SEP.split(chunk) if p.strip()]
            nums = [p.strip().replace(",", ".") for p in parts]
            try:
                w = float(nums[0])
                r = int(float(nums[1])) if len(nums) > 1 else None
                count = int(float(nums[2])) if len(nums) > 2 else 1
            except (ValueError, IndexError):
                continue
            for _ in range(max(1, count)):
                result.append((w, r, note))
        else:
            nums = _NUM.findall(chunk)
            for i in range(0, len(nums) - 1, 2):
                w = float(nums[i].replace(",", "."))
                r = int(float(nums[i + 1].replace(",", ".")))
                result.append((w, r, note))
            if len(nums) % 2 == 1:  # одиночное число -> вес без повторов
                result.append((float(nums[-1].replace(",", ".")), None, note))
    return result


def fmt_sets(pairs) -> str:
    """«55×5, 60×5 (Гантели по 27,5 кг)» — пометки выносим в конец, без повторов."""
    out, notes = [], []
    for item in pairs:
        w, r = item[0], item[1]
        note = item[2] if len(item) > 2 else None
        w_s = ("%g" % w) if w is not None else "?"
        r_s = str(r) if r is not None else "?"
        out.append(f"{w_s}×{r_s}")
        if note and note not in notes:
            notes.append(note)
    line = ", ".join(out)
    if notes:
        line += " (" + "; ".join(notes) + ")"
    return line


async def last_result_block(s: AsyncSession, uid: int, exercise_name: str,
                            exclude_session_id: int | None = None) -> str:
    """Многострочный блок «Прошлый раз Понедельник (06.07):» + подходы."""
    res = await db.last_exercise_result(s, uid, exercise_name, exclude_session_id)
    if not res:
        return "🆕 Это упражнение раньше не записывал."
    ws, pairs = res
    wd = WEEKDAYS[ws.started_at.weekday()]
    date = ws.started_at.strftime("%d.%m")
    return f"\U0001F4C5 Прошлый раз {wd} ({date}):\n" + "\n".join(fmt_set_lines(pairs))


def current_block(pairs: list[tuple[float | None, int | None]]) -> str:
    if not pairs:
        return ""
    return "🔥 Сейчас:\n" + "\n".join(fmt_set_lines(pairs))


def prompt_text(name: str, prev_block: str, cur_pairs) -> str:
    """Единое сообщение выбранного упражнения (пункты 5 и 6)."""
    parts = [f"<b>{name}</b>", "", prev_block]
    cur = current_block(cur_pairs)
    if cur:
        parts += ["", cur]
    parts += ["", "Введите подходы:",
              "<code>50х8 · 50/8 · 50:8 · 50-8</code>",
              "<code>50х8х3</code>",
              "<code>(27,5)х8</code> — гантели по 27,5 кг (запишу 55)"]
    return "\n".join(parts)


def edit_view_text(groups: list[dict], title: str, date: str | None = None,
                   comment: str | None = None) -> str:
    head = f"📋 <b>{title}</b>"
    if date:
        head += f" ({date})"
    if not groups:
        body = head + "\n\nПока ничего не записано."
    else:
        lines = [head, ""]
        for g in groups:
            lines.append(f"• {g['name']}:")
            lines.append(fmt_sets(g['pairs']))
        lines.append("\n✏️ — изменить, 🗑 — удалить.")
        body = "\n".join(lines)
    if comment:
        body += f"\n\n💬 {comment}"
    return body


async def previous_reminder(s: AsyncSession, uid: int, category: str,
                            exclude_id: int | None = None) -> str:
    """Текст «в прошлый раз ты делал ...» по последней завершённой тренировке."""
    prev = await db.previous_finished_session(s, uid, category, exclude_id)
    if not prev:
        return "Прошлых тренировок этой группы пока нет — с этой начнём историю."
    sets = await db.session_sets(s, prev.id)
    by_ex: dict[str, list] = {}
    for st in sets:
        by_ex.setdefault(st.exercise_name, []).append(st)
    date = prev.started_at.strftime("%d.%m")
    lines = [f"🗓 Прошлая тренировка ({date}):"]
    for name, items in by_ex.items():
        weights = [i.weight for i in items if i.weight is not None]
        top = ("%g" % max(weights)) + " кг" if weights else "—"
        lines.append(f"• {name} — {len(items)}×подх., макс {top}")
    return "\n".join(lines)


async def rotation_hint(s: AsyncSession, uid: int, category: str) -> str:
    """Подсказка по чередованию. Правила:
    - показываем только если в группе уже была хотя бы одна тренировка;
    - не показываем упражнения, сделанные на прошлой тренировке (1 трен. назад);
    - показываем те, что делались 2+ трен. назад или никогда;
    - каждое упражнение с новой строки.
    """
    exercises = await db.list_exercises(s, uid, category)
    slots: dict[str, list] = {}
    for ex in exercises:
        if ex.slot:
            slots.setdefault(ex.slot, []).append(ex)
    slots = {k: v for k, v in slots.items() if len(v) > 1}
    if not slots:
        return ""

    sessions = await db.finished_sessions(s, uid, category, limit=12)
    if not sessions:  # первой тренировки ещё не было — чередование не подсказываем
        return ""

    last_ago: dict[str, int] = {}
    for ago, ws in enumerate(sessions, start=1):
        for st in await db.session_sets(s, ws.id):
            last_ago.setdefault(st.exercise_name, ago)

    blocks = []
    for names in slots.values():
        shown = [ex for ex in names if last_ago.get(ex.name, 0) != 1]
        if not shown:
            continue
        lines = []
        suggest = None
        suggest_score = -1
        for ex in shown:
            ago = last_ago.get(ex.name, 0)
            tag = "никогда" if ago == 0 else f"{ago} трен. назад"
            lines.append(f"\u2022 {ex.name} ({tag})")
            score = 999 if ago == 0 else ago
            if score > suggest_score:
                suggest_score, suggest = score, ex.name
        if suggest:
            lines.append(f"\u2192 давно не делал: <b>{suggest}</b>")
        blocks.append("\n".join(lines))

    if not blocks:
        return ""
    return "\U0001F504 <b>Чередование:</b>\n" + "\n\n".join(blocks)


async def session_summary(s: AsyncSession, session_id: int) -> str:
    sets = await db.session_sets(s, session_id)
    if not sets:
        return "Пусто — ни одного упражнения не записано."
    by_ex: dict[str, list] = {}
    for st in sets:
        by_ex.setdefault(st.exercise_name, []).append(st)
    lines = []
    total_vol = 0.0
    for name, items in by_ex.items():
        pairs = [(i.weight, i.reps, i.note) for i in items]
        for w, r, _n in pairs:
            if w and r:
                total_vol += w * r
        lines.append(f"• {name}: {fmt_sets(pairs)}")
    lines.append(f"\n📊 Тоннаж: {total_vol:g} кг · упражнений: {len(by_ex)} · подходов: {len(sets)}")
    ws = await s.get(db.WorkoutSession, session_id)
    if ws and ws.comment:
        lines.append(f"\n💬 <b>Комментарий:</b>\n{ws.comment}")
    return "\n".join(lines)


async def history_summary(s: AsyncSession, uid: int, limit: int = 8) -> str:
    """Компактная сводка последних тренировок для рекомендаций (минимум токенов)."""
    from seed_data import CATEGORIES
    sessions = await db.recent_sessions_all(s, uid, limit)
    if not sessions:
        return "(истории пока нет)"
    lines = []
    for ws in sessions:
        sets = await db.session_sets(s, ws.id)
        by_ex: dict[str, list] = {}
        for st in sets:
            by_ex.setdefault(st.exercise_name, []).append(st)
        parts = []
        for name, items in by_ex.items():
            weights = [i.weight for i in items if i.weight]
            reps = [i.reps for i in items if i.reps]
            top = ("%g" % max(weights)) if weights else "?"
            parts.append(f"{name} {top}кг×{len(items)}п")
        date = ws.started_at.strftime("%d.%m")
        cat = CATEGORIES.get(ws.category, ws.category)
        lines.append(f"{date} {cat}: " + "; ".join(parts))
    return "\n".join(lines)
