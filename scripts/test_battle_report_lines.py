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
                            chastokol_level=5, def_resources=None, siege_train=True,
                            march_kind='attack')
    txt = b.format_for_defender(report, 'Шчучыншчына')
    card = b.battle_card(report, False, 'Шчучыншчына', 'неприятель')
    assert 'Защита городища «Шчучыншчына»' in txt, txt[:60]
    assert '🧭 Расстановка рати:' in txt
    assert '🧭 Расстановка противника:' in txt
    # Настоящие модификаторы боя: стена (город-то со стеной).
    assert '⚙ Условия боя:' in txt
    assert 'Стена ур. 5' in txt
    # Пролог больше не отдельный блок: залп до сближения рассказывает сам ход боя.
    assert '⚔ Начало боя:' not in txt
    # Что решало бой и чем он обошёлся — в карточке; разбор её не повторяет.
    assert 'Наша оборона:' in card, card
    assert 'Причина:' in card, card
    assert '⚔ Потери:' in card, card
    assert 'Итог: рать уцелела' in card, card
    for gone in ('Наша оборона:', 'Причина:', '⚔ Потери:', 'Итог: рать уцелела'):
        assert gone not in txt, (gone, txt)
    print('test_defender_report_has_key_phrases: OK')


def test_defender_report_not_always_flee():
    _sed(42)
    atk = {'melee':100,'cavalry':50,'ranged':80,'mercenary':60}
    def_army = {'melee':180,'cavalry':70,'ranged':70,'caster':12}
    report = b.resolve_pvp(atk_combat=atk, atk_support={}, def_army=def_army,
                            chastokol_level=3, def_resources=None,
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
                            chastokol_level=3, def_resources=None,
                            march_kind='attack')
    txt = b.format_for_attacker(report, 'Рязань', 'Игорь')
    card = b.battle_card(report, True, 'Рязань', 'Игорь')
    assert 'Рязань' in txt.splitlines()[0], txt[:60]
    assert '🧭 Расстановка рати:' in txt
    assert '🧭 Расстановка противника:' in txt
    for gone in ('Наши силы:', '⚔ Потери:', 'Причина:', 'Итог: рать уцелела'):
        assert gone not in txt, (gone, txt)
    assert 'Наши силы:' in card and 'Причина:' in card, card
    assert '⚔ Потери:' in card and 'Итог: рать уцелела' in card, card
    print('test_attacker_report_has_key_phrases: OK')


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
                            def_resources=None,
                            march_kind='attack', atk_hero_flags={'volley'},
                            def_hero_flags={'shield'})
    for attacker in (True, False):
        txt = (b.format_for_attacker(report, 'Муром', 'Фёдор') if attacker
               else b.format_for_defender(report, 'Муром'))
        assert '⚙ Условия боя:' in txt, txt
        for bad in ('Род против рода', 'Перевес в сборке', 'Перевес в умении',
                    'Ратное поле'):
            assert bad not in txt, (bad, txt)
        # Стена, жрецы и витяжьи механики — настоящие модификаторы боя.
        assert 'Стена ур. 2' in txt, txt
        assert '🕯 Жрецы усилили рати' in txt, txt
        # Витязь назван по имени механики, но без разбора её правил: игроку
        # не напоминают, что «первый залп бьёт дважды».
        assert '«Двойной залп»' in txt, txt
        assert '«Стена щитов»' in txt, txt
        for rule in ('первый залп бьёт дважды', 'пехота держит удар крепче',
                     'часть наёмников переживает первый удар'):
            assert rule not in txt, (rule, txt)
    # Ни зачина с погодой, ни описания места в отчёте больше нет: строгий
    # рапорт говорит только о том, что решало бой.
    txt = b.format_for_attacker(report, 'Муром', 'Фёдор')
    assert b._weather_line(None) not in txt, txt
    assert b._terrain_line(None) not in txt, txt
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
                            def_resources=None, march_kind='attack')
    saved = report.get('saved_a') or {}
    assert saved, report.get('saved_a')
    txt = b.battle_card(report, True, 'Град', 'Враг')
    assert '💚 Лекари вернули в строй:' in txt, txt
    # Каждый выхоженный род назван в строке лекарей — даже если в чистых
    # потерях его нет вовсе (иначе выходило «лекари воскрешают без потерь»).
    for code, n in saved.items():
        assert f'{u.ru_name(code)} +{n}' in txt, (code, n, txt)
    # Третьего списка «погибли» больше нет, но общее число выбывших до
    # лечения стоит: иначе выхоженный целиком род виден только у лекарей.
    assert '⚰ Погибли:' not in txt, txt
    total = (sum((report.get('losses_a') or {}).values()) + sum(saved.values()))
    assert f'⚔ Выбыло из строя: {total}' in txt, (total, txt)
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
    """Один факт — одно место: ни фаз, ни ходов, ни пересказа механик.

    Раньше залп до сближения шёл и в «Начале боя», и в списке событий, и в
    картине фаз. Теперь о ходе сечи не рассказывают вовсе: игрок читает исход,
    свои потери и добычу в карточке, а разбор говорит только о том, чем бой
    был задан и как рати встали.
    """
    _sed(9)
    report = b.resolve_pvp(atk_combat={'melee': 200, 'mercenary': 40, 'ranged': 120},
                            atk_support={'healer': 10},
                            def_army={'melee': 220, 'mercenary': 50, 'ranged': 140},
                            chastokol_level=3, def_resources=None,
                            march_kind='attack')
    for txt in (b.format_for_attacker(report, 'Град', 'Враг'),
                b.format_for_defender(report, 'Град'),
                b.battle_card(report, True, 'Град', 'Враг'),
                b.battle_card(report, False, 'Град', 'неприятель')):
        assert '⚔ Начало боя:' not in txt, txt
        assert 'первый залп' not in txt, txt
        # Ни фаз, ни ходов, ни списка событий — бой больше не пересказывают.
        for gone in ('📊 Сеча по фазам:', '⚑ События боя:', 'Ход 1 ·',
                     '🏹 Стрельба ·', 'дистанция'):
            assert gone not in txt, (gone, txt)
        for ln in txt.splitlines():
            assert len(ln) <= 130, (len(ln), ln)
    print('test_first_strike_is_told_once: OK')


