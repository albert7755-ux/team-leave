# -*- coding: utf-8 -*-
"""
固收科動態表 — 休假／外訓／公出 線上登記
--------------------------------------------------
‧ 資料存在 Supabase 的 team_leave 資料表
‧ 需要在 Streamlit Cloud 的 Secrets 設定：
    SUPABASE_URL  = "https://xxxx.supabase.co"
    SUPABASE_KEY  = "service_role 金鑰"
    TEAM_PASSWORD = "科內密碼"
    TEAM_LEAVE_KEY = "跟龍蝦 Render 環境變數同一組"（選填，填了才會推 LINE 通知）
    TEAM_ADMIN_PASSWORD = "阿堡特准碼"（選填，填了表單才會出現特准欄，可超過每日人數上限）
"""
import calendar
import datetime as dt
import io
from zoneinfo import ZoneInfo
import threading

import pandas as pd
import requests
import streamlit as st

# ============ 1. 可自行修改的設定 ============
MEMBERS = ["美芳", "語萱", "萱英", "Brian", "信佐", "Jack", "Melody", "阿堡"]  # 科內成員（要加人就加在這裡）
PERIODS = ["全天", "上午", "下午", "其他"]
KINDS = ["休假", "外訓", "公出", "新人訓", "教育訓練", "客說會", "國定假日", "其他"]
WARN_LIMIT = 3  # 同一天「全天不在」達幾人就跳提醒（特准超額時用）
MAX_FULL_OUT = 2  # 同一天「全天不在」（休假、公出、外訓…任何全天事件）最多幾人
CAP_EXEMPT = {"Jack"}  # 不列入每日人數上限計算的人（自己登記不受限，也不佔名額）

KIND_COLOR = {  # 每種類型的顏色（淺色底＋深色字）
    "休假": ("#FDE8E8", "#B42318"),
    "外訓": ("#E8F1FD", "#1D4ED8"),
    "公出": ("#EAF7EE", "#15803D"),
    "新人訓": ("#FFF4E0", "#B45309"),
    "教育訓練": ("#F3E8FF", "#7E22CE"),
    "客說會": ("#E0F7F7", "#0F766E"),
    "國定假日": ("#EEEEEE", "#555555"),
    "其他": ("#F5F5F4", "#44403C"),
}
WEEKDAY = ["一", "二", "三", "四", "五", "六", "日"]
TIME_OPTS = [f"{h:02d}:{m:02d}" for h in range(7, 21) for m in (0, 30)]  # 07:00～20:30，每 30 分鐘
HOURS_PER_DAY = 8  # 統計時幾小時算 1 天

st.set_page_config(page_title="固收科動態表", page_icon="📅", layout="wide")

st.markdown(
    """
<style>
.stApp {background:#F7F8FB;}
h1, h2, h3 {color:#0B2545;}
.cal {width:100%; border-collapse:collapse; table-layout:fixed;}
.cal th {background:#0B2545; color:#fff; padding:8px; font-weight:600;}
.cal td {background:#fff; border:1px solid #E3E6EC; vertical-align:top; height:110px; padding:6px;}
.cal td.out {background:#F3F4F6;}
.cal td.today {outline:3px solid #C9A227; outline-offset:-3px;}
.cal .d {font-weight:700; color:#0B2545; font-size:15px;}
.cal .d.dim {color:#B0B4BC;}
.chip {display:block; border-radius:6px; padding:2px 6px; margin-top:3px; font-size:13px; line-height:1.35;}
.card {background:#fff; border-radius:12px; padding:14px 18px; border-left:6px solid #C9A227;
       box-shadow:0 1px 3px rgba(0,0,0,.06);}
.legend span {display:inline-block; border-radius:6px; padding:2px 8px; margin:0 6px 6px 0; font-size:13px;}
</style>
""",
    unsafe_allow_html=True,
)

