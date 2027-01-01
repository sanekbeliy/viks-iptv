import asyncio
import aiohttp
import re
from urllib.parse import urljoin

OUTPUT_FILE = "playlist.m3u"
CONCURRENCY = 25

u_iptv = "https://" + "iptv-org." + "github.io/iptv/"
u_gh = "https://" + "raw.githubusercontent." + "com/"

SOURCES = [
    u_iptv + "countries/ua.m3u",
    u_iptv + "languages/rus.m3u",
    u_gh + "Free-TV/IPTV/master/playlists/playlist_ukraine.m3u8",
    u_gh + "Free-TV/IPTV/master/playlists/playlist_russia.m3u8",
    u_gh + "Dimonchik24/IPTV/main/playlist.m3u",
    u_gh + "SmartTVNews/iptv/master/playlist.m3u",
]

EPG_URL = "http://" + "epg.one/" + "epg2.xml.gz"

CATEGORY_RULES = [
    ("Фильмы и сериалы", ["кино", "фильм", "movie", "cinema", "сериал", "tv1000", "vip", "amedia", "fox", "hollywood", "paramount", "дом кино", "иллюзион", "нст", "страшное", "комедия", "боевик", "драма", "фантастика", "ужас", "kion", "okko", "start", "premier"]),
    ("Спорт", ["спорт", "sport", "матч", "футбол", "football", "кхл", "khl", "eurosport", "евроспорт", "setanta", "viasat sport", "боец", "бокс", "udar", "удар", "авто", "драйв", "экстрим", "охота", "рыбалка", "рыболов", "конный"]),
    ("Детские", ["детск", "мульт", "kids", "cartoon", "nickelodeon", "nick", "disney", "дисней", "карусель", "tiji", "gulli", "пиксель", "піксель", "плюсплюс", "союзмультфильм", "ералаш", "сказк", "малыш"]),
    ("Познавательные", ["discovery", "national geographic", "nat geo", "history", "история", "viasat", "animal", "планета", "наука", "техно", "travel", "приключения", "доктор", "еда", "кухня", "бобер", "бобёр", "galaxy", "365", "dnk", "знание"]),
    ("Музыка", ["муз", "music", "mtv", "europa plus", "bridge", "ru.tv", "ру тв", "жара", "тнт music", "ля минор", "шансон", "хит", "m1", "м1", "m2", "м2"]),
    ("Новости", ["новост", "news", "24", "рбк", "rbc", "дождь", "bbc", "cnn", "euronews", "известия", "прямий", "прямой", "еспресо", "5 канал", "пятый"]),
]

def detect_category(title, orig_group=""):
    text = (title + " " + orig_group).lower()
    for cat_name, keywords in CATEGORY_RULES:
        if any(kw in text for kw in keywords):
            return cat_name
    return "Общие и развлекательные"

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

            # Берем первую не-комментарий строку (ссылку на вложенный m3u8 или видеосегмент)
            sub_urls = [line.strip() for line in content.splitlines() if line.strip() and not line.startswith("#")]
            if not sub_urls:
                return False

            next_url = urljoin(str(resp.url), sub_urls[0])

            # Если это мастер-плейлист (ведет на другой .m3u8), проверяем его глубже
            if ".m3u8" in next_url.lower():
                return await verify_hls_deep(session, next_url, headers, depth + 1)

            # Проверяем реальную загрузку первого видеосегмента (.ts / .m4s)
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
        print("Собираем каналы из открытых баз...")
        raw_channels = {}
        for url in SOURCES:
            found = await fetch_m3u(session, url)
            print(f"  Загружено {len(found)} из {url.split('/')[-1]}")
            for ch in found:
                if ch["url"] not in raw_channels:
                    raw_channels[ch["url"]] = ch

        candidates = list(raw_channels.values())
        print(f"Всего кандидатов: {len(candidates)}. Запускаем глубокую проверку видеосегментов...")

        semaphore = asyncio.Semaphore(CONCURRENCY)
        tasks = [check_stream(session, semaphore, ch) for ch in candidates]
        checked = await asyncio.gather(*tasks)

        working = [ch for ch in checked if ch is not None]
        working.sort(key=lambda x: (x["group"], x["title"]))
        print(f"Гарантированно рабочих каналов: {len(working)}")

        m3u_lines = [f'#EXTM3U url-tvg="{EPG_URL}"']
        for ch in working:
            m3u_lines.append(f'#EXTINF:-1 group-title="{ch["group"]}" tvg-logo="{ch["logo"]}",{ch["title"]}')
            m3u_lines.append(ch["url"])

        with open(OUTPUT_FILE, "w", encoding="utf-8") as f:
            f.write("\n".join(m3u_lines))

        print(f"Готово! Сохранено {len(working)} рабочих каналов.")

if __name__ == "__main__":
    asyncio.run(main())
