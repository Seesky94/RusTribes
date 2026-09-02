from pathlib import Path
text = Path('screens/profile.py').read_text(encoding='utf-8')
assert 'from game.artefacts import ARTEFACT_BY_CODE' in text
assert 'for code, count in artefacts.items()' in text
assert 'item.title' in text
assert 'item.desc' in text
print('Отображение артефактов: OK')
