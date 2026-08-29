import re
import sys
import time
import urllib.request
from pathlib import Path

from bs4 import BeautifulSoup, NavigableString, Tag

BASE = "https://ru.mlgame.org/wiki-ru/Wiki.jsp?page={}"
ROOT = Path(__file__).resolve().parent.parent
RAW_DIR = ROOT / "data" / "reference" / "ml_wiki_raw"
MD_DIR = ROOT / "data" / "reference" / "ml_wiki"

PAGES = {
    "core": ["Start", "Race", "City", "Sectors", "Resources", "BlackPearl", "People"],
    "buildings": [
        "Buildings", "City_hall", "Gate", "Alchemist", "Samwill", "Mine_stone",
        "Shop", "Windmill", "Mine_iron", "Mine_gold", "Recovery", "Houses",
        "Market", "Warehouse", "Terraformer", "Diplomat", "Resurrector",
        "Temple", "Clan_warehouse", "Clan_reservation", "Artefact_store",
        "Tavern", "Prison", "Scavenger_build", "Melee_build", "Cavalry_build",
        "Flyer_build", "Range_build", "Healer_build", "Miner_build",
        "Mage_build", "Merch_guild", "Spy_guild", "Antispy_guild", "Exped",
        "Colony", "Watch_tower", "Antiwatch_tower", "Fortification", "Magic_Tower",
    ],
    "units": ["Units", "UnitDescription", "UnitParametrs"],
    "science": ["Science", "ScienceDescription"],
    "combat": ["Attack", "Title", "Combat", "Calculator", "Joint_attack", "Assist"],
    "noncombat": ["NonAttack", "Espionage", "Exploration", "Colonization", "Watch", "MoveResources", "MoveArmy"],
    "outer_estates": ["Outer_estates", "Pit", "Mine", "Lake", "Grail"],
    "hero": ["HeroTemp", "HeroClasses", "Skills", "SpellName"],
    "world": ["Ruin", "Stonehenge"],
}

HEADERS = {"User-Agent": "Mozilla/5.0 (reference scraper for personal game design; contact: local)"}


def fetch(page: str) -> str | None:
    url = BASE.format(urllib.request.quote(page))
    req = urllib.request.Request(url, headers=HEADERS)
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return resp.read().decode("utf-8", errors="replace")
    except Exception as e:
        print(f"  FAIL {page}: {e}")
        return None


def cell_text(cell: Tag) -> str:
    text = cell.get_text(" ", strip=True)
    text = text.replace("|", "\\|")
    span = int(cell.get("colspan", 1))
    parts = [text] + ["" for _ in range(span - 1)]
    return "/".join(parts)


def table_to_md(table: Tag) -> str:
    rows = []
    for tr in table.find_all("tr"):
        if tr.find_parent("table") is not table:
            continue
        rows.append([cell_text(c) for c in tr.find_all(["td", "th"], recursive=False)])
    rows = [r for r in rows if any(x for x in r)]
    if not rows:
        return ""
    width = max(len(r) for r in rows)
    for r in rows:
        r += [""] * (width - len(r))
    lines = ["| " + " | ".join(rows[0]) + " |", "|" + "---|" * width]
    for r in rows[1:]:
        lines.append("| " + " | ".join(r) + " |")
    return "\n".join(lines)


def render(el: Tag, out: list[str], buf: list[str]) -> None:
    def flush():
        text = "".join(buf).strip()
        buf.clear()
        if text:
            out.append(text)

    def walk(node):
        if isinstance(node, NavigableString):
            buf.append(str(node))
            return
        if not isinstance(node, Tag):
            return
        name = node.name
        if name == "br":
            buf.append(" ")
        elif name in ("h1", "h2", "h3", "h4"):
            flush()
            title = node.get_text(" ", strip=True)
            if title:
                out.append("\n" + "#" * (int(name[1]) + 1) + " " + title)
        elif name == "table":
            md = table_to_md(node)
            if md:
                flush()
                out.append("\n" + md)
        elif name == "img":
            src = node.get("src", "")
            buf.append(f" `[img/{src.rsplit('/', 1)[-1]}]` ")
        elif name in ("script", "style"):
            return
        else:
            for child in node.children:
                walk(child)

    walk(el)
    flush()


def extract_markdown(html: str) -> str:
    soup = BeautifulSoup(html, "html.parser")
    page_div = soup.find("div", class_="page")
    if page_div is None:
        return ""
    out: list[str] = []
    render(page_div, out, [])
    text = "\n".join(out)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def main() -> None:
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    MD_DIR.mkdir(parents=True, exist_ok=True)
    ok, fail = 0, 0
    for section, pages in PAGES.items():
        print(f"[{section}]")
        for page in pages:
            html = fetch(page)
            if html is None:
                fail += 1
                continue
            (RAW_DIR / f"{page}.html").write_text(html, encoding="utf-8")
            md = extract_markdown(html)
            header = f"# {page}\n\nsection: {section}\nsource: {BASE.format(page)}\n\n"
            (MD_DIR / f"{page}.md").write_text(header + md, encoding="utf-8")
            ok += 1
            time.sleep(0.4)
    index = ["# My Lands wiki reference", ""]
    for section, pages in PAGES.items():
        index.append(f"## {section}")
        index.extend(f"- {p}" for p in pages)
        index.append("")
    (MD_DIR.parent / "INDEX.md").write_text("\n".join(index), encoding="utf-8")
    print(f"\ndone: {ok} saved, {fail} failed")


if __name__ == "__main__":
    sys.exit(main())
