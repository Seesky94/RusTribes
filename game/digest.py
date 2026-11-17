# -*- coding: utf-8 -*-
"""Однотипные вести за день — одной строкой, с раскрытием в летопись.

Набеги ватаги и раскопки курганов идут пачками: за ночь игрок получает с десяток
строк «Нападение отбито», и настоящая весть — о потере города или о находке —
тонет в них. Поэтому такие случаи не плодят записи, а копятся в одну весть дня:
«Набеги ватаги на «Городище» за день: 2 — 1 отбит, 1 прорвался». Числа, потери
и унесённое складываются, а каждый случай целиком остаётся в летописи: под
вестной лежит кнопка «Разобрать набеги», и за ней видно каждый бой.

Курганы в чат не идут совсем: раскопок за ночь много, и каждая слала новую
строку с растущим числом. Их отчёт дня живёт в «⏳ Текущих делах» — кнопка
«Курганы»; в «Вестях» остаётся одна строка дня, как и у набегов.

Свёртка живёт в `notifications` (колонки `digest` и `digest_json`): одна строка
на вид и день. Второй случай того же вида правит её текст и поднимает наверх,
поэтому в «Вестях» у дня одна строка, а не двадцать.
"""
import json
import time

from vkbottle import Keyboard, Text

import db
from game import messaging
from game.textfmt import plural

# Ресурсы — именительным падежом: «дерево +300». Родительный тут не нужен:
# число стоит после слова, а не перед ним.
_RES = {
    "gold": "золото", "wood": "дерево", "grain": "еда",
    "stone": "камень", "iron": "железо", "silver": "серебро",
}

RAID = "raid"
KURGAN = "kurgan"
# Подписи кнопок отчётов на экране «Текущие дела» — коротко, одним словом:
# рядом с ними стоят «Строительство», «Армия» и прочие разделы.
RAID_BUTTON = "Набеги"
KURGAN_BUTTON = "Курганы"

# А в чате под свёрткой набегов — полной фразой: там нет экрана дел, и короткое
# слово путалось бы с разделом. Курганы в чат не пишутся вовсе; их старая
# кнопка «⛏ Разобрать курганы» живёт только в уже отправленных вестях и
# разбирается роутером.
RAID_PUSH = "📜 Разобрать набеги"

# Свёртка и летопись зовут случаи по-разному: курган лежит в истории
# экспедицией. Раскрытие ищет записи по этому имени, иначе находит пусто.
HISTORY_KIND = {RAID: "raid", KURGAN: "expedition"}


def day_start(now=None) -> int:
    """Начало сегодняшних суток по местным часам — граница вести дня.

    Срок считается по календарю, а не «последние 24 часа»: весть дня должна
    закончиться вместе с днём, иначе вчерашние набеги попадут в сегодняшнюю
    строку, и итог перестанет быть итогом.
    """
    t = time.localtime(time.time() if now is None else now)
    return int(time.mktime((t.tm_year, t.tm_mon, t.tm_mday, 0, 0, 0, 0, 0, -1)))


def _keyboard(label) -> str:
    return Keyboard().row().add(Text(label)).get_json()


def _add(into: dict, extra: dict) -> None:
    """Сложить счётчики по родам или ресурсам, не потеряв уже накопленное."""
    for key, value in (extra or {}).items():
        if value:
            into[key] = into.get(key, 0) + int(value)


def _num(value) -> str:
    value = float(value)
    return (str(int(round(value))) if abs(value - round(value)) < 0.001
            else "{:.1f}".format(value))


def _res_line(res: dict, sign: str) -> str:
    return ", ".join("{} {}{}".format(_RES.get(k, k), sign, _num(v))
                     for k, v in sorted(res.items()) if v)


def _loss_line(losses: dict) -> str:
    """Потери по родам — тем же языком, что карточка набега: «пехота −40»."""
    if not losses:
        return ""
    from game.units import ru_name
    return "⚔ Потери: {}.".format(
        ", ".join("{} −{}".format(ru_name(slot), n)
                  for slot, n in sorted(losses.items()) if n))


