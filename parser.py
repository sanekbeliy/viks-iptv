import asyncio
import aiohttp
import re
import glob
import os

OUTPUT_FILE = "playlist.m3u"
CONCURRENCY = 50

ALLOWED_GROUPS = {
    "Украина | Українські": "Украинские",
    "Кино": "Фильмовые",
    "Кинозалы": "Кинозалы",
    "Познавательные": "Познавательные",
    "Взрослые": "Взрослые"
}

GROUP_ORDER = [
    "Украинские",
    "Фильмовые",
    "Кинозалы",
    "Познавательные",
    "Взрослые"
]

TOP_CHANNELS = [
    "1+1", "ictv", "стб", "новий", "новый", "інтер", "интер", "тет", "2+2", "суспільне", "перший",
    "viju+ premiere", "viju+ megahit", "viju tv1000", "кинопремьера", "кинохит", "киномикс", "дом кино", "amedia", "hollywood",
    "discovery", "national geographic", "nat geo", "animal planet", "history", "viju explore", "viju nature", "моя планета", "наука",
    "brazzers", "hustler", "penthouse", "dorcel", "русская ночь"
]

SKIP_KEYWORDS = ["+1", "+2", "+3", "+4", "+5", "+6", "+7", "+8", "(омск)", "(томск)", "(липецк)", "(тамбов)", "(элиста)", "(алтай)", "(владивосток)", "(иркутск)", "orig", " 50"]

EPG_URL = "http://" + "epg.one/" + "epg.xml.gz"

def find_input_file():
    # Ищем любой .m3u или .m3u8 файл, кроме самого итогового playlist.m3u
    for ext in ("*.m3u", "*.m3u8"):
        for f in glob.glob(ext):
            if os.path.basename(f).lower() != OUTPUT_FILE.lower():
                return f
    return None

def clean_base_name(title):
    name = re.sub(r'\b(fhd|hd|uhd|4k|sd|ua|ru|orig|50)\b', '', title, flags=re.IGNORECASE)
    return re.sub(r'\s+', ' ', name).strip().lower()

def quality_rank(title):
    t = title.lower()
    if "4k" in t or "uhd" in t:
        return 1
    if "fhd" in t:
        return 2
    if "hd" in t:
        return 3
    return 4

def priority_rank(title):
    t = title.lower()
    for i, kw in enumerate(TOP_CHANNELS):
        if kw in t:
            return i
    return 999

def parse_source_file(filename):
    best_channels = {}
    with open(filename, "r", encoding="utf-8", errors="ignore") as f:
        lines = [line.strip() for line in f if line.strip()]

    for i in range(len(lines)):
        if lines[i].startswith("#EXTINF:"):
            extinf = lines[i]
            stream_url = ""
            for j in range(i + 1, min(i + 4, len(lines))):
                if lines[j].startswith("http"):
                    stream_url = lines[j]
                    break

            if not stream_url:
                continue

            grp_match = re.search(r'group-title="([^"]*)"', extinf)
            orig_group = grp_match.group(1) if grp_match else ""

            if orig_group not in ALLOWED_GROUPS:
                continue

            new_group = ALLOWED_GROUPS[orig_group]
            title = extinf.split(",")[-1].strip()
            title_lower = title.lower()

            if any(kw in title_lower for kw in SKIP_KEYWORDS):
                continue

            clean_extinf = re.sub(r'group-title="[^"]*"', f'group-title="{new_group}"', extinf)
            base_name = f"{new_group}_{clean_base_name(title)}"
            q_rank = quality_rank(title)

            if base_name not in best_channels or q_rank < best_channels[base_name]["q_rank"]:
                best_channels[base_name] = {
                    "title": title,
                    "extinf": clean_extinf,
                    "url": stream_url,
                    "group": new_group,
                    "q_rank": q_rank
                }

    return list(best_channels.values())

async def check_stream(session, semaphore, ch):
    async with semaphore:
        try:
            headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}
            async with session.get(ch["url"], headers=headers, timeout=2) as resp:
                if resp.status == 200:
                    content = await resp.text(errors="ignore")
                    if "#EXTM3U" in content or "#EXT-X-" in content:
                        return ch
        except Exception:
            pass
    return None

async def main():
    input_file = find_input_file()
    if not input_file:
        print("ОШИБКА: В репозитории не найден ни один исходный файл .m3u или .m3u8!")
        return

    print(f"Найден исходный файл: {input_file}")
    candidates = parse_source_file(input_file)
    print(f"Отобрано уникальных каналов по вашим 5 категориям: {len(candidates)}")

    if not candidates:
        return

    async with aiohttp.ClientSession() as session:
        test_tasks = [check_stream(session, asyncio.Semaphore(5), ch) for ch in candidates[:5]]
        test_res = await asyncio.gather(*test_tasks)
        alive_sample = sum(1 for r in test_res if r is not None)

        if alive_sample == 0:
            print("Сервер не отвечает с IP GitHub, сохраняем весь очищенный список без проверки...")
            working = candidates
        else:
            semaphore = asyncio.Semaphore(CONCURRENCY)
            tasks = [check_stream(session, semaphore, ch) for ch in candidates]
            checked = await asyncio.gather(*tasks)
            working = [ch for ch in checked if ch is not None]

    working.sort(key=lambda x: (
        GROUP_ORDER.index(x["group"]) if x["group"] in GROUP_ORDER else 99,
        priority_rank(x["title"]),
        x["title"].lower()
    ))

    m3u_lines = [f'#EXTM3U x-tvg-url="{EPG_URL}"']
    for ch in working:
        m3u_lines.append(ch["extinf"])
        m3u_lines.append(ch["url"])

    with open(OUTPUT_FILE, "w", encoding="utf-8") as f:
        f.write("\n".join(m3u_lines))

    print(f"Готово! В итоговый playlist.m3u сохранено {len(working)} каналов.")

if __name__ == "__main__":
    asyncio.run(main())
