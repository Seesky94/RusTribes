from pathlib import Path
# На главном экране артефакты свёрнуты в одну строку (без эффектов) —
# все бонусы собраны в разделе «⚡ Бонусы» (меню).
profile = Path('screens/profile.py').read_text(encoding='utf-8')
assert '🧿 Артефакты: ' in profile
assert 'item.desc' not in profile, 'эффекты не должны выводиться на главном экране'

bonuses = Path('screens/bonuses.py').read_text(encoding='utf-8')
for section in ('🧿 Артефакты', '📜 Свитки', '🏛 Наука', '🏳 Знамёна', '⚔ Воеводы'):
    assert section in bonuses, f'в «Бонусах» нет раздела {section}'
assert 'Двор волхвов' in bonuses
assert 'artefact_bonuses' in bonuses

common = Path('screens/common.py').read_text(encoding='utf-8')
assert '⚡ Бонусы' in common, 'нет кнопки «⚡ Бонусы» в меню'
print('Бонусы собраны в меню (артефакты, свитки, наука, знамёна, воеводы): OK')