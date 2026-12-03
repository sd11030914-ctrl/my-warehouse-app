import streamlit as st
import pandas as pd
import gspread
import gspread.exceptions
import json
from datetime import datetime
import pytz
import streamlit.components.v1 as components
import time

# 設定台灣時區
TW_TZ = pytz.timezone('Asia/Taipei')

# Google 試算表設定 (倉庫資料庫)
SPREADSHEET_ID = "1QovEQSMk_KLmN9otXIGE2JJRY0J0HAPlGSQRfrcOABQ"

# 原生網頁設定 (必須放在所有 st 畫面元件之前)
st.set_page_config(page_title="雲端倉庫與生產管理系統", page_icon="📦", layout="wide")


# --- Google Sheets 連線與資料處理 ---
@st.cache_resource
def get_gspread_client():
    secrets_dict = json.loads(st.secrets["google_json"])
    return gspread.service_account_from_dict(secrets_dict)


def get_worksheet(sheet_name="工作表1"):
    gc = get_gspread_client()
    sh = gc.open_by_key(SPREADSHEET_ID)
    try:
        return sh.worksheet(sheet_name)
    except gspread.exceptions.WorksheetNotFound:
        if sheet_name == "歷史紀錄":
            ws = sh.add_worksheet(title="歷史紀錄", rows=1000, cols=6)
            ws.append_row(["時間", "類型", "物品名稱", "變動數量", "結算總數", "位置/儲位"])
            return ws
        return sh.sheet1


def fetch_inventory_from_sheet():
    """直接向 Google Sheets 讀取最新庫存（供寫入前精準計算使用，避免快取時間差）"""
    ws = get_worksheet("工作表1")
    data = ws.get_all_values()
    if len(data) <= 1:
        return pd.DataFrame(columns=["物品名稱", "庫存數量", "儲位"])
    df = pd.DataFrame(data[1:], columns=["物品名稱", "庫存數量", "儲位"])
    df["物品名稱"] = df["物品名稱"].astype(str).str.strip()
    df["儲位"] = df["儲位"].astype(str).str.strip()
    df["庫存數量"] = pd.to_numeric(df["庫存數量"], errors='coerce').fillna(0).astype(int)
    return df


@st.cache_data(ttl=30)
def get_current_data():
    """快取版庫存讀取（30 秒內不重複呼叫 API，搜尋與切分頁不卡頓）"""
    return fetch_inventory_from_sheet()


@st.cache_data(ttl=30)
def get_history_data():
    """快取版歷史紀錄讀取"""
    ws_log = get_worksheet("歷史紀錄")
    log_data = ws_log.get_all_values()
    if len(log_data) <= 1:
        return pd.DataFrame(columns=["時間", "類型", "物品名稱", "變動數量", "結算總數", "位置/儲位"])
    return pd.DataFrame(log_data[1:], columns=log_data[0])


def save_all_data(df):
    """安全寫入資料：先覆蓋新資料再清除多餘舊列，避免斷線導致整張表變空白"""
    ws = get_worksheet("工作表1")
    header = [["物品名稱", "庫存數量", "儲位"]]
    rows = df[["物品名稱", "庫存數量", "儲位"]].astype(str).values.tolist() if not df.empty else []
    all_values = header + rows

    # 先覆寫有效範圍
    ws.update(range_name="A1", values=all_values)

    # 若有刪除列（例如庫存歸零移除），清除下方殘留的舊資料列
    if ws.row_count > len(all_values):
        ws.batch_clear([f"A{len(all_values) + 1}:C{ws.row_count}"])

    st.cache_data.clear()


def log_history(action_type, item_name, change_qty, total_qty, location):
    ws_log = get_worksheet("歷史紀錄")
    now_str = datetime.now(TW_TZ).strftime("%Y-%m-%d %H:%M:%S")
    ws_log.append_row([now_str, action_type, item_name, str(change_qty), str(total_qty), location])
    st.cache_data.clear()


# --- 初始化 Session State (計瓶器所需) ---
if 'batch_item' not in st.session_state:
    st.session_state.batch_item = ""
if 'batch_count' not in st.session_state:
    st.session_state.batch_count = 0