# ============ 2. 密碼保護 ============
def check_password() -> bool:
    if st.session_state.get("ok"):
        return True
    st.title("📅 固收科動態表")
    pw = st.text_input("請輸入科內密碼", type="password")
    if pw:
        if pw == st.secrets.get("TEAM_PASSWORD", ""):
            st.session_state.ok = True
            st.rerun()
        else:
            st.error("密碼不對喔，再試一次")
    return False


if not check_password():
    st.stop()

# ============ 3. 資料庫存取（Supabase REST） ============
URL = st.secrets["SUPABASE_URL"].rstrip("/") + "/rest/v1/team_leave"
KEY = st.secrets["SUPABASE_KEY"]
HEADERS = {"apikey": KEY, "Content-Type": "application/json"}
if KEY.startswith("eyJ"):  # 舊版 service_role 金鑰才需要 Authorization；新版 sb_secret_ 只用 apikey
    HEADERS["Authorization"] = f"Bearer {KEY}"


@st.cache_data(ttl=30)
def load_all() -> pd.DataFrame:
    r = requests.get(URL, headers=HEADERS, params={"select": "*", "order": "leave_date"}, timeout=20)
    r.raise_for_status()
    df = pd.DataFrame(r.json())
    if df.empty:
        df = pd.DataFrame(columns=["id", "person", "leave_date", "period", "kind", "note", "created_at", "start_time", "end_time"])
    for c in ("start_time", "end_time"):
        if c not in df.columns:
            df[c] = ""
    df["leave_date"] = pd.to_datetime(df["leave_date"]).dt.date
    df["note"] = df["note"].fillna("")
    df["start_time"] = df["start_time"].fillna("")
    df["end_time"] = df["end_time"].fillna("")
    return df


def add_rows(rows: list[dict]):
    r = requests.post(URL, headers=HEADERS, json=rows, timeout=20)
    r.raise_for_status()
    load_all.clear()


def delete_ids(ids: list[int]):
    ids_txt = ",".join(str(int(i)) for i in ids)
    r = requests.delete(URL, headers=HEADERS, params={"id": f"in.({ids_txt})"}, timeout=20)
    r.raise_for_status()
    load_all.clear()


def notify_lobster(action: str, rows: list[dict]):
    """新增／刪除後通知龍蝦，由龍蝦推 LINE 給阿堡（失敗不影響登記）"""
    key = st.secrets.get("TEAM_LEAVE_KEY", "")
    if not key or not rows:
        return
    url = st.secrets.get("LOBSTER_URL", "https://eln-bot.onrender.com").rstrip("/") + "/team-leave/notify"
    payload = {"key": key, "action": action, "rows": [
        {k: (v.isoformat() if isinstance(v, dt.date) else v) for k, v in r.items()
         if k in ("person", "leave_date", "period", "kind", "note", "start_time", "end_time")} for r in rows]}

    def _send():
        try:
            requests.post(url, json=payload, timeout=20)
        except Exception:
            pass

    threading.Thread(target=_send, daemon=True).start()


def _hours(s: str, e: str) -> float:
    try:
        h1, m1 = map(int, s.split(":")); h2, m2 = map(int, e.split(":"))
        return max(0.0, (h2 * 60 + m2 - h1 * 60 - m1) / 60)
    except Exception:
        return 0.0


def day_weight(period: str, s: str = "", e: str = "") -> float:
    """全天=1、半天=0.5、其他=實際時數÷8"""
    if period == "全天":
        return 1.0
    if period in ("上午", "下午"):
        return 0.5
    return round(_hours(s, e) / HOURS_PER_DAY, 2) if s and e else 0.0


def when_text(period: str, s: str = "", e: str = "") -> str:
    """時段文字：全天／上午／下午／14:00–16:30"""
    if period == "其他" and s and e:
        return f"{s}–{e} "
    return "" if period == "全天" else period


def chip(row) -> str:
    bg, fg = KIND_COLOR.get(row.kind, KIND_COLOR["其他"])
    if row.person == "全科":
        text = row.note or row.kind
    else:
        text = f"<b>{row.person}</b> {when_text(row.period, row.start_time, row.end_time)}{row.kind}"
        if row.note and row.note != row.kind:
            text += f"・{row.note}"
    return f'<span class="chip" style="background:{bg};color:{fg}">{text}</span>'


