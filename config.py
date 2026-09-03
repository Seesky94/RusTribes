"""Константы проекта — все магические числа в одном месте."""

# --- Экономика ---
MAX_OFFLINE_HOURS = 12
OBEREG_BONUS = 0.02            # бонус оберега к производству
TAX_BASE_RATE = 0.04           # ставка налога с населения
TAX_GORODISHE_MULT = 0.12      # множитель городища к налогу
TAX_GORODISHE_FLAT = 2.5       # дань княжьего двора за уровень Городища (в час)
SCIENCE_GORODISHE_BASE = 1.0   # наука за уровень Городища (5 ур → 5/ч)
SCIENCE_KAPISHCHE_BASE = 0.5   # наука за уровень Капища (в час)

# --- Население ---
POPULATION_BASE = 120          # базовое население
POPULATION_PER_HOUSE = 80      # жителей за избу (совпадает с prod_per_level)
POPULATION_GORODISHE_BONUS = 20 # жителей за уровень городища
POP_FOOD_PER_HOUR = 0.5         # еды в час на каждого жителя (население кормит войско)
POP_FOOD_MELNICA_BONUS = 0.10   # +10% еды от населения за уровень Мельницы (×2 на 10 ур)
POP_FOOD_PASHNI_BONUS = 0.15    # +15% еды от населения за уровень Пашен (×2.5 на 10 ур)

# --- Походы ---
MARCH_BASE_ATTACK = 60         # базовое время похода (сек)
MARCH_PER_DIST_ATTACK = 90     # секунд за клетку (атака)
MARCH_BASE_EXPEDITION = 30     # базовое время экспедиции
MARCH_PER_DIST_EXPEDITION = 60 # секунд за клетку (экспедиция)
MARCH_BASE_REINFORCE = 45      # базовое время подмоги
MARCH_PER_DIST_REINFORCE = 75  # секунд за клетку (подмога)

# --- Грабёж ---
ROB_MAX_PER_DAY = 2            # максимум грабежей одного города в сутки
SLAVE_MAX_PER_DAY = 2          # максимум набегов за полоном в сутки (анти-фарм)
WATAGA_RAID_MAX_PER_DAY = 2    # максимум набегов ватаги на одного игрока в сутки
ROB_LOOT_SHARE = 0.50          # доля казны при грабеже
ROB_ATTACK_MULT = 0.95         # множитель атаки при грабеже
WAR_ATTACK_BONUS = 1.15        # бонус атаки против воюющей братчины
SLAVE_SHARE = 0.30             # доля населения при захвате рабов
SLAVE_GOLD_PER = 12            # золото за раба при продаже
DEMOLISH_SHARE_PER_BUILDING = 0.20  # 20% прорыва — 1 здание

# --- Курганы ---
KURGAN_BASE_CARRY = 350        # базовая вместимость обоза
KURGAN_CARRY_PER_CARRIER = 120 # вместимость за обозника
KURGAN_PATROL_MIN_RATE = 0.13  # мин. доля локаций 10×10 с курганом при патруле
KURGAN_PATROL_MAX_RATE = 0.25  # макс. доля локаций 10×10 с курганом при патруле
KURGAN_PATROL_MAX = 20         # потолок курганов за один патруль
MAX_ACTIVE_KURGANS = 40       # лимит разведанных курганов у игрока (старые отсекаются)

# --- Владения ---
ESTATE_SPAWN_CHANCE = 0.05     # шанс появления владения при патруле
ESTATE_WILD_BUDGET = 100       # максимум диких владений в мире
ESTATE_LOCATION_LIMIT = 3      # максимум владений в локации 10×10
ESTATE_MIN_LIFE_DAYS = 7       # мин. срок жизни (дни)
ESTATE_MAX_LIFE_DAYS = 30      # макс. срок жизни (дни)

# --- Рейтинг ---
RATING_THRESHOLDS = [
    (0, "Дружинник"),
    (1500, "Воевода"),
    (4000, "Княжич"),
    (9000, "Князь"),
    (18000, "Великий князь"),
]

# --- Разведка ---
SCOUT_BASE_TIME = 10           # базовое время разведки
SCOUT_PER_DIST = 10            # секунд за клетку
PATROL_BASE_TIME = 45          # базовое время патруля
PATROL_PER_DIST = 6            # секунд за клетку пути до точки патруля
PATROL_PER_LOCATION = 25       # секунд за каждую исследуемую локацию 10×10
PATROL_MAX_TIME = 1800         # потолок времени патруля (30 мин)

# --- Свитки ---
SCROLL_HARVEST_MULT = 1.5      # множитель урожая от свитка

# --- Рынок ---
MARKET_PRICES = {
    "wood": 3,
    "grain": 2,
    "stone": 4,
    "iron": 5,
    "silver": 50,
}

# --- Оповещения ---
NOTIFY_FAILED_TEXT = "⚠ Не удалось выполнить команду. Попробуй ещё раз или напиши «меню»."
NOTIFY_MIN_INTERVAL_SEC = 15
NOTIFY_QUEUE_LIMIT = 20

# --- Безопасность ---
MSG_RATE_LIMIT_SEC = 0.7       # минимум между сообщениями от одного игрока
