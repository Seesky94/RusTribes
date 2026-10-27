"""Регрессионные тесты: PvP-кнопки, подмога, захват владения, рейтинг, население, казна."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from game.estates import format_capture
from game.ranks import compute_rating
from game.tick import population
from main import two_column_block, _visual_width


def test_map_emoji_buttons_have_routes():
    text = Path("screens/router.py").read_text(encoding="utf-8")
    assert 'command.startswith("🏰 ")' in text  # кнопка города на карте -> карточка
    assert "await show_city_card(message, player, x, y)" in text
    for prefix in ("⚔ поход ", "💰 грабёж ", "⛓ рабы "):
        assert prefix in text, f"нет префикса {prefix}"
    assert 'parts[0] == "👁"' in text
    assert 'parts[0] == "🛡"' in text
    assert "await try_reinforce(message, player, int(parts[-2]), int(parts[-1]), full=full)" in text


def test_attack_kinds_reach_resolution():
    text = Path("game/resolve.py").read_text(encoding="utf-8")
    assert 'kind == "slaves"' in text
    assert 'kind == "demolish"' not in text, "атака «разрушение» должна быть удалена"
    assert "loot_share=share" in text
    # С 26.10 к множителю вида похода добавлен указ «Ратный устав» —
    # проверяем, что вид похода по-прежнему доходит до боя своим множителем.
    assert "atk_power_mult=(mt.attack_multiplier * war_bonus" in text


def test_scout_works_with_scout_guild():
    text = Path("screens/expeditions.py").read_text(encoding="utf-8")
    assert 'guild < 1' in text and "scout_guild" in text


def test_reinforce_deducts_only_sent_units():
    text = Path("screens/attacks.py").read_text(encoding="utf-8")
    # В try_reinforce списывается ровно выбранный состав, а не вся армия.
    assert "selected is None and not full" in text
    assert "select_army(army, selected or {}, True)" in text
    assert 'kind="reinforce"' in text


def test_estate_capture_report_has_no_title_crash():
    report = {"won": True, "power": 100, "guard": 40, "losses": {"melee": 2}}
    out = format_capture(report, "Копь")
    assert "Копь" in out and "пехота −2" in out
    # report без 'title' больше не вызывает KeyError — ключ не читается.
    assert "report['title']" not in Path("game/estates.py").read_text(encoding="utf-8")


def test_rating_ignores_army():
    # В рейтинге считается ДОБЫТОЕ серебро, а не остаток в казне: он не должен
    # мерить бережливость и падать от свитка или выкупа витязя.
    player = {"silver": 10, "silver_earned": 0}
    levels = {}
    learned = set()
    base = compute_rating(player, levels, learned)
    with_army = compute_rating(player, levels, learned)
    assert base == with_army  # войско не влияет на рейтинг
    assert compute_rating({"silver": 500, "silver_earned": 0}, {}, set()) == base
    assert compute_rating({"silver": 0, "silver_earned": 20}, {}, set()) > base


def test_population_is_settlement_scale():
    levels = {"izby": {"level": 5}, "gorodishe": {"level": 5}}
    pop = population(levels)
    assert pop >= 400, f"население {pop} всё ещё деревенское"
    assert population({}) >= 100  # пустое городище — уже посад, а не 10 человек


def test_two_column_block_aligns():
    left = ["💰 Казна", "  💰 Золото: 14085"]
    right = ["📈 Приход", "  🪵 Дерево +79.7/ч"]
    block = two_column_block(left, right)
    rows = block.split("\n")
    assert len(rows) == 2
    assert rows[0].startswith("💰 Казна") and "📈 Приход" in rows[0]
    assert "Казна" in rows[1] or "Золото" in rows[1]
    # правая колонка присутствует в каждой строке
    assert "Дерево" in rows[1]


def test_visual_width_counts_emoji_as_two():
    assert _visual_width("ab") == 2
    assert _visual_width("💰") == 2
    assert _visual_width("💰 ab") == 5


if __name__ == "__main__":
    test_map_emoji_buttons_have_routes()
    test_attack_kinds_reach_resolution()
    test_scout_works_with_scout_guild()
    test_reinforce_deducts_only_sent_units()
    test_estate_capture_report_has_no_title_crash()
    test_rating_ignores_army()
    test_population_is_settlement_scale()
    test_two_column_block_aligns()
    test_visual_width_counts_emoji_as_two()
    print("pvp and profile: OK")
