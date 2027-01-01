import asyncio
import aiohttp
import re

INPUT_FILE = "source.m3u"
OUTPUT_FILE = "playlist.m3u"
CONCURRENCY = 25

# Оставляем только нужные вам 5 категорий в заданном порядке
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

# Фильтр дублей по часовым поясам и городам
SKIP_KEYWORDS = ["+1", "+2", "+3", "+4", "+5", "+6", "+7", "+8", "(омск)", "(томск)", "(липецк)", "(тамбов)", "(элиста)", "(алтай)", "(владивосток)", "(иркутск)"]

EPG_URL = "http://" + "epg.one/" + "epg.xml.gz"

def parse_source_file(filename):
    channels = []
    try:
        with open(filename, "r", encoding="utf-8", errors="ignore") as f:
            lines = [line.strip() for line in f if line.strip()]
    except FileNotFoundError:
        print(f"Файл {filename} не найден в репозитории!")
        return []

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

            # Пропускаем все категории, кроме 5 выбранных
            if orig_group not in ALLOWED_GROUPS:
                continue

            new_group = ALLOWED_GROUPS[orig_group]
            title = extinf.split(",")[-1].strip()
            title_lower = title.lower()

            # Пропускаем дубли с часовыми поясами и регионами
            if any(kw in title_lower for kw in SKIP_KEYWORDS):
                continue

            # Заменяем название группы на более короткое и аккуратное
            clean_extinf = re.sub(r'group-title="[^"]*"', f'group-title="{new_group}"', extinf)

            channels.append({
                "title": title,
                "extinf": clean_extinf,
                "url": stream_url,
                "group": new_group
            })

    return channels

async def check_stream(session, semaphore, ch):
    async with semaphore:
        try:
            headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}
            async with session.get(ch["url"], headers=headers, timeout=6) as resp:
                if resp.status == 200:
                    content = await resp.text(errors="ignore")
                    if "#EXTM3U" in content or "#EXT-X-" in content:
                        return ch
        except Exception:
            pass
    return None

async def main():
    print("Читаем шаблон source.m3u...")
    candidates = parse_source_file(INPUT_FILE)
    print(f"Отобрано каналов по вашим категориям: {len(candidates)}")

    if not candidates:
        return

    async with aiohttp.ClientSession() as session:
        # Проверяем работоспособность первых 5 каналов, чтобы понять, жив ли ключ доступа
        test_tasks = [check_stream(session, asyncio.Semaphore(5), ch) for ch in candidates[:5]]
        test_res = await asyncio.gather(*test_tasks)
        alive_sample = sum(1 for r in test_res if r is not None)

        if alive_sample == 0:
            print("ВНИМАНИЕ: Ключ доступа в source.m3u заблокирован или недоступен с серверов GitHub.")
            print("Сохраняем отфильтрованный список без проверки доступности...")
            working = candidates
        else:
            print("Ключ активен! Проверяем весь список каналов...")
            semaphore = asyncio.Semaphore(CONCURRENCY)
            tasks = [check_stream(session, semaphore, ch) for ch in candidates]
            checked = await asyncio.gather(*tasks)
            working = [ch for ch in checked if ch is not None]

    # Сортируем строго по вашему порядку категорий
    working.sort(key=lambda x: GROUP_ORDER.index(x["group"]) if x["group"] in GROUP_ORDER else 99)

    m3u_lines = [f'#EXTM3U x-tvg-url="{EPG_URL}"']
    for ch in working:
        m3u_lines.append(ch["extinf"])
        m3u_lines.append(ch["url"])

    with open(OUTPUT_FILE, "w", encoding="utf-8") as f:
        f.write("\n".join(m3u_lines))

    print(f"Готово! В итоговый playlist.m3u записано {len(working)} каналов.")

if __name__ == "__main__":
    asyncio.run(main())