df = load_all()
today = dt.datetime.now(ZoneInfo("Asia/Taipei")).date()  # 伺服器在國外（UTC），一律用台灣時間

# ============ 4. 頁首：今天誰不在 ============
st.title("📅 固收科動態表")
today_df = df[(df.leave_date == today) & (df.person != "全科")]
if today_df.empty:
    msg = "今天全員到齊 💪"
else:
    msg = "、".join(f"{r.person}（{when_text(r.period, r.start_time, r.end_time) or '全天'}{r.kind}）" for r in today_df.itertuples())
st.markdown(
    f'<div class="card"><b>今天 {today:%m/%d}（{WEEKDAY[today.weekday()]}）</b>　{msg}</div>',
    unsafe_allow_html=True,
)
st.write("")

tab_cal, tab_add, tab_mine, tab_stat = st.tabs(["📅 月曆總表", "✍️ 我要登記", "🗂️ 查詢／刪除", "📊 統計與匯出"])

# ============ 5. 月曆總表 ============
with tab_cal:
    c1, c2, _ = st.columns([1, 1, 4])
    year = c1.selectbox("年", list(range(2026, today.year + 2)), index=list(range(2026, today.year + 2)).index(today.year))
    month = c2.selectbox("月", list(range(1, 13)), index=today.month - 1, format_func=lambda m: f"{m} 月")

    st.markdown(
        '<div class="legend">'
        + "".join(f'<span style="background:{b};color:{f}">{k}</span>' for k, (b, f) in KIND_COLOR.items())
        + "</div>",
        unsafe_allow_html=True,
    )

    weeks = calendar.Calendar(firstweekday=0).monthdatescalendar(year, month)
    html = '<table class="cal"><tr>' + "".join(f"<th>星期{w}</th>" for w in WEEKDAY[:5]) + "</tr>"
    for week in weeks:
        html += "<tr>"
        for d in week[:5]:  # 只顯示週一到週五
            cls = []
            if d.month != month:
                cls.append("out")
            if d == today:
                cls.append("today")
            items = df[df.leave_date == d]
            chips = "".join(chip(r) for r in items.itertuples()) if d.month == month else ""
            dim = " dim" if d.month != month else ""
            html += f'<td class="{" ".join(cls)}"><div class="d{dim}">{d.day}</div>{chips}</td>'
        html += "</tr>"
    html += "</table>"
    st.markdown(html, unsafe_allow_html=True)

