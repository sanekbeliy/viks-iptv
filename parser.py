import asyncio
from playwright.async_api import async_playwright

BASE_URL = "https://viks.tv"
OUTPUT_FILE = "playlist.m3u"
CONCURRENCY = 5

CATEGORIES = [
    ("Популярные", "https://viks.tv"),
    ("Фильмы и сериалы", "https://viks.tv"),
    ("Развлекательные", "https://viks.tv"),
    ("Спортивные", "https://viks.tv"),
    ("Футбольные", "https://viks.tv"),
    ("Детские", "https://viks.tv"),
    ("Образовательные", "https://viks.tv"),
    ("Музыкальные", "https://viks.tv"),
    ("Новостные", "https://viks.tv"),
    ("Спутниковые HD", "https://viks.tv"),
    ("Все каналы", "https://viks.tv")
]

async def extract_channels_from_page(page, url, group_name):
    try:
        await page.goto(url, wait_until="domcontentloaded", timeout=20000)
        return await page.evaluate("""(groupName) => {
            const items = [];
            const links = document.querySelectorAll('a[href*=".html"]');
            links.forEach(a => {
                const img = a.querySelector('img');
                const title = a.innerText.trim() || (img ? img.alt.trim() : '');
                const logo = img ? img.src : '';
                if (title && a.href && !a.href.includes('news') && !a.href.includes('programm')) {
                    items.push({ title, url: a.href, logo, group: groupName });
                }
            });
            return items;
        }""", group_name)
    except Exception:
        return []

async def check_channel(context, semaphore, ch, idx, total):
    async with semaphore:
        page = await context.new_page()
        stream_url = None

        async def handle_request(request):
            nonlocal stream_url
            if ".m3u8" in request.url and not stream_url:
                stream_url = request.url

        page.on("request", handle_request)

        try:
            await page.goto(ch["url"], wait_until="domcontentloaded", timeout=15000)
            for _ in range(8):
                if stream_url:
                    break
                await asyncio.sleep(0.5)

            if not stream_url:
                for frame in page.frames:
                    try:
                        await frame.click("body", timeout=800)
                    except Exception:
                        pass
                await asyncio.sleep(2)
        except Exception:
            pass
        finally:
            page.remove_listener("request", handle_request)
            await page.close()

        status = "OK" if stream_url else "Нет потока"
        print(f"[{idx}/{total}] {ch['title']} -> {status}")
        return ch, stream_url

async def main():
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        context = await browser.new_context(
            user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
        )
        page = await context.new_page()

        channels_map = {}
        print("Собираем список каналов...")
        for group_name, cat_url in CATEGORIES:
            found = await extract_channels_from_page(page, cat_url, group_name)
            for item in found:
                if item["url"] not in channels_map:
                    channels_map[item["url"]] = item

        await page.close()

        channels = list(channels_map.values())
        print(f"Всего каналов для проверки: {len(channels)}")

        semaphore = asyncio.Semaphore(CONCURRENCY)
        tasks = [
            check_channel(context, semaphore, ch, idx, len(channels))
            for idx, ch in enumerate(channels, 1)
        ]
        results = await asyncio.gather(*tasks)

        await browser.close()

        m3u_lines = ['#EXTM3U url-tvg="http://epg.one"']
        for ch, stream_url in results:
            if stream_url:
                m3u_lines.append(f'#EXTINF:-1 group-title="{ch["group"]}" tvg-logo="{ch["logo"]}",{ch["title"]}')
                m3u_lines.append(f'#EXTVLCOPT:http-referrer={BASE_URL}')
                m3u_lines.append(stream_url)

        with open(OUTPUT_FILE, "w", encoding="utf-8") as f:
            f.write("\n".join(m3u_lines))

        print(f"Готово! Собрано каналов: {len(m3u_lines) // 3}")

if __name__ == "__main__":
    asyncio.run(main())
