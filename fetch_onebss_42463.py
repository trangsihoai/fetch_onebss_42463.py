import os
import json
import time
import re
import requests

# Đọc cấu hình từ biến môi trường (GitHub Secrets / Workflow inputs)
GAS_WEBAPP_URL = os.environ["GAS_WEBAPP_URL"].strip()
GAS_API_SECRET = os.environ["GAS_API_SECRET"].strip()

BAOCAO_ID = "42463"
VPHANVUNG_ID = "13"
VPHANVUNG_TEXT = "Tp Cần Thơ"

# Kỳ hóa đơn: mặc định 20261101 (11/2026 - Chu ky 01), có thể truyền động khi chạy tay
VKYHOADON = os.environ.get("VKYHOADON", "20261101").strip()
VKYHOADON_HT = os.environ.get("VKYHOADON_HT", VKYHOADON).strip()

FILTER_DON_VI = "VNPT Thốt Nốt"
COL_DON_VI_INDEX = 0
COL_TONGPS_INDEX = 10
NUM_COLUMNS = 30
COL_THANHTOAN_ID_INDEX = 1   # Cột B
COL_THUEBAO_ID_INDEX = 20    # Cột U
COL_TONGNO_INDEX = 23        # Cột X
COL_TEN_NV_TC_INDEX = 26     # Cột AA
SYNC_MODE = os.environ.get("SYNC_MODE", "sync_tongno").strip()  # 'sync_tongno' hoặc 'full_overwrite'
CHUNK_SIZE = 3000  # Số dòng gửi mỗi lần về Google Sheet


def format_ky_text(ky_str: str) -> str:
    """Chuyển '20261101' -> '11/2026 - Chu ky 01'"""
    yyyy = ky_str[:4]
    mm = ky_str[4:6]
    ck = ky_str[6:8]
    return f"{mm}/{yyyy} - Chu ky {ck}"


def get_onebss_token(max_retries: int = 2) -> str:
    for attempt in range(1, max_retries + 1):
        print(f"=== [BƯỚC 1/4] Gọi Apps Script đăng nhập OneBSS & lấy OTP (Lần {attempt}/{max_retries}) ===")
        t0 = time.time()
        resp = requests.get(
            GAS_WEBAPP_URL,
            params={"action": "get_token", "secret": GAS_API_SECRET},
            timeout=300,
        )
        resp.raise_for_status()
        data = resp.json()
        if data.get("ok") and data.get("token"):
            print(f"Đã lấy Access Token thành công trong {time.time() - t0:.1f}s.")
            return data["token"].strip()
        print(f"Cảnh báo lần {attempt}: {data.get('error')}")
        if attempt < max_retries:
            print("Đợi 10 giây rồi thử xin lại OTP mới...")
            time.sleep(10)
    raise RuntimeError(f"Không lấy được token từ Apps Script sau {max_retries} lần thử.")


