import asyncio
import aiohttp
import re
import glob
import os
from urllib.parse import urljoin, urlparse

OUTPUT_FILE = "playlist.m3u"
CHANNELS_FILE = "channels.txt"
CONCURRENCY = 15
MAX_MIRRORS = 3

GH_RAW = "https://" + "raw.githubusercontent." + "com/"
TG_BASE = "https://" + "t.me/s/"

# Только проверенные русско-украинские агрегаторы
DEFAULT_URLS = [
    GH_RAW + "SmartTVNews/iptv/master/playlist.m3u",
    GH_RAW + "Dimonchik24/IPTV/main/playlist.m3u",
    GH_RAW + "spr24/iptv/main/playlist.m3u",
    GH_RAW + "Free-TV/IPTV/master/playlists/playlist_ukraine.m3u8",
]

EPG_URL = "http://" + "epg.one/" + "epg.xml.gz"

GROUP_ORDER = [
    "Украинские",
    "Фильмовые",
    "Кинозалы",
    "Познавательные",
    "Взрослые"
]

GROUP_KEYWORDS = [
    ("Украинские", ["украина", "українські", "1+1", "ictv", "стб", "новий", "інтер", "тет", "2+2", "суспільне", "перший", "бігуді", "плюсплюс", "піксель", "мега", "нтн", "к1", "к2", "еспресо", "прямий", "уніан", "сонце"]),
    ("Кинозалы", ["кинозал", "bcu", "cineman", "yosso", "liberty", "fresh", "magic", "eye ", "mm ", "vf ", "pg ", "box ", "strahtv", "tviksel", "зал "]),
    ("Фильмовые", ["кино", "фильм", "фільм", "сериал", "серіал", "viju", "tv1000", "amedia", "fox", "fx", "hollywood", "paramount", "дом кино", "иллюзион", "нст", "страшное", "комедия", "боевик", "драма", "ужас", "kion", "кион", "start", "дорама", "индийское", "мосфильм"]),
    ("Познавательные", ["познавательн", "discovery", "дискавери", "national geographic", "nat geo", "history", "история", "animal", "планета", "наука", "техно", "travel", "приключения", "доктор", "еда", "кухня", "бобер", "бобёр", "galaxy", "365", "дикий", "охота", "рыбалка", "рыболов", "загород", "усадьба", "авто", "драйв", "зоо", "животных"]),
    ("Взрослые", ["взросл", "18+", "xxx", "эротик", "brazzers", "hustler", "penthouse", "dorcel", "playboy", "русская ночь", "redlight", "babes", "vivid", "private", "xxl"]),
]

TOP_CHANNELS = [
    "1+1", "ictv", "стб", "новий", "інтер", "тет", "2+2", "суспільне", "перший",
    "viju+ premiere", "viju+ megahit", "viju tv1000", "кинопремьера", "кинохит", "киномикс", "дом кино", "amedia", "hollywood",
    "discovery", "national geographic", "nat geo", "animal planet", "history", "viju explore", "viju nature", "моя планета", "наука",
    "brazzers", "hustler", "penthouse", "dorcel", "русская ночь"
]

SKIP_KEYWORDS = [
    "+1", "+2", "+3", "+4", "+5", "+6", "+7", "+8",
    "(омск)", "(томск)", "(липецк)", "(тамбов)", "(элиста)", "(алтай)", "(владивосток)", "(иркутск)",
    "orig", " 50", "ещё больше листов", "community_content"
]

# Зарубежные коды и слова, которые отсеивают любые иностранные версии каналов
FOREIGN_MARKERS = [
    " de", " pl", " tr", " uk", " us", " it", " fr", " ro", " il", " es", " pt", " br",
    " se", " no", " dk", " fi", " nl", " cz", " hr", " rs", " bg", " gr", " ae", " qa",
    " in", " kr", " jp", " cn", " ar", " mx", " au", " ca", " ee", " lv", " lt", " ge",
    " am", " az", " uz", " tj", " kz", " kg", "(de)", "(pl)", "(tr)", "(uk)", "(us)", "(it)", "(fr)", "(ro)", "(il)", "(es)"
]

def load_custom_lines():
    urls = list(DEFAULT_URLS)
    if os.path.exists(CHANNELS_FILE):
        with open(CHANNELS_FILE, "r", encoding="utf-8", errors="ignore") as f:
            for raw_line in f:
                line = raw_line.strip()
                if not line or line.startswith("#"):
                    continue
                if line.startswith("http"):
                    urls.append(line)
                else:
                    clean_name = line.lstrip('@').split('/')[0].strip()
                    if clean_name:
                        urls.append(TG_BASE + clean_name)
    return list(dict.fromkeys(urls))

