"""Экраны поручений («Поручения воеводы»).

Вынесено из main.py: экран цепочки поручений и проверка выполнения квестов
после действий игрока. Логика цепочки живёт в game/quests.py.
"""
import db
from game import quests

from screens.common import RES_TITLES, _as_dict, city_of, kb_menu


async def send_quests_menu(message, player):
    """Экран поручений: текущее задание, подсказка, награда и прогресс."""
    player = _as_dict(player)
    step = player.get("quest_step") or 0
    lines = ["📜 Поручения воеводы — {}".format(city_of(player))]
    task = quests.current_task(step)
    if task is None:
        lines.append("✅ Все поручения выполнены! Ты — опытный воевода.")
    else:
        lines.append("")
        lines.append("📋 Этап {}/{}: {}".format(step + 1, len(quests.QUESTS), task["title"]))
        lines.append("💡 {}".format(task["hint"]))
        reward_str = ", ".join("{} +{}".format(RES_TITLES.get(k, k), v) for k, v in task["reward"].items())
        lines.append("🎁 Награда: {}".format(reward_str))
        lines.append("")
        lines.append("Прогресс:")
        for i, q in enumerate(quests.QUESTS):
            mark = "✅" if i < step else ("👉" if i == step else "⬜")
            lines.append("  {} {}".format(mark, q["title"]))
    lines.append("")
    lines.append("Поручения выполняются автоматически — просто играй!")
    await message.answer("\n".join(lines), keyboard=kb_menu())
    await db.set_menu(player["vk_id"], "menu")


async def _check_quests(message, player):
    """Проверяет цепочку поручений и уведомляет о завершённых."""
    player = _as_dict(player)
    levels = await db.get_levels(player["vk_id"])
    army = await db.get_army(player["vk_id"])
    sciences = await db.get_sciences(player["vk_id"])
    estates = await db.get_estates(player["vk_id"])
    new_step, completed = await quests.advance(
        player, levels, army, sciences, len(estates), player.get("expeditions_done", 0) or 0,
        player.get("scouts_done", 0) or 0)
    if completed:
        for q in completed:
            reward_str = ", ".join("{} +{}".format(RES_TITLES.get(k, k), v) for k, v in q["reward"].items())
            await message.answer("📜 Поручение выполнено: {}!\n🎁 Награда: {}".format(q["title"], reward_str))
        # Показать следующее задание, если есть.
        nxt = quests.current_task(new_step)
        if nxt:
            await message.answer("📋 Следующее поручение: {}\n💡 {}".format(nxt["title"], nxt["hint"]))
        else:
            await message.answer("📜 Все поручения выполнены! Ты — опытный воевода.")
