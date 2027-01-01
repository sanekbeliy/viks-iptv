import asyncio
import aiohttp
import re
from urllib.parse import urljoin

OUTPUT_FILE = "playlist.m3u"
CONCURRENCY = 30

u_gh = "https://" + "raw.githubusercontent." + "com/"
u_iptv = "https://" + "iptv-org." + "github.io/iptv/"

# Актуальные агрегаторы с рейтинговыми каналами (кино, спорт, познавательные)
SOURCES = [
    u_gh + "SmartTVNews/iptv/master/playlist.m3u",
    u_gh + "Dimonchik24/IPTV/main/playlist.m3u",
    u_gh + "spr24/iptv/main/playlist.m3u",
    u_gh + "Free-TV/IPTV/master/playlists/playlist_ukraine.m3u8",
    u_iptv + "countries/ua.m3u",
]

EPG_URL = "http://" + "epg.one/" + "epg2.xml.gz"

# Строгий порядок категорий в плеере (от самых важных к остальным)
GROUP_ORDER = [
    "Популярные и общие",
    "Фильмы и сериалы",
    "Познавательные",
    "Спорт",
    "Детские",
    "Музыка",
    "Новости",
    "Региональные и прочие"
]

# Правила распределения по папкам
CATEGORY_RULES = [
    ("Фильмы и сериалы", ["кино", "фильм", "movie", "cinema", "сериал", "tv1000", "1000", "vip", "viju", "amedia", "fox", "hollywood", "paramount", "дом кино", "иллюзион", "нст", "страшное", "комедия", "боевик", "драма", "фантастика", "ужас", "kion", "okko", "start", "premier", "рос. кино", "наше", "любимое", "родное", "русский роман", "детектив"]),
    ("Познавательные", ["discovery", "дискавери", "national geographic", "nat geo", "history", "история", "viasat", "animal", "планета", "наука", "техно", "travel", "приключения", "доктор", "еда", "кухня", "бобер", "бобёр", "galaxy", "365", "dnk", "знание", "дикий", "охота", "рыбалка", "рыболов"]),
    ("Спорт", ["спорт", "sport", "матч", "футбол", "football", "кхл", "khl", "eurosport", "евроспорт", "setanta", "сетанта", "боец", "бокс", "udar", "удар", "авто", "драйв", "экстрим", "конный", "xsport", "беларусь 5"]),
    ("Детские", ["детск", "мульт", "kids", "cartoon", "nickelodeon", "nick", "disney", "дисней", "карусель", "tiji", "gulli", "пиксель", "піксель", "плюсплюс", "союзмультфильм", "ералаш", "сказк", "малыш", "ani"]),
    ("Музыка", ["муз", "music", "mtv", "europa plus", "bridge", "ru.tv", "ру тв", "жара", "тнт music", "ля минор", "шансон", "хит", "m1", "м1", "m2", "м2"]),
    ("Популярные и общие", ["первый", "россия 1", "нтв", "тнт", "стс", "рен тв", "рен-тв", "домашний", "пятый", "звезда", "твц", "тв-3", "тв3", "че", "пятница", "суббота", "ю", "мир", "1+1", "ictv", "стб", "новый канал", "інтер", "интер", "тет", "2+2", "суспільне", "україна", "квартал"]),
    ("Новости", ["новост", "news", "24", "рбк", "rbc", "дождь", "bbc", "cnn", "euronews", "известия", "прямий", "прямой", "еспресо"]),
]

# Топ-каналы, которые всегда поднимаются на самый верх внутри своей категории
TOP_PRIORITY = [
    "первый", "россия 1", "нтв", "тнт", "стс", "1+1", "ictv", "стб", "новый канал",
    "tv1000", "vip premiere", "vip megahit", "кинохит", "кинопремьера", "дом кино", "amedia",
    "discovery", "national geographic", "animal planet", "history", "моя планета", "наука",
    "матч", "eurosport", "setanta", "кхл", "футбол",
    "nickelodeon", "disney", "карусель", "мульт", "плюсплюс"
]

def detect_category(title, orig_group=""):
    text = (title + " " + orig_group).lower()
    for cat_name, keywords in CATEGORY_RULES:
        if any(kw in text for kw in keywords):
            return cat_name
    return "Региональные и прочие"

