"""用無頭瀏覽器打開預排休假表；如果睡著了就按「Yes, get this app back up!」叫醒它。
Streamlit Cloud 沒人用一段時間會休眠，單純 ping 網址不夠（要真的開頁面）。"""
import sys
from playwright.sync_api import sync_playwright

URL = "https://fixed-income-team-leave-6xkxkpanxiakvrk74kv8hl.streamlit.app/"

with sync_playwright() as p:
    b = p.chromium.launch()
    pg = b.new_page()
    pg.goto(URL, wait_until="domcontentloaded", timeout=120_000)
    pg.wait_for_timeout(15_000)
    btn = pg.get_by_role("button", name="Yes, get this app back up!")
    if btn.count():
        print("app 在睡覺 → 叫醒")
        btn.first.click()
        pg.wait_for_timeout(90_000)  # 等它開機
    else:
        print("app 醒著")
    # Streamlit 本身的頁面在 iframe 裡，看得到密碼框就代表活著
    ok = any("請輸入科內密碼" in (f.content() if f else "") for f in pg.frames)
    print("密碼頁有出現：", ok)
    b.close()
    sys.exit(0)
