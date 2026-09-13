"""Племена Руси — точка входа и фасад бота.

main.py больше не монолит: вся игровая логика и экраны живут в game/ и
screens/, а этот файл только:
  * настраивает рантайм (runtime.py) и подключает бота к диспетчеру;
  * запускает фоновые задачи (sweeper'ы) и long-poll;
  * реэкспортирует публичные имена для совместимости со старыми тестами
    (from main import route_message и т.п. продолжают работать).
"""
import asyncio
import os
import random
import re
import time

import aiohttp
from vkbottle import Keyboard, Text

import db
import config
from runtime import (
    bot, log, GROUP_ID,
    INSTANCE_LOCK_PATH, BOT_PID_PATH,
    remember_event, _processed_event_ids,
)
from game import tick
from game.buildings import (
    BUILDING_BY_CODE, BUILDING_BY_TITLE,
    build_time_sec, cost_for, prod_for, storage_cap,
    CATEGORIES, patrol_radius, extra_bonus_text, train_bonus,
    spy_speed_mult,
)
from game.nations import NATIONS
from game.sciences import SCIENCES, SCIENCE_BY_CODE
from game.units import UNIT_BY_CODE, UNITS, unit_cost
from game import worldmap
from game import quests
from screens.quests import send_quests_menu, _check_quests
from screens.news import send_notifications_menu, send_history_entry
from screens.achievements import send_achievements_menu
from screens.market import send_market_menu
from screens.science import send_science_menu
from screens.tasks import send_tasks_menu
from screens.map import (
    send_map, show_kurgan_card, send_kurgans_menu,
    _menu_map_viewport, _back_to_map,
)
from screens.profile import send_profile, progress_line
from screens.construction import (
    kb_build_categories, send_construction_categories, send_build_category,
    send_building_detail, building_parameter_text, send_buildings_list, try_build,
)
from screens.army import (
    unit_stats_line, counter_matchup, counter_hint, send_army_menu,
    send_hire_menu, send_garrisons_menu, send_unit_card, training_queue_limit,
    try_hire, try_dismiss,
)
from screens.estates import (
    handle_estate_card, show_estate_capture_planner, handle_estate_capture,
    handle_estate_garrison, handle_estate_garrison_return, send_estates_menu,
)
from screens.research import try_research
from screens.market_cmds import (
    handle_market_sell, handle_market_buy, handle_market_cancel,
    try_sell_dump, try_transfer,
)
from screens.scrolls import send_scrolls_menu, try_buy_scroll
from screens.camp import show_camp_card, show_camp_compose, try_destroy_camp
from screens.attacks import (
    try_attack, try_sortie, try_relief, _clan_relation, show_city_card,
    show_attack_planner, show_attack_compose, show_reinforce_compose,
    try_reinforce, try_spy, KIND_LABELS, lift_siege,
)
from screens.rally import (
    send_rally_menu, handle_rally, create_rally_cmd, join_rally, cancel_rally,
)
from screens.clan import (
    ROLE_TITLES, _clan_role, kb_clan_main, send_clan_menu, send_clan_treasury,
    send_clan_treasury_log, send_clan_members, send_clan_diplomacy,
    handle_clan_alliance, handle_clan_war, handle_clan_peace, handle_clan_donate,
    handle_clan_payout, handle_clan_scroll, handle_clan_invite,
    handle_clan_promote, handle_clan_kick, handle_clan_leave,
    handle_clan_disband, _try_create_clan, begin_input, prompt_clan_name,
    handle_clan, handle_clan_fix_memberships,
)
from screens.commands import (
    _btn_key, norm, command_name, MENU_ALIASES, TOP_LEVEL_COMMANDS, INFO_TEXT,
)
from screens.router import (
    ensure_coords, show_main_menu, handle_navigation_command, menu_select,
    _welcome_start, do_restart, route_message, dispatcher, top_players,
)
from game.kurgans import recommend_expedition_army
from game.raids import raid_candidates as _raid_candidates
from game.messaging import (
    notify, notify_battle, notify_clan_members, _notification_last_sent, _short_report,
    kb_full_report,
)
from screens.expeditions import (
    try_scout, build_scout_report, try_patrol, select_army, try_expedition,
    march_science_mult,
)
from game.resolve import (
    resolve_march, resolve_rally, station_garrison, handle_estate_capture_arrival,
    resolve_camp_destroy, resolve_sortie, resolve_relief, start_siege_from_march,
    _history_battle_result,
)
from game.sweepers import (
    build_sweeper, training_sweeper, research_sweeper, _bg_tick_player,
    expedition_sweeper, scout_sweeper, patrol_sweeper, spy_sweeper,
    wild_estate_sweeper, estate_expiry_sweeper, march_sweeper, siege_sweeper,
    rally_sweeper, transfer_sweeper, _camp_raid, _raid_tick, raid_sweeper,
    backup_sweeper, market_sweeper, event_sweeper,
    _patrol_kurgans, _patrol_finds, _replenish_wild_estates,
    arch_kurgan_sweeper, heroes_sweeper,
)
from game.meet import meet_sweeper
from screens.common import (
    RES_TITLES, RES_ORDER, EMOJI,
    city_of, _as_dict, fmt_duration, fmt_cost,
    kb_main, kb_menu, kb_map_nav, kb_settings, kb_numbers,
    kb_army_hub, kb_garrisons, kb_hire_menu, kb_dismiss, kb_hire,
    _visual_width, _vwidth, two_column_block, ru_name, split_army_local,
)

