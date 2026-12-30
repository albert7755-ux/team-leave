"""用無頭瀏覽器打開各個 Streamlit 網站；睡著了就按「Yes, get this app back up!」叫醒。
Streamlit Cloud 沒人用一段時間會休眠，單純 ping 網址不夠（要真的開頁面）。
要多顧一個網站，就把網址加進 URLS。"""
from playwright.sync_api import sync_playwright

URLS = [
    "https://fixed-income-team-leave-6xkxkpanxiakvrk74kv8hl.streamlit.app/",   # 預排休假表
    "https://bond-islands-app-o5w4gswyhgsjuuyj8yj5kc.streamlit.app/?q=1",      # 查報價／債券知識島
]

with sync_playwright() as p:
    b = p.chromium.launch()
    for url in URLS:
        pg = b.new_page()
        try:
            pg.goto(url, wait_until="domcontentloaded", timeout=120_000)
            pg.wait_for_timeout(15_000)
            btn = pg.get_by_role("button", name="Yes, get this app back up!")
            if btn.count():
                print(f"睡著了 → 叫醒：{url}")
                btn.first.click()
                pg.wait_for_timeout(90_000)  # 等它開機
            else:
                print(f"醒著：{url}")
        except Exception as e:  # 一個網站出錯不影響其他網站
            print(f"打開失敗：{url} → {e}")
        finally:
            pg.close()
    b.close()
