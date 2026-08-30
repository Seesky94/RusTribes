"""Механика ранений: лекари возвращают часть потерь, приоритет — высшие тиры."""
import random
import sys
from pathlib import Path

random.seed(7)  # ранения случайны; закрепляем сид для детерминированной проверки

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from game.battle import apply_wounds, apply_healers
from game.units import UNITS, UNIT_BY_CODE

# 1. Все юниты имеют атаку, здоровье и защиту (для карточки найма и армии).
for u in UNITS:
    assert u.attack is not None, u.code
    assert u.health > 0, u.code
    assert u.defense >= 0, u.code  # наёмник — стеклянная пушка, брони нет

# 2. Лекари не могут спасти больше, чем ранено, и бюджет здоровья соблюдается.
losses = {"mercenary": 10, "melee": 10}
army = {"mercenary": 50, "melee": 50, "healer": 20}
saved = apply_healers(losses, army, army["healer"])
hp_budget = army["healer"] * 30
for code, n in saved.items():
    assert n <= losses[code], (code, n, losses)
    assert n * UNIT_BY_CODE[code].health <= hp_budget, code
assert sum(saved.values()) >= 2, saved  # раненых минимум 10% от 20 потерь — всех хватает бюджета

# 3. Приоритет лечения — от высшего тира к низшему: при малом бюджете
# спасают только высший тир, и только пока хватает здоровья.
losses2 = {"flying": 10, "melee": 10}
army2 = {"flying": 50, "melee": 50, "healer": 5}  # бюджет 150 HP: только 7 flying (20 HP каждый)
saved2 = apply_healers(losses2, army2, army2["healer"])
# Приоритет высшего тира: меле не лечат, пока ранены flying; бюджет 150 HP ≤ 7 flying.
assert set(saved2) <= {"flying"}, saved2
assert sum(saved2.values()) * 20 <= 150, saved2

# 4. apply_wounds возвращает (итоговые потери, спасённые) без лекарей — потери полные.
final, saved3 = apply_wounds({"melee": 10}, {"melee": 100})
assert final == {"melee": 10} and not saved3, (final, saved3)

# 5. С лекарями итоговые потери меньше исходных и неотрицательны.
final2, saved4 = apply_wounds({"melee": 10}, {"melee": 100, "healer": 10})
assert 0 <= sum(final2.values()) < 10, final2
assert all(final2[c] >= 0 for c in final2)
assert sum(saved4.values()) == 10 - sum(final2.values()), (final2, saved4)

# 6. Пустые потери не дают спасённых и не падают.
assert apply_wounds({}, {"melee": 10}) == ({}, {})

print("1. статы юнитов (атака/здоровье/защита): OK")
print(f"2. бюджет лечения: спасено {dict(saved)}: OK")
print(f"3. приоритет высших тиров: {saved2}: OK")
print(f"4. без лекарей: {final}: OK")
print(f"5. с лекарями: итог {final2}, спасено {saved4}: OK")
print("6. пустые потери: OK")
print("WOUNDS_OK")
