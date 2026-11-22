"""Разграбление купеческого каравана конницей.

Событие «Караван» приходит фоном: пока караван стоит у ворот (около получаса),
игрок может отправить конницу на налёт.
"""
import json
import random
import time

import db
from game.messaging import overflow_line

_LOOT_NAMES = {
    "gold": "золото", "wood": "дерево", "grain": "еда",
    "stone": "камень", "iron": "железо", "silver": "серебро",
}


def _fmt_loot(loot: dict) -> str:
    return ", ".join("{} +{}".format(_LOOT_NAMES.get(r, r), v) for r, v in loot.items())


async def raid_power(vk_id: int, cavalry: int) -> int:
    """Сила налёта конницы: науки и знамёна — те же, что в самом налёте.

    Одна мера на весть о караване и на бой с его охраной: иначе весть обещала
    бы одно, а налёт решался бы другим числом.
    """
    from game.estates import attack_power
    from game.banners import banner_effects as _banner_eff
    return attack_power({"cavalry": cavalry}, await db.get_sciences(vk_id),
                        banner_attack=_banner_eff(await db.get_banners(vk_id))["attack"])


async def handle_caravan_raid(message, player):
    car = await db.get_caravan(player["vk_id"])
    if not car:
        await message.answer("Караванов поблизости нет.")
        return
    if int(car["expires_at"]) < int(time.time()):
        await db.remove_caravan(player["vk_id"])
        await message.answer("Караван уже ушёл за поворот.")
        return
    army = await db.get_army(player["vk_id"])
    cav = int(army.get("cavalry", 0))
    if cav <= 0:
        await message.answer("Некого послать: для налёта на караван нужна конница.")
        return
    guards = int(car["guards"])
    loot = json.loads(car["loot_json"])
    atk = await raid_power(player["vk_id"], cav)
    await db.remove_caravan(player["vk_id"])
    if atk >= guards:
        left = await db.apply_loot(player["vk_id"], loot, kind="caravan",
                                   note="караван разграблен")
        words = "🏇 Конница налетела с тыла! Охрана смята ({} против {}).\nДобыча сдана на склад: {}.".format(
            atk, guards, _fmt_loot(loot))
        over = overflow_line(left)
        if over:
            words += "\n" + over
        await message.answer(words)
    else:
        lost = max(1, int(cav * random.uniform(0.3, 0.6)))
        await db.add_army(player["vk_id"], "cavalry", -lost)
        await message.answer("🏇 Конница атаковала, но охрана ({}) отбила налёт ({}).\nПотери: конница -{}.".format(
            guards, atk, lost))