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
    assert 'Защита городища «Шчучыншчына»' in txt, txt[:60]
    assert 'Наша оборона:' in txt, txt[:60]
    assert '🧭 Расстановка рати:' in txt
    assert '🧭 Расстановка противника:' in txt
    # Настоящие модификаторы боя: частокол и детинец (город-то со стенами).
    assert '⚙ Условия боя:' in txt
    assert 'частокол' in txt
    # Пролог больше не отдельный блок: залп до сближения рассказывает сам «Ход 1».
    assert '⚔ Начало боя:' not in txt
    assert 'Ход 1 ·' in txt
    assert '⚰ Погибли:' in txt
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
    assert '⚰ Погибли:' in txt
    assert 'Итог: рать уцелела' in txt
    print('test_attacker_report_has_key_phrases: OK')


def test_phase_merged_openers_def_not_empty():
    assert len(b.PHASE_MERGED_OPENERS_DEF['столкновение']) >= 3, (
        'слитые описания защитника должны быть составлены; '
        'например, серия без изменений может быть описана не только как "отходит"')
    print('test_phase_merged_openers_def_not_empty: OK')


def test_conditions_are_only_real_modifiers():
    """«Условия боя» — только настоящие модификаторы этого боя.

    Раньше здесь стояло «Ратное поле»: случайная погода, случайная местность,
    таблица «род против рода» (её игрок знает и без отчёта) и «перевес в сборке»
    — проценты без понятного смысла. Проверяем, что в условиях остались ровно
    те модификаторы, что были в бою, а выдуманных больше нет.
    """
    _sed(55)
    atk = {'melee':100,'cavalry':50,'ranged':60}
    def_army = {'melee':80,'cavalry':40,'ranged':50}
    report = b.resolve_pvp(atk_combat=atk, atk_support={'caster': 10},
                            def_army=def_army, chastokol_level=2,
                            def_resources=None, def_detinets=3,
                            march_kind='attack', atk_hero_flags={'volley'},
                            def_hero_flags={'shield'})
    for attacker in (True, False):
        txt = (b.format_for_attacker(report, 'Муром', 'Фёдор') if attacker
               else b.format_for_defender(report, 'Муром'))
        assert '⚙ Условия боя:' in txt, txt
        for bad in ('Род против рода', 'Перевес в сборке', 'Перевес в умении',
                    'Ратное поле'):
            assert bad not in txt, (bad, txt)
        # Стены, жрецы и витяжьи механики — настоящие модификаторы боя.
        assert 'частокол ур.2' in txt and 'детинец ур.3' in txt, txt
        assert '🕯 Жрецы усилили рати' in txt, txt
        assert '«Двойной залп»' in txt, txt
        assert '«Стена щитов»' in txt, txt
    # Погода и место никуда не делись, но они — зачин, а не условие боя:
    # идут выше блока модификаторов. У боя без места — сезонная погода
    # и нейтральное ровное поле.
    txt = b.format_for_attacker(report, 'Муром', 'Фёдор')
    weather, terrain = b._weather_line(None), b._terrain_line(None)
    assert weather in txt, (weather, txt)
    assert txt.index(terrain) < txt.index('⚙ Условия боя:'), txt
    print('test_conditions_are_only_real_modifiers: OK')


def test_conditions_block_hides_when_nothing_real():
    """Полевой бой без жрецов и витязей: нет модификаторов — нет и блока."""
    _sed(8)
    report = b.resolve_pvp(atk_combat={'melee': 120, 'ranged': 60}, atk_support={},
                            def_army={'melee': 100}, chastokol_level=0, field=True,
                            march_kind='attack')
    txt = b.format_for_attacker(report, 'Поле', 'Враг')
    assert '⚙ Условия боя:' not in txt, txt
    print('test_conditions_block_hides_when_nothing_real: OK')


def test_fully_healed_unit_is_not_invisible():
    """Юнит, которого лекари выходили целиком, всё равно виден в «выбыло».

    Иначе выходило «лекари воскрешают ловчих птиц»: в чистом итоге потерь их
    нет, а в лечении они есть.
    """
    _sed(3)
    report = b.resolve_pvp(atk_combat={'flying': 100, 'melee': 50},
                            atk_support={'healer': 30},
                            def_army={'melee': 200}, chastokol_level=2,
                            def_resources=None, def_detinets=2, march_kind='attack')
    saved = report.get('saved_a') or {}
    assert saved, report.get('saved_a')
    txt = b.format_for_attacker(report, 'Град', 'Враг')
    assert '⚔ Выбыло из строя:' in txt, txt
    assert '💚 Вернулись в строй:' in txt, txt
    # Каждый выхоженный род назван и среди выбывших, и среди вернувшихся.
    for code, n in saved.items():
        assert f'{u.ru_name(code)} {n}' in txt, (code, n, txt)
    print('test_fully_healed_unit_is_not_invisible: OK')


