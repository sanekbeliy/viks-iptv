import asyncio
import re
from playwright.async_api import async_playwright

BASE_URL = "https://viks.tv"
OUTPUT_FILE = "playlist.m3u"

async def main():
    async with async_playwright() as p:
        # Запускаем фоновый браузер
        browser = await p.chromium.launch(headless=True)
        context = await browser.new_context(
            user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
        )
        page = await context.new_page()

        print("Загружаем главную страницу...")
        await page.goto(BASE_URL, wait_until="domcontentloaded", timeout=30000)

        # Собираем ссылки на страницы каналов и логотипы
        channels = await page.evaluate("""() => {
            const items = [];
            const links = document.querySelectorAll('a[href*=".html"]');
            links.forEach(a => {
                const img = a.querySelector('img');
                const title = a.innerText.trim() || (img ? img.alt.trim() : '');
                const logo = img ? img.src : '';
                if (title && a.href && !a.href.includes('news') && !a.href.includes('programm')) {
                    items.push({ title, url: a.href, logo });
                }
            });
            // Убираем дубликаты по URL
            const unique = [];
            const seen = new Set();
            for (const item of items) {
                if (!seen.has(item.url)) {
                    seen.add(item.url);
                    unique.push(item);
                }
            }
            return unique;
        }""")

        print(f"Найдено каналов: {len(channels)}")

        m3u_lines = ["#EXTM3U"]

        for idx, ch in enumerate(channels, 1):
            stream_url = None

            # Перехватываем сетевые запросы на наличие m3u8
            async def handle_request(request):
                nonlocal stream_url
                if ".m3u8" in request.url and not stream_url:
                    stream_url = request.url

            page.on("request", handle_request)

            try:
                print(f"[{idx}/{len(channels)}] Проверяем: {ch['title']}...")
                await page.goto(ch["url"], wait_until="domcontentloaded", timeout=20000)
                
                # Ждем до 5 секунд, пока плеер инициализируется и запросит поток
                for _ in range(10):
                    if stream_url:
                        break
                    await asyncio.sleep(0.5)

                # Если поток не пошел сам, пробуем кликнуть по кнопке Play / iframe
                if not stream_url:
                    frames = page.frames
                    for frame in frames:
                        try:
                            await frame.click("body", timeout=1000)
                        except:
                            pass
                    await asyncio.sleep(3)

            except Exception as e:
                print(f"  Ошибка при загрузке {ch['title']}: {e}")
            finally:
                page.remove_listener("request", handle_request)

            if stream_url:
                print(f"  -> Поток найден!")
                m3u_lines.append(f'#EXTINF:-1 tvg-logo="{ch["logo"]}",{ch["title"]}')
                m3u_lines.append(f'#EXTVLCOPT:http-referrer={BASE_URL}')
                m3u_lines.append(stream_url)
            else:
                print(f"  -> Поток не найден.")

        await browser.close()

        # Сохраняем результат в файл
        with open(OUTPUT_FILE, "w", encoding="utf-8") as f:
            f.write("\n".join(m3u_lines))

        print(f"Готово! Сохранено в {OUTPUT_FILE}")

if __name__ == "__main__":
    asyncio.run(main())
