import os
import re
import time
import html
import requests

# ================= CẤU HÌNH TỪ GITHUB SECRETS / ENV =================
GAS_WEBAPP_URL = os.environ.get("GAS_WEBAPP_URL", "").strip()
GAS_API_SECRET = os.environ.get("GAS_API_SECRET", "").strip()
TELEGRAM_BOT_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
TELEGRAM_CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID", "").strip()

VKYHOADON = os.environ.get("VKYHOADON", "20261101").strip()
VKYHOADON_HT = os.environ.get("VKYHOADON_HT", "20261101").strip()
SYNC_MODE = os.environ.get("SYNC_MODE", "sync_tongno").strip()

# Cấu hình cố định của báo cáo 42463 (VNPT Cần Thơ)
BAOCAO_ID = "42463"
VPHANVUNG_ID = "13"
VPHANVUNG_TEXT = "Tp Cần Thơ"

# Vị trí cột (0-based) trong báo cáo 42463
COL_THANHTOAN_ID_INDEX = 1   # Cột B
COL_TONGPS_INDEX = 10        # Cột K
COL_THUEBAO_ID_INDEX = 20    # Cột U
COL_TONGNO_INDEX = 23        # Cột X
COL_TEN_NV_TC_INDEX = 26     # Cột AA

CHUNK_SIZE = 2000


def norm_id(val) -> str:
    if val is None:
        return ""
    s = str(val).strip()
    if s.endswith(".0"):
        s = s[:-2]
    return s


def format_ky_text(ky: str) -> str:
    """Chuyển '20261101' -> '11/2026 - Chu ky 01'."""
    s = str(ky).strip()
    if len(s) >= 8 and s[:8].isdigit():
        return f"{s[4:6]}/{s[:4]} - Chu ky {s[6:8]}"
    return s


def send_telegram_alert(error_msg: str, max_retries: int = 3):
    if not TELEGRAM_BOT_TOKEN or not TELEGRAM_CHAT_ID:
        print(
            f"[Telegram] Bỏ qua gửi cảnh báo do thiếu secret "
            f"(TOKEN={'có' if TELEGRAM_BOT_TOKEN else 'TRỐNG'}, "
            f"CHAT_ID={'có' if TELEGRAM_CHAT_ID else 'TRỐNG'}).",
            flush=True,
        )
        return

    repo = os.environ.get("GITHUB_REPOSITORY", "")
    run_id = os.environ.get("GITHUB_RUN_ID", "")
    run_url = f"https://github.com/{repo}/actions/runs/{run_id}" if (repo and run_id) else ""

    safe_err = re.sub(r"token=[^&\s\"']+", "token=***", str(error_msg))
    text = (
        f"🚨 <b>LỖI ĐỒNG BỘ CƯỚC ONEBSS ({BAOCAO_ID})</b>\n"
        f"• Chế độ: <code>{SYNC_MODE}</code> | Kỳ: <code>{VKYHOADON}</code>\n"
        f"• Chi tiết lỗi:\n<pre>{html.escape(safe_err[:1500])}</pre>"
    )
    if run_url:
        text += f"\n🔗 <a href='{run_url}'>Xem chi tiết log trên GitHub Actions</a>"

    url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage"
    payload = {
        "chat_id": TELEGRAM_CHAT_ID,
        "text": text,
        "parse_mode": "HTML",
        "disable_web_page_preview": True,
    }

    for attempt in range(1, max_retries + 1):
        try:
            r = requests.post(url, json=payload, timeout=15)
            if r.status_code == 200:
                print("[Telegram] Đã gửi cảnh báo lỗi thành công.", flush=True)
                return
            print(f"[Telegram] Lần {attempt}/{max_retries} thất bại (HTTP {r.status_code}): {r.text[:300]}", flush=True)
        except requests.RequestException as ex:
            print(f"[Telegram] Lần {attempt}/{max_retries} lỗi kết nối: {ex}", flush=True)
        if attempt < max_retries:
            time.sleep(2 * attempt)


