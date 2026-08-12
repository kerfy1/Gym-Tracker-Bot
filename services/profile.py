"""Профиль пользователя хранится как отдельный .md файл (по одному на юзера).
Файл маленький и подгружается ТОЛЬКО когда нужен (рекомендации / показ / правка),
а не при каждом запросе — так экономятся токены."""
import os

from config import config

TEMPLATE = """# Профиль

## Цели
(не указано)

## Опыт и уровень
(не указано)

## Ограничения и травмы
(не указано)

## Предпочтения по тренировкам
(не указано)

## Заметки
"""


def _path(uid: int) -> str:
    os.makedirs(config.profiles_dir, exist_ok=True)
    return os.path.join(config.profiles_dir, f"{uid}.md")


def exists(uid: int) -> bool:
    return os.path.exists(_path(uid))


def read(uid: int) -> str:
    p = _path(uid)
    if not os.path.exists(p):
        return TEMPLATE
    with open(p, encoding="utf-8") as f:
        return f.read()


def write(uid: int, text: str) -> None:
    with open(_path(uid), "w", encoding="utf-8") as f:
        f.write(text.strip() + "\n")
