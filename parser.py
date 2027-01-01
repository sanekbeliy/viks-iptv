import asyncio
import aiohttp
import re

OUTPUT_FILE = "playlist.m3u"
CONCURRENCY = 20  # Проверяем 20 каналов одновременно (весь процесс займет ~1-2 минуты)

# Открытые источники плейлистов без привязки к IP
SOURCES = [
    ("Украинские", "https://github.io"),
    ("Русскоязычные", "https://github.io"),
    ("Фильмы", "https://github.io"),
    ("Спорт", "https://github.io"),
    ("Детские", "https://github.io"),
    ("Познавательные", "https://github.io"),
    ("Музыка", "https://github.io"),
]

# Фильтр для тематических категорий (оставляем только русские и украинские каналы)
ALLOWED_LANG_KEYWORDS = [
    "ua", "ukr", "ukrainian", "рус", "ru", "rus", "russian", "кино", "фильм", 
    "спорт", "мульт", "детск", "муз", "тв", "канал", "1+1", "ictv", "стб", 
    "новый", "інтер", "тет", "2+2", "суспільне", "мега", "піксель", "плюсплюс"
]

def is_relevant(title, extinf, group_name):
    if group_name in ["Украинские", "Русскоязычные"]:
        return True
    text = (title + " " + extinf).lower()
    return any(kw in text for kw in ALLOWED_LANG_KEYWORDS)

async def fetch_m3u(session, group_name, url):
    channels = []
    try:
        async with session.get(url, timeout=15) as resp:
            if resp.status != 200:
                return []
            text = await resp.text()
            lines = [line.strip() for line in text.splitlines() if line.strip()]
            
            for i in range(len(lines)):
                if lines[i].startswith("#EXTINF:"):
                    extinf = lines[i]
                    # Ищем следующую строку со ссылкой
                    stream_url = ""
                    for j in range(i + 1, min(i + 4, len(lines))):
                        if lines[j].startswith("http"):
                            stream_url = lines[j]
                            break
                    
                    if not stream_url:
                        continue

                    title = extinf.split(",")[-1].strip()
                    if not is_relevant(title, extinf, group_name):
                        continue

                    # Извлекаем логотип
                    logo_match = re.search(r'tvg-logo="([^"]*)"', extinf)
                    logo = logo_match.group(1) if logo_match else ""

                    channels.append({
                        "title": title,
                        "url": stream_url,
                        "logo": logo,
                        "group": group_name
                    })
    except Exception as e:
        print(f"Ошибка загрузки {group_name}: {e}")
    return channels

async def check_stream(session, semaphore, ch):
    async with semaphore:
        try:
            headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}
            async with session.get(ch["url"], headers=headers, timeout=8) as resp:
                if resp.status == 200:
                    content = await resp.text(errors="ignore")
                    # Проверяем, что в ответе действительно видеоманифест HLS
                    if "#EXTM3U" in content or "#EXT-X-" in content:
                        return ch
        except Exception:
            pass
    return None

async def main():
    async with aiohttp.ClientSession() as session:
        print("Скачиваем списки каналов из открытых источников...")
        raw_channels = {}
        for group_name, url in SOURCES:
            found = await fetch_m3u(session, group_name, url)
            print(f"  {group_name}: найдено {len(found)} кандидатов")
            for ch in found:
                if ch["url"] not in raw_channels:
                    raw_channels[ch["url"]] = ch

        candidates = list(raw_channels.values())
        print(f"Всего уникальных ссылок для проверки: {len(candidates)}")

        semaphore = asyncio.Semaphore(CONCURRENCY)
        tasks = [check_stream(session, semaphore, ch) for ch in candidates]
        checked = await asyncio.gather(*tasks)

        working = [ch for ch in checked if ch is not None]
        print(f"Рабочих каналов после проверки: {len(working)}")

        m3u_lines = ['#EXTM3U url-tvg="http://epg.one"']
        for ch in working:
            m3u_lines.append(f'#EXTINF:-1 group-title="{ch["group"]}" tvg-logo="{ch["logo"]}",{ch["title"]}')
            m3u_lines.append(ch["url"])

        with open(OUTPUT_FILE, "w", encoding="utf-8") as f:
            f.write("\n".join(m3u_lines))

        print(f"Готово! Файл {OUTPUT_FILE} обновлен.")

if __name__ == "__main__":
    asyncio.run(main())
