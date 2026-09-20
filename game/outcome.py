# -*- coding: utf-8 -*-
"""Исход боя: одно место, где потери движка доходят до войска.

Раньше каждый боевой путь списывал потери сам — поход, сбор, перехват,
встречный бой, лагерь, владение, орда, курган, ватага. Три пути успевали
забыть про потери вовсе (сбор не бил по подмоге, поле — по чужой рати),
а двойники потом чинились по одному. Здесь
списание одно на всех, и оно же возвращает опись списанного: по ней видно,
что до войска дошло ровно то, что посчитал движок (scripts/test_loss_parity).

Опись — {держатель: {род: потеряно}}, держатели: «field» (рать в поле),
«vk:<id>» (городская рать), «garrison:<id>» (гарнизон подмоги).
"""

import db


def survivors(army: dict, losses: dict) -> dict:
    """Состав после потерь: потери снимаются, пустые рода уходят."""
    left = {}
    for slot, count in (army or {}).items():
        rest = max(0, int(count or 0) - int((losses or {}).get(slot, 0) or 0))
        if rest:
            left[slot] = rest
    return left


def _clip(losses: dict, army: dict) -> dict:
    """Потери, урезанные по составу: больше воинов, чем есть, не потерять."""
    out = {}
    for slot, count in (losses or {}).items():
        take = min(int(count or 0), int((army or {}).get(slot, 0) or 0))
        if take > 0:
            out[slot] = take
    return out


async def _write_home(vk_id: int, army: dict) -> None:
    """Уцелевшая рать встаёт в город."""
    for slot, count in (army or {}).items():
        if count:
            await db.add_army(vk_id, slot, count)


async def _write_city_losses(vk_id: int, losses: dict) -> dict:
    """Потери снимаются с городской рати. Возвращает списанное."""
    army = await db.get_army(vk_id)
    clipped = _clip(losses, army)
    if clipped:
        await db.apply_losses(vk_id, clipped)
    return clipped


def _holder(contingent: dict, index: int) -> str:
    if "garrison_id" in contingent:
        return "garrison:{}".format(contingent["garrison_id"])
    who = (contingent.get("vk_id") or contingent.get("owner_vk_id")
           or contingent.get("vk"))
    return "vk:{}".format(int(who)) if who else "army:{}".format(index)


def _is_db_holder(contingent: dict) -> bool:
    """Контингент из базы (город/гарнизон) или рать в памяти (сбор в поле)."""
    return "garrison_id" in contingent or bool(
        contingent.get("vk_id") or contingent.get("owner_vk_id"))


async def apply_battle_outcome(losses: dict | None = None, *, field: dict | None = None,
                               home: int | None = None, city: int | None = None,
                               contingents: list | None = None) -> dict:
    """Списать исход боя на одну сторону. Возвращает опись списанного.

    losses      — {род: потеряно} из отчёта движка (уже после лекарей).
    field       — рать в поле: потери снимаются с этого состава на месте
                  (поход, перехват, встреча, лагерь).
    home        — чей город принимает уцелевшую рать (рать выводили в поход);
                  ставятся не потери, а то, что от рати осталось, поэтому в
                  опись этот держатель не идёт — он уже в поле («field»).
    city        — чья городская рать стоит дома и несёт потери (оборона).
    contingents — раздача по контингентам ([{losses, army | vk_id | owner_vk_id
                  | garrison_id}]): у сбора и у обороны города потери у каждого
                  свои. Контингент из базы ищется по vk_id/owner_vk_id
                  (городская рать) или garrison_id (гарнизон подмоги);
                  контингент без них — рать в памяти, её состав правится здесь.

    Сумма описи обязана сойтись с потерями отчёта — это и стережёт
    scripts/test_loss_parity.py. Никакой другой способ списывать потери
    боевым путям не нужен.
    """
    ledger: dict = {}
    if field is not None:
        clipped = _clip(losses, field)
        left = survivors(field, clipped)
        field.clear()
        field.update(left)
        if clipped:
            ledger["field"] = clipped
    if home is not None and field is not None:
        await _write_home(home, field)
    if city is not None:
        clipped = await _write_city_losses(city, losses)
        if clipped:
            ledger["vk:{}".format(city)] = clipped
    for index, contingent in enumerate(contingents or []):
        own = _clip(contingent.get("losses") or {}, contingent.get("army") or {})
        if not own:
            continue
        if "garrison_id" in contingent:
            left = survivors(contingent.get("army") or {}, own)
            await db.update_garrison_army(contingent["garrison_id"], left)
        elif _is_db_holder(contingent):
            who = int(contingent.get("vk_id") or contingent.get("owner_vk_id"))
            own = await _write_city_losses(who, own)
            if not own:
                continue
        else:
            army = contingent.get("army")
            if army is not None:
                left = survivors(army, own)
                army.clear()
                army.update(left)
        ledger[_holder(contingent, index)] = own
    return ledger