# ============ 6. 我要登記 ============
with tab_add:
    st.subheader("登記休假／外訓／公出")
    fv = st.session_state.get("form_v", 0)  # 送出成功後換一組 key，表單就會清空
    with st.container(border=True):
        a1, a2 = st.columns(2)
        person = a1.selectbox("姓名", MEMBERS + ["全科"], help="國定假日或全科活動請選「全科」", key=f"p{fv}")
        dates = a2.date_input("日期（可選一段區間，會自動跳過週末）", value=(today, today), key=f"d{fv}")
        b1, b2 = st.columns(2)
        period = b1.radio("時段", PERIODS, horizontal=True, key=f"t{fv}")
        kind = b2.selectbox("類型", KINDS, key=f"k{fv}")
        start_t = end_t = ""
        if period == "其他":
            t1, t2 = st.columns(2)
            start_t = t1.selectbox("開始時間", TIME_OPTS, index=TIME_OPTS.index("14:00"), key=f"s{fv}")
            end_t = t2.selectbox("結束時間", TIME_OPTS, index=TIME_OPTS.index("16:00"), key=f"e{fv}")
        note = st.text_input("備註（選填）", placeholder="例如：世貿教室新人訓、南桃園分行教育訓練", key=f"n{fv}")
        st.caption(f"📌 同一天最多 {MAX_FULL_OUT} 位全天不在（含全天休假、公出、外訓等；Jack 不列入計算），如有特殊狀況請私阿堡。")
        override = ""
        if st.secrets.get("TEAM_ADMIN_PASSWORD", ""):
            override = st.text_input("阿堡特准碼（一般不用填）", type="password", key=f"o{fv}")
        sent = st.button("送出登記", type="primary", use_container_width=True, key=f"b{fv}")

    if sent and period == "其他" and _hours(start_t, end_t) <= 0:
        st.error("結束時間要晚於開始時間喔")
        sent = False

    if sent:
        if isinstance(dates, (tuple, list)):
            start, end = (dates[0], dates[-1]) if len(dates) else (today, today)
        else:
            start = end = dates
        days = [start + dt.timedelta(n) for n in range((end - start).days + 1)]
        days = [d for d in days if d.weekday() < 5]
        holidays = set(df[df.kind == "國定假日"].leave_date)
        skipped_hol = [d for d in days if d in holidays and kind != "國定假日"]
        days = [d for d in days if d not in skipped_hol]
        exist = df[(df.person == person) & (df.period == period)]
        if period == "其他":  # 同一天可以有好幾段不同時間
            exist = exist[(exist.start_time == start_t) & (exist.end_time == end_t)]
        dup = [d for d in days if d in set(exist.leave_date)]
        days = [d for d in days if d not in dup]

        msgs = []
        # 人數上限：一天最多 MAX_FULL_OUT 位全天不在（阿堡特准碼可放行）
        approved = bool(override) and override == st.secrets.get("TEAM_ADMIN_PASSWORD", "")
        blocked = []
        if period == "全天" and person != "全科" and person not in CAP_EXEMPT and kind not in ("國定假日",) and not approved:
            full_now = df[(df.person != "全科") & (~df.person.isin(CAP_EXEMPT)) & (df.period == "全天") & (df.kind != "國定假日")]
            for d in days:
                others = set(full_now[(full_now.leave_date == d) & (full_now.person != person)].person)
                if len(others) >= MAX_FULL_OUT:
                    blocked.append((d, others))
        if blocked:
            lines = "\n".join(f"- {d:%m/%d}（{WEEKDAY[d.weekday()]}）已有 {'、'.join(sorted(o))} 全天不在" for d, o in blocked)
            msgs.append(("error", f"🚫 這次沒有登記成功：同一天最多 {MAX_FULL_OUT} 位全天不在。\n\n{lines}\n\n"
                                  "請改其他日期或改半天；如有特殊狀況請私阿堡。"))
            days = []
            dup = []
            skipped_hol = []
        if blocked:
            pass
        elif not days:
            msgs.append(("warning", "沒有可以登記的日期（可能都是週末，或已經登記過了）"))
        else:
            new_rows = [
                {"person": person, "leave_date": d.isoformat(), "period": period, "kind": kind, "note": note.strip(),
                 "start_time": start_t or None, "end_time": end_t or None}
                for d in days
            ]
            add_rows(new_rows)
            notify_lobster("add", new_rows)
            msgs.append(("success", f"✅ 已登記 {person} {len(days)} 天：{days[0]:%m/%d}"
                         + (f" ～ {days[-1]:%m/%d}" if len(days) > 1 else "")))
            # 人力提醒：同一天全天不在的人數
            new_df = load_all()
            full = new_df[(new_df.person != "全科") & (~new_df.person.isin(CAP_EXEMPT)) & (new_df.period == "全天") & (new_df.kind != "國定假日")]
            for d in days:
                n = full[full.leave_date == d].person.nunique()
                if n >= WARN_LIMIT:
                    who_out = "、".join(full[full.leave_date == d].person.unique())
                    msgs.append(("warning", f"⚠️ {d:%m/%d} 全天不在的已有 {n} 人（{who_out}），請留意人力安排"))
        if skipped_hol:
            msgs.append(("info", "以下是國定假日，這次略過：" + "、".join(f"{d:%m/%d}" for d in skipped_hol)))
        if dup:
            msgs.append(("info", "以下日期已經登記過，這次略過：" + "、".join(f"{d:%m/%d}" for d in dup)))
        st.session_state.flash = msgs
        if not blocked and days:
            st.session_state.form_v = fv + 1
        st.rerun()  # 重新整理，讓月曆和今日動態馬上更新

    for level, text in st.session_state.pop("flash", []):
        getattr(st, level)(text)