def is_blocked_domain(url):
    try:
        host = urlparse(url).netloc.lower().split(":")[0]
        # Отбрасываем домены РФ/РБ и известные заблокированные CDN
        if host.endswith((".ru", ".su", ".by", ".xn--p1ai")):
            return True
    except Exception:
        pass
    return False

def is_foreign_channel(title, orig_group):
    t_low = title.lower().strip()
    g_low = orig_group.lower().strip()

    # 1. Отсекаем любые коды стран в названии (например, "Discovery Channel PL" или "Fox TR")
    if any(t_low.endswith(fm) or fm in t_low for fm in FOREIGN_MARKERS):
        return True

    # 2. Отсекаем иностранные группы
    foreign_groups = ["турция", "индия", "румыния", "польша", "германия", "франция", "италия", "испания", "сша", "канада", "бразилия", "арабские", "армения", "грузия", "азербайджан", "узбекистан", "таджикистан", "литва", "латвия", "эстония", "чехия", "хорватия", "швеция", "норвегия", "дания", "финляндия", "нидерланды", "египет", "оаэ", "израиль", "киргизия", "казахстан", "молдавия", "беларусь", "english", "usa", "uk", "germany", "france", "turkey", "poland", "spain", "italy", "romania", "india", "arabic"]
    if any(fg in g_low for fg in foreign_groups):
        return True

    # 3. ЖЕСТКОЕ ПРАВИЛО: Если в названии нет ни одной русской/украинской буквы,
    # пропускаем канал ТОЛЬКО если его исходная группа написана на кириллице!
    has_cyrillic_title = bool(re.search(r'[а-яА-ЯёЁіїєґІЇЄҐ]', title))
    has_cyrillic_group = bool(re.search(r'[а-яА-ЯёЁіїєґІЇЄҐ]', orig_group))
    
    if not has_cyrillic_title and not has_cyrillic_group:
        return True

    return False

def classify_channel(title, orig_group):
    if is_foreign_channel(title, orig_group):
        return None

    g_low = orig_group.lower()
    t_low = title.lower()

    for cat_name, keywords in GROUP_KEYWORDS:
        if any(kw in g_low for kw in keywords):
            return cat_name
    for cat_name, keywords in GROUP_KEYWORDS:
        if any(kw in t_low for kw in keywords):
            return cat_name
    return None

def clean_base_name(title):
    name = re.sub(r'\b(fhd|hd|uhd|4k|sd|ua|ru|orig|50)\b', '', title, flags=re.IGNORECASE)
    return re.sub(r'\s+', ' ', name).strip().lower()

def quality_rank(title):
    t = title.lower()
    if "4k" in t or "uhd" in t: return 1
    if "fhd" in t: return 2
    if "hd" in t: return 3
    return 4

def priority_rank(title):
    t = title.lower()
    for i, kw in enumerate(TOP_CHANNELS):
        if kw in t:
            return i
    return 999

def extract_from_m3u(text):
    extracted = []
    lines = [line.strip() for line in text.splitlines() if line.strip()]

    for i in range(len(lines)):
        if lines[i].startswith("#EXTINF:"):
            extinf = lines[i]
            stream_url = ""
            for j in range(i + 1, min(i + 4, len(lines))):
                if lines[j].startswith("http"):
                    stream_url = lines[j]
                    break

            if not stream_url or stream_url.endswith(".mp4") or ".mpd" in stream_url:
                continue

            if is_blocked_domain(stream_url):
                continue

            grp_match = re.search(r'group-title="([^"]*)"', extinf)
            orig_group = grp_match.group(1) if grp_match else ""
            title = extinf.split(",")[-1].strip()
            title_lower = title.lower()

            if len(title) < 2 or any(kw in title_lower for kw in SKIP_KEYWORDS):
                continue

            category = classify_channel(title, orig_group)
            if not category:
                continue

            if 'group-title="' in extinf:
                clean_extinf = re.sub(r'group-title="[^"]*"', f'group-title="{category}"', extinf)
            else:
                clean_extinf = extinf.replace("#EXTINF:-1", f'#EXTINF:-1 group-title="{category}"', 1)

            extracted.append({
                "title": title,
                "extinf": clean_extinf,
                "url": stream_url,
                "domain": urlparse(stream_url).netloc.lower(),
                "group": category,
                "q_rank": quality_rank(title)
            })
    return extracted