def raid_text(agg: dict) -> str:
    """Строка набегов дня: сколько было, сколько отбито и что унесли.

    Нули не печатаются: «0 отбито» — это не факт, а пустое место. Если все
    набеги прорвались, строка так и говорит, без «отбито 0».
    """
    runs = int(agg.get("runs") or 0)
    if not runs:
        return ""
    won, lost = int(agg.get("won") or 0), int(agg.get("lost") or 0)
    parts = []
    if won:
        parts.append("{} {}".format(won, plural(won, "отбит", "отбито", "отбито")))
    if lost:
        parts.append("{} {}".format(lost, plural(lost, "прорвался", "прорвались",
                                                 "прорвались")))
    lines = ["🛡 Набеги ватаги на «{}» за день: {} — {}.".format(
        agg.get("city") or "город", runs, ", ".join(parts) or "ничего не сказано")]
    loot = agg.get("loot") or {}
    if loot:
        lines.append("📦 Унесено: {}.".format(_res_line(loot, "")))
    losses = _loss_line(agg.get("losses") or {})
    if losses:
        lines.append(losses)
    return "\n".join(lines)


def kurgan_text(agg: dict) -> str:
    """Строка раскопок дня: сколько курганов и что из них взяли."""
    digs = int(agg.get("digs") or 0)
    if not digs:
        return ""
    got = []
    res = agg.get("resources") or {}
    if res:
        got.append(_res_line(res, "+"))
    if int(agg.get("silver") or 0):
        got.append("серебро +{}".format(_num(agg["silver"])))
    head = "⛏ Курганы за день: раскопано {}.".format(digs)
    lines = [head + (" Добыча: {}.".format(", ".join(got)) if got
                     else " Добычи не было.")]
    losses = _loss_line(agg.get("losses") or {})
    if losses:
        lines.append(losses)
    return "\n".join(lines)


def should_digest(report: dict) -> bool:
    """Курган идёт в свёртку, только если в нём нет находки.

    Артефакт и оберег — не рядовая добыча: такую весть игрок читает сразу и
    отдельно, в свёртке дня она потерялась бы между «раскопано» и «потери».
    """
    return not (report.get("artefact") or report.get("obereg"))


async def _store(vk_id, kind: str, text: str, agg: dict, keyboard: str = None,
                 chat: bool = True) -> None:
    """Записать весть дня: обновить прежнюю строку или завести новую.

    В чат свёртка идёт общим ключом частоты (`general`), как шли набеги до неё:
    свой ключ на каждый вид подарил бы свёртке собственный лимит, и чата стало
    бы больше, хотя вся затея — чтобы его стало меньше.

    `chat=False` — весть остаётся в «Вестях», но в чат не стучится. Так живут
    раскопки: их место — «⏳ Текущие дела», где отчёт дня лежит за кнопкой
    «Курганы». Раньше каждая раскопка слала в чат новую строку с растущим
    числом и кнопкой «Разобрать курганы», и за ночь чат забивался одинаковыми
    вестями, где менялась одна цифра.
    """
    row = await db.get_digest(vk_id, kind, day_start())
    await db.save_digest(vk_id, kind, text, json.dumps(agg, ensure_ascii=False),
                         row["id"] if row else None)
    if not chat:
        return
    await messaging.push(vk_id, text, kind="general", keyboard=keyboard)


async def raid(vk_id, city_name: str, report: dict, entry_id: int = 0) -> str:
    """Свернуть набег ватаги в весть дня и отдать её игроку."""
    row = await db.get_digest(vk_id, RAID, day_start())
    agg = json.loads(row["digest_json"] or "{}") if row else {}
    agg["city"] = city_name
    agg["runs"] = int(agg.get("runs") or 0) + 1
    agg["won" if report.get("won") else "lost"] = \
        int(agg.get("won" if report.get("won") else "lost") or 0) + 1
    _add(agg.setdefault("losses", {}), report.get("losses") or {})
    _add(agg.setdefault("loot", {}), report.get("loot") or {})
    text = raid_text(agg)
    await _store(vk_id, RAID, text, agg, _keyboard(RAID_PUSH))
    return text


async def kurgan(vk_id, report: dict, entry_id: int = 0) -> str:
    """Свернуть раскопку кургана в весть дня — для «Текущих дел», без вести в чат."""
    row = await db.get_digest(vk_id, KURGAN, day_start())
    agg = json.loads(row["digest_json"] or "{}") if row else {}
    agg["digs"] = int(agg.get("digs") or 0) + 1
    _add(agg.setdefault("resources", {}), report.get("resources") or {})
    agg["silver"] = int(agg.get("silver") or 0) + int(report.get("silver") or 0)
    _add(agg.setdefault("losses", {}), report.get("losses") or {})
    text = kurgan_text(agg)
    await _store(vk_id, KURGAN, text, agg, chat=False)
    return text
