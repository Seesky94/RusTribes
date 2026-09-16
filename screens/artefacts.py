# -*- coding: utf-8 -*-
"""Экран «🧿 Артефакты»: коллекция с эффектами и итоговыми бонусами.

На главном экране артефакты свёрнуты в одну строку — подробности здесь.
"""

import db
from game.artefacts import ARTEFACTS, artefact_bonuses
from game.textfmt import headed


async def send_artefacts_menu(message, player):
    vk_id = player["vk_id"]
    artefacts = await db.get_artefacts(vk_id)
    lines = ["🧿 Артефакты", ""]
    total = 0
    if artefacts:
        for a in ARTEFACTS:
            count = artefacts.get(a.code, 0)
            if not count:
                continue
            total += count
            lines.append("• {} ×{} — {}".format(a.title, count, a.desc))
    else:
        lines.append("Артефактов пока нет — их находят в экспедициях к курганам.")
    if total:
        lines.append("")
        b = artefact_bonuses(artefacts)
        parts = []
        if b["attack"] != 1.0:
            parts.append("⚔ Атака +{:.0f}%".format((b["attack"] - 1) * 100))
        if b["defense"] != 1.0:
            parts.append("🛡 Оборона +{:.0f}%".format((b["defense"] - 1) * 100))
        if b["carry"] != 1.0:
            parts.append("📦 Обоз +{:.0f}%".format((b["carry"] - 1) * 100))
        if b["prod"] != 1.0:
            parts.append("💰 Добыча +{:.0f}%".format((b["prod"] - 1) * 100))
        # Бонусы столбиком: одной строкой перечень уезжает далеко вправо.
        lines.append(headed("Итоговые бонусы:", parts))
    lines.append("")
    lines.append("Эффекты артефактов уже учтены в боях, добыче и обозе.")
    await message.answer("\n".join(lines))
    await db.set_menu(vk_id, "artefacts")