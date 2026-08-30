NATIONS = {
    "polyane": {
        "title": "Поляне",
        "emoji": "🌾",
        "region": "Киев, юг",
        "desc": "Земледельцы и торговцы. Путь «из варяг в греки» проходит через их земли.",
        "bonus": "+25% добычи золота, вместительные клети",
        "units": {
            "carrier": "Челядин",
            "melee": "Отрок",
            "cavalry": "Витязь",
            "ranged": "Киевский лучник",
            "flying": "Сокольник",
            "healer": "Травник",
            "caster": "Владыка",
            "mercenary": "Варяги",
        },
    },
    "slovene": {
        "title": "Словене",
        "emoji": "🌲",
        "region": "Новгород, север",
        "desc": "Вечевая вольница у Ильмень-озера. Леса, лодки и сильные волхвы.",
        "bonus": "+25% добычи дерева, дешёвое ополчение",
        "units": {
            "carrier": "Лодейник",
            "melee": "Ополченец",
            "cavalry": "Посадская сотня",
            "ranged": "Самострельщик",
            "flying": "Кречетник",
            "healer": "Ведун",
            "caster": "Ильменский волхв",
            "mercenary": "Варяги",
        },
    },
    "vyatichi": {
        "title": "Вятичи",
        "emoji": "🐻",
        "region": "Окские леса",
        "desc": "Лесные металлурги и бортники. Упрямые хранители старой веры.",
        "bonus": "+25% добычи железа и мёда, крепкая оборона",
        "units": {
            "carrier": "Бортник",
            "melee": "Засечник",
            "cavalry": "Верховой охотник",
            "ranged": "Охотник",
            "flying": "Ястребник",
            "healer": "Знахарь",
            "caster": "Кудесник",
            "mercenary": "Варяги",
        },
    },
    "pechenegs": {
        "title": "Печенеги",
        "emoji": "🏹",
        "region": "Степь",
        "desc": "Кочевые наездники. Их табуны и аилы кочуют вдоль русских рубежей.",
        "bonus": "дешёвая быстрая конница, награда за набеги",
        "units": {
            "carrier": "Возница",
            "melee": "Батыр",
            "cavalry": "Тархан",
            "ranged": "Саадачник",
            "flying": "Беркутчик",
            "healer": "Бахсы",
            "caster": "Кам",
            "mercenary": "Гулямы",
        },
    },
}

NATION_BY_TITLE = {data["title"]: key for key, data in NATIONS.items()}

START_RESOURCES = {
    "gold": 800,
    "wood": 800,
    "grain": 800,
    "stone": 500,
    "iron": 400,
    "silver": 5,
}

START_SCIENCE = 50

STARTER_ARMY = {
    "carrier": 3,
    "melee": 5,
}
