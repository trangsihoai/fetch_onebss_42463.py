import os
import re
import json
import time
import unicodedata
import requests

# ================= CẤU HÌNH TỪ GITHUB SECRETS / ENV =================
GAS_WEBAPP_URL = os.environ.get("GAS_WEBAPP_URL", "").strip()
GAS_API_SECRET = os.environ.get("GAS_API_SECRET", "").strip()

VKYHOADON = os.environ.get("VKYHOADON", "20261101").strip()
VKYHOADON_HT = os.environ.get("VKYHOADON_HT", "20261101").strip()
SYNC_MODE = os.environ.get("SYNC_MODE", "sync_tongno").strip()

# Cấu hình cố định của báo cáo 42463 (VNPT Cần Thơ)
BAOCAO_ID = "42463"
VPHANVUNG_ID = "13"
VPHANVUNG_TEXT = "Tp Cần Thơ"

# Vị trí cột (0-based) trong báo cáo 42463
COL_DONVI_INDEX = 0          # Cột A (Đơn vị: 'VNPT Thốt Nốt')
COL_THANHTOAN_ID_INDEX = 1   # Cột B (THANHTOAN_ID)
COL_TONGPS_INDEX = 10        # Cột K (TONGPS)
COL_THUEBAO_ID_INDEX = 20    # Cột U (THUEBAO_ID)
COL_TONGNO_INDEX = 23        # Cột X (TONGNO)
COL_TEN_NV_TC_INDEX = 26     # Cột AA (TEN_NV_TC)

CHUNK_SIZE = 2000


def norm_id(val) -> str:
    if val is None:
        return ""
    if isinstance(val, bool):
        return str(val)
    if isinstance(val, int):
        return str(val)
    if isinstance(val, float):
        return str(int(val)) if val.is_integer() else str(val)
    s = str(val).strip()
    if s.endswith(".0") and s[:-2].lstrip("-").isdigit():
        s = s[:-2]
    return s


def norm_text(s) -> str:
    """Chuẩn hóa bỏ dấu, bỏ khoảng trắng thừa/NBSP, chuyển chữ thường để so khớp an toàn."""
    if s is None:
        return ""
    s = unicodedata.normalize("NFD", str(s))
    s = "".join(ch for ch in s if unicodedata.category(ch) != "Mn")
    s = s.replace("đ", "d").replace("Đ", "D")
    return re.sub(r"\s+", " ", s).strip().lower()


def mask_sensitive(text: str) -> str:
    s = re.sub(r"token=[^&\s\"']+", "token=***", str(text), flags=re.IGNORECASE)
    s = re.sub(r"eyJ[A-Za-z0-9_\-]+\.[A-Za-z0-9_\-]+\.[A-Za-z0-9_\-]+", "***JWT***", s)
    return s


def decode_html_bytes(raw_bytes: bytes, content_type: str) -> tuple[str, str]:
    candidates = []
    if content_type:
        m = re.search(r"charset=([^\s;\"']+)", content_type, re.IGNORECASE)
        if m:
            candidates.append(m.group(1).strip().lower())

    head_latin = raw_bytes[:4096].decode("latin-1", errors="ignore")
    m_meta = re.search(r"<meta[^>]+charset=[\"']?([^\s\"'/>;]+)", head_latin, re.IGNORECASE)
    if m_meta:
        candidates.append(m_meta.group(1).strip().lower())

    if raw_bytes.startswith(b"\xef\xbb\xbf"):
        candidates.insert(0, "utf-8-sig")
    elif raw_bytes.startswith((b"\xff\xfe", b"\xfe\xff")):
        candidates.insert(0, "utf-16")

    for enc in candidates:
        try:
            return raw_bytes.decode(enc), enc
        except (LookupError, UnicodeDecodeError):
            continue

    try:
        return raw_bytes.decode("utf-8"), "utf-8"
    except UnicodeDecodeError:
        try:
            return raw_bytes.decode("windows-1258"), "windows-1258"
        except UnicodeDecodeError:
            return raw_bytes.decode("utf-8", errors="replace"), "utf-8(replace)"


def format_ky_text(ky: str) -> str:
    """Chuyển '20261101' -> '11/2026 - Chu ky 01'."""
    s = str(ky).strip()
    if len(s) >= 8 and s[:8].isdigit():
        return f"{s[4:6]}/{s[:4]} - Chu ky {s[6:8]}"
    return s