if 'last_completed_item' not in st.session_state:
    st.session_state.last_completed_item = ""
if 'last_completed_count' not in st.session_state:
    st.session_state.last_completed_count = 0


# --- 核心：獨立裝置字體放大功能 + 疊加數量按鈕藍色化（防重複掛載監聽器） ---
custom_js = """
<script>
    const savedSize = window.localStorage.getItem('device_font_size');
    if (savedSize) {
        window.parent.document.documentElement.style.fontSize = savedSize + 'px';
    }

    const styleAddButton = () => {
        const btns = window.parent.document.querySelectorAll('button');
        btns.forEach(btn => {
            if (btn.innerText && btn.innerText.includes('疊加數量')) {
                btn.style.backgroundColor = '#007BFF';
                btn.style.color = 'white';
                btn.style.borderColor = '#007BFF';
            }
        });
    };

    styleAddButton();

    if (!window.parent.warehouseBtnObserverAttached) {
        const observer = new MutationObserver(styleAddButton);
        observer.observe(window.parent.document.body, {childList: true, subtree: true});
        window.parent.warehouseBtnObserverAttached = true;
    }
</script>
"""
components.html(custom_js, height=0, width=0)

st.title("⚡ 雲端倉庫與生產管理系統")

# 主功能頁籤分頁
tab1, tab2, tab3, tab4, tab5 = st.tabs([
    "📋 當前總庫存", "📥 物品進貨", "📦 物品出庫", "🧪 即時生產計數", "⚙️ 其他"
])

# ==========================================
# 1. 當前總庫存
# ==========================================
with tab1:
    st.subheader("📋 當前倉庫總庫存盤點表")
    if st.button("🔄 刷新最新資料"):
        st.cache_data.clear()
        st.rerun()

    df_inventory = get_current_data()
    if df_inventory.empty:
        st.info("💡 目前倉庫內沒有任何貨物。")
    else:
        col_search, col_filter = st.columns([2, 1])
        with col_search:
            search_term = st.text_input("🔍 快捷搜尋物品名稱：", placeholder="例如：洗髮精...")
        with col_filter:
            zone_filter = st.text_input("🗺️ 按存放地點/關鍵字過濾：", placeholder="例如：A區...")

        filtered_df = df_inventory.copy()
        if search_term.strip():
            filtered_df = filtered_df[
                filtered_df["物品名稱"].str.contains(search_term.strip(), case=False, na=False, regex=False)
            ]
        if zone_filter.strip():
            filtered_df = filtered_df[
                filtered_df["儲位"].str.contains(zone_filter.strip(), case=False, na=False, regex=False)
            ]

        st.dataframe(filtered_df, use_container_width=True)
        st.metric(label="📊 目前篩選貨物總瓶/件數", value=f"{filtered_df['庫存數量'].sum()} 件")

