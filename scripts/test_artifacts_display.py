from pathlib import Path
text = Path('main.py').read_text(encoding='utf-8')
assert 'from game.artefacts import ARTEFACT_BY_CODE' in text
assert 'for code, count in artefacts.items()' in text
assert 'artifact.title' in text
assert 'artifact.desc' in text
print('Отображение артефактов: OK')
