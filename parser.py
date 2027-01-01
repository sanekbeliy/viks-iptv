import asyncio
from playwright.async_api import async_playwright

BASE_URL = "https://viks.tv"
OUTPUT_FILE = "playlist.m3u"

# Категории в том порядке, в котором они будут проверяться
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
        await page.goto(url, wait_until="domcontentloaded", timeout=25000)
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
    except Exception as e:
        print(f"Не удалось загрузить категорию {group_name}: {e}")
        return []

async def main():
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        context = await browser.new_context(
            user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
        )
        page = await context.new_page()

        channels_map = {}

        print("Собираем каналы по категориям...")
        for group_name, cat_url in CATEGORIES:
            found = await extract_channels_from_page(page, cat_url, group_name)
            print(f"  Категория '{group_name}': найдено {len(found)} шт.")
            for item in found:
                if item["url"] not in channels_map:
                    channels_map[item["url"]] = item

        channels = list(channels_map.values())
        print(f"Всего уникальных каналов: {len(channels)}")

      m3u_lines = ['#EXTM3U url-tvg="http://epg.one"']


        for idx, ch in enumerate(channels, 1):
            stream_url = None

            async def handle_request(request):
                nonlocal stream_url
                if ".m3u8" in request.url and not stream_url:
                    stream_url = request.url

            page.on("request", handle_request)

            try:
                print(f"[{idx}/{len(channels)}] ({ch['group']}) {ch['title']}...")
                await page.goto(ch["url"], wait_until="domcontentloaded", timeout=20000)

                for _ in range(10):
                    if stream_url:
                        break
                    await asyncio.sleep(0.5)

                if not stream_url:
                    for frame in page.frames:
                        try:
                            await frame.click("body", timeout=1000)
                        except:
                            pass
                    await asyncio.sleep(3)

            except Exception as e:
                print(f"  Ошибка: {e}")
            finally:
                page.remove_listener("request", handle_request)

            if stream_url:
                print(f"  -> Поток найден!")
                m3u_lines.append(f'#EXTINF:-1 group-title="{ch["group"]}" tvg-logo="{ch["logo"]}",{ch["title"]}')
                m3u_lines.append(f'#EXTVLCOPT:http-referrer={BASE_URL}')
                m3u_lines.append(stream_url)
            else:
                print(f"  -> Поток не найден.")

        await browser.close()

        with open(OUTPUT_FILE, "w", encoding="utf-8") as f:
            f.write("\n".join(m3u_lines))

        print(f"Готово! Сохранено в {OUTPUT_FILE}")

if __name__ == "__main__":
    asyncio.run(main())