# ==========================================
# 2. 物品進貨
# ==========================================
with tab2:
    st.subheader("📥 物品進貨登記")
    with st.form("inbound_form", clear_on_submit=True):
        inbound_item = st.text_input("物品/產品名稱", placeholder="例如：洗髮精 A")
        inbound_qty = st.number_input("進貨數量", min_value=1, value=1, step=1)
        inbound_location = st.text_input(
            "存放地點 / 儲位 (若已有庫存且不填寫，將自動沿用原儲位)",
            placeholder="例如：A區-01架..."
        )

        submit_inbound = st.form_submit_button("確認進貨入庫", type="primary")

        if submit_inbound:
            if not inbound_item.strip():
                st.error("❌ 請輸入物品名稱！")
            else:
                # 寫入前強制讀取雲端最新狀態，防止多人同時操作覆蓋
                df = fetch_inventory_from_sheet()
                item_name = inbound_item.strip()
                loc_input = inbound_location.strip()

                name_mask = (df["物品名稱"] == item_name)

                if loc_input:
                    # 有指定儲位：優先找「同名 + 同儲位」
                    exact_mask = name_mask & (df["儲位"] == loc_input)
                    unassigned_mask = name_mask & (df["儲位"] == "未指定儲位")

                    if exact_mask.any():
                        target_idx = df[exact_mask].index[0]
                        df.loc[target_idx, "庫存數量"] += inbound_qty
                        final_qty = int(df.loc[target_idx, "庫存數量"])
                        location_str = loc_input
                    elif unassigned_mask.any():
                        # 原為未指定儲位，直接補上新儲位並累加
                        target_idx = df[unassigned_mask].index[0]
                        df.loc[target_idx, "庫存數量"] += inbound_qty
                        df.loc[target_idx, "儲位"] = loc_input
                        final_qty = int(df.loc[target_idx, "庫存數量"])
                        location_str = loc_input
                    else:
                        # 全新物品，或同名但存放在不同新儲位
                        location_str = loc_input
                        new_row = pd.DataFrame([{
                            "物品名稱": item_name,
                            "庫存數量": inbound_qty,
                            "儲位": location_str
                        }])
                        df = pd.concat([df, new_row], ignore_index=True)
                        final_qty = inbound_qty
                else:
                    # 未填寫儲位：若有舊資料則沿用原儲位，不洗掉原本紀錄
                    if name_mask.any():
                        target_idx = df[name_mask].index[0]
                        df.loc[target_idx, "庫存數量"] += inbound_qty
                        final_qty = int(df.loc[target_idx, "庫存數量"])
                        location_str = df.loc[target_idx, "儲位"]
                    else:
                        location_str = "未指定儲位"
                        new_row = pd.DataFrame([{
                            "物品名稱": item_name,
                            "庫存數量": inbound_qty,
                            "儲位": location_str
                        }])
                        df = pd.concat([df, new_row], ignore_index=True)
                        final_qty = inbound_qty

                save_all_data(df)
                log_history("📥 物品進貨", item_name, f"+{inbound_qty}", final_qty, location_str)

                st.balloons()
                st.success("✅ **已經確定進貨！**")
                st.info(f"詳細資訊：【{item_name}】（儲位：{location_str}）新增 {inbound_qty} 件，該儲位目前庫存為 {final_qty} 件。")
                time.sleep(1.5)
                st.rerun()

# ==========================================
# 3. 物品出庫
# ==========================================
with tab3:
    st.subheader("📦 物品出庫登記")
    df_out_view = get_current_data()
    if df_out_view.empty:
        st.warning("倉庫目前沒有貨物可以出庫。")
    else:
        item_options = df_out_view.apply(
            lambda r: f"{r['物品名稱']} (位置: {r['儲位']}, 現有: {r['庫存數量']}件)", axis=1
        ).tolist()
        selected_option = st.selectbox("請選擇要出庫的物品：", item_options)
        selected_idx = item_options.index(selected_option)
        current_item = df_out_view.iloc[selected_idx]

        target_name = current_item["物品名稱"]
        target_loc = current_item["儲位"]
        current_stock = int(current_item["庫存數量"])

        remove_qty = st.number_input(
            f"出貨數量 (目前最多可出 {current_stock} 件)：",
            min_value=1,
            max_value=max(1, current_stock),
            value=1,
            step=1
        )

        remaining_preview = current_stock - remove_qty
        st.info(f"💡 出貨後此物品剩餘庫存將自動更新為：**{remaining_preview}** 件")

        if st.button("確認出貨", type="primary"):
            # 再次向雲端確認最新數量，避免超賣或扣錯列
            df_latest = fetch_inventory_from_sheet()
            match_mask = (df_latest["物品名稱"] == target_name) & (df_latest["儲位"] == target_loc)

            if not match_mask.any():
                st.error("❌ 找不到該筆庫存（可能剛被其他人出庫完畢），請刷新畫面！")
                st.cache_data.clear()
            else:
                real_idx = df_latest[match_mask].index[0]
                real_stock = int(df_latest.loc[real_idx, "庫存數量"])

                if remove_qty > real_stock:
                    st.error(f"❌ 庫存不足！最新實際庫存僅剩 {real_stock} 件，請重新調整數量。")
                    st.cache_data.clear()
                else:
                    df_latest.loc[real_idx, "庫存數量"] -= remove_qty
                    remaining_qty = int(df_latest.loc[real_idx, "庫存數量"])

                    if remaining_qty <= 0:
                        df_latest = df_latest.drop(real_idx).reset_index(drop=True)

                    save_all_data(df_latest)
                    log_history("📦 物品出庫", target_name, f"-{remove_qty}", remaining_qty, target_loc)

                    st.balloons()
                    st.success("✅ **已經確定出貨！**")
                    st.info(f"詳細資訊：順利扣除【{target_name}】{remove_qty} 件，當前剩餘庫存為 {remaining_qty} 件。")
                    time.sleep(1.5)
                    st.rerun()

