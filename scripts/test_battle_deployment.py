import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from game.battle import deployment, turn_battle

army = {"melee": 10, "cavalry": 4, "ranged": 8, "flying": 2, "mercenary": 3, "caster": 1, "healer": 2, "carrier": 5}
placed = deployment(army)
assert placed["центр"]["melee"] == 10
assert placed["левое крыло"]["cavalry"] == 2
assert placed["правое крыло"]["cavalry"] == 2
assert placed["второй эшелон"]["ranged"] == 8
assert placed["передовая ударная линия"]["mercenary"] == 3
assert placed["тыл"]["healer"] == 2
assert placed["глубокий тыл"]["carrier"] == 5
result = turn_battle(army, {"melee": 20}, 1000, 1000)
assert result["state"].deployment_a["центр"]["melee"] == 10
assert len(result["turns"]) <= 30
print("Автоматическая расстановка по линиям — OK")
