import aiosqlite

import db
from game.nations import STARTER_ARMY

# Поручение о копьях: пять копий ополчения новичок получает при основании города
# (`STARTER_ARMY`), поэтому счёт идёт до них ПЛЮС пять нанятых. Пока проверка
# считала любые пять копий, этап закрывался сам собой, едва дойдя до очереди, —
# ни Дружинного двора, ни найма игрок не видел, а награда приходила даром.
STARTER_SPEARS = int(STARTER_ARMY.get("melee", 0))
SPEARS_TO_HIRE = 5
SPEARS_TOTAL = STARTER_SPEARS + SPEARS_TO_HIRE

QUESTS = [
    {
        "title": "Построй Двор дровосека",
        "hint": "Двор дровосека даст лес — с него начинается стройка.",
        "check": lambda lv, ar, sc, es, exp, scouted: lv["dvor_drovoseka"]["level"] >= 1,
        "reward": {"gold": 100},
    },
    {
        "title": "Возведи Клети-амбары",
        "hint": "Амбары поднимут вместимость.",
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
        "title": "Собери отряд в {} копий".format(SPEARS_TOTAL),
        # Без слова о дворе подсказка врала бы: нанять копейщиков без него
        # нельзя, и новичок искал бы в «Найме» кнопку, которой там нет.
        "hint": "Построй Дружинный двор и найми ещё {} копий:"
                " {} ополченцев у тебя уже есть.".format(
                    SPEARS_TO_HIRE, STARTER_SPEARS),
        "check": lambda lv, ar, sc, es, exp, scouted: (
            lv["dvor_druzhiny"]["level"] >= 1
            and ar.get("melee", 0) >= SPEARS_TOTAL
        ),
        "reward": {"grain": 200},
    },
    {
        "title": "Проведи первую разведку",
        "hint": "Разведай окрестности города.",
        "check": lambda lv, ar, sc, es, exp, scouted: scouted >= 1,
        "reward": {"stone": 150},
    },
    {
        "title": "Найми первых стрелков",
        "hint": "Построй Стрелковый двор и найми стрелков.",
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
        "hint": "Владения откроются со вторым уровнем Городища.",
        "check": lambda lv, ar, sc, es, exp, scouted: es >= 1,
        "reward": {"iron": 150},
    },
    {
        "title": "Построй Капище и изучи знание",
        "hint": "Науки поднимают добычу.",
        "check": lambda lv, ar, sc, es, exp, scouted: len(sc) >= 1,
        "reward": {"gold": 400},
    },
]


async def _claim_step(vk_id: int, step: int) -> bool:
    """Заявка на этап поручений: шаг двигает ровно один вызов.

    Сверка идёт по самому этапу в базе, поэтому два сообщения разом не выдадут
    награду за одно поручение дважды (раньше этап читался в начале, а писался
    после выдачи награды — в этом окне оба вызова видели один и тот же шаг).
    """
    async with aiosqlite.connect(db.DB_PATH) as d:
        cur = await d.execute(
            "UPDATE players SET quest_step = ?"
            " WHERE vk_id = ? AND COALESCE(quest_step, 0) = ?",
            (step + 1, vk_id, step),
        )
        await d.commit()
        return cur.rowcount > 0


async def _release_step(vk_id: int, step: int) -> None:
    """Отпускает этап, если награда не легла: иначе она потерялась бы совсем."""
    async with aiosqlite.connect(db.DB_PATH) as d:
        await d.execute(
            "UPDATE players SET quest_step = ?"
            " WHERE vk_id = ? AND COALESCE(quest_step, 0) = ?",
            (step, vk_id, step + 1),
        )
        await d.commit()


async def _read_step(vk_id: int) -> int:
    async with aiosqlite.connect(db.DB_PATH) as d:
        cur = await d.execute("SELECT COALESCE(quest_step, 0) FROM players WHERE vk_id = ?",
                              (vk_id,))
        row = await cur.fetchone()
        return int(row[0]) if row else 0


async def grant_reward(vk_id: int, reward: dict) -> dict:
    """Награда за поручение идёт тем же путём, что всякая находка — с журналом.

    Серебро раньше писалось здесь отдельным запросом («вместе со счётчиком
    добытого»), а остальное — через `apply_loot`. Это была та же самая запись
    вторым хозяином: в журнале награда за поручение и осталась бы без следа.

    **Возвращает то, что в амбары не влезло.** Амбары — общий предел на всё
    добро города, и поручение его не отменяет: новичок с полными амбарами иначе
    прочитал бы «Награда: Камень +150», не получив ничего, — так и рождалась
    жалоба «не за все поручения даются награды». Остаток называет весть
    (`completed_text`).
    """
    return await db.apply_loot(vk_id, reward, kind="quest", note="награда за поручение")


def completed_text(entry) -> str:
    """Весть о выполненном поручении: что обещано и что влезло в амбары.

    Одна формулировка на все три пути вести — тик в чате, фоновые «Вести» и
    экран поручений: награда не пропадает молча, а строку о полных амбарах
    говорит общий `overflow_line` (он же в вестях о находке, кургане, походе
    и караване).
    """
    from game.messaging import overflow_line
    from screens.common import RES_TITLES

    reward_str = ", ".join("{} +{}".format(RES_TITLES.get(k, k), v)
                           for k, v in entry["reward"].items())
    text = "📜 Поручение выполнено: {}!\n🎁 Награда: {}".format(entry["title"], reward_str)
    over = overflow_line(entry.get("left") or {})
    return text + ("\n" + over if over else "")


def current_task(step: int):
    if step >= len(QUESTS):
        return None
    return QUESTS[step]


async def advance(player_row, levels: dict, army: dict, sciences: set,
                  estates_count: int, expeditions_done: int, scouts_done: int = 0):
    """Проверяет цепочку поручений. Возвращает (новый этап, список завершённых заданий)."""
    step = player_row["quest_step"] or 0
    completed = []
    # Этап заявляется ДО награды: иначе два сообщения разом выдали бы её дважды,
    # а сбой на самой награде возвращает этап обратно (_release_step).
    for _ in range(len(QUESTS) + 1):
        if step >= len(QUESTS):
            break
        q = QUESTS[step]
        if not q["check"](levels, army, sciences, estates_count, expeditions_done, scouts_done):
            break
        if not await _claim_step(player_row["vk_id"], step):
            # Этап уже сдвинул кто-то другой (второе сообщение, задачник): идём
            # с того места, где он остановился, чтобы свои поручения не потерять.
            fresh = await _read_step(player_row["vk_id"])
            if fresh <= step:
                break
            step = fresh
            continue
        try:
            left = await grant_reward(player_row["vk_id"], q["reward"])
        except Exception:
            await _release_step(player_row["vk_id"], step)
            raise
        # Копия, а не сам QUESTS[step]: остаток от амбаров — про ЭТОГО игрока,
        # а определения цепочки одни на всех.
        entry = dict(q)
        entry["left"] = left or {}
        completed.append(entry)
        step += 1
    return step, completed