def download_gridviewer_html(token: str) -> str:
    print("=== [BƯỚC 2/4] Tải trọn vẹn báo cáo 42463 từ GridViewer.aspx ===", flush=True)
    t0 = time.time()
    session = requests.Session()
    ua = (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/136.0.7103.48 Safari/537.36"
    )
    session.headers.update({"User-Agent": ua})

    # 2A. Khởi tạo phiên để lấy cookie ASP.NET_SessionId
    init_url = f"https://report-onebss.vnpt.vn/?baocao_id={BAOCAO_ID}&token={token}"
    print("Đang kết nối khởi tạo phiên (Init Session)...", flush=True)
    r_init = session.get(init_url, timeout=(30, 60))
    r_init.raise_for_status()
    print(f"[Init Session] HTTP {r_init.status_code} | Cookies: {list(session.cookies.keys())}", flush=True)

    # 2B. Tải GridViewer.aspx theo luồng (stream) để thấy tiến độ từng 10 MB
    params = {
        "baocao_id": BAOCAO_ID,
        "vphanvung_id": VPHANVUNG_ID,
        "vphanvung_id_text": VPHANVUNG_TEXT,
        "vkyhoadon": VKYHOADON,
        "vkyhoadon_text": format_ky_text(VKYHOADON),
        "vkyhoadon_ht": VKYHOADON_HT,
        "vkyhoadon_ht_text": format_ky_text(VKYHOADON_HT),
    }
    grid_url = "https://report-onebss.vnpt.vn/GridViewer.aspx"
    print("Đang gửi yêu cầu tải GridViewer.aspx (chờ server xuất dữ liệu)...", flush=True)

    chunks = []
    downloaded = 0
    next_log_mb = 10

    with session.get(
        grid_url,
        params=params,
        headers={
            "Referer": init_url,
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "vi-VN,vi;q=0.9,en-US;q=0.6,en;q=0.5",
        },
        timeout=(30, 300),
        stream=True,
    ) as r_grid:
        r_grid.raise_for_status()
        print(f"[GridViewer] Server đã phản hồi HTTP {r_grid.status_code} sau {time.time() - t0:.1f}s. Bắt đầu tải dữ liệu...", flush=True)
        for chunk in r_grid.iter_content(chunk_size=1024 * 1024):
            if chunk:
                chunks.append(chunk)
                downloaded += len(chunk)
                mb = downloaded / (1024 * 1024)
                if mb >= next_log_mb:
                    print(f"  -> Đã tải {mb:.1f} MB ({time.time() - t0:.1f}s)...", flush=True)
                    next_log_mb += 10

    raw_bytes = b"".join(chunks)
    html = raw_bytes.decode("utf-8", errors="replace")
    size_mb = len(raw_bytes) / (1024 * 1024)
    has_end_html = "</html>" in html[-500:].lower()
    print(
        f"[GridViewer] Tải xong {size_mb:.2f} MB trong {time.time() - t0:.1f}s | Đủ file (</html>): {has_end_html}",
        flush=True,
    )
    return html

def parse_and_filter_rows(html: str) -> list:
    print("=== [BƯỚC 3/4] Lọc dữ liệu VNPT Thốt Nốt & TONGPS > 0 ===")
    t0 = time.time()
    target_lower = FILTER_DON_VI.lower()
    html_lower = html.lower()

    filtered_rows = []
    total_matched = 0
    skipped_tongps = 0
    parse_errors = 0

    pos = 0
    while True:
        pos = html_lower.find(target_lower, pos)
        if pos == -1:
            break

        open_bracket = html.rfind("[", max(0, pos - 10), pos)
        if open_bracket == -1:
            pos += len(target_lower)
            continue

        end_idx = html.find("],[", pos)
        if end_idx == -1:
            end_idx = html.find("]]", pos)
        if end_idx == -1:
            end_idx = html.find("]", pos)
        if end_idx == -1:
            break

        total_matched += 1
        snippet = html[open_bracket : end_idx + 1]

        arr = None
        try:
            arr = json.loads(snippet)
        except json.JSONDecodeError:
            try:
                cleaned = re.sub(r"[\r\n\t]+", " ", snippet)
                arr = json.loads(cleaned)
            except json.JSONDecodeError:
                parse_errors += 1

        if isinstance(arr, list) and len(arr) > COL_TONGPS_INDEX:
            ten_dv = str(arr[COL_DON_VI_INDEX] or "").strip().lower()
            raw_tongps = arr[COL_TONGPS_INDEX]
            try:
                tongps = float(str(raw_tongps).replace(",", "").strip()) if raw_tongps is not None else 0.0
            except ValueError:
                tongps = 0.0

            if ten_dv == target_lower:
                if tongps > 0:
                    clean_row = [
                        "" if v is None else v
                        for v in arr[:NUM_COLUMNS]
                    ]
                    filtered_rows.append(clean_row)
                else:
                    skipped_tongps += 1

        pos = end_idx + 1

    print(
        f"[THỐNG KÊ] Tổng dòng '{FILTER_DON_VI}': {total_matched} | "
        f"Đạt (TONGPS > 0): {len(filtered_rows)} | "
        f"Loại (TONGPS <= 0): {skipped_tongps} | "
        f"Lỗi parse: {parse_errors} | Thời gian lọc: {time.time() - t0:.2f}s"
    )
    return filtered_rows


