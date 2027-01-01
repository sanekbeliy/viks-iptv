import asyncio
import aiohttp
import re
import glob
import os
from urllib.parse import urljoin, urlparse

OUTPUT_FILE = "playlist.m3u"
CHANNELS_FILE = "channels.txt"
CONCURRENCY = 20
MAX_MIRRORS = 3
MAX_LINKS_PER_SITE = 60  # Сколько плейлистов забирать с одного сайта

TG_BASE = "https://" + "t.me/s/"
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
    ("Кинозалы", ["кинозал", "bcu", "cineman", "yosso", "liberty", "fresh", "magic", "eye ", "mm ", "vf ", "pg ", "box ", "strahtv", "tviksel", "зал ", "antenna", "кадр", "сити эдем", "kinowalk"]),
    ("Фильмовые", ["кино", "фильм", "фільм", "сериал", "серіал", "viju", "tv1000", "amedia", "fox", "fx", "hollywood", "paramount", "дом кино", "иллюзион", "нст", "страшное", "комедия", "боевик", "драма", "ужас", "kion", "кион", "start", "дорама", "индийское", "мосфильм"]),
    ("Познавательные", ["познавательн", "discovery", "дискавери", "national geographic", "nat geo", "history", "история", "animal", "планета", "наука", "техно", "travel", "приключения", "доктор", "еда", "кухня", "бобер", "бобёр", "galaxy", "365", "дикий", "охота", "рыбалка", "рыболов", "загород", "усадьба", "авто", "драйв", "зоо", "животных", "тайна", "вдох", "факты"]),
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
    "orig", " 50", "ещё больше листов", "community_content", "(vpn)"
]

GEO_BLOCKED_DOMAINS = (
    "stb.md", "mkpnet.ru", "cdntv.online", "hls.tv", "bolshoe.tv",
    "ttk.mx", "ngenix.net", "thestream.cyou", "televizor-24-tochka.ru", "kinowalk.hopto.org"
)

FOREIGN_MARKERS = [
    " de", " pl", " tr", " uk", " us", " it", " fr", " ro", " il", " es", " pt", " br",
    " se", " no", " dk", " fi", " nl", " cz", " hr", " rs", " bg", " gr", " ae", " qa",
    " in", " kr", " jp", " cn", " ar", " mx", " au", " ca", " ee", " lv", " lt", " ge",
    " am", " az", " uz", " tj", " kz", " kg", "(de)", "(pl)", "(tr)", "(uk)", "(us)", "(it)", "(fr)", "(ro)", "(il)", "(es)"
]

STUB_AND_DRM_MARKERS = [
    "stub", "/token.ts", "blocked", "ban.", "error", "expired", "no_stream", "dummy", "zaglushka",
    "sample-aes", "widevine", "playready", "skd://", "urn:uuid"
]

def load_custom_lines():
    urls = []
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

def is_foreign_channel(title, orig_group):
    t_low = title.lower().strip()
    g_low = orig_group.lower().strip()

    if any(t_low.endswith(fm) or fm in t_low for fm in FOREIGN_MARKERS):
        return True

    foreign_groups = ["турция", "индия", "румыния", "польша", "германия", "франция", "италия", "испания", "сша", "канада", "бразилия", "арабские", "армения", "грузия", "азербайджан", "узбекистан", "таджикистан", "литва", "латвия", "эстония", "чехия", "хорватия", "швеция", "норвегия", "дания", "финляндия", "нидерланды", "египет", "оаэ", "израиль", "киргизия", "казахстан", "молдавия", "беларусь", "english", "usa", "uk", "germany", "france", "turkey", "poland", "spain", "italy", "romania", "india", "arabic"]
    if any(fg in g_low for fg in foreign_groups):
        return True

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
            vlc_opts = []

            for j in range(i + 1, min(i + 6, len(lines))):
                if lines[j].startswith(("#EXTVLCOPT:", "#EXTHTTP:")):
                    vlc_opts.append(lines[j])
                elif lines[j].startswith("http"):
                    stream_url = lines[j]
                    break
                elif lines[j].startswith("#EXTINF:"):
                    break

            if not stream_url or stream_url.endswith(".mp4") or ".mpd" in stream_url or ":6878/ace/" in stream_url:
                continue

            dom = urlparse(stream_url.split("|")[0]).netloc.lower()
            if any(bad in dom for bad in GEO_BLOCKED_DOMAINS):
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
                "vlc_opts": vlc_opts,
                "url": stream_url,
                "domain": dom,
                "group": category,
                "q_rank": quality_rank(title)
            })
    return extracted

async def download_if_playlist(session, sem, link, headers):
    async with sem:
        clean_link = link.replace("&amp;", "&").strip()
        try:
            async with session.get(clean_link, headers=headers, timeout=10) as resp:
                if resp.status == 200:
                    body = await resp.text(errors="ignore")
                    if "#EXTINF:" in body:
                        return clean_link, body
        except Exception:
            pass
    return None

