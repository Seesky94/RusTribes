# -*- coding: utf-8 -*-
"""Место и погода боя: правда о мире — из клетки и сезона, а не жребием из списка.

Раньше оба описания выбирались жребием из общего списка: в июле могло мести
(«Холодный ветер рвёт знамёна»), а «бой у кромки леса» шёл среди ровного поля.
Теперь рельеф берётся с карты (`worldmap.terrain_at`), биом — по широте
(`worldmap.biome_at_y`), а погода — из текущего сезона (`game/season.py`).
Сами строки в отчёт о бое больше не идут: отчёт стал строгим рапортом и говорит
только о том, что решало исход (`game/battle._verdict_reason`).

Проверяем:
  * рельеф берётся из клетки боя (лес, вода, взгорье, поле);
  * на краю света видно край: тундра на полночи, степь на полудне;
  * погода — строго из своего сезона, наборы сезонов не пересекаются;
  * пурга бывает только зимой в тундре, суховей — летом в степи;
  * погода держится на день и округу: одна округа — одно небо, другой день —
  * другое, а не новый жребий при каждом открытии;
  * сам отчёт боя погоды и места не показывает, зато несёт причину исхода;
  * настоящий поход заканчивается отчётом с этой причиной у обеих сторон.
"""
import asyncio
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import aiosqlite

import db
import main as m
from game import battle as b
from game import worldmap


class Msg:
    def __init__(self, vk_id):
        self.from_id = str(vk_id)
        self.answers = []

    async def answer(self, text, **kwargs):
        self.answers.append(text)


async def reset(vk):
    async with aiosqlite.connect(db.DB_PATH) as d:
        for t in ("players", "buildings", "armies", "marches", "battle_history",
                  "notifications"):
            await d.execute(f"DELETE FROM {t} WHERE vk_id=?", (vk,))
        await d.commit()


def find_cell(pred, y_from=0, y_to=worldmap.SIZE - 1):
    """Первая клетка карты, где рельеф (и широта) подходят под условие."""
    for y in range(y_from, y_to + 1):
        for x in range(worldmap.SIZE):
            if pred(worldmap.terrain_base(worldmap.terrain_at(x, y)), y):
                return x, y
    return None


def test_terrain_comes_from_cell():
    """Рельеф отчёта — из клетки боя, по одному на каждый вид местности."""
    # Поле берём в средней полосе: на краю света его подменяет биом (проверка 2).
    for cell_base, y_from, y_to in (("🌲", 0, worldmap.SIZE - 1),
                                    ("💧", 0, worldmap.SIZE - 1),
                                    ("⛰", 0, worldmap.SIZE - 1),
                                    ("🟩", 35, 165)):
        cell = find_cell(lambda base, y, want=cell_base: base == want, y_from, y_to)
        assert cell, "на карте не нашлось клетки " + cell_base
        expected = b.TERRAIN_LINES[cell_base]
        got = b._terrain_line(cell)
        assert got == expected, (cell, cell_base, got)
    # Разные клетки — разные описания: иначе от места ничего не зависит.
    forest = find_cell(lambda base, y: base == "🌲")
    water = find_cell(lambda base, y: base == "💧")
    assert b._terrain_line(forest) != b._terrain_line(water)
    print("1. рельеф берётся из клетки боя: OK")


def test_biome_edges_are_visible():
    """Край света виден в описании: тундра на полночи, степь на полудне."""
    north = find_cell(lambda base, y: base == "🟩", 0, 34)
    south = find_cell(lambda base, y: base == "🟩", 166, worldmap.SIZE - 1)
    assert north and south, (north, south)
    assert b._terrain_line(north) == b.BIOME_PLAIN_LINES["snow"]
    assert b._terrain_line(south) == b.BIOME_PLAIN_LINES["desert"]
    # В лесу биом не подменяет рельеф — важнее то, что стоит на клетке.
    wood_north = find_cell(lambda base, y: base == "🌲", 0, 34)
    if wood_north:
        assert b._terrain_line(wood_north) == b.TERRAIN_LINES["🌲"]
    print("2. край света виден в описании места: OK")


def test_weather_comes_from_season():
    """Погода — из сезона: зимой не бывает зноя, летом — стылой крупы."""
    middle = (100, 100)  # середина карты: у погоды нет биомных исключений
    assert worldmap.biome_at_y(middle[1]) == "temperate", middle
    for season_key, lines in b.SEASON_WEATHER.items():
        got = {b._weather_line(middle, season=season_key, day=d) for d in range(1, 60)}
        assert got <= set(lines), (season_key, got - set(lines))
        assert got == set(lines), (season_key, "сезон не раскрывает всех своих строк")
    # Сезоны не должны пересекаться формулировками — иначе погода «из сезона»
    # была бы только на словах.
    all_lines = [line for lines in b.SEASON_WEATHER.values() for line in lines]
    assert len(all_lines) == len(set(all_lines)), "сезоны повторяют друг друга"
    print("3. погода берётся из сезона: OK")


def test_edge_weather_only_in_its_season():
    """Пурга — только зимой и только в тундре; суховей — летом в степи."""
    tundra = (100, 10)
    steppe = (100, 190)
    assert worldmap.biome_at_y(tundra[1]) == "snow", tundra
    assert worldmap.biome_at_y(steppe[1]) == "desert", steppe
    assert b._weather_line(tundra, season="winter", day=200) == \
        b.BIOME_WEATHER[("snow", "winter")]
    assert b._weather_line(steppe, season="summer", day=200) == \
        b.BIOME_WEATHER[("desert", "summer")]
    # В другие сезоны тот же край живёт по общему списку сезона.
    assert b._weather_line(tundra, season="summer", day=200) in b.SEASON_WEATHER["summer"]
    assert b._weather_line(steppe, season="winter", day=200) in b.SEASON_WEATHER["winter"]
    print("4. пурга и суховей — только в свой сезон: OK")


