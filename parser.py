import asyncio
import aiohttp
import re
import glob
import os

OUTPUT_FILE = "playlist.m3u"
CONCURRENCY = 50

# Публичные Telegram-каналы с ежедневными свежими листами (веб-версия t.me/s/...)
TG_BASE = "https://" + "t.me/s/"
TG_CHANNELS = [
    TG_BASE + "community_content",
    TG_BASE + "iptv_playlists",
    TG_BASE + "iptv_m3u_free",
    TG_BASE + "free_iptv_2025",
]

ALLOWED_GROUPS = {
    "Украина | Українські": "Украинские",
    "Украинские": "Украинские",
    "Украина": "Украинские",
    "Кино": "Фильмовые",
    "Фильмы": "Фильмовые",
    "Фильмовые": "Фильмовые",
    "Кинозалы": "Кинозалы",
    "Познавательные": "Познавательные",
    "Взрослые": "Взрослые",
    "18+": "Взрослые"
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

SKIP_KEYWORDS = [
    "+1", "+2", "+3", "+4", "+5", "+6", "+7", "+8",
    "(омск)", "(томск)", "(липецк)", "(тамбов)", "(элиста)", "(алтай)", "(владивосток)", "(иркутск)",
    "orig", " 50", "ещё больше листов", "community_content"
]

EPG_URL = "http://" + "epg.one/" + "epg.xml.gz"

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

def parse_m3u_text(text):
    best_channels = {}
    lines = [line.strip() for line in text.splitlines() if line.strip()]

    for i in range(len(lines)):
        if lines[i].startswith("#EXTINF:"):
            extinf = lines[i]
            stream_url = ""
            for j in range(i + 1, min(i + 4, len(lines))):
                if lines[j].startswith("http"):
                    stream_url = lines[j]
                    break

            if not stream_url or stream_url.endswith(".mp4"):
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

async def fetch_telegram_playlists(session):
    found_texts = []
    headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"}

    for tg_url in TG_CHANNELS:
        try:
            print(f"Проверяем Telegram-канал: {tg_url}...")
            async with session.get(tg_url, headers=headers, timeout=15) as resp:
                if resp.status != 200:
                    continue
                html = await resp.text(errors="ignore")

                # Ищем прямые ссылки на скачивание прикрепленных документов из Telegram CDN и ссылки на .m3u/.m3u8
                doc_links = re.findall(r'href="(https://[^"]+\.m3u8?[^"]*)"', html)
                cdn_links = re.findall(r'href="(https://cdn\d*\.telesco\.pe/file/[^"]+)"', html)

                # Берем последние 5 свежих ссылок из канала (внизу страницы самые новые посты)
                all_links = list(dict.fromkeys(doc_links + cdn_links))[-5:]

                for link in reversed(all_links):
                    try:
                        async with session.get(link, headers=headers, timeout=15) as file_resp:
                            if file_resp.status == 200:
                                content = await file_resp.text(errors="ignore")
                                if "#EXTM3U" in content and "#EXTINF:" in content:
                                    print(f"  -> Найден свежий плейлист ({len(content)} байт)!")
                                    found_texts.append(content)
                    except Exception:
                        pass
        except Exception as e:
            print(f"Ошибка при чтении {tg_url}: {e}")

    return found_texts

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
    async with aiohttp.ClientSession() as session:
        # 1. Пытаемся скачать свежие плейлисты из открытых Telegram-каналов
        tg_texts = await fetch_telegram_playlists(session)

        # 2. Добавляем ваш локальный файл из репозитория в качестве резервного источника
        for ext in ("*.m3u", "*.m3u8"):
            for f in glob.glob(ext):
                if os.path.basename(f).lower() != OUTPUT_FILE.lower():
                    with open(f, "r", encoding="utf-8", errors="ignore") as file:
                        tg_texts.append(file.read())

        if not tg_texts:
            print("Не найдено ни одного исходного плейлиста.")
            return

        # Перебираем найденные листы от самого свежего к старому и ищем рабочий ключ
        selected_channels = []
        for idx, text in enumerate(tg_texts, 1):
            candidates = parse_m3u_text(text)
            if not candidates:
                continue

            print(f"Проверяем лист #{idx} ({len(candidates)} каналов после фильтра)...")
            test_tasks = [check_stream(session, asyncio.Semaphore(5), ch) for ch in candidates[:5]]
            test_res = await asyncio.gather(*test_tasks)
            alive_sample = sum(1 for r in test_res if r is not None)

            if alive_sample > 0:
                print(f"  -> Лист #{idx} рабочий! Фильтруем мертвые каналы...")
                semaphore = asyncio.Semaphore(CONCURRENCY)
                tasks = [check_stream(session, semaphore, ch) for ch in candidates]
                checked = await asyncio.gather(*tasks)
                selected_channels = [ch for ch in checked if ch is not None]
                break
            elif not selected_channels:
                # Если ни один лист не ответил с IP GitHub, запоминаем первый подходящий как запасной
                selected_channels = candidates

        if not selected_channels:
            print("Подходящих каналов не найдено.")
            return

        selected_channels.sort(key=lambda x: (
            GROUP_ORDER.index(x["group"]) if x["group"] in GROUP_ORDER else 99,
            priority_rank(x["title"]),
            x["title"].lower()
        ))

        m3u_lines = [f'#EXTM3U x-tvg-url="{EPG_URL}"']
        for ch in selected_channels:
            m3u_lines.append(ch["extinf"])
            m3u_lines.append(ch["url"])

        with open(OUTPUT_FILE, "w", encoding="utf-8") as f:
            f.write("\n".join(m3u_lines))

        print(f"Готово! В playlist.m3u сохранено {len(selected_channels)} каналов.")

if __name__ == "__main__":
    asyncio.run(main())
