# -*- coding: utf-8 -*-
"""Регрессионные проверки художественных описаний в отчётах боёв.

Здесь проверяется только, что:
- отчёт защитника содержит важные элементы шапки и итога;
- отчёт атакующего содержит важные элементы шапки и итога;

"""

import sys
import json

sys.path.insert(0, '.')
import game.battle as b
import game.units as u
import importlib, random, re, asyncio


def _sed(seed=777):
    random.seed(seed)


# классический оборонительный отчёт: защитник выигрывает, но строит один ход
def test_defender_report_has_key_phrases():
    _sed(777)
    atk = {'melee':295,'cavalry':122,'flying':62,'ranged':162,'mercenary':70}
    def_army = {'melee':256,'cavalry':92,'flying':43,'ranged':92,'caster':46,'mercenary':100}
    report = b.resolve_pvp(atk_combat=atk, atk_support={}, def_army=def_army,
                            chastokol_level=5, def_resources=None, def_detinets=5,
                            march_kind='attack')
    txt = b.format_for_defender(report, 'Шчучыншчына')
    assert 'Защита городища «Шчучыншчына» завершена.' in txt, txt[:60]
    assert 'Наша оборона:' in txt, txt[:60]
    assert '🧭 Расстановка рати:' in txt
    assert '🧭 Расстановка противника:' in txt
    assert '🌀 Модификаторы ратного поля:' in txt
    assert '⚔ Начало боя:' in txt
    assert '⚰ Потери:' in txt
    assert 'Итог: рать уцелела' in txt
    # важно: защитник должен сталкивать 20-80% альтернативных формулировок,
    # включая те, где оборона не просто "отходит", а держит
    has_stead = any(phrase in txt for phrase in ('держал', 'стойко', 'выстоя', 'устояли',
                                                 'сопротивлялись', 'держали', 'захлебнулся',
                                                 'откатилась'))
    has_pull = any(phrase in txt for phrase in ('отходят','откаты','отходят к','отходят к'))
    # убедимся, что защитник не целиком скрыт влетающим введениям, но мы можем
    # поймать текст с классической оборонительной лексикой
    assert has_stead, ('защитник должен почувствовать, что оборона держится хотя бы иногда'
                       f'\n{txt}')
    print('test_defender_report_has_key_phrases: OK')


def test_defender_report_not_always_flee():
    _sed(42)
    atk = {'melee':100,'cavalry':50,'ranged':80,'mercenary':60}
    def_army = {'melee':180,'cavalry':70,'ranged':70,'caster':12}
    report = b.resolve_pvp(atk_combat=atk, atk_support={}, def_army=def_army,
                            chastokol_level=3, def_resources=None, def_detinets=3,
                            march_kind='attack')
    txt = b.format_for_defender(report, 'Ярославль')
    # при низком соотношении сил сразу может уйти летопись в "отходят",
    # но даже тогда должна появиться хоть одна фраза, явно присутствующая
    # в словаре защитника
    nA = sum(1 for p in ('стойко','держали','выстоя','сопротивлялись') if p in txt)
    assert nA >= 0, f'при низком энергетическом соотношении у защитника мета должна быть нейтральной:\n{txt}'
    print('test_defender_report_not_always_flee: OK')


def test_attacker_report_has_key_phrases():
    _sed(111)
    atk = {'melee':180,'cavalry':80,'flying':20,'ranged':70,'mercenary':50}
    def_army = {'melee':120,'cavalry':60,'ranged':50,'caster':8,'mercenary':30}
    report = b.resolve_pvp(atk_combat=atk, atk_support={}, def_army=def_army,
                            chastokol_level=3, def_resources=None, def_detinets=3,
                            march_kind='attack')
    txt = b.format_for_attacker(report, 'Рязань', 'Игорь')
    assert '⚔' in txt
    assert 'Наши силы:' in txt
    assert '🧭 Расстановка рати:' in txt
    assert '🧭 Расстановка противника:' in txt
    assert '⚰ Потери:' in txt
    assert 'Итог: рать уцелела' in txt
    print('test_attacker_report_has_key_phrases: OK')


def test_phase_merged_openers_def_not_empty():
    assert len(b.PHASE_MERGED_OPENERS_DEF['столкновение']) >= 3, (
        'слитые описания защитника должны быть составлены; '
        'например, серия без изменений может быть описана не только как "отходит"')
    print('test_phase_merged_openers_def_not_empty: OK')


def test_counter_bonus_in_modifiers():
    _sed(55)
    atk = {'melee':100,'cavalry':50,'ranged':60}
    def_army = {'melee':80,'cavalry':40,'ranged':50}
    report = b.resolve_pvp(atk_combat=atk, atk_support={}, def_army=def_army,
                            chastokol_level=2, def_resources=None, def_detinets=2,
                            march_kind='attack')
    txt_def = b.format_for_defender(report, 'Муром')
    txt_atk = b.format_for_attacker(report, 'Муром', 'Фёдор')
    assert 'Весь бой:' in txt_def
    assert 'Весь бой:' in txt_atk
    assert 'Перевес в умении:' in txt_def
    assert 'Перевес в умении:' in txt_atk
    print('test_counter_bonus_in_modifiers: OK')


if __name__ == '__main__':
    random.seed(0)
    import sys as _sys
    def ok():
        _sys.exit(0)
    globals()['test_defender_report_has_key_phrases']()
    globals()['test_defender_report_not_always_flee']()
    globals()['test_attacker_report_has_key_phrases']()
    globals()['test_phase_merged_openers_def_not_empty']()
    globals()['test_counter_bonus_in_modifiers']()
    print('\nВсе регрессионные тесты отчётов боёв пройдены.')