# ============ 7. 查詢／刪除 ============
with tab_mine:
    st.subheader("查詢與刪除")
    f1, f2 = st.columns(2)
    who = f1.selectbox("看誰的登記", ["全部"] + MEMBERS + ["全科"])
    only_future = f2.toggle("只看今天以後", value=True)
    view = df.copy()
    if who != "全部":
        view = view[view.person == who]
    if only_future:
        view = view[view.leave_date >= today]
    view = view.sort_values("leave_date")

    if view.empty:
        st.info("目前沒有資料")
    else:
        show = view[["id", "leave_date", "person", "period", "kind", "note"]].copy()
        show["period"] = [when_text(p, a, b).strip() or "全天" for p, a, b in zip(view.period, view.start_time, view.end_time)]
        show.insert(0, "刪除", False)
        edited = st.data_editor(
            show,
            hide_index=True,
            use_container_width=True,
            disabled=["id", "leave_date", "person", "period", "kind", "note"],
            column_config={
                "id": None,
                "leave_date": st.column_config.DateColumn("日期", format="YYYY/MM/DD"),
                "person": "姓名", "period": "時段", "kind": "類型", "note": "備註",
            },
            key=f"editor_{who}_{only_future}_{len(view)}",
        )
        to_del = edited[edited["刪除"]]["id"].tolist()
        if to_del and st.button(f"🗑️ 刪除勾選的 {len(to_del)} 筆", type="primary"):
            removed = view[view["id"].isin(to_del)].to_dict("records")
            delete_ids(to_del)
            notify_lobster("delete", removed)
            st.success("已刪除")
            st.rerun()

# ============ 8. 統計與匯出 ============
with tab_stat:
    st.subheader("統計（全天＝1 天、半天＝0.5 天、其他按時數÷8）")
    years = sorted({d.year for d in df.leave_date}) or [today.year]
    sy = st.selectbox("年度", years, index=len(years) - 1, key="sy")
    sdf = df[(pd.to_datetime(df.leave_date).dt.year == sy) & (df.person != "全科")].copy()
    if sdf.empty:
        st.info("這一年還沒有資料")
    else:
        sdf["天數"] = [day_weight(p, a, b) for p, a, b in zip(sdf.period, sdf.start_time, sdf.end_time)]
        pv = sdf.pivot_table(index="person", columns="kind", values="天數", aggfunc="sum", fill_value=0)
        pv["合計"] = pv.sum(axis=1)
        pv = pv.sort_values("合計", ascending=False)
        pv.index.name = "姓名"
        pv.columns.name = None
        st.dataframe(pv.style.format("{:.1f}"), use_container_width=True)

        st.markdown("**每人休假天數（依月份）**")
        lv = sdf[sdf.kind == "休假"].copy()
        lv["月"] = pd.to_datetime(lv.leave_date).dt.month
        mpv = lv.pivot_table(index="月", columns="person", values="天數", aggfunc="sum", fill_value=0)
        st.bar_chart(mpv)

    # 匯出 Excel
    buf = io.BytesIO()
    out = df.sort_values("leave_date")[["leave_date", "person", "period", "start_time", "end_time", "kind", "note"]]
    out.columns = ["日期", "姓名", "時段", "開始", "結束", "類型", "備註"]
    with pd.ExcelWriter(buf, engine="openpyxl") as xw:
        out.to_excel(xw, index=False, sheet_name="明細")
        if not sdf.empty:
            pv.to_excel(xw, sheet_name=f"{sy}統計")
    st.download_button(
        "⬇️ 下載 Excel（全部明細＋統計）",
        buf.getvalue(),
        file_name=f"固收科動態表_{today:%Y%m%d}.xlsx",
        mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )

st.caption("固收科內部使用｜正式請假仍請依人事系統辦理")