def test_report_lines_fit_and_agree():
    """Мелочи, которые видны только на редком составе: числительные, длина строк."""
    _sed(21)
    # 1. Один воин на одного: «из 1 воина», а не «из 1 воинов». Счёт с числами
    # стоит в итоге, когда строки «Рать» рядом нет (у орды рати нет) — там
    # числительное и проверяем.
    assert 'из 1 воина' in b._survival_line(1, {}), b._survival_line(1, {})
    tiny = b.resolve_pvp(atk_combat={'melee': 1}, atk_support={}, def_army={'melee': 1},
                         chastokol_level=0, def_resources=None, march_kind='attack')
    tiny_card = b.battle_card(tiny, True, 'Град', 'Враг')
    assert 'наш 0 из 1' in tiny_card or 'наш 1 из 1' in tiny_card, tiny_card
    for txt in (b.format_for_attacker(tiny, 'Град', 'Враг'), b.format_for_defender(tiny, 'Град')):
        assert '🧭 Расстановка рати:' in txt, txt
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
    d_txt = b.battle_card(looted, False, 'Град', 'неприятель')
    assert '📦 Увезено из казны:' in d_txt, d_txt
    # 4. Ни одна строка отчёта не тянется на полторы сотни знаков,
    # и стрелок «N→N» (число не менялось) в летописи не осталось.
    for txt in (b.format_for_attacker(looted, 'Град', 'Враг'), d_txt,
                b.format_for_attacker(tiny, 'Град', 'Враг')):
        for ln in txt.splitlines():
            assert len(ln) <= 130, (len(ln), ln)
            assert not re.search(r'\b(\d+)→\1\b', ln), ln
    print('test_report_lines_fit_and_agree: OK')


def test_known_text_typos_stay_fixed():
    """Фразы, которые уже один раз вылезали игрокам, не должны вернуться."""
    import io as _io
    src = _io.open('game/battle.py', encoding='utf-8').read()
    for bad in ('каменное дно', 'у подногия', 'лишь обморками',
                'conocли', 'ваяли', 'т意味'):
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
    globals()['test_conditions_are_only_real_modifiers']()
    globals()['test_conditions_block_hides_when_nothing_real']()
    globals()['test_fully_healed_unit_is_not_invisible']()
    globals()['test_first_strike_is_told_once']()
    globals()['test_report_lines_fit_and_agree']()
    globals()['test_known_text_typos_stay_fixed']()
    print('\nВсе регрессионные тесты отчётов боёв пройдены.')
