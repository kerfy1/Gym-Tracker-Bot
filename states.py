from aiogram.fsm.state import State, StatesGroup


class Reg(StatesGroup):
    promo = State()          # ввод промокода


class Onboard(StatesGroup):
    profile = State()        # первичное заполнение профиля


class Sets(StatesGroup):
    waiting = State()        # ждём ввод подходов для выбранного упражнения


class AddEx(StatesGroup):
    name = State()           # ввод названия нового упражнения


class EditEx(StatesGroup):
    rename = State()         # переименование упражнения в менеджере списка


class Comment(StatesGroup):
    text = State()           # комментарий к тренировке (во время/после)
    edit = State()           # редактирование существующего комментария


class CatMgr(StatesGroup):
    add = State()            # новая группа мышц
    rename = State()         # переименование группы


class Import(StatesGroup):
    waiting = State()        # ждём фото/файл/текст со списком упражнений
    confirm = State()        # подтверждение импорта


class Free(StatesGroup):
    input = State()          # ждём «большой текст» тренировки
    confirm = State()        # подтверждение распарсенного текста


class Prof(StatesGroup):
    text = State()           # правка профиля


class Admin(StatesGroup):
    promo = State()          # создание промокода


class PresetSt(StatesGroup):
    add = State()            # новый пресет
    rename = State()         # переименование пресета


class SetEdit(StatesGroup):
    one = State()            # правка одного подхода
    add = State()            # добавить подход в упражнение