def get_onebss_token(max_retries: int = 2) -> str:
    last_err = "Không rõ lỗi"
    for attempt in range(1, max_retries + 1):
        print(f"=== [BƯỚC 1/4] Gọi Apps Script đăng nhập OneBSS & lấy OTP (Lần {attempt}/{max_retries}) ===", flush=True)
        t0 = time.time()
        resp = requests.get(
            GAS_WEBAPP_URL,
            params={"action": "get_token", "secret": GAS_API_SECRET},
            timeout=180,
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
                content_type = r.headers.get("Content-Type", "")
                print(
                    f"[GridViewer] HTTP {r.status_code} sau {time.time() - t0:.1f}s | "
                    f"Content-Type: {content_type} | Content-Length: {r.headers.get('Content-Length', '')}",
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
            text, used_enc = decode_html_bytes(raw_bytes, content_type)
            has_end = "</html>" in text[-5000:].lower()
            total_mb = len(raw_bytes) / (1024 * 1024)
            print(
                f"[GridViewer] Tải xong {total_mb:.2f} MB trong {time.time() - t0:.1f}s | "
                f"Encoding: {used_enc} | Đủ file (</html>): {has_end}",
                flush=True,
            )

            if not has_end or total_mb < 1.0:
                snippet = mask_sensitive(re.sub(r"\s+", " ", text[:300]).strip())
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


def extract_extjs_columns(html_text: str) -> list[str]:
    """Lấy danh sách tên cột (dataIndex) từ phần khai báo lưới ExtJS ở đầu file."""
    head = html_text[:300000]
    cols = re.findall(r"dataIndex\s*:\s*['\"]([^'\"]+)['\"]", head)
    if cols:
        return cols
    m_fields = re.search(r"\bfields\s*:\s*\[([^\]]+)\]", head)
    if m_fields:
        return re.findall(r"['\"]([^'\"]+)['\"]", m_fields.group(1))
    return []


def locate_data_array_starts(html_text: str) -> list[int]:
    """Tìm vị trí ký tự '[' mở đầu mảng 2 chiều chứa dữ liệu báo cáo trong ExtJS."""
    candidates = []
    seen = set()

    def add(idx: int):
        if idx >= 0 and idx not in seen:
            seen.add(idx)
            candidates.append(idx)

    # Ưu tiên quét 500 KB đầu (nhanh tức thì), nếu không có mới quét toàn bộ
    for scope in (html_text[:500000], html_text):
        for m in re.finditer(r"(?:\bdata\s*:|=|\bloadData\s*\()\s*(\[\s*\[)", scope, re.IGNORECASE):
            add(m.start(1))
        for m in re.finditer(r"\[\s*\[\s*(?:\"|null|-?\d)", scope):
            add(m.start(0))
        if candidates:
            break

    return candidates


def iter_rows_from_2d_array(html_text: str, start_idx: int):
    """Đọc luồng từng dòng [...] bằng JSONDecoder.raw_decode để tiết kiệm RAM."""
    n = len(html_text)
    i = start_idx + 1  # bỏ qua '[' ngoài cùng
    decoder = json.JSONDecoder(strict=False)
    ws = " \t\r\n,"
    while i < n:
        ch = html_text[i]
        if ch in ws:
            i += 1
            continue
        if ch == "]":
            break
        if ch == "[":
            row, end_i = decoder.raw_decode(html_text, i)
            yield row
            i = end_i
        else:
            snippet = mask_sensitive(re.sub(r"\s+", " ", html_text[i : i + 120]))
            raise ValueError(f"Ký tự không mong đợi khi đọc mảng dữ liệu @{i}: {snippet}")


def parse_to_float(val) -> float:
    if val is None or val == "":
        return 0.0
    if isinstance(val, (int, float)) and not isinstance(val, bool):
        return float(val)
    s = str(val).replace(",", "").strip()
    return float(s) if s else 0.0


def parse_and_filter(html_text: str) -> list:
    print("=== [BƯỚC 3/4] Đọc mảng dữ liệu ExtJS & lọc VNPT Thốt Nốt (TONGPS > 0) ===", flush=True)
    t0 = time.time()

    col_names = extract_extjs_columns(html_text)
    if col_names:
        mapped = ", ".join(f"{idx}:{name}" for idx, name in enumerate(col_names))
        print(f"[Cấu trúc cột] Tìm thấy {len(col_names)} cột dataIndex: {mapped}", flush=True)
        for label, idx in [
            ("THANHTOAN_ID", COL_THANHTOAN_ID_INDEX),
            ("TONGPS", COL_TONGPS_INDEX),
            ("THUEBAO_ID", COL_THUEBAO_ID_INDEX),
            ("TONGNO", COL_TONGNO_INDEX),
            ("TEN_NV_TC", COL_TEN_NV_TC_INDEX),
        ]:
            if idx < len(col_names):
                actual = col_names[idx]
                if label.lower() not in actual.lower():
                    print(
                        f"  [Cảnh báo cột] Vị trí {idx} trên báo cáo là '{actual}' (cấu hình đang dùng cho {label}).",
                        flush=True,
                    )

    candidates = locate_data_array_starts(html_text)
    decoder = json.JSONDecoder(strict=False)
    selected_start = -1
    first_row = None

    for start_idx in candidates:
        j = start_idx + 1
        while j < len(html_text) and html_text[j] in " \t\r\n":
            j += 1
        if j >= len(html_text) or html_text[j] != "[":
            continue
        try:
            peek_row, _ = decoder.raw_decode(html_text, j)
        except json.JSONDecodeError:
            continue
        if isinstance(peek_row, list) and len(peek_row) > COL_TEN_NV_TC_INDEX:
            selected_start = start_idx
            first_row = peek_row
            break

    if selected_start == -1:
        snippet_idx = html_text.find("storeBAOCAO")
        around = ""
        if snippet_idx != -1:
            around = mask_sensitive(re.sub(r"\s+", " ", html_text[max(0, snippet_idx - 100) : snippet_idx + 300]))
        raise RuntimeError(
            f"Không tìm thấy mảng dữ liệu 2 chiều hợp lệ (> {COL_TEN_NV_TC_INDEX} cột) trong HTML. "
            f"Ứng viên đã kiểm tra: {candidates[:10]} | Quanh 'storeBAOCAO': {around}"
        )

    print(
        f"[ExtJS Store] Đã định vị mảng dữ liệu tại @{selected_start} ({len(first_row)} cột/dòng). Đang lọc...",
        flush=True,
    )

    total_rows = 0
    total_thotnot = 0
    passed_rows = []
    skipped_zero = 0
    parse_err = 0
    sample_units = set()
    non_null_tongno = 0

    for row in iter_rows_from_2d_array(html_text, selected_start):
        total_rows += 1
        if not isinstance(row, list) or len(row) <= COL_TEN_NV_TC_INDEX:
            parse_err += 1
            continue

        unit_raw = "" if row[COL_DONVI_INDEX] is None else str(row[COL_DONVI_INDEX]).strip()
        if len(sample_units) < 20 and unit_raw:
            sample_units.add(unit_raw)

        # Chỉ lọc chính xác theo cột 0 (Đơn vị), tránh dính địa chỉ có chữ "Thốt Lốt"/"Thốt Nốt"
        if norm_text(unit_raw) != "vnpt thot not":
            continue
        total_thotnot += 1

        try:
            tongps_val = parse_to_float(row[COL_TONGPS_INDEX])
        except (ValueError, TypeError):
            parse_err += 1
            continue

        if tongps_val > 0:
            if row[COL_TONGNO_INDEX] not in (None, ""):
                non_null_tongno += 1
            passed_rows.append(["" if v is None else v for v in row])
        else:
            skipped_zero += 1

    print(
        f"[THỐNG KÊ] Tổng dòng báo cáo: {total_rows} | Tổng dòng 'VNPT Thốt Nốt': {total_thotnot} | "
        f"Đạt (TONGPS > 0): {len(passed_rows)} (có TONGNO khác trống: {non_null_tongno}) | "
        f"Loại (TONGPS <= 0): {skipped_zero} | Lỗi parse: {parse_err} | "
        f"Thời gian lọc: {time.time() - t0:.2f}s",
        flush=True,
    )

    if not passed_rows:
        print(f"• Các đơn vị tìm thấy ở cột 0 (tối đa 20): {sorted(sample_units)}", flush=True)
        raise RuntimeError("Không lọc được dòng dữ liệu nào của VNPT Thốt Nốt có TONGPS > 0.")

    sample_row = passed_rows[0]
    print(
        f"• Mẫu dòng đạt đầu tiên: Đơn vị='{sample_row[COL_DONVI_INDEX]}' | "
        f"THANHTOAN_ID={norm_id(sample_row[COL_THANHTOAN_ID_INDEX])} | "
        f"TONGPS={sample_row[COL_TONGPS_INDEX]} | "
        f"THUEBAO_ID={norm_id(sample_row[COL_THUEBAO_ID_INDEX])} | "
        f"TONGNO={sample_row[COL_TONGNO_INDEX]!r} | "
        f"TEN_NV_TC={sample_row[COL_TEN_NV_TC_INDEX]!r}",
        flush=True,
    )
    return passed_rows


def push_to_google_sheet(rows: list):
    if SYNC_MODE == "sync_tongno":
        print(f"=== [BƯỚC 4/4] So sánh & cập nhật TONGNO (cột X) và TEN_NV_TC (cột AA) cho {len(rows)} dòng ===", flush=True)
        sync_map = {}
        for row in rows:
            if len(row) > COL_TEN_NV_TC_INDEX:
                key = f"{norm_id(row[COL_THANHTOAN_ID_INDEX])}|{norm_id(row[COL_THUEBAO_ID_INDEX])}"
                try:
                    val_no = parse_to_float(row[COL_TONGNO_INDEX])
                except (ValueError, TypeError):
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
        max_cols = max(len(r) for r in chunk)
        norm_chunk = [r + [""] * (max_cols - len(r)) for r in chunk]
        payload = {
            "secret": GAS_API_SECRET,
            "action": "full_overwrite",
            "clearFirst": (i == 0),
            "rows": norm_chunk,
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
    main()
