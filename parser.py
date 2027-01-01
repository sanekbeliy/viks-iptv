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

GH_RAW = "https://" + "raw.githubusercontent." + "com/"
TG_BASE = "https://" + "t.me/s/"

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
        host = urlparse(url.split("|")[0]).netloc.lower().split(":")[0]
        if host.endswith((".ru", ".su", ".by", ".xn--p1ai")):
            return True
    except Exception:
        pass
    return False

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

            # Собираем все теги #EXTVLCOPT / #EXTHTTP между #EXTINF и ссылкой http
            for j in range(i + 1, min(i + 6, len(lines))):
                if lines[j].startswith(("#EXTVLCOPT:", "#EXTHTTP:")):
                    vlc_opts.append(lines[j])
                elif lines[j].startswith("http"):
                    stream_url = lines[j]
                    break
                elif lines[j].startswith("#EXTINF:"):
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
                "vlc_opts": vlc_opts,
                "url": stream_url,
                "domain": urlparse(stream_url.split("|")[0]).netloc.lower(),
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

            unique_sublinks = list(dict.fromkeys(combined))[-5:]
            for sub in unique_sublinks:
                try:
                    async with session.get(sub, headers=headers, timeout=10) as sub_resp:
                        if sub_resp.status == 200:
                            sub_body = await sub_resp.text(errors="ignore")
                            if "#EXTINF:" in sub_body:
                                texts.append(sub_body)
                except Exception:
                    pass
    except Exception:
        pass
    return texts

def build_headers_for_channel(ch):
    headers = {"User-Agent": "VLC/3.0.18 LibVLC/3.0.18"}
    for opt in ch.get("vlc_opts", []):
        if "http-referrer=" in opt:
            headers["Referer"] = opt.split("http-referrer=", 1)[1].strip()
        elif "http-user-agent=" in opt:
            headers["User-Agent"] = opt.split("http-user-agent=", 1)[1].strip()
    if "|Referer=" in ch["url"]:
        headers["Referer"] = ch["url"].split("|Referer=", 1)[1].split("&")[0].strip()
    return headers

async def deep_verify_video(session, url, headers, depth=0):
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

            sub_urls = [line.strip() for line in content.splitlines() if line.strip() and not line.startswith("#")]
            if not sub_urls:
                return False

            next_url = urljoin(str(resp.url), sub_urls[0])
            if ".m3u8" in next_url.lower():
                return await deep_verify_video(session, next_url, headers, depth + 1)

            async with session.get(next_url, headers=headers, timeout=4) as seg_resp:
                if seg_resp.status == 200:
                    data = await seg_resp.content.read(512)
                    return len(data) > 100
    except Exception:
        return False
    return False

def is_token_playlist(channels):
    if len(channels) < 10:
        return False
    domains = {ch["domain"] for ch in channels[:15]}
    return len(domains) == 1

async def main():
    all_target_urls = load_custom_lines()
    headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"}

    async with aiohttp.ClientSession() as session:
        all_texts = []
        for url in all_target_urls:
            res = await fetch_from_url_or_site(session, url, headers)
            all_texts.extend(res)

        for ext in ("*.m3u", "*.m3u8"):
            for f in glob.glob(ext):
                if os.path.basename(f).lower() != OUTPUT_FILE.lower():
                    with open(f, "r", encoding="utf-8", errors="ignore") as file:
                        all_texts.append(file.read())

        alive_channels = []
        free_candidates = []

        for idx, text in enumerate(all_texts, 1):
            parsed = extract_from_m3u(text)
            if not parsed:
                continue

            if is_token_playlist(parsed):
                sample = parsed[len(parsed) // 2]
                if await deep_verify_video(session, sample["url"], build_headers_for_channel(sample)):
                    print(f"Лист #{idx} (ключевой): видеопоток ЖИВОЙ (+{len(parsed)} каналов)")
                    alive_channels.extend(parsed)
                else:
                    print(f"Лист #{idx} (ключевой): ключ МЁРТВ или заблокирован")
            else:
                free_candidates.extend(parsed)

        if free_candidates:
            unique_free = list({ch["url"]: ch for ch in free_candidates}.values())
            print(f"Глубокая проверка видеосегментов для {len(unique_free)} открытых каналов...")
            sem = asyncio.Semaphore(CONCURRENCY)

            async def check_one(ch):
                async with sem:
                    ok = await deep_verify_video(session, ch["url"], build_headers_for_channel(ch))
                    return ch if ok else None

            res = await asyncio.gather(*(check_one(c) for c in unique_free))
            working_free = [c for c in res if c is not None]
            print(f"Прошли проверку видеокадра: {len(working_free)} каналов")
            alive_channels.extend(working_free)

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

        print(f"Готово! Сохранено {len(final_list)} реально показывающих каналов.")

if __name__ == "__main__":
    asyncio.run(main())