async def fetch_from_url_or_site(session, url, headers):
    texts = []
    try:
        async with session.get(url, headers=headers, timeout=15) as resp:
            if resp.status != 200:
                print(f"[Ошибка {resp.status}] Не удалось открыть {url}")
                return texts
            body = await resp.text(errors="ignore")

            # Если это сам файл плейлиста
            if "#EXTINF:" in body:
                print(f"[Плейлист] Скачан напрямую: {url[:65]}")
                texts.append(body)
                return texts

            # 1. Ищем любые явные ссылки на .m3u / .m3u8 / .txt в тексте и тегах
            direct_files = re.findall(r'(https?://[^\s"\'<>]+\.(?:m3u8?|txt)(?:\?[^\s"\'<>]*)?)', body, flags=re.IGNORECASE)
            # 2. Ищем все ссылки href="..." на странице, которые похожи на плейлисты или скачивание
            hrefs = re.findall(r'href=["\']([^"\'\s<>]+)["\']', body, flags=re.IGNORECASE)
            cdn_links = re.findall(r'href=["\'](https://cdn\d*\.telesco\.pe/file/[^"\']+)["\']', body)

            candidates = list(direct_files) + list(cdn_links)
            ignore_ext = (".jpg", ".jpeg", ".png", ".gif", ".svg", ".css", ".js", ".ico", ".webp", ".mp4", ".avi", ".mkv", ".pdf")
            playlist_hints = ("m3u", "iptv", "playlist", "list", "download", "raw", "get", "tv", "free", "pl")

            for h in hrefs:
                full_url = urljoin(str(resp.url), h)
                low_url = full_url.lower()
                if not low_url.startswith("http") or low_url.endswith(ignore_ext):
                    continue
                if any(hint in low_url for hint in playlist_hints):
                    candidates.append(full_url)

            unique_links = list(dict.fromkeys(candidates))[:MAX_LINKS_PER_SITE]
            print(f"[Сайт] {url[:50]} -> найдено {len(unique_links)} ссылок-кандидатов, проверяем...")

            sem = asyncio.Semaphore(15)
            results = await asyncio.gather(*(download_if_playlist(session, sem, link, headers) for link in unique_links))

            found_count = 0
            for item in results:
                if item:
                    _, content = item
                    texts.append(content)
                    found_count += 1
            print(f"  -> С этого сайта успешно забрано плейлистов: {found_count} шт.")
    except Exception as e:
        print(f"[Ошибка] {url}: {e}")
    return texts

def build_headers_for_channel(ch):
    headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"}
    for opt in ch.get("vlc_opts", []):
        if "http-referrer=" in opt:
            headers["Referer"] = opt.split("http-referrer=", 1)[1].strip()
        elif "http-user-agent=" in opt:
            headers["User-Agent"] = opt.split("http-user-agent=", 1)[1].strip()
    if "|Referer=" in ch["url"]:
        headers["Referer"] = ch["url"].split("|Referer=", 1)[1].split("&")[0].strip()
    return headers

async def verify_real_stream(session, url, headers, depth=0):
    if depth > 2:
        return False
    clean_url = url.split("|")[0]
    try:
        async with session.get(clean_url, headers=headers, timeout=5) as resp:
            if resp.status != 200:
                return False
            content = await resp.text(errors="ignore")
            if "#EXTM3U" not in content:
                return False

            content_low = content.lower()
            if any(marker in content_low for marker in STUB_AND_DRM_MARKERS):
                return False

            key_match = re.search(r'#EXT-X-KEY:METHOD=AES-128,URI="([^"]+)"', content, flags=re.IGNORECASE)
            if key_match:
                key_url = urljoin(str(resp.url), key_match.group(1))
                async with session.get(key_url, headers=headers, timeout=4) as k_resp:
                    if k_resp.status != 200:
                        return False

            sub_urls = [line.strip() for line in content.splitlines() if line.strip() and not line.startswith("#")]
            if not sub_urls:
                return False

            next_url = urljoin(str(resp.url), sub_urls[0])
            if any(marker in next_url.lower() for marker in STUB_AND_DRM_MARKERS):
                return False

            if ".m3u8" in next_url.lower():
                return await verify_real_stream(session, next_url, headers, depth + 1)

            async with session.get(next_url, headers=headers, timeout=4) as seg_resp:
                if seg_resp.status == 200:
                    data = await seg_resp.content.read(1024)
                    return len(data) > 200
    except Exception:
        return False
    return False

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

        unique_candidates = list({ch["url"]: ch for ch in raw_candidates}.values())
        print(f"Отобрано уникальных каналов без геоблока: {len(unique_candidates)}. Проверяем видеопотоки...")

        sem = asyncio.Semaphore(CONCURRENCY)

        async def check_one(ch):
            async with sem:
                ok = await verify_real_stream(session, ch["url"], build_headers_for_channel(ch))
                return ch if ok else None

        res = await asyncio.gather(*(check_one(c) for c in unique_candidates))
        alive_channels = [c for c in res if c is not None]
        print(f"Живых каналов подтверждено: {len(alive_channels)}")

        grouped_channels = {}
        for ch in alive_channels:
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
            for opt in ch.get("vlc_opts", []):
                m3u_lines.append(opt)
            m3u_lines.append(ch["url"])

        with open(OUTPUT_FILE, "w", encoding="utf-8") as f:
            f.write("\n".join(m3u_lines))

        print(f"Готово! В playlist.m3u сохранено {len(final_list)} рабочих каналов.")

if __name__ == "__main__":
    asyncio.run(main())