def norm_id(val) -> str:
    if val is None:
        return ""
    if isinstance(val, float) and val.is_integer():
        return str(int(val))
    s = str(val).strip()
    return s[:-2] if s.endswith(".0") else s


def push_to_google_sheet(rows: list):
    if SYNC_MODE == "sync_tongno":
        print(f"=== [BƯỚC 4/4] So sánh & cập nhật TONGNO (cột X) và TEN_NV_TC (cột AA) cho {len(rows)} dòng ===", flush=True)
        sync_map = {}
        for row in rows:
            if len(row) > COL_TEN_NV_TC_INDEX:
                key = f"{norm_id(row[COL_THANHTOAN_ID_INDEX])}|{norm_id(row[COL_THUEBAO_ID_INDEX])}"
                raw_no = row[COL_TONGNO_INDEX]
                try:
                    val_no = float(str(raw_no).replace(",", "").strip()) if raw_no not in (None, "") else 0.0
                except ValueError:
                    val_no = 0.0
                val_no = int(val_no) if val_no.is_integer() else val_no
                val_nv = str(row[COL_TEN_NV_TC_INDEX] or "").strip()
                sync_map[key] = [val_no, val_nv]

        payload = {
            "secret": GAS_API_SECRET,
            "action": "sync_tongno",
            "syncMap": sync_map,
        }
        resp = requests.post(GAS_WEBAPP_URL, json=payload, timeout=180)
        resp.raise_for_status()
        try:
            res_json = resp.json()
        except ValueError:
            raise RuntimeError(
                f"Apps Script không trả về JSON (HTTP {resp.status_code}). "
                f"Nội dung phản hồi: {resp.text[:500]}"
            )
        if not res_json.get("ok"):
            raise RuntimeError(f"Lỗi cập nhật: {res_json}")
        print(
            f"  -> KẾT QUẢ CẬP NHẬT: "
            f"Đổi TONGNO: {res_json.get('updatedNo')} dòng | "
            f"Đổi NV (cột AA): {res_json.get('updatedNv')} dòng | "
            f"Giữ nguyên: {res_json.get('unchanged')} dòng | "
            f"Không thấy trong báo cáo mới: {res_json.get('notFound')} dòng",
            flush=True,
        )
        return
    # Chế độ full_overwrite (dùng khi sang kỳ hóa đơn mới)
    print(f"=== [BƯỚC 4/4] Ghi đè toàn bộ {len(rows)} dòng (mỗi đợt {CHUNK_SIZE} dòng) ===", flush=True)
    if not rows:
        resp = requests.post(
            GAS_WEBAPP_URL,
            json={"secret": GAS_API_SECRET, "clearFirst": True, "rows": []},
            timeout=120,
        )
        resp.raise_for_status()
        print("Không có dòng nào đạt điều kiện. Đã xóa dữ liệu cũ.", flush=True)
        return

    total_chunks = (len(rows) + CHUNK_SIZE - 1) // CHUNK_SIZE
    for i in range(0, len(rows), CHUNK_SIZE):
        chunk = rows[i : i + CHUNK_SIZE]
        chunk_idx = i // CHUNK_SIZE + 1
        payload = {
            "secret": GAS_API_SECRET,
            "clearFirst": (i == 0),
            "rows": chunk,
        }
        resp = requests.post(GAS_WEBAPP_URL, json=payload, timeout=180)
        resp.raise_for_status()
        res_json = resp.json()
        if not res_json.get("ok"):
            raise RuntimeError(f"Lỗi ghi đợt {chunk_idx}/{total_chunks}: {res_json}")
        print(
            f"  -> Đợt {chunk_idx}/{total_chunks}: đã ghi {res_json.get('written')} dòng "
            f"(Tổng hiện tại trên Sheet: {res_json.get('totalRowsNow')})",
            flush=True,
        )

def main():
    token = get_onebss_token()
    html = download_gridviewer_html(token)
    rows = parse_and_filter_rows(html)
    push_to_google_sheet(rows)
    print("=== HOÀN TẤT TOÀN BỘ QUY TRÌNH ===")


if __name__ == "__main__":
    main()