# ==========================================
# 4. 即時生產計數
# ==========================================
with tab4:
    st.subheader("🧪 產品製作與計瓶器")

    if st.session_state.last_completed_item:
        st.info(f"⏮️ **上次完成紀錄**：【{st.session_state.last_completed_item}】共製作了 **{st.session_state.last_completed_count}** 瓶")

    is_counting = st.session_state.batch_count > 0

    if is_counting:
        st.success(f"📌 **當前生產中產品**：【{st.session_state.batch_item}】｜ 當前累計：**{st.session_state.batch_count}** 瓶")
    else:
        st.caption("⚠️ 目前尚未開始任何產品的計數。")

    st.write("---")

    # 計數進行中時鎖定產品名稱，防止中途改名導致數量混帳
    item_input = st.text_input(
        "產品名稱" + (" (計數中已鎖定，如需更換請先完成或歸零)" if is_counting else ""),
        value=st.session_state.batch_item,
        placeholder="例如：洗髮精 A",
        disabled=is_counting
    )
    add_qty = st.number_input("本次製作數量 (瓶)", min_value=1, value=1, step=1)

    btn_col1, btn_col2, btn_col3 = st.columns([2, 2, 1])

    with btn_col1:
        if st.button("➕ 疊加數量", use_container_width=True):
            active_name = st.session_state.batch_item if is_counting else item_input.strip()
            if not active_name:
                st.error("❌ 請輸入產品名稱！")
            else:
                st.session_state.batch_item = active_name
                st.session_state.batch_count += add_qty
                st.toast(f"已累加 {add_qty} 瓶！目前共 {st.session_state.batch_count} 瓶", icon="🧪")
                st.rerun()

    with btn_col2:
        if st.button("✅ 完成此產品", type="primary", use_container_width=True):
            if st.session_state.batch_count == 0:
                st.error("❌ 當前累計瓶數為 0，無法結算！請先點擊「疊加數量」。")
            else:
                df_latest = fetch_inventory_from_sheet()
                item_name = st.session_state.batch_item
                added_qty = st.session_state.batch_count

                mask = (df_latest["物品名稱"] == item_name)
                if mask.any():
                    target_idx = df_latest[mask].index[0]
                    df_latest.loc[target_idx, "庫存數量"] += added_qty
                    final_qty = int(df_latest.loc[target_idx, "庫存數量"])
                    used_loc = df_latest.loc[target_idx, "儲位"]
                else:
                    used_loc = "未指定儲位"
                    new_row = pd.DataFrame([{
                        "物品名稱": item_name,
                        "庫存數量": added_qty,
                        "儲位": used_loc
                    }])
                    df_latest = pd.concat([df_latest, new_row], ignore_index=True)
                    final_qty = added_qty

                save_all_data(df_latest)
                log_history("🧪 生產完工", item_name, f"+{added_qty}", final_qty, used_loc)

                st.session_state.last_completed_item = item_name
                st.session_state.last_completed_count = added_qty
                st.session_state.batch_item = ""
                st.session_state.batch_count = 0

                st.balloons()
                st.success("✅ **已經確定完工！**")
                st.info(f"詳細資訊：【{item_name}】本次新增 {added_qty} 瓶，目前總庫存為 {final_qty} 瓶！")
                time.sleep(1.5)
                st.rerun()

    with btn_col3:
        if st.button("🗑️ 歸零重算", use_container_width=True, disabled=not is_counting):
            st.session_state.batch_item = ""
            st.session_state.batch_count = 0
            st.toast("已清除當前計數", icon="🗑️")
            st.rerun()