def get_onebss_token(max_retries: int = 2) -> str:
    last_err = "Không rõ lỗi"
    for attempt in range(1, max_retries + 1):
        print(f"=== [BƯỚC 1/4] Gọi Apps Script đăng nhập OneBSS & lấy OTP (Lần {attempt}/{max_retries}) ===", flush=True)
        t0 = time.time()
        resp = requests.get(
            GAS_WEBAPP_URL,
            params={"action": "get_token", "secret": GAS_API_SECRET},
            timeout=300,
        )
        resp.raise_for_status()
        try:
            data = resp.json()
        except ValueError:
            raise RuntimeError(f"Apps Script get_token không trả về JSON: {resp.text[:400]}")

        if data.get("ok") and data.get("token"):
            print(f"Đã lấy Access Token thành công trong {time.time() - t0:.1f}s.", flush=True)
            return data["token"]

        last_err = data.get("error", "Không rõ lỗi")
        print(f"Cảnh báo lần {attempt}: {last_err}", flush=True)
        if attempt < max_retries:
            print("Đợi 60 giây rồi thử xin lại OTP mới...", flush=True)
            time.sleep(60)

    raise RuntimeError(f"Không lấy được token từ Apps Script sau {max_retries} lần thử. Lỗi cuối: {last_err}")


def download_report_42463(token: str, max_retries: int = 2) -> str:
    ua = (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/136.0.7103.48 Safari/537.36"
    )
    init_url = f"https://report-onebss.vnpt.vn/?baocao_id={BAOCAO_ID}&token={token}"
    grid_url = "https://report-onebss.vnpt.vn/GridViewer.aspx"
    params = {
        "baocao_id": BAOCAO_ID,
        "vphanvung_id": VPHANVUNG_ID,
        "vphanvung_id_text": VPHANVUNG_TEXT,
        "vkyhoadon": VKYHOADON,
        "vkyhoadon_text": format_ky_text(VKYHOADON),
        "vkyhoadon_ht": VKYHOADON_HT,
        "vkyhoadon_ht_text": format_ky_text(VKYHOADON_HT),
    }

    for attempt in range(1, max_retries + 1):
        try:
            print(
                f"=== [BƯỚC 2/4] Tải trọn vẹn báo cáo {BAOCAO_ID} từ GridViewer.aspx "
                f"(Lần {attempt}/{max_retries}) ===",
                flush=True,
            )
            session = requests.Session()
            session.headers.update({"User-Agent": ua})

            print("Đang kết nối khởi tạo phiên (Init Session)...", flush=True)
            r_init = session.get(init_url, timeout=(30, 60))
            if r_init.status_code != 200:
                raise RuntimeError(f"Init Session thất bại (HTTP {r_init.status_code}).")
            cookie_names = [c.name for c in session.cookies]
            print(f"[Init Session] HTTP {r_init.status_code} | Cookies: {cookie_names}", flush=True)

            if "ASP.NET_SessionId" not in cookie_names:
                raise RuntimeError(
                    f"Init Session không trả về cookie ASP.NET_SessionId (Cookies hiện có: {cookie_names})."
                )

            print("Đang gửi yêu cầu tải GridViewer.aspx (chờ server xuất dữ liệu, tối đa 10 phút)...", flush=True)
            t0 = time.time()
            chunks = []
            downloaded = 0
            next_log_mb = 10

            with session.get(grid_url, params=params, stream=True, timeout=(30, 600)) as r:
                r.raise_for_status()
                print(
                    f"[GridViewer] Server đã phản hồi HTTP {r.status_code} sau {time.time() - t0:.1f}s. "
                    f"Bắt đầu tải dữ liệu...",
                    flush=True,
                )
                for chunk in r.iter_content(chunk_size=1024 * 256):
                    if chunk:
                        chunks.append(chunk)
                        downloaded += len(chunk)
                        mb = downloaded / (1024 * 1024)
                        if mb >= next_log_mb:
                            print(f"  -> Đã tải {next_log_mb:.1f} MB ({time.time() - t0:.1f}s)...", flush=True)
                            next_log_mb += 10

            raw_bytes = b"".join(chunks)
            text = raw_bytes.decode("utf-8", errors="replace")
            has_end = "</html>" in text[-5000:].lower()
            total_mb = len(raw_bytes) / (1024 * 1024)
            print(
                f"[GridViewer] Tải xong {total_mb:.2f} MB trong {time.time() - t0:.1f}s | "
                f"Đủ file (</html>): {has_end}",
                flush=True,
            )

            if not has_end or total_mb < 1.0:
                snippet = re.sub(r"\s+", " ", text[:300]).strip()
                raise RuntimeError(
                    f"File báo cáo {BAOCAO_ID} tải về không đầy đủ "
                    f"({total_mb:.2f} MB, has_end={has_end}). Trích đầu file: {snippet}"
                )

            return text

        except (requests.exceptions.ReadTimeout, requests.exceptions.ConnectionError) as e:
            print(f"Cảnh báo lần {attempt}: Lỗi mạng/timeout khi tải report-onebss ({e})", flush=True)
            if attempt < max_retries:
                print("Đợi 15 giây rồi thử tải lại...", flush=True)
                time.sleep(15)
            else:
                raise