async def fetch_from_url_or_site(session, url, headers):
    texts = []
    try:
        async with session.get(url, headers=headers, timeout=12) as resp:
            if resp.status != 200:
                return texts
            body = await resp.text(errors="ignore")

            if "#EXTINF:" in body:
                print(f"[Плейлист] Скачан: {url[:60]}...")
                texts.append(body)
                return texts

            found_links = re.findall(r'["\'](https?://[^"\'\s<>]+\.m3u8?(?:\?[^"\'\s<>]*)?)["\']', body)
            rel_links = re.findall(r'href=["\']([^"\'\s<>]+\.m3u8?(?:\?[^"\'\s<>]*)?)["\']', body)
            cdn_links = re.findall(r'href=["\'](https://cdn\d*\.telesco\.pe/file/[^"\']+)["\']', body)

            combined = []
            for link in found_links + cdn_links:
                combined.append(link)
            for rel in rel_links:
                combined.append(urljoin(str(resp.url), rel))

            unique_sublinks = list(dict.fromkeys(combined))[-6:]
            for sub in unique_sublinks:
                try:
                    async with session.get(sub, headers=headers, timeout=10) as sub_resp:
                        if sub_resp.status == 200:
                            sub_body = await sub_resp.text(errors="ignore")
                            if "#EXTINF:" in sub_body:
                                print(f"[Сайт/Агрегатор] Найден лист: {sub[:60]}...")
                                texts.append(sub_body)
                except Exception:
                    pass
    except Exception:
        pass
    return texts

async def verify_stream(session, semaphore, ch):
    async with semaphore:
        headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}
        try:
            async with session.get(ch["url"], headers=headers, timeout=3) as resp:
                if resp.status == 200:
                    content = await resp.text(errors="ignore")
                    if "#EXTM3U" in content or "#EXT-X-" in content:
                        return ch
        except Exception:
            pass
    return None

async def main():
    all_target_urls = load_custom_lines()
    headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"}

    async with aiohttp.ClientSession() as session:
        print(f"Сканируем ваши источники ({len(all_target_urls)} шт.)...")
        all_texts = []
        for url in all_target_urls:
            res = await fetch_from_url_or_site(session, url, headers)
            all_texts.extend(res)

        for ext in ("*.m3u", "*.m3u8"):
            for f in glob.glob(ext):
                if os.path.basename(f).lower() != OUTPUT_FILE.lower():
                    with open(f, "r", encoding="utf-8", errors="ignore") as file:
                        all_texts.append(file.read())

        raw_candidates = []
        for text in all_texts:
            raw_candidates.extend(extract_from_m3u(text))

        unique_by_url = list({ch["url"]: ch for ch in raw_candidates}.values())
        print(f"Отобрано кандидатов (только СНГ/Украина): {len(unique_by_url)}. Проверяем потоки...")

        semaphore = asyncio.Semaphore(CONCURRENCY)
        tasks = [verify_stream(session, semaphore, ch) for ch in unique_by_url]
        checked = await asyncio.gather(*tasks)

        alive = [ch for ch in checked if ch is not None]
        print(f"Рабочих потоков подтверждено: {len(alive)}")

        grouped_channels = {}
        for ch in alive:
            base_key = f"{ch['group']}_{clean_base_name(ch['title'])}"
            grouped_channels.setdefault(base_key, []).append(ch)

        final_list = []
        for base_key, variants in grouped_channels.items():
            variants.sort(key=lambda x: x["q_rank"])
            
            selected_mirrors = []
            used_domains = set()
            
            for v in variants:
                if len(selected_mirrors) >= MAX_MIRRORS:
                    break
                if v["domain"] not in used_domains:
                    selected_mirrors.append(v)
                    used_domains.add(v["domain"])
            
            for v in variants:
                if len(selected_mirrors) >= MAX_MIRRORS:
                    break
                if v not in selected_mirrors:
                    selected_mirrors.append(v)

            for idx, m in enumerate(selected_mirrors, 1):
                if idx > 1:
                    prefix, _, name_part = m["extinf"].partition(",")
                    m["extinf"] = f"{prefix},{name_part.strip()} [Зеркало {idx}]"
                final_list.append(m)

        final_list.sort(key=lambda x: (
            GROUP_ORDER.index(x["group"]) if x["group"] in GROUP_ORDER else 99,
            priority_rank(x["title"]),
            clean_base_name(x["title"]),
            x["title"].lower()
        ))

        m3u_lines = [f'#EXTM3U x-tvg-url="{EPG_URL}"']
        for ch in final_list:
            m3u_lines.append(ch["extinf"])
            m3u_lines.append(ch["url"])

        with open(OUTPUT_FILE, "w", encoding="utf-8") as f:
            f.write("\n".join(m3u_lines))

        print(f"Готово! В playlist.m3u сохранено {len(final_list)} каналов (с зеркалами).")

if __name__ == "__main__":
    asyncio.run(main())
