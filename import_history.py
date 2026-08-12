"""Восстановление базы из текстового экспорта истории тренировок.

Читает файл вида:
    2026-07-07 18:03 Вторник — Спина
      Тяга гантелей на наклонной скамье: 40×20, 55×12
      💬 [2026-07-08 12:43] комментарий

и записывает в базу бота:
  • тренировки (sessions) с датами и группами,
  • подходы (sets),
  • комментарии (session_comments),
  • библиотеку упражнений и блоки — восстанавливаются ИЗ САМОЙ ИСТОРИИ
    (порядок = по частоте использования, слоты чередования — по эвристике).

Запуск:
    python import_history.py workout_history.txt --user 123456789
    python import_history.py workout_history.txt --user 123456789 --db data/bot.db

Безопасно: если тренировка с такой же датой и группой уже есть — она пропускается.
"""
from __future__ import annotations

import argparse
import asyncio
import os
import re
import sys
import difflib
from collections import Counter, defaultdict
from datetime import datetime

# --- группы из экспорта -> ключи в БД ---
CATEGORY_KEYS = {
    "грудь": "chest",
    "спина": "back",
    "руки": "arms",
    "ноги": "legs",
    "плечи": "shoulders",
    "пресс": "abs",
}

# --- эвристика слотов чередования: (ключевые слова) -> слот ---
SLOT_RULES: list[tuple[tuple[str, ...], str]] = [
    (("французский",), "трицепс_база"),
    (("жим книзу", "разгибание рук", "трицепс"), "трицепс_изоляция"),
    (("скамья скотта", "бицепс", "сгибание рук"), "бицепс_база"),
    (("молотк",), "молотки"),
    (("подтягив", "вертикальная тяга"), "вертикаль"),
    (("горизонтальная тяга", "рычажная тяга", "тяга к поясу", "гребля"), "горизонталь"),
    (("тяга гантел",), "тяга_гантели"),
    (("шраги",), "трапеции"),
    (("жим гантелей на наклон", "жим штанги на наклон"), "жим_наклон"),
    (("жим штанги лёжа", "жим штанги лежа", "жим гантелей лёжа", "жим гантелей лежа"), "жим_горизонт"),
    (("сведение", "сведения", "разведение гантелей лёжа", "бабочка"), "сведения"),
    (("жим платформы", "жим ногами", "присед"), "ноги_база"),
    (("разгибание ног",), "квадрицепс"),
    (("сгибание ног", "сгибания ног", "сгибание ноги"), "бицепс_бедра"),
    (("носки", "икр"), "икры"),
    (("махи гантелями стоя", "махи в кроссовере", "средняя дельта"), "средняя_дельта"),
    (("жим вверх", "жим сидя", "жим арнольда"), "дельта_жим"),
]

HEADER_RE = re.compile(
    r"^(\d{4}-\d{2}-\d{2})[ T](\d{2}:\d{2})\s+\S+\s+[—–-]\s+(.+?)\s*$")
COMMENT_RE = re.compile(r"^\s*💬\s*(?:\[([^\]]+)\]\s*)?(.+?)\s*$")
EX_RE = re.compile(r"^\s{2,}(.+?):\s*(.+?)\s*$")
PAIR_RE = re.compile(r"(\d+(?:[.,]\d+)?)\s*[×xх*]\s*(\d+)")


def guess_slot(name: str) -> str | None:
    low = name.lower()
    for keys, slot in SLOT_RULES:
        if any(k in low for k in keys):
            return slot
    return None