# ==========================================
# 5. 其他 (內含：歷史紀錄 與 獨立字體設定)
# ==========================================
with tab5:
    st.subheader("⚙️ 其他設定與歷史紀錄")

    sub_tab1, sub_tab2 = st.tabs(["📜 歷史紀錄", "🔤 本機字體大小設定"])

    # 子分頁 1：歷史紀錄
    with sub_tab1:
        st.subheader("📜 歷史進出貨與生產時間日誌")
        try:
            df_log = get_history_data()
            if not df_log.empty:
                search_mode = st.radio(
                    "請選擇查詢模式：",
                    ["📅 依日期篩選", "🔍 全局關鍵字搜尋 (無視日期)"],
                    horizontal=True,
                    key="history_search_mode"
                )

                if search_mode == "📅 依日期篩選":
                    col_date, col_keyword = st.columns([1, 2])
                    with col_date:
                        selected_date = st.date_input(
                            "📅 選擇日誌日期",
                            value=datetime.now(TW_TZ),
                            key="history_date_input"
                        )
                    with col_keyword:
                        log_search = st.text_input(
                            "🔍 關鍵字過濾 (在選定日期內)",
                            placeholder="例如：洗髮精...",
                            key="history_date_keyword"
                        )

                    target_date_str = selected_date.strftime("%Y-%m-%d")
                    df_filtered_base = df_log[df_log["時間"].str.startswith(target_date_str, na=False)]

                    if log_search.strip():
                        df_filtered_base = df_filtered_base[
                            df_filtered_base["物品名稱"].str.contains(
                                log_search.strip(), case=False, na=False, regex=False
                            )
                        ]

                    date_label_text = target_date_str

                else:
                    log_search = st.text_input(
                        "🔍 搜尋所有歷史紀錄 (輸入物品名稱)",
                        placeholder="例如：洗髮精...",
                        key="history_global_keyword"
                    )
                    if log_search.strip():
                        df_filtered_base = df_log[
                            df_log["物品名稱"].str.contains(
                                log_search.strip(), case=False, na=False, regex=False
                            )
                        ]
                    else:
                        df_filtered_base = df_log
                    date_label_text = "所有日期"

                log_tab_in, log_tab_prod, log_tab_out, log_tab_all = st.tabs([
                    "📥 進貨紀錄", "🧪 生產紀錄", "📦 出貨紀錄", "🌐 全部異動"
                ])

                def render_log_table(data_frame, category_label):
                    if data_frame.empty:
                        st.caption(f"🗓️ {date_label_text} 無【{category_label}】紀錄。")
                    else:
                        st.caption(f"顯示範圍：**{date_label_text}**（{category_label} 共 {len(data_frame)} 筆）")
                        st.dataframe(data_frame.iloc[::-1], use_container_width=True, height=250)

                with log_tab_in:
                    render_log_table(df_filtered_base[df_filtered_base["類型"] == "📥 物品進貨"], "物品進貨")

                with log_tab_prod:
                    render_log_table(df_filtered_base[df_filtered_base["類型"] == "🧪 生產完工"], "生產完工")

                with log_tab_out:
                    render_log_table(df_filtered_base[df_filtered_base["類型"] == "📦 物品出庫"], "物品出貨")

                with log_tab_all:
                    render_log_table(df_filtered_base, "全部異動")

            else:
                st.caption("尚無歷史異動紀錄。")
        except Exception as e:
            st.error(f"載入歷史紀錄失敗：{e}")

    # 子分頁 2：字體大小設定
    with sub_tab2:
        st.markdown("### 🔤 本機顯示字體大小")
        st.info("💡 這裡的字體大小調整只會記憶在「您現在使用的這台手機或電腦」上，其他人的畫面與系統資料完全不受影響。")

        selected_font_size = st.slider(
            "調整畫面字體與版面倍率：",
            min_value=12,
            max_value=32,
            value=16,
            step=1,
            key="font_slider"
        )

        if st.button("💾 套用並記憶字體大小", type="primary"):
            save_font_js = f"""
            <script>
                window.parent.document.documentElement.style.fontSize = '{selected_font_size}px';
                window.localStorage.setItem('device_font_size', '{selected_font_size}');
            </script>
            """
            components.html(save_font_js, height=0, width=0)
            st.success(f"✅ 成功！這台裝置的基準字體已設定為 {selected_font_size}px。")