def _pid_alive(pid: int) -> bool:
    """Жив ли процесс с данным PID (кросс-платформенно)."""
    if os.name == "nt":
        import ctypes
        PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
        h = ctypes.windll.kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        if not h:
            return False
        ctypes.windll.kernel32.CloseHandle(h)
        return True
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True

def acquire_instance_lock():
    """Блокирует запуск второй копии; сам лечит битые замки после жёсткого kill."""
    INSTANCE_LOCK_PATH.parent.mkdir(parents=True, exist_ok=True)
    for _ in range(2):
        try:
            fd = os.open(str(INSTANCE_LOCK_PATH), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            os.write(fd, str(os.getpid()).encode("ascii"))
            os.close(fd)
            return
        except FileExistsError:
            pass
        try:
            old_pid = int(INSTANCE_LOCK_PATH.read_text(encoding="ascii").strip())
        except (OSError, ValueError):
            old_pid = None
        if old_pid and old_pid != os.getpid() and _pid_alive(old_pid):
            log.warning("Another instance running (PID %s).", old_pid)
            raise SystemExit(1)
        log.warning("Removing stale instance lock (PID %s).", old_pid)
        try:
            INSTANCE_LOCK_PATH.unlink(missing_ok=True)
        except OSError:
            raise SystemExit(1)
    raise SystemExit(1)

def release_instance_lock():
    try:
        INSTANCE_LOCK_PATH.unlink(missing_ok=True)
    except OSError:
        pass

# --- Utilities ---

# --- Common UI and screens ---

# --- Construction, recruitment, scouting and expeditions ---

# --- Navigation and command routing ---

# --- Missing gameplay helpers ---

# --- Bot startup ---
if bot is not None and GROUP_ID:
    bot.polling.group_id = GROUP_ID
    bot.on.message()(dispatcher)

class ShimMsg:
    def __init__(self, from_id, text, peer_id=None):
        self.from_id = str(from_id)
        self.text = text or ""
        self.peer_id = peer_id if peer_id is not None else int(from_id)
    async def answer(self, text, **kwargs): return None

async def poll_loop():
    if bot is None:
        log.error("VK_TOKEN is not configured")
        return
    runner = getattr(bot, "run_polling", None) or getattr(bot, "run_forever", None)
    if runner is not None:
        # В VKBottle 4 run_polling сам запускает polling и не требует
        # ручного get_long_poll_server; fallback используется только в старых API.
        result = runner()
        if hasattr(result, "__await__"):
            await result
        return
    # VKBottle 4 fallback: own long-poll loop, with explicit group_id.
    server = await bot.api.groups.get_long_poll_server(GROUP_ID)
    async with aiohttp.ClientSession() as session:
        ts = server.ts
        while True:
            url = "https://{}/{}".format(server.server, "?act=a_check&key={}&ts={}&wait=25".format(server.key, ts))
            async with session.get(url, timeout=40) as response:
                payload = await response.json()
            ts = payload.get("ts", ts)
            for event in payload.get("updates", []):
                if event.get("type") != "message_new":
                    continue
                obj = event.get("object", {})
                await dispatcher(ShimMsg(obj.get("from_id"), obj.get("text", ""),
                                         obj.get("peer_id") or obj.get("from_id")))

async def main():
    acquire_instance_lock()
    BOT_PID_PATH.write_text(str(os.getpid()), encoding="ascii")
    tasks = []
    try:
        await db.init_db()
        workers = [build_sweeper, training_sweeper, research_sweeper, expedition_sweeper, scout_sweeper, patrol_sweeper, spy_sweeper, estate_expiry_sweeper, wild_estate_sweeper, march_sweeper, meet_sweeper, siege_sweeper, rally_sweeper, raid_sweeper, transfer_sweeper, market_sweeper, backup_sweeper, event_sweeper, arch_kurgan_sweeper, heroes_sweeper]
        tasks = [asyncio.create_task(worker(), name=worker.__name__) for worker in workers]
        log.info("Бот запущен, слушаю события...")
        await poll_loop()
    finally:
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        BOT_PID_PATH.unlink(missing_ok=True)
        release_instance_lock()

if __name__ == "__main__":
    asyncio.run(main())