def parse_file(path: str) -> list[dict]:
    """Разбирает экспорт -> список тренировок."""
    if not os.path.exists(path):
        sys.exit(f"Файл не найден: {path}")
    workouts: list[dict] = []
    cur: dict | None = None
    with open(path, encoding="utf-8") as f:
        for raw in f:
            line = raw.rstrip("\n")
            if not line.strip():
                continue
            m = HEADER_RE.match(line)
            if m:
                date_s, time_s, cat = m.groups()
                cur = {"dt": datetime.strptime(f"{date_s} {time_s}", "%Y-%m-%d %H:%M"),
                       "category": cat.strip(), "exercises": [], "comments": []}
                workouts.append(cur)
                continue
            if cur is None:
                continue
            mc = COMMENT_RE.match(line)
            if mc:
                stamp, text = mc.groups()
                when = cur["dt"]
                if stamp:
                    for fmt in ("%Y-%m-%d %H:%M", "%d.%m %H:%M"):
                        try:
                            parsed = datetime.strptime(stamp.strip(), fmt)
                            when = (parsed if fmt.startswith("%Y")
                                    else parsed.replace(year=cur["dt"].year))
                            break
                        except ValueError:
                            continue
                cur["comments"].append({"text": text.strip(), "at": when})
                continue
            me = EX_RE.match(line)
            if me:
                name, sets_s = me.groups()
                pairs = [(float(w.replace(",", ".")), int(r))
                         for w, r in PAIR_RE.findall(sets_s)]
                if pairs:
                    cur["exercises"].append({"name": name.strip(), "pairs": pairs})
    return workouts