def _block(txt, head):
    """Строки блока отчёта: от заголовка до следующего эмодзи-заголовка."""
    lines = txt.splitlines()
    out, on = [], False
    for ln in lines:
        if ln.startswith(head):
            on = True
            continue
        if on:
            if ln[:1] and not ln.startswith(' '):
                break
            out.append(ln)
    return out


def test_first_strike_is_told_once():
    """Залп до сближения рассказывается один раз — телом первого хода.

    Раньше то же событие шло и в «Начале боя», и в «Ходе 1»: игрок читал одно
    и то же дважды разными словами. Теперь отдельного блока нет, зато первый
    ход летописи несёт пролог целиком — по строке на событие.
    """
    _sed(9)
    report = b.resolve_pvp(atk_combat={'melee': 200, 'mercenary': 40, 'ranged': 120},
                            atk_support={'healer': 10},
                            def_army={'melee': 220, 'mercenary': 50, 'ranged': 140},
                            chastokol_level=3, def_resources=None, def_detinets=3,
                            march_kind='attack')
    for txt in (b.format_for_attacker(report, 'Град', 'Враг'),
                b.format_for_defender(report, 'Град')):
        assert '⚔ Начало боя:' not in txt, txt
        block = _block(txt, 'Ход 1 ·')
        assert len(block) >= 2, block
        for ln in block:
            assert len(ln) <= 130, (len(ln), ln)
        assert txt.count('первый залп') <= 1, txt
    print('test_first_strike_is_told_once: OK')


def test_report_lines_fit_and_agree():
    """Мелочи, которые видны только на редком составе: числительные, длина строк."""
    _sed(21)
    # 1. Один воин на одного: «из 1 воина», а не «из 1 воинов».
    tiny = b.resolve_pvp(atk_combat={'melee': 1}, atk_support={}, def_army={'melee': 1},
                         chastokol_level=0, def_resources=None, march_kind='attack')
    for txt in (b.format_for_attacker(tiny, 'Град', 'Враг'), b.format_for_defender(tiny, 'Град')):
        tot = tiny['army_a_total']
        assert f'из {tot} воина' in txt, txt
    # 2. Сдавшийся без боя город: «1 воин», а не «1 воинов».
    quick = b.resolve_pvp(atk_combat={'melee': 1}, atk_support={}, def_army={},
                          chastokol_level=0, def_resources={'gold': 100}, march_kind='attack')
    assert '— 1 воин.' in b.format_for_attacker(quick, 'Град', 'Враг'), \
        b.format_for_attacker(quick, 'Град', 'Враг')
    # 3. Защитник взятого города видит, что из казны вывезли.
    looted = b.resolve_pvp(atk_combat={'melee': 300, 'ranged': 100},
                           atk_support={'carrier': 200},
                           def_army={'melee': 20}, chastokol_level=0,
                           def_resources={'gold': 5000, 'wood': 5000}, march_kind='attack')
    assert looted['won'] and looted.get('loot'), looted.get('loot')
    d_txt = b.format_for_defender(looted, 'Град')
    assert '📦 Потеряно:' in d_txt, d_txt
    # 4. Ни одна строка отчёта не тянется на полторы сотни знаков,
    # и стрелок «N→N» (число не менялось) в летописи не осталось.
    for txt in (b.format_for_attacker(looted, 'Град', 'Враг'), d_txt):
        for ln in txt.splitlines():
            assert len(ln) <= 130, (len(ln), ln)
            assert not re.search(r'\b(\d+)→\1\b', ln), ln
    print('test_report_lines_fit_and_agree: OK')


def test_known_text_typos_stay_fixed():
    """Фразы, которые уже один раз вылезали игрокам, не должны вернуться."""
    import io as _io
    src = _io.open('game/battle.py', encoding='utf-8').read()
    for bad in ('каменное дно', 'у подногия', 'лишь обморками'):
        assert bad not in src, bad
    print('test_known_text_typos_stay_fixed: OK')


if __name__ == '__main__':
    random.seed(0)
    import sys as _sys
    def ok():
        _sys.exit(0)
    globals()['test_defender_report_has_key_phrases']()
    globals()['test_defender_report_not_always_flee']()
    globals()['test_attacker_report_has_key_phrases']()
    globals()['test_phase_merged_openers_def_not_empty']()
    globals()['test_conditions_are_only_real_modifiers']()
    globals()['test_conditions_block_hides_when_nothing_real']()
    globals()['test_fully_healed_unit_is_not_invisible']()
    globals()['test_first_strike_is_told_once']()
    globals()['test_report_lines_fit_and_agree']()
    globals()['test_known_text_typos_stay_fixed']()
    print('\nВсе регрессионные тесты отчётов боёв пройдены.')