def test_weather_holds_for_day_and_region():
    """Погода — не жребий: одна округа в один день видит одно небо."""
    here = (100, 100)
    nearby = (105, 103)  # та же округа (WEATHER_REGION = 20 клеток)
    another_region = (140, 100)
    day = 210
    assert b._weather_line(here, season="summer", day=day) == \
        b._weather_line(nearby, season="summer", day=day)
    # Другой день и другая округа дают другой жребий — но всегда из своего сезона.
    days = {b._weather_line(here, season="summer", day=d) for d in range(day, day + 20)}
    assert len(days) > 1, "погода не меняется день ото дня"
    assert b._weather_line(another_region, season="summer", day=day) in b.SEASON_WEATHER["summer"]
    regions = {b._weather_line((100 + 20 * i, 100), season="spring", day=day) for i in range(6)}
    assert len(regions) > 1, "у всех округ одна и та же погода"
    # Погода не зависит от того, когда отчёт открыли: тот же день — тот же текст.
    assert b._weather_line(here, season="spring", day=day) == \
        b._weather_line(here, season="spring", day=day)
    print("5. погода держится на день и округу: OK")


def test_no_place_still_works():
    """Бой без места (старый отчёт, тестовый бой) не падает и не выдумывает."""
    assert b._terrain_line(None) == b.TERRAIN_LINES["🟩"]
    assert b._weather_line(None) in [ln for lines in b.SEASON_WEATHER.values() for ln in lines]
    assert b._weather_line(None, season="winter", day=5) in b.SEASON_WEATHER["winter"]
    report = b.resolve_pvp(atk_combat={"melee": 100}, atk_support={},
                           def_army={"melee": 100}, chastokol_level=0,
                           march_kind="attack", field=True)
    assert report.get("place") is None, report.get("place")
    txt = b.format_for_attacker(report, "Поле", "Враг")
    card = b.battle_card(report, True, "Поле", "Враг")
    # Строгий рапорт: ни погоды, ни описания места в текстах нет — есть исход.
    for line in b.TERRAIN_LINES.values():
        assert line not in txt and line not in card, (line, txt, card)
    assert b._weather_line(None) not in txt, txt
    assert b._weather_line(None) not in card, card
    assert "Причина:" in card, card
    print("6. бой без места не выдумывает картину, но объясняет исход: OK")


async def test_live_attack_reports_the_reason():
    """Настоящий поход: обе стороны получают отчёт с причиной исхода."""
    db.DB_PATH = os.path.join(tempfile.mkdtemp(), "test_scene_place.db")
    await db.init_db()
    va, vb = 999651, 999652
    await reset(va)
    await reset(vb)
    # Город защитника ставим в лес: отчёт обязан сказать про чащу, а не про поле.
    cell = find_cell(lambda base, y: base == "🌲", 35, 165)
    assert cell, "на карте не нашлось леса в средней полосе"
    cx, cy = cell
    await db.create_player(va, "Атакующий", "polyane")
    await db.set_coords(va, cx - 3, cy - 3)
    await db.create_player(vb, "Защитник", "polyane")
    await db.set_coords(vb, cx, cy)
    # Щит молодого города проверяется отдельно; здесь нужен обычный бой.
    async with aiosqlite.connect(db.DB_PATH) as d:
        await d.execute("UPDATE players SET created_at=datetime('now','-3 days') WHERE vk_id=?", (vb,))
        await d.commit()
    async with aiosqlite.connect(db.DB_PATH) as d:
        await d.execute("DELETE FROM armies WHERE vk_id IN (?, ?)", (va, vb))
        await d.commit()
    await db.add_army(va, "melee", 120)
    await db.add_army(vb, "melee", 100)

    msg = Msg(va)
    await m.try_attack(msg, dict(await db.get_player(va)), cx, cy,
                       requested={"melee": 120}, march_kind="attack")
    marches = await db.get_marches(va)
    assert marches, "поход не создан"
    await m.resolve_march(marches[0])
    async with aiosqlite.connect(db.DB_PATH) as d:
        await d.execute("DELETE FROM marches WHERE vk_id=?", (va,))
        await d.commit()

    hist_a = await db.get_history(va)
    hist_d = await db.get_history(vb)
    assert hist_a and hist_d, (hist_a, hist_d)
    full_a = hist_a[0]["full_text"] or ""
    full_d = hist_d[0]["full_text"] or ""
    # Разбор — распорядок ратей, исход и причину несёт весть о бое.
    notes_a = [r["text"] for r in await db.get_notifications(va)]
    notes_d = [r["text"] for r in await db.get_notifications(vb)]
    for text in (full_a, full_d):
        assert "🧭 Расстановка рати:" in text, text
        # Погода и место в отчёт не идут: он о том, как рати встали.
        assert b._weather_line((cx, cy)) not in text, text
        assert b.TERRAIN_LINES["🌲"] not in text, text
    for notes in (notes_a, notes_d):
        assert notes, notes
        assert any("Причина:" in n for n in notes), notes
        assert any("⚔ Итог: рать уцелела" in n for n in notes), notes
        assert any(b._weather_line((cx, cy)) not in n for n in notes), notes
    print("7. настоящий поход объясняет исход обеим сторонам: OK")


async def run():
    test_terrain_comes_from_cell()
    test_biome_edges_are_visible()
    test_weather_comes_from_season()
    test_edge_weather_only_in_its_season()
    test_weather_holds_for_day_and_region()
    test_no_place_still_works()
    await test_live_attack_reports_the_reason()
    print("\nВсе проверки места, погоды и отчёта пройдены.")


if __name__ == "__main__":
    asyncio.run(run())
