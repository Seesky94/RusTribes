import aiosqlite

import db

QUESTS = [
    {
        "title": "Построй Двор дровосека",
        "hint": "Открой «Строительство» и выбери Двор дровосека.",
        "check": lambda lv, ar, sc, es, exp, scouted: lv["dvor_drovoseka"]["level"] >= 1,
        "reward": {"gold": 100},
    },
    {
        "title": "Возведи Клети-амбары",
        "hint": "Амбары поднимут предел казны.",
        "check": lambda lv, ar, sc, es, exp, scouted: lv["kleti"]["level"] >= 1,
        "reward": {"wood": 150},
    },
    {
        "title": "Построй Гильдию разведчиков",
        "hint": "Без неё ты не увидишь курганы на карте — а это главный источник добычи.",
        "check": lambda lv, ar, sc, es, exp, scouted: lv["scout_guild"]["level"] >= 1,
        "reward": {"gold": 150},
    },
    {
        "title": "Собери отряд в 5 копий",
        "hint": "Построй Дружинный двор и найми 5 пехоты.",
        "check": lambda lv, ar, sc, es, exp, scouted: (
            ar.get("melee", 0) + ar.get("cavalry", 0)
            + ar.get("ranged", 0) + ar.get("flying", 0) >= 5
        ),
        "reward": {"grain": 200},
    },
    {
        "title": "Проведи первую разведку",
        "hint": "Открой «Карта» и отправь разведку («исследовать» или «разведка X Y»).",
        "check": lambda lv, ar, sc, es, exp, scouted: scouted >= 1,
        "reward": {"stone": 150},
    },
    {
        "title": "Найми первых стрелков",
        "hint": "Построй Стрелковый двор и найми стрелков — они бьют издалека первыми.",
        "check": lambda lv, ar, sc, es, exp, scouted: ar.get("ranged", 0) >= 1,
        "reward": {"gold": 100, "grain": 100},
    },
    {
        "title": "Одолей первый курган",
        "hint": "Разведай курганы, собери войско от 3 копий и брось вызов диким племенам.",
        "check": lambda lv, ar, sc, es, exp, scouted: exp >= 1,
        "reward": {"silver": 1},
    },
    {
        "title": "Расширь избы до 2 уровня",
        "hint": "Население — рабочие твоего городища.",
        "check": lambda lv, ar, sc, es, exp, scouted: lv["izby"]["level"] >= 2,
        "reward": {"stone": 200},
    },
    {
        "title": "Захвати первое внешнее владение",
        "hint": "Подними Городище до ур. 2 и открой «Владения».",
        "check": lambda lv, ar, sc, es, exp, scouted: es >= 1,
        "reward": {"iron": 150},
    },
    {
        "title": "Построй Капище и изучи знание",
        "hint": "Знания дают вечные бонусы добычи.",
        "check": lambda lv, ar, sc, es, exp, scouted: len(sc) >= 1,
        "reward": {"gold": 400},
    },
]


async def set_quest_step(vk_id: int, step: int) -> None:
    async with aiosqlite.connect(db.DB_PATH) as d:
        await d.execute("UPDATE players SET quest_step = ? WHERE vk_id = ?", (step, vk_id))
        await d.commit()


async def grant_reward(vk_id: int, reward: dict) -> None:
    if "silver" in reward:
        async with aiosqlite.connect(db.DB_PATH) as d:
            await d.execute(
                "UPDATE players SET silver = silver + ? WHERE vk_id = ?",
                (reward["silver"], vk_id),
            )
            await d.commit()
        rest = {k: v for k, v in reward.items() if k != "silver"}
        if rest:
            await db.apply_loot(vk_id, rest)
    else:
        await db.apply_loot(vk_id, reward)


def current_task(step: int):
    if step >= len(QUESTS):
        return None
    return QUESTS[step]


async def advance(player_row, levels: dict, army: dict, sciences: set,
                  estates_count: int, expeditions_done: int, scouts_done: int = 0):
    """Проверяет цепочку поручений. Возвращает (новый этап, список завершённых заданий)."""
    step = player_row["quest_step"] or 0
    completed = []
    while step < len(QUESTS):
        q = QUESTS[step]
        if not q["check"](levels, army, sciences, estates_count, expeditions_done, scouts_done):
            break
        await grant_reward(player_row["vk_id"], q["reward"])
        step += 1
        await set_quest_step(player_row["vk_id"], step)
        completed.append(q)
    return step, completed