def get_priority_score(title):
    t = title.lower()
    for idx, kw in enumerate(TOP_PRIORITY):
        if kw in t:
            return idx
    return 999

async def fetch_m3u(session, url):
    channels = []
    try:
        async with session.get(url, timeout=15) as resp:
            if resp.status != 200:
                return []
            text = await resp.text(errors="ignore")
            lines = [line.strip() for line in text.splitlines() if line.strip()]

            for i in range(len(lines)):
                if lines[i].startswith("#EXTINF:"):
                    extinf = lines[i]
                    stream_url = ""
                    for j in range(i + 1, min(i + 4, len(lines))):
                        if lines[j].startswith("http"):
                            stream_url = lines[j]
                            break

                    if not stream_url or ".mpd" in stream_url:
                        continue

                    title = extinf.split(",")[-1].strip()
                    if not title or len(title) < 2:
                        continue

                    logo_match = re.search(r'tvg-logo="([^"]*)"', extinf)
                    logo = logo_match.group(1) if logo_match else ""

                    grp_match = re.search(r'group-title="([^"]*)"', extinf)
                    orig_group = grp_match.group(1) if grp_match else ""

                    category = detect_category(title, orig_group)

                    channels.append({
                        "title": title,
                        "url": stream_url,
                        "logo": logo,
                        "group": category
                    })
    except Exception:
        pass
    return channels

async def verify_hls_deep(session, url, headers, depth=0):
    if depth > 2:
        return False
    try:
        async with session.get(url, headers=headers, timeout=6) as resp:
            if resp.status != 200:
                return False
            content = await resp.text(errors="ignore")
            if "#EXTM3U" not in content:
                return False

            sub_urls = [line.strip() for line in content.splitlines() if line.strip() and not line.startswith("#")]
            if not sub_urls:
                return False

            next_url = urljoin(str(resp.url), sub_urls[0])

            if ".m3u8" in next_url.lower():
                return await verify_hls_deep(session, next_url, headers, depth + 1)

            async with session.get(next_url, headers=headers, timeout=5) as seg_resp:
                if seg_resp.status == 200:
                    chunk = await seg_resp.content.read(512)
                    return len(chunk) > 0
    except Exception:
        return False
    return False

async def check_stream(session, semaphore, ch):
    async with semaphore:
        headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}
        is_ok = await verify_hls_deep(session, ch["url"], headers)
        return ch if is_ok else None

async def main():
    async with aiohttp.ClientSession() as session:
        print("Собираем каналы из открытых агрегаторов...")
        raw_channels = {}
        for url in SOURCES:
            found = await fetch_m3u(session, url)
            print(f"  Загружено {len(found)} из {url.split('/')[-1]}")
            for ch in found:
                if ch["url"] not in raw_channels:
                    raw_channels[ch["url"]] = ch

        candidates = list(raw_channels.values())
        print(f"Всего кандидатов: {len(candidates)}. Запускаем глубокую проверку потоков...")

        semaphore = asyncio.Semaphore(CONCURRENCY)
        tasks = [check_stream(session, semaphore, ch) for ch in candidates]
        checked = await asyncio.gather(*tasks)

        working = [ch for ch in checked if ch is not None]

        # Сортируем строго по заданному порядку категорий, затем по рейтингу канала, затем по алфавиту
        working.sort(key=lambda x: (
            GROUP_ORDER.index(x["group"]) if x["group"] in GROUP_ORDER else 99,
            get_priority_score(x["title"]),
            x["title"].lower()
        ))

        print(f"Рабочих каналов после проверки: {len(working)}")

        m3u_lines = [f'#EXTM3U url-tvg="{EPG_URL}"']
        for ch in working:
            m3u_lines.append(f'#EXTINF:-1 group-title="{ch["group"]}" tvg-logo="{ch["logo"]}",{ch["title"]}')
            m3u_lines.append(ch["url"])

        with open(OUTPUT_FILE, "w", encoding="utf-8") as f:
            f.write("\n".join(m3u_lines))

        print(f"Готово! Сохранено {len(working)} каналов.")

if __name__ == "__main__":
    asyncio.run(main())
