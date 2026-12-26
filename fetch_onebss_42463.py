import os
import re
import time
import html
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


def norm_text(s: str) -> str:
    """Chuẩn hóa bỏ dấu, bỏ khoảng trắng thừa/NBSP, chuyển chữ thường để so khớp an toàn."""
    s = unicodedata.normalize("NFD", s)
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
                content_type = r.headers.get("Content-Type", "")
                content_encoding = r.headers.get("Content-Encoding", "")
                content_length = r.headers.get("Content-Length", "")
                print(
                    f"[GridViewer] HTTP {r.status_code} sau {time.time() - t0:.1f}s | "
                    f"Content-Type: {content_type} | Content-Encoding: {content_encoding} | "
                    f"Content-Length: {content_length} | URL: {mask_sensitive(r.url)}",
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


def print_diagnostics(html_text: str, total_tr: int, sample_trs: list, sample_col0: list):
    print("=== [CHẨN ĐOÁN CẤU TRÚC FILE HTML TẢI VỀ] ===", flush=True)
    low = html_text.lower()
    keywords = [
        "<tr", "</tr>", "<td", "</td>", "<script", "&lt;tr",
        "__viewstate", "vnpt", "thốt", "thot", "&#7889;", "&#7888;",
        "&#x1ed1;", "&ocirc;", "cần thơ", "can tho", "tongps", "ten_nv_tc",
    ]
    counts = {k: low.count(k) for k in keywords}
    print(f"• Độ dài HTML: {len(html_text):,} ký tự | Số <tr>...</tr> khớp regex: {total_tr}", flush=True)
    print(f"• Tần suất từ khóa: {counts}", flush=True)

    head_snip = mask_sensitive(re.sub(r"\s+", " ", html_text[:500]).strip())
    tail_snip = mask_sensitive(re.sub(r"\s+", " ", html_text[-500:]).strip())
    print(f"• 500 ký tự đầu: {head_snip}", flush=True)
    print(f"• 500 ký tự cuối: {tail_snip}", flush=True)

    for probe in ["thốt", "thot", "&#7889;", "&#7888;", "&#x1ed1;", "tongps", "ten_nv_tc"]:
        idx = low.find(probe)
        if idx != -1:
            start = max(0, idx - 120)
            end = min(len(html_text), idx + 220)
            around = mask_sensitive(re.sub(r"\s+", " ", html_text[start:end]).strip())
            print(f"• Vị trí đầu tiên '{probe}' (@{idx}): {around}", flush=True)

    if sample_trs:
        for i, s in enumerate(sample_trs, 1):
            print(f"• Mẫu <tr> #{i}: {mask_sensitive(s[:260])}", flush=True)
    if sample_col0:
        print(f"• Mẫu giá trị cột 0 (tối đa 15 đơn vị): {sample_col0}", flush=True)
    print("=== [HẾT CHẨN ĐOÁN] ===", flush=True)


def parse_and_filter(html_text: str) -> list:
    print("=== [BƯỚC 3/4] Lọc dữ liệu VNPT Thốt Nốt & TONGPS > 0 ===", flush=True)
    t0 = time.time()
    tr_pattern = re.compile(r"<tr[^>]*>(.*?)</tr>", re.IGNORECASE | re.DOTALL)
    td_pattern = re.compile(r"<td[^>]*>(.*?)</td>", re.IGNORECASE | re.DOTALL)
    tag_strip = re.compile(r"<[^>]+>")

    total_tr = 0
    total_thotnot = 0
    passed_rows = []
    skipped_zero = 0
    parse_err = 0

    sample_trs = []
    sample_col0_seen = set()
    sample_col0 = []

    for tr_match in tr_pattern.finditer(html_text):
        total_tr += 1
        tr_html = tr_match.group(1)

        if len(sample_trs) < 3:
            sample_trs.append(re.sub(r"\s+", " ", html.unescape(tag_strip.sub(" ", tr_html))).strip())

        tr_low = tr_html.lower()
        maybe_thotnot = (
            "thốt" in tr_low
            or "thot" in tr_low
            or "o\u0302" in tr_low
            or "&#7889;" in tr_low
            or "&#7888;" in tr_low
            or "&#x1ed1;" in tr_low
            or "&#x1ed0;" in tr_low
            or "&ocirc;" in tr_low
        )
        if not maybe_thotnot:
            if len(sample_col0) < 15 and total_tr <= 5000:
                tds = td_pattern.findall(tr_html)
                if len(tds) > COL_TEN_NV_TC_INDEX:
                    c0 = html.unescape(tag_strip.sub("", tds[0])).replace("\xa0", " ").strip()
                    if c0 and c0 not in sample_col0_seen:
                        sample_col0_seen.add(c0)
                        sample_col0.append(c0)
            continue

        row_norm = norm_text(html.unescape(tag_strip.sub(" ", tr_html)))
        if "vnpt thot not" not in row_norm:
            continue
        total_thotnot += 1

        cells = [
            html.unescape(tag_strip.sub("", td)).replace("\xa0", " ").strip()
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
        f"[THỐNG KÊ] Tổng <tr>: {total_tr} | Tổng dòng 'VNPT Thốt Nốt': {total_thotnot} | "
        f"Đạt (TONGPS > 0): {len(passed_rows)} | Loại (TONGPS <= 0): {skipped_zero} | "
        f"Lỗi parse: {parse_err} | Thời gian lọc: {time.time() - t0:.2f}s",
        flush=True,
    )

    if not passed_rows:
        print_diagnostics(html_text, total_tr, sample_trs, sample_col0)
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
    main()