def parse_and_filter(html_text: str) -> list:
    print("=== [BƯỚC 3/4] Lọc dữ liệu VNPT Thốt Nốt & TONGPS > 0 ===", flush=True)
    t0 = time.time()
    tr_pattern = re.compile(r"<tr[^>]*>(.*?)</tr>", re.IGNORECASE | re.DOTALL)
    td_pattern = re.compile(r"<td[^>]*>(.*?)</td>", re.IGNORECASE | re.DOTALL)
    tag_strip = re.compile(r"<[^>]+>")

    total_thotnot = 0
    passed_rows = []
    skipped_zero = 0
    parse_err = 0

    for tr_match in tr_pattern.finditer(html_text):
        tr_html = tr_match.group(1)
        if "VNPT Thốt Nốt" not in tr_html:
            continue
        total_thotnot += 1

        cells = [
            html.unescape(tag_strip.sub("", td)).strip()
            for td in td_pattern.findall(tr_html)
        ]
        if len(cells) <= COL_TEN_NV_TC_INDEX:
            parse_err += 1
            continue

        try:
            tongps_str = cells[COL_TONGPS_INDEX].replace(",", "").strip()
            tongps_val = float(tongps_str) if tongps_str else 0.0
        except ValueError:
            parse_err += 1
            continue

        if tongps_val > 0:
            passed_rows.append(cells)
        else:
            skipped_zero += 1

    print(
        f"[THỐNG KÊ] Tổng dòng 'VNPT Thốt Nốt': {total_thotnot} | "
        f"Đạt (TONGPS > 0): {len(passed_rows)} | Loại (TONGPS <= 0): {skipped_zero} | "
        f"Lỗi parse: {parse_err} | Thời gian lọc: {time.time() - t0:.2f}s",
        flush=True,
    )

    if not passed_rows:
        raise RuntimeError("Không lọc được dòng dữ liệu nào của VNPT Thốt Nốt có TONGPS > 0.")

    return passed_rows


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

    # --- CHẾ ĐỘ FULL OVERWRITE (ĐẦU KỲ CƯỚC MỚI) ---
    print(f"=== [BƯỚC 4/4] Ghi đè toàn bộ {len(rows)} dòng vào Google Sheet ===", flush=True)
    for i in range(0, len(rows), CHUNK_SIZE):
        chunk = rows[i : i + CHUNK_SIZE]
        payload = {
            "secret": GAS_API_SECRET,
            "action": "full_overwrite",
            "clearFirst": (i == 0),
            "rows": chunk,
        }
        resp = requests.post(GAS_WEBAPP_URL, json=payload, timeout=180)
        resp.raise_for_status()
        try:
            res_json = resp.json()
        except ValueError:
            raise RuntimeError(f"Apps Script lỗi chunk {i}: {resp.text[:400]}")
        if not res_json.get("ok"):
            raise RuntimeError(f"Lỗi ghi chunk {i}: {res_json}")
        print(f"  -> Đã ghi {min(i + CHUNK_SIZE, len(rows))}/{len(rows)} dòng...", flush=True)


def main():
    if not GAS_WEBAPP_URL or not GAS_API_SECRET:
        raise RuntimeError("Thiếu biến môi trường GAS_WEBAPP_URL hoặc GAS_API_SECRET.")
    token = get_onebss_token()
    html_text = download_report_42463(token)
    rows = parse_and_filter(html_text)
    push_to_google_sheet(rows)
    print("=== HOÀN TẤT TOÀN BỘ QUY TRÌNH ===", flush=True)


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        send_telegram_alert(str(e))
        raise