def build_library(workouts: list[dict]) -> dict[str, list[dict]]:
    """Восстанавливает библиотеку упражнений из истории: {категория: [упражнения]}."""
    usage: dict[str, Counter] = defaultdict(Counter)
    for w in workouts:
        for ex in w["exercises"]:
            usage[w["category"]][ex["name"]] += 1
    library: dict[str, list[dict]] = {}
    for cat, counter in usage.items():
        items = []
        for name, times in counter.most_common():   # чаще использовал -> выше в списке
            items.append({"name": name, "slot": guess_slot(name), "times": times})
        library[cat] = items
    return library


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("file", help="файл экспорта (workout_history_*.txt)")
    ap.add_argument("--user", type=int, required=True, help="твой telegram id")
    ap.add_argument("--db", default=None, help="путь к базе (по умолчанию из .env / data/bot.db)")
    ap.add_argument("--dry-run", action="store_true", help="только показать, что будет импортировано")
    ap.add_argument("--clean-defaults", action="store_true",
                    help="убрать дефолтные блоки, которых нет в истории (для чистой базы)")
    args = ap.parse_args()

    if args.db:
        os.environ["DB_PATH"] = args.db
    os.environ.setdefault("BOT_TOKEN", "import")
    os.environ.setdefault("OPENROUTER_API_KEY", "import")
    os.environ.setdefault("ADMIN_IDS", str(args.user))

    workouts = parse_file(args.file)
    if not workouts:
        sys.exit("В файле не найдено тренировок — проверь формат.")
    library = build_library(workouts)

    print(f"Найдено тренировок: {len(workouts)}")
    print(f"Период: {workouts[0]['dt']:%d.%m.%Y} — {workouts[-1]['dt']:%d.%m.%Y}")
    print("\nВосстановленная библиотека упражнений:")
    for cat, items in library.items():
        print(f"  {cat}: {len(items)} упр.")
        for it in items:
            slot = f"  [слот: {it['slot']}]" if it["slot"] else ""
            print(f"     · {it['name']} (×{it['times']}){slot}")
    if args.dry_run:
        print("\n--dry-run: в базу ничего не записано.")
        return

    import db  # импорт после установки переменных окружения

    await db.init_db()
    async with db.Sessionmaker() as s:
        user = await db.get_or_create_user(s, args.user, is_admin=True)
        user.status = "approved"
        await s.commit()

        # 1) блоки тренировок + упражнения
        added_names: list[str] = []
        await db.ensure_cat_fork(s, user.id)
        await s.commit()
        existing_cats = {c.title.lower(): c for c in await db.list_categories(s, user.id)}
        key_map: dict[str, str] = {}

        async def all_exercises() -> dict[str, object]:
            """Все упражнения пользователя во всех блоках: имя(lower) -> Exercise."""
            out = {}
            for cc in await db.list_categories(s, user.id):
                for e in await db.list_exercises(s, user.id, cc.key):
                    out.setdefault(e.name.lower(), e)
            return out
        for cat_title, items in library.items():
            c = existing_cats.get(cat_title.lower())
            if c is None:
                c = await db.add_category(s, user.id, cat_title)
                await s.commit()
            key_map[cat_title] = c.key
            await db.ensure_fork(s, user.id, c.key)
            await s.commit()
            have = await all_exercises()   # ищем по ВСЕМ блокам (напр. «добивка» плеч)
            for it in items:
                ex = have.get(it["name"].lower())
                if ex is None:
                    # переименование? тогда наследуем слот у самого похожего упражнения
                    # этого же блока — чтобы чередование работало как раньше
                    slot = it["slot"]
                    same_cat = await db.list_exercises(s, user.id, c.key)
                    best, best_ratio = None, 0.0
                    low_new = it["name"].lower()
                    for e in same_cat:
                        low_old = e.name.lower()
                        # антагонисты (сгибание/разгибание, жим/тяга) — это НЕ переименование
                        if any(a in low_new and b in low_old or b in low_new and a in low_old
                               for a, b in (("сгибан", "разгибан"), ("жим", "тяга"))):
                            continue
                        r = difflib.SequenceMatcher(None, low_new, low_old).ratio()
                        if r > best_ratio:
                            best, best_ratio = e, r
                    if best is not None and best_ratio >= 0.6:
                        slot = best.slot
                    ex = await db.add_custom_exercise(s, user.id, c.key, it["name"], slot)
                    src = f" ← как «{best.name}»" if best is not None and best_ratio >= 0.6 else ""
                    added_names.append(f"{c.title}: {it['name']}{src}")
                elif it["slot"] and not ex.slot:
                    ex.slot = it["slot"]
            await s.commit()

        # 2) тренировки, подходы, комментарии
        imported = skipped = 0
        for w in workouts:
            cat_key = key_map.get(w["category"], "chest")
            existing = await db.previous_finished_session(s, user.id, cat_key)
            dupe = False
            for prev in await db.finished_sessions(s, user.id, cat_key, limit=200):
                if abs((prev.started_at - w["dt"]).total_seconds()) < 60:
                    dupe = True
                    break
            if dupe:
                skipped += 1
                continue

            ws = await db.start_session(s, user.id, cat_key)
            ws.started_at = w["dt"]
            ws.status = "finished"
            ws.ended_at = w["dt"]
            await s.flush()

            lib = await all_exercises()
            for ex in w["exercises"]:
                e = lib.get(ex["name"].lower())
                await db.add_sets(s, ws.id, e.id if e else None, ex["name"],
                                  e.slot if e else None, ex["pairs"])
            for c in w["comments"]:
                cm = await db.add_session_comment(s, ws.id, c["text"])
                cm.created_at = c["at"]
            await s.commit()
            imported += 1

        # 3) (опционально) убрать дефолтные блоки, которых нет в истории.
        # По умолчанию НЕ трогаем — при слиянии со старой базой там свои блоки
        # и упражнения, которые ещё ни разу не записывались.
        if args.clean_defaults:
            restored_keys = set(key_map.values())
            removed = []
            for c in await db.list_categories(s, user.id):
                if c.key in restored_keys:
                    continue
                used = len(await db.finished_sessions(s, user.id, c.key, limit=1))
                if not used:
                    c.active = False
                    removed.append(c.title)
            await s.commit()
            if removed:
                print(f"\nУбраны пустые блоки по умолчанию: {', '.join(removed)}")

        if added_names:
            print(f"\nДобавлено новых упражнений в списки: {len(added_names)}")
            for n in added_names:
                print(f"   + {n}")
        print(f"\n✅ Импортировано тренировок: {imported}")
        if skipped:
            print(f"↩️  Пропущено (уже были в базе): {skipped}")
        total_sets = sum(len(e["pairs"]) for w in workouts for e in w["exercises"])
        print(f"   Подходов: ~{total_sets}, комментариев: "
              f"{sum(len(w['comments']) for w in workouts)}")
        print("\nГотово. Проверь в боте: «💪 Мои тренировки» и «🛠 Мои упражнения».")
        print("Слоты чередования расставлены эвристически — поправь в «Изменить список», если нужно.")


if __name__ == "__main__":
    asyncio.run(main())
