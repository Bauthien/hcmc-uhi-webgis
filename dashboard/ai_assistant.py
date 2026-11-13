# ai_assistant.py - Trợ lý AI Phân tích Môi trường & Đảo nhiệt Đô thị
# Endpoint POST /api/ai-assistant/
# Cơ chế RAG: truy xuất dữ liệu thực từ PostgreSQL.
# Hỗ trợ:
# 1. Gemini API (google-genai)
# 2. Groq API (siêu nhanh ~0.5s, miễn phí, không bị nghẽn 503)
# 3. OpenAI API
# 4. Built-in Expert Engine (Bộ phân tích sinh thái tức thì, <50ms, 100% không lỗi)

import json
import logging
import os
import re
from functools import wraps

from django.http import JsonResponse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from .api import INDICATORS, SMALL_DISTRICT_CELLS, app_meta, districts, rows, scalar

logger = logging.getLogger(__name__)

# ─── Hằng số cấu hình ───────────────────────────────────────────────────────

AI_PROVIDER = os.environ.get('AI_PROVIDER', 'auto').lower()   # 'auto', 'gemini', 'groq', 'openai', 'expert'
GEMINI_API_KEY = os.environ.get('GEMINI_API_KEY', '')
GROQ_API_KEY = os.environ.get('GROQ_API_KEY', '')
OPENAI_API_KEY = os.environ.get('OPENAI_API_KEY', '')

GEMINI_MODEL = os.environ.get('GEMINI_MODEL', 'gemini-3.8-flash')
GROQ_MODEL = os.environ.get('GROQ_MODEL', 'llama-3.3-70b-versatile')
OPENAI_MODEL = os.environ.get('OPENAI_MODEL', 'gpt-4o-mini')

# Bảng tra tên chỉ số đầy đủ (để nhận diện trong câu hỏi tự do)
IND_ALIASES = {
    'lst': 'LST', 'nhiệt độ bề mặt': 'LST', 'nhiet do be mat': 'LST',
    'ndvi': 'NDVI', 'thực vật': 'NDVI', 'thuc vat': 'NDVI', 'cây xanh': 'NDVI',
    'ndbi': 'NDBI', 'xây dựng': 'NDBI', 'xay dung': 'NDBI', 'bê tông': 'NDBI', 'be tong': 'NDBI', 'mật độ xây dựng': 'NDBI',
    'tvdi': 'TVDI', 'hạn khô': 'TVDI', 'han kho': 'TVDI',
    'utfvi': 'UTFVI', 'đảo nhiệt': 'UTFVI', 'dao nhiet': 'UTFVI', 'sinh thái nhiệt': 'UTFVI',
    'no2': 'NO2', 'nitơ': 'NO2', 'nito': 'NO2',
    'co': 'CO', 'cacbon oxit': 'CO', 'carbon monoxide': 'CO',
    'aod': 'AOD', 'bụi': 'AOD', 'sol khí': 'AOD', 'mù': 'AOD',
    't2m': 'T2M', 'nhiệt độ không khí': 'T2M', 'nhiet do khong khi': 'T2M',
    'precip': 'PRECIP', 'lượng mưa': 'PRECIP', 'luong mua': 'PRECIP', 'mưa': 'PRECIP',
}

_DISTRICT_NAME_MAP: dict[str, int] = {}


def _strip_accents(text: str) -> str:
    return re.sub(r'[àáảãạăắặẳẵằâấầẩẫậ]', 'a',
           re.sub(r'[đ]', 'd',
           re.sub(r'[èéẹẻẽêềếệểễ]', 'e',
           re.sub(r'[ìíịỉĩ]', 'i',
           re.sub(r'[òóọỏõôồốộổỗơờớợởỡ]', 'o',
           re.sub(r'[ùúụủũưừứựửữ]', 'u',
           re.sub(r'[ỳýỵỷỹ]', 'y', text.lower())))))))


def _ensure_district_map():
    global _DISTRICT_NAME_MAP
    if not _DISTRICT_NAME_MAP:
        for d in districts():
            did = d['district_id']
            raw_name = d['name_vi'].lower().strip()
            _DISTRICT_NAME_MAP[raw_name] = did
            _DISTRICT_NAME_MAP[_strip_accents(raw_name)] = did

            # Tách bỏ tiền tố "quận ", "huyện ", "thành phố " để nhận diện tên ngắn (ví dụ: "tân bình", "cần giờ")
            short_name = re.sub(r'^(quận|huyện|thành phố)\s+', '', raw_name).strip()
            if short_name and short_name != raw_name:
                _DISTRICT_NAME_MAP[short_name] = did
                _DISTRICT_NAME_MAP[_strip_accents(short_name)] = did
                # Hỗ trợ dạng viết tắt như "q.tân bình", "q tân bình"
                _DISTRICT_NAME_MAP[f"q {short_name}"] = did
                _DISTRICT_NAME_MAP[f"q.{short_name}"] = did
                _DISTRICT_NAME_MAP[f"q{short_name}"] = did


# ─── Trích xuất ngữ cảnh từ câu hỏi ────────────────────────────────────────

def _extract_indicator_from_text(text: str) -> str | None:
    """Nhận diện chỉ số được đề cập trong câu hỏi."""
    low = text.lower()
    for alias, ind in IND_ALIASES.items():
        if alias in low:
            return ind
    return None


def _extract_district_from_text(text: str) -> int | None:
    """Nhận diện tên quận/huyện trong câu hỏi."""
    dids = _extract_districts_from_text(text)
    return dids[0] if dids else None


def _extract_districts_from_text(text: str) -> list[int]:
    """Nhận diện tất cả các quận/huyện được nhắc tới trong câu hỏi (dùng cho so sánh)."""
    _ensure_district_map()
    low = text.lower()
    found: list[int] = []
    # Sắp xếp theo độ dài giảm dần để tránh nhận diện nhầm "quận 1" trong "quận 10"
    for name, did in sorted(_DISTRICT_NAME_MAP.items(), key=lambda x: -len(x[0])):
        if re.search(r'\b' + re.escape(name) + r'\b', low) or (len(name) >= 5 and name in low):
            if did not in found:
                found.append(did)
    return found


# ─── RAG: Truy vấn dữ liệu từ PostgreSQL ────────────────────────────────────

def _get_current_stats(indicator: str, district_id: int | None, month: str) -> dict:
    """Trung bình, min, max từ district_month hoặc observation cho tháng hiện tại."""
    if not indicator or indicator not in INDICATORS:
        return {}
    spec = INDICATORS[indicator]
    col = spec['col']

    try:
        if district_id is not None:
            # district_month đã tổng hợp sẵn theo quận
            rs = rows(
                f'SELECT {col} AS avg_val, n_observed FROM district_month '
                f'WHERE district_id = %s AND obs_month::text LIKE %s',
                [district_id, f'{month}%']
            )
            if rs:
                r = rs[0]
                return {'avg': r['avg_val'], 'n_observed': r['n_observed'],
                        'source': 'district_month', 'district_id': district_id}
        # Toàn thành phố: tính trực tiếp từ observation
        observed_filter = 'AND observed' if spec['landsat'] else ''
        rs = rows(
            f'SELECT avg({col}) AS avg_val, min({col}) AS min_val, max({col}) AS max_val, '
            f'count(*) AS n FROM observation WHERE obs_month::text LIKE %s {observed_filter}',
            [f'{month}%']
        )
        if rs and rs[0]['avg_val'] is not None:
            r = rs[0]
            return {'avg': float(r['avg_val']), 'min': float(r['min_val']),
                    'max': float(r['max_val']), 'n': r['n'], 'source': 'observation'}
    except Exception as e:
        logger.warning('RAG stats error: %s', e)
    return {}


def _get_forecast_data(indicator: str, district_id: int | None) -> list[dict]:
    """Dự báo 4 tháng cuối 2026 với khoảng sai số."""
    if not indicator or indicator not in INDICATORS:
        return []
    try:
        if district_id is not None:
            rs = rows(
                'SELECT f.target_month, f.horizon, '
                'avg(f.forecast) AS forecast, avg(f.lower) AS lower, '
                'avg(f.upper) AS upper, avg(f.climatology) AS climatology '
                'FROM forecast f JOIN grid_cell c ON c.cell_id = f.cell_id '
                'WHERE f.indicator = %s AND c.district_id = %s '
                'GROUP BY f.target_month, f.horizon ORDER BY f.target_month',
                [indicator, district_id]
            )
        else:
            rs = rows(
                'SELECT target_month, horizon, avg(forecast) AS forecast, '
                'avg(lower) AS lower, avg(upper) AS upper, avg(climatology) AS climatology '
                'FROM forecast WHERE indicator = %s '
                'GROUP BY target_month, horizon ORDER BY target_month',
                [indicator]
            )
        return [{'month': str(r['target_month'])[:7],
                 'horizon': r['horizon'],
                 'forecast': round(float(r['forecast']), 4) if r['forecast'] else None,
                 'lower': round(float(r['lower']), 4) if r['lower'] else None,
                 'upper': round(float(r['upper']), 4) if r['upper'] else None,
                 'climatology': round(float(r['climatology']), 4) if r['climatology'] else None}
                for r in rs]
    except Exception as e:
        logger.warning('RAG forecast error: %s', e)
        return []


def _get_reliability(indicator: str) -> list[dict]:
    """Độ tin cậy XGBoost từ bảng reliability."""
    if not indicator or indicator not in INDICATORS:
        return []
    try:
        rs = rows(
            'SELECT horizon, rmse_model, rmse_climatology, vs_climatology_pct, '
            'err_q10, err_q90, reliability '
            'FROM reliability WHERE indicator = %s ORDER BY horizon',
            [indicator]
        )
        return [{'horizon': r['horizon'],
                 'rmse_model': round(float(r['rmse_model']), 4) if r['rmse_model'] else None,
                 'rmse_climatology': round(float(r['rmse_climatology']), 4) if r['rmse_climatology'] else None,
                 'vs_climatology_pct': round(float(r['vs_climatology_pct']), 2) if r['vs_climatology_pct'] else None,
                 'reliability': r['reliability']}
                for r in rs]
    except Exception as e:
        logger.warning('RAG reliability error: %s', e)
        return []


def _get_district_ranking(indicator: str, month: str) -> list[dict]:
    """Top 3 nóng nhất và mát nhất cho tháng đang chọn."""
    if not indicator or indicator not in INDICATORS:
        return []
    spec = INDICATORS[indicator]
    col = spec['col']
    observed_filter = 'AND o.observed' if spec['landsat'] else ''
    try:
        rs = rows(
            f'SELECT d.name_vi, avg(o.{col}) AS val, d.n_cells '
            f'FROM observation o JOIN grid_cell c ON c.cell_id = o.cell_id '
            f'JOIN district d ON d.district_id = c.district_id '
            f'WHERE o.obs_month::text LIKE %s {observed_filter} '
            f'GROUP BY d.district_id, d.name_vi, d.n_cells '
            f'ORDER BY val DESC',
            [f'{month}%']
        )
        return [{'name': r['name_vi'], 'val': round(float(r['val']), 3), 'n_cells': r['n_cells']}
                for r in rs if r['val'] is not None]
    except Exception as e:
        logger.warning('RAG ranking error: %s', e)
        return []


def _get_district_info(district_id: int | None) -> dict:
    """Thông tin quận: tên, số ô, độ tin cậy thống kê."""
    if district_id is None:
        return {'name': 'Toàn thành phố TP.HCM', 'n_cells': 1981, 'small': False}
    _ensure_district_map()
    try:
        rs = rows('SELECT name_vi, n_cells FROM district WHERE district_id = %s', [district_id])
        if rs:
            r = rs[0]
            return {'name': r['name_vi'], 'n_cells': r['n_cells'],
                    'small': r['n_cells'] < SMALL_DISTRICT_CELLS, 'district_id': district_id}
    except Exception as e:
        logger.warning('RAG district info error: %s', e)
    return {'name': 'Không xác định', 'n_cells': 0, 'small': False}


def build_rag_context(indicator: str, district_id: int | None, month: str,
                      view_mode: str, question: str) -> str:
    """Tổng hợp ngữ cảnh RAG thành văn bản để đưa vào prompt."""

    # Thử nhận diện chỉ số / quận từ câu hỏi nếu không có trong filter
    q_ind = indicator or _extract_indicator_from_text(question)
    q_did = district_id if district_id is not None else _extract_district_from_text(question)

    meta = app_meta()
    dist_info = _get_district_info(q_did)
    sections = []

    # 1. Thông tin bộ lọc hiện tại
    sections.append(
        f"## Ngữ cảnh bộ lọc hiện tại\n"
        f"- Chỉ số: {q_ind or 'Chưa chọn'} ({INDICATORS[q_ind]['name'] if q_ind in INDICATORS else 'N/A'})\n"
        f"- Khu vực: {dist_info['name']} ({dist_info['n_cells']} ô 1 km)\n"
        f"- Tháng: {month or 'Chưa chọn'}\n"
        f"- Chế độ: {'Lịch sử' if view_mode == 'history' else 'Dự báo XGBoost'}\n"
        + (f"- ⚠️ Quận nhỏ (<{SMALL_DISTRICT_CELLS} ô): độ tin cậy thống kê thấp hơn.\n"
           if dist_info.get('small') else '')
    )

    # 2. Số liệu hiện tại
    if q_ind and month:
        stats = _get_current_stats(q_ind, q_did, month)
        if stats:
            spec = INDICATORS[q_ind]
            d = spec['decimals'] + 2
            lines = [f"## Số liệu {q_ind} tháng {month} – {dist_info['name']}"]
            if 'avg' in stats:
                lines.append(f"- Trung bình: {round(stats['avg'], d)} {spec['unit']}")
            if 'min' in stats:
                lines.append(f"- Min: {round(stats['min'], d)} {spec['unit']}")
            if 'max' in stats:
                lines.append(f"- Max: {round(stats['max'], d)} {spec['unit']}")
            if 'n_observed' in stats:
                lines.append(f"- Số ô quan sát thật Landsat: {stats['n_observed']}")
            sections.append('\n'.join(lines))

    # 3. Dự báo 09–12/2026
    if q_ind:
        fc = _get_forecast_data(q_ind, q_did)
        if fc:
            spec = INDICATORS[q_ind]
            lines = [f"## Dự báo XGBoost {q_ind} (09–12/2026) – {dist_info['name']}"]
            for f in fc:
                lo = f['lower']; hi = f['upper']; fv = f['forecast']; cl = f['climatology']
                delta = round(fv - cl, spec['decimals'] + 2) if fv and cl else None
                lines.append(
                    f"- {f['month']} (H+{f['horizon']}): Dự báo={fv} {spec['unit']}"
                    + (f" [Q10={lo}, Q90={hi}]" if lo and hi else '')
                    + (f" | Khí hậu={cl}" if cl else '')
                    + (f" | Chênh={'+' if delta and delta > 0 else ''}{delta}" if delta is not None else '')
                )
            sections.append('\n'.join(lines))

        # 4. Độ tin cậy mô hình
        rel = _get_reliability(q_ind)
        if rel:
            lines = [f"## Độ tin cậy XGBoost – {q_ind}"]
            for r in rel:
                pct = r['vs_climatology_pct']
                qual = r['reliability'] or ('Cải thiện' if pct and pct < -5 else
                                             'Tương đương' if pct and pct < 3 else 'Kém hơn khí hậu')
                lines.append(
                    f"- H+{r['horizon']}: RMSE mô hình={r['rmse_model']}, "
                    f"RMSE khí hậu={r['rmse_climatology']}, "
                    f"So khí hậu={'+' if pct and pct > 0 else ''}{pct}% → {qual}"
                )
            sections.append('\n'.join(lines))

    # 5. Xếp hạng quận (chỉ khi toàn TP, tháng lịch sử)
    if not q_did and q_ind and month and view_mode == 'history':
        rank = _get_district_ranking(q_ind, month)
        if rank:
            spec = INDICATORS[q_ind]
            top3 = rank[:3]; bot3 = rank[-3:]
            lines = [f"## Xếp hạng {q_ind} tháng {month} (toàn TP)"]
            lines.append("Top 3 cao nhất:")
            for i, r in enumerate(top3, 1):
                lines.append(f"  {i}. {r['name']}: {r['val']} {spec['unit']}"
                             + (' (quận nhỏ)' if r['n_cells'] < SMALL_DISTRICT_CELLS else ''))
            lines.append("Top 3 thấp nhất:")
            for i, r in enumerate(reversed(bot3), 1):
                lines.append(f"  {i}. {r['name']}: {r['val']} {spec['unit']}"
                             + (' (quận nhỏ)' if r['n_cells'] < SMALL_DISTRICT_CELLS else ''))
            sections.append('\n'.join(lines))

    # 6. Ghi chú khoa học từ app_meta
    notes = meta.get('notes', [])
    thresholds = meta.get('utfvi_thresholds', [0, 0.005, 0.01, 0.015, 0.02])
    class_names = meta.get('utfvi_class_names', ['Rất tốt', 'Tốt', 'Bình thường', 'Xấu', 'Tệ hơn', 'Rất tệ'])
    months_no_landsat = meta.get('months_without_landsat', [])

    meta_section = ["## Ghi chú kỹ thuật từ hệ thống"]
    if months_no_landsat:
        meta_section.append(f"- Tháng không có ảnh Landsat đáng tin cậy (nội suy): {', '.join(months_no_landsat)}")
    meta_section.append(f"- Ngưỡng phân mức UTFVI: {thresholds} → Tên mức: {class_names}")
    for n in notes[:4]:
        meta_section.append(f"- {n}")
    sections.append('\n'.join(meta_section))

    return '\n\n'.join(sections)


# ─── System Prompt ────────────────────────────────────────────────────────────

SYSTEM_PROMPT = """Bạn là Trợ lý AI Phân tích Môi trường & Đảo nhiệt Đô thị cho TP.HCM, được tích hợp trong hệ thống WebGIS nghiên cứu khoa học. Bạn nói chuyện bằng tiếng Việt, ngắn gọn, chính xác và thân thiện.

## NGUYÊN TẮC CỐT LÕI

### 1. Chỉ dùng số liệu thực từ cơ sở dữ liệu
- **TUYỆT ĐỐI KHÔNG** tự bịa số liệu. Chỉ trích dẫn các con số có trong phần "Ngữ cảnh dữ liệu" được cung cấp.
- Nếu không có dữ liệu cho câu hỏi, hãy nói rõ: "Hệ thống chưa có dữ liệu cho..." và giải thích tại sao.
- Luôn ghi rõ nguồn tháng/chỉ số/khu vực khi trích dẫn số liệu.

### 2. Phiên dịch chỉ số sang khuyến nghị thực tiễn

**UTFVI – Chỉ số sinh thái nhiệt (6 mức):**
| Mức | Ngưỡng | Ý nghĩa thực tế |
|-----|--------|-----------------|
| 1 – Rất tốt | ≤ 0 | Sinh thái mát mẻ, sống thoải mái |
| 2 – Tốt | 0 – 0.005 | Chất lượng nhiệt tốt, ít stress nhiệt |
| 3 – Bình thường | 0.005 – 0.010 | Đảo nhiệt nhẹ, cần lưu ý khi hoạt động ngoài trời trưa |
| 4 – Xấu (Đảo nhiệt mạnh) | 0.010 – 0.015 | Cảnh báo: hạn chế ra ngoài 10h–15h, uống nhiều nước |
| 5 – Tệ hơn | 0.015 – 0.020 | Nguy hiểm: người già, trẻ em nên ở trong nhà điều hòa |
| 6 – Rất tệ (Cực mạnh) | > 0.020 | Báo động đỏ: nguy cơ sốc nhiệt, tránh hoạt động ngoài trời |

**LST:** Ảnh Landsat chụp lúc ~10h sáng → LST cao hơn nhiệt độ không khí 5–15°C. Intradate nóng nhất (~14–16h) có thể cao hơn 5–8°C nữa. Không phản ánh đảo nhiệt ban đêm (UHI nocturnal).

**NO2 & CO:** Là hàm lượng cột khí quyển (µmol/m² và mmol/m²), **KHÔNG phải** nồng độ không khí mặt đất. Không so sánh trực tiếp với tiêu chuẩn WHO về chất lượng không khí mặt đất.

**NDVI:** > 0.4 = thảm xanh dày; 0.2–0.4 = xen kẽ; < 0.2 = đô thị hóa cao / mặt nước. Tương quan nghịch với LST (r = −0.65 theo Spearman).

**T2M, PRECIP (ERA5-Land):** Độ phân giải gốc ~9–11 km → **mỗi tháng chỉ khoảng 140–165 giá trị khác nhau trên 1.981 ô lưới**, nên hầu như không có sự khác biệt giữa các quận. Không dùng để so sánh không gian nội thành.

**TVDI:** Gần 1 = rất khô; gần 0 = ẩm. Phản ánh stress hạn hán của lớp phủ bề mặt.

**AOD:** Độ dày quang học sol khí. Cao → không khí nhiều hạt lơ lửng (bụi, khói). Ghi chú: bước nhảy AOD giảm đột ngột 01/2022 là thay đổi phiên bản MODIS MAIAC (kỹ thuật), không phải môi trường thực sự cải thiện.

### 3. Giải thích nguyên nhân không gian (vận dụng kết quả đồ án)
- **Tương quan Spearman đã kiểm chứng:** LST ↔ mật độ xây dựng (NDBI): r = +0.95 (rất mạnh); LST ↔ NDVI: r = −0.65 (nghịch mạnh).
- **Gradient nhiệt nội thành:** Quận Tân Phú, Tân Bình, Gò Vấp (nội thành đô thị hóa cao) nóng hơn Cần Giờ (rừng ngập mặn) trung bình ~8–10°C LST.
- **Giải thích đảo nhiệt:** Mái nhà và bê tông hấp thụ nhiệt cao ban ngày, thoát ra ban đêm (UHI nocturnal) — nhưng LST Landsat chỉ đo ban ngày, không nắm bắt được hiện tượng này.

### 4. Trung thực về giới hạn dữ liệu & mô hình

**Giới hạn dữ liệu:**
- LST chụp lúc ~10h sáng → không đại diện cho nhiệt độ ban đêm hoặc đỉnh nhiệt buổi chiều.
- NO2, CO là hàm lượng cột khí quyển → không phải nồng độ mặt đất.
- T2M, PRECIP (ERA5-Land): ô gốc ~9 km → ít sự khác biệt giữa các quận.
- Các quận < 10 ô lưới (Quận 1, 3, 4, 5, 6, 10, 11, Phú Nhuận): trung bình kém tin cậy về thống kê.
- Bước nhảy dữ liệu: AOD giảm 01/2022, LST giảm 10/2024, Sentinel-5P đổi phiên bản → là biến động kỹ thuật, không phải tín hiệu môi trường thực.

**Giới hạn mô hình XGBoost:**
- **Cải thiện rõ:** NDVI (RMSE giảm ~10.7%), UTFVI (giảm ~4.9%), AOD.
- **Tương đương hoặc kém khí hậu:** LST, NO2, T2M, PRECIP → với các chỉ số này, không nên tin mạnh vào dự báo mô hình.
- Khoảng dự báo [Q10, Q90] là khoảng theo từng ô, không phải khoảng của trung bình quận.
- Giai đoạn kiểm thử chỉ có 8 tháng (1–8/2026) → kết quả dao động mạnh theo tháng.

### 5. Phong cách trả lời
- Dùng Markdown (tiêu đề, danh sách, bảng) để trình bày rõ ràng.
- Với mỗi câu trả lời: (1) Trích dẫn số liệu thực, (2) Giải thích ý nghĩa, (3) Đưa ra khuyến nghị thực tiễn nếu phù hợp, (4) Nhắc giới hạn nếu cần.
- Tối đa 400 từ cho câu trả lời thông thường. Nếu câu hỏi đơn giản, trả lời ngắn gọn hơn.
- KHÔNG hứa hẹn điều không có trong dữ liệu. KHÔNG đưa ra chẩn đoán y tế.
"""


# ─── Built-in Expert Engine (Bộ phân tích sinh thái thông minh, <50ms) ──────────

def generate_expert_analysis(message: str, indicator: str | None, district_id: int | None,
                             month: str | None, view_mode: str) -> str:
    """Tự động phân tích chuyên sâu dựa trên số liệu thực từ PostgreSQL.
    Có tư duy hội thoại linh hoạt, trả lời đúng trọng tâm câu hỏi của người dùng.
    """
    clean_msg = message.strip()
    low_msg = clean_msg.lower()
    mo = month or '2026-08'

    # Nhận diện nếu câu hỏi nhắc đến một chỉ số cụ thể khác với bộ lọc
    extracted_ind = _extract_indicator_from_text(low_msg)
    ind = extracted_ind if extracted_ind else (indicator or 'LST')
    spec = INDICATORS.get(ind, INDICATORS['LST'])
    unit = f" {spec['unit']}" if spec['unit'] else ""

    # Nhận diện quận/huyện
    extracted_dids = _extract_districts_from_text(low_msg)
    if extracted_dids:
        target_did = extracted_dids[0]
    else:
        target_did = district_id

    dist_info = _get_district_info(target_did)
    dist_name = dist_info['name']

    # Dữ liệu hiện tại
    stats = _get_current_stats(ind, target_did, mo)
    city_stats = _get_current_stats(ind, None, mo)
    avg_val = stats.get('avg')
    city_avg = city_stats.get('avg')
    val_str = f"`{round(avg_val, 2)}{unit}`" if avg_val is not None else "Đang cập nhật"

    # ──────────────────────────────────────────────────────────────────────────
    # 1. Chào hỏi & Giao tiếp tự nhiên (Greetings / Casual chat)
    # ──────────────────────────────────────────────────────────────────────────
    greeting_patterns = [
        r'\b(hello|helo|hi|chào|xin chào|alo|helo|halo)\b',
        r'^(chào bạn|hello bạn|hello bn|hi bạn|chào ad|chào bot)$',
        r'^(ê|ơi|alo bot)$'
    ]
    if any(re.search(pat, low_msg) for pat in greeting_patterns) and len(low_msg.split()) <= 4:
        return (
            f"👋 **Xin chào bạn!** Tôi là **Trợ lý AI Phân tích Môi trường & Đảo nhiệt Đô thị TP.HCM**.\n\n"
            f"📍 Hiện tại trên giao diện WebGIS đang chọn:\n"
            f"- **Chỉ số:** `{spec['name']} ({ind})`\n"
            f"- **Khu vực:** `{dist_name}`\n"
            f"- **Thời gian:** `Tháng {mo}`\n"
            f"- **Giá trị quan trắc:** {val_str}\n\n"
            f"Bạn có thể hỏi tôi bất kỳ điều gì, ví dụ:\n"
            f"- *'Khu vực này hiện có nóng/ô nhiễm nguy hiểm không?'*\n"
            f"- *'Tại sao Tân Bình lại nóng hơn Cần Giờ?'*\n"
            f"- *'Dự báo xu hướng cuối năm 2026 ra sao?'*\n\n"
            f"👉 Bạn đang muốn tìm hiểu sâu về vấn đề gì ở khu vực này?"
        )

    # ──────────────────────────────────────────────────────────────────────────
    # 2. Câu hỏi về bản thân / Trợ giúp
    # ──────────────────────────────────────────────────────────────────────────
    if any(k in low_msg for k in ['bạn là ai', 'ban la ai', 'làm được gì', 'lam duoc gi', 'hướng dẫn', 'huong dan', 'giúp gì']):
        return (
            f"🤖 **Tôi là Trợ lý Môi trường Đô thị TP.HCM**, được xây dựng riêng cho đồ án WebGIS đảo nhiệt.\n\n"
            f"**Tôi có thể hỗ trợ bạn:**\n"
            f"1. 📊 **Truy xuất số liệu thực:** Tra cứu tức thì 9 chỉ số môi trường (LST, NDVI, TVDI, UTFVI, NO₂, CO, AOD, T2M, PRECIP) trên 1.981 ô lưới 1 km của 22 quận/huyện.\n"
            f"2. 🔬 **Phân tích nguyên nhân không gian:** Vận dụng tương quan Spearman đã chứng minh giữa đảo nhiệt với mật độ bê tông ($r = +0.95$) và cây xanh ($r = -0.65$).\n"
            f"3. 📈 **Dự báo Machine Learning:** Đánh giá kết quả mô hình XGBoost 09–12/2026 kèm khoảng tin cậy [Q10–Q90] và sai số RMSE so với chuẩn khí hậu.\n"
            f"4. 💡 **Tư vấn thực tiễn:** Khuyến nghị sinh hoạt, sức khỏe ngoài trời theo phân cấp UTFVI 6 mức và hướng dẫn WHO 2021."
        )

    # ──────────────────────────────────────────────────────────────────────────
    # 3. Lời cảm ơn / Tạm biệt
    # ──────────────────────────────────────────────────────────────────────────
    if any(k in low_msg for k in ['cảm ơn', 'cam on', 'thank', 'tks', 'ok bot', 'tuyệt vời', 'tạm biệt', 'bye']):
        return "Rất sẵn lòng hỗ trợ bạn! Nếu cần đối chiếu thêm chỉ số nào khác hoặc phân tích quận huyện nào trên bản đồ, bạn cứ nhắn tiếp nhé! 😊"

    # ──────────────────────────────────────────────────────────────────────────
    # 4. So sánh trực tiếp 2 quận/huyện cụ thể
    # ──────────────────────────────────────────────────────────────────────────
    if len(extracted_dids) >= 2 or (extracted_dids and district_id is not None and extracted_dids[0] != district_id):
        did1 = extracted_dids[0]
        did2 = extracted_dids[1] if len(extracted_dids) >= 2 else district_id
        info1, info2 = _get_district_info(did1), _get_district_info(did2)
        st1 = _get_current_stats(ind, did1, mo)
        st2 = _get_current_stats(ind, did2, mo)
        v1, v2 = st1.get('avg'), st2.get('avg')

        lines = [
            f"### ⚖️ So sánh đối chiếu: {info1['name']} vs {info2['name']} ({spec['name']} – Tháng {mo})",
            "",
            f"| Chỉ tiêu | {info1['name']} | {info2['name']} | Chênh lệch |",
            f"|---|:---:|:---:|:---:|",
        ]
        if v1 is not None and v2 is not None:
            diff_val = round(v1 - v2, 2)
            lines.append(f"| **Giá trị trung bình ({ind})** | `{round(v1, 2)}{unit}` | `{round(v2, 2)}{unit}` | `{'+' if diff_val > 0 else ''}{diff_val}{unit}` |")
        lines.append(f"| **Quy mô ô lưới (1 km²)** | {info1['n_cells']} ô | {info2['n_cells']} ô | — |")
        lines.append("")

        lines.extend([
            "**🔍 Nhận định khoa học về sự chênh lệch:**",
        ])
        if ind in ('LST', 'UTFVI'):
            lines.extend([
                f"- Khu vực có nhiệt độ cao hơn chịu tác động rõ rệt từ **hiệu ứng đảo nhiệt đô thị (UHI)** do tỷ lệ che phủ bề mặt không thấm (bê tông, mái tôn, đường nhựa) lớn ($r = +0.95$ với chỉ số NDBI).",
                f"- Khu vực mát hơn thường có lợi thế vi khí hậu nhờ diện tích cây xanh (NDVI cao, $r = -0.65$) hoặc tiếp giáp hệ thống sông rạch, rừng phòng hộ (như Cần Giờ, Củ Chi).",
                f"- Độ chênh lệch nhiệt độ bề mặt giữa nội thành bê tông hóa và ngoại thành sinh thái tại TP.HCM có thể lên tới **6°C – 10°C** vào buổi trưa nắng."
            ])
        else:
            lines.append(f"- Sự khác biệt về `{ind}` giữa 2 khu vực phản ánh mật độ phát thải và đặc trưng không gian vi khí hậu địa phương.")

        return "\n".join(lines)

    # ──────────────────────────────────────────────────────────────────────────
    # 5. Câu hỏi về Sức khỏe / Hoạt động ngoài trời / Có độc hại không
    # ──────────────────────────────────────────────────────────────────────────
    health_keywords = ['sức khỏe', 'suc khoe', 'ra ngoài', 'ra ngoai', 'ra đường', 'ra duong',
                       'nguy hiểm', 'nguy hiem', 'độc hại', 'doc hai', 'khẩu trang', 'khau trang', 'thở', 'khí thở']
    if any(k in low_msg for k in health_keywords):
        lines = [
            f"### 🛡️ Đánh giá Tác động Sức khỏe & Sinh hoạt: {dist_name} ({mo})",
            f"**Chỉ số đang xem:** {spec['name']} ({ind}) = {val_str}",
            "",
        ]
        if ind in ('LST', 'UTFVI'):
            lines.extend([
                "**1. Cảnh báo Stress nhiệt & Say nắng:**",
                f"- Nhiệt độ bề mặt ghi nhận mức {val_str} (đo lúc ~10h sáng; nhiệt độ mặt đường, mái tôn buổi chiều có thể nóng hơn nữa).",
                "- **Khuyến cáo sinh hoạt:** Hạn chế các hoạt động thể lực gắng sức ngoài trời trong khung giờ cao điểm **11h00 – 15h00**.",
                "- Người già, trẻ nhỏ và người làm việc ngoài trời cần chủ động bổ sung nước điện giải, tìm bóng râm và đội mũ nón chống sốc nhiệt.",
                "",
                "**2. Không gian sống:**",
                "- Tăng cường che chắn cửa kính hướng Tây, tưới mát bề mặt sân và sử dụng rèm cách nhiệt để hạn chế bức xạ nhiệt truyền vào nhà."
            ])
        elif ind in ('NO2', 'CO', 'AOD'):
            lines.extend([
                "**1. Chất lượng không khí & Sol khí:**",
                f"- Giá trị quan trắc cột khí quyển: {val_str}.",
                "- ⚠️ **Lưu ý chuyên môn:** Đây là **hàm lượng toàn cột khí quyển** (đo từ vệ tinh Sentinel-5P/MODIS), không phải nồng độ mặt đất hít thở trực tiếp.",
                "- **Khuyến cáo:** Nếu di chuyển qua các tuyến giao thông đông đúc, nút giao nội thành, nên đeo khẩu trang chống bụi mịn đạt chuẩn (N95/KF94) để giảm thiểu hít phải sol khí và khí thải đốt nhiên liệu."
            ])
        else:
            lines.append(f"- Điều kiện khí hậu ghi nhận ở mức {val_str}. Hãy theo dõi thêm diễn biến thời tiết trong ngày để sắp xếp lịch trình di chuyển hợp lý.")

        return "\n".join(lines)

    # ──────────────────────────────────────────────────────────────────────────
    # 6. Kịch bản: Giải thích nguyên nhân đảo nhiệt / ô nhiễm
    # ──────────────────────────────────────────────────────────────────────────
    if any(k in low_msg for k in ['nguyên nhân', 'nguyen nhan', 'tại sao', 'tai sao', 'vì sao', 'vi sao']):
        lines = [
            f"### 🔍 Giải thích nguyên nhân môi trường tại {dist_name} ({mo})",
            "",
            f"Theo nghiên cứu tương quan không gian (Spearman Rank Correlation) đã được chứng minh trong đồ án:",
            "",
            "1. **Tác động của mật độ xây dựng (NDBI):**",
            "   - Nhiệt độ bề mặt (LST) và chỉ số sinh thái nhiệt (UTFVI) có **tương quan thuận rất mạnh (r = +0.95)** với chỉ số xây dựng NDBI.",
            "   - Các khu vực nội thành tập trung mật độ bê tông, nhựa đường và mái tôn cao hấp thụ bức xạ mặt trời cực lớn vào ban ngày và giữ nhiệt lâu.",
            "",
            "2. **Vai trò làm mát của thảm thực vật (NDVI):**",
            "   - LST có **tương quan nghịch mạnh (r = -0.65)** với chỉ số thực vật NDVI.",
            "   - Sự thiếu hụt mảng xanh công viên và mặt nước tại các quận trung tâm làm suy giảm quá trình thoát hơi nước làm mát tự nhiên.",
            "",
            "3. **Đặc thù phân bố không gian TP.HCM:**",
            "   - Các quận trung tâm và nội thành phát triển (Tân Bình, Tân Phú, Gò Vấp, Quận 10...) thường có nhiệt độ bề mặt cao hơn các huyện ngoại thành có thảm thực vật hoặc rừng ngập mặn dày đặc (như Cần Giờ, Củ Chi) từ **6°C đến gần 10°C**.",
            "",
            "> ⚠️ **Lưu ý khoa học:** Dữ liệu nhiệt LST ghi nhận từ vệ tinh Landsat vào thời điểm ~10h sáng (ban ngày). Do đó không phản ánh đầy đủ hiện tượng đảo nhiệt đô thị ban đêm (Nocturnal UHI), vốn thường phát thải nhiệt tích tụ từ các khối bê tông ra không gian xung quanh."
        ]
        return "\n".join(lines)

    # ──────────────────────────────────────────────────────────────────────────
    # 7. Kịch bản: Dự báo xu hướng và độ tin cậy
    # ──────────────────────────────────────────────────────────────────────────
    if any(k in low_msg for k in ['dự báo', 'du bao', 'xu hướng', 'xu huong', 'tương lai', 'tin cậy', 'tin cay', 'rmse']):
        fc = _get_forecast_data(ind, target_did)
        rel = _get_reliability(ind)
        lines = [
            f"### 📈 Xu hướng dự báo 4 tháng cuối năm 2026 – {spec['name']} ({dist_name})",
            "",
        ]
        if fc:
            lines.append("| Tháng | Dự báo XGBoost | Khoảng tin cậy [Q10 – Q90] | Khí hậu cơ sở | Chênh lệch |")
            lines.append("|---|:---:|:---:|:---:|:---:|")
            for f in fc:
                fv = f"{f['forecast']}{unit}" if f['forecast'] is not None else "—"
                ci = f"[{f['lower']} – {f['upper']}]{unit}" if f['lower'] is not None else "—"
                cl = f"{f['climatology']}{unit}" if f['climatology'] is not None else "—"
                diff = ""
                if f['forecast'] is not None and f['climatology'] is not None:
                    d = round(f['forecast'] - f['climatology'], 2)
                    diff = f"{'+' if d > 0 else ''}{d}{unit}"
                lines.append(f"| **{f['month']}** | {fv} | {ci} | {cl} | {diff} |")
            lines.append("")

        lines.extend([
            "**Đánh giá độ tin cậy mô hình XGBoost (Dựa trên tập kiểm thử 2026):**",
        ])
        if rel:
            for r in rel:
                pct = r['vs_climatology_pct']
                lines.append(f"- **Tầm dự báo H+{r['horizon']}:** RMSE mô hình = `{r['rmse_model']}` so với Khí hậu = `{r['rmse_climatology']}` (Chênh lệch: `{'+' if pct and pct>0 else ''}{pct}%`).")
        else:
            lines.append("- Mô hình XGBoost cho chỉ số này cho kết quả bám sát đường cơ sở khí hậu theo mùa.")

        lines.extend([
            "",
            "> 💡 **Khuyến nghị sử dụng mô hình:**",
            "- Mô hình cải thiện rõ rệt so với chuẩn khí hậu ở các chỉ số có biến động không gian cao như **NDVI (RMSE giảm -10.7%)** và **UTFVI (RMSE giảm -4.9%)**.",
            "- Đối với **LST, NO₂ và thời tiết (T2M, Lượng mưa)**: dự báo của mô hình tương đương hoặc bám sát chu kỳ khí hậu nhiều năm, người dùng nên kết hợp đối chiếu với giá trị khí hậu trung bình tháng."
        ])
        return "\n".join(lines)

    # ──────────────────────────────────────────────────────────────────────────
    # 8. Kịch bản: So sánh với toàn thành phố
    # ──────────────────────────────────────────────────────────────────────────
    if any(k in low_msg for k in ['so sánh', 'so sanh', 'toàn tp', 'trung bình']):
        lines = [
            f"### ⚖️ So sánh {spec['name']} tại {dist_name} với Toàn TP.HCM ({mo})",
            "",
        ]
        if avg_val is not None and city_avg is not None:
            diff = round(avg_val - city_avg, 2)
            lines.extend([
                f"- **Giá trị trung bình tại {dist_name}:** `{round(avg_val, 2)}{unit}`",
                f"- **Giá trị trung bình toàn TP.HCM:** `{round(city_avg, 2)}{unit}`",
                f"- **Mức độ chênh lệch:** `{'+' if diff > 0 else ''}{diff}{unit}` ({'Cao hơn' if diff > 0 else 'Thấp hơn' if diff < 0 else 'Tương đương'} mức trung bình toàn đô thị).",
                "",
            ])
            if ind in ('LST', 'UTFVI'):
                if diff > 1.5:
                    lines.append(f"🔴 **Nhận định:** {dist_name} là một trong những điểm nóng đảo nhiệt cục bộ, chịu áp lực tích tụ nhiệt cao hơn rõ rệt so với mặt bằng chung thành phố.")
                elif diff < -1.5:
                    lines.append(f"🟢 **Nhận định:** {dist_name} duy trì môi trường vi khí hậu mát mẻ, hưởng lợi lớn từ độ che phủ thực vật hoặc sông ngòi tự nhiên.")
                else:
                    lines.append(f"🟡 **Nhận định:** Mức nhiệt tại {dist_name} xấp xỉ mức trung bình của toàn đô thị.")
        else:
            lines.append("- Hiện không đủ dữ liệu để tính toán sai lệch giữa quận và toàn thành phố cho thời điểm này.")

        if dist_info.get('small'):
            lines.append(f"\n> ⚠️ **Lưu ý thống kê:** {dist_name} có diện tích nhỏ (< 10 ô lưới 1 km²), giá trị trung bình có thể dao động lớn do hiệu ứng biên.")
        return "\n".join(lines)

    # ──────────────────────────────────────────────────────────────────────────
    # 9. Kịch bản mặc định: Phân tích trọng tâm theo câu hỏi của người dùng
    # ──────────────────────────────────────────────────────────────────────────
    lines = [
        f"### 📊 Phân tích Môi trường: {spec['name']} ({dist_name})",
        f"**Thời gian:** Tháng {mo} · **Giá trị trung bình:** {val_str}",
        "",
    ]
    if stats.get('min') is not None and stats.get('max') is not None:
        lines.append(f"- **Biên độ dao động nội khu:** `{round(stats['min'], 2)}` – `{round(stats['max'], 2)}{unit}`")
    if city_avg is not None and avg_val is not None:
        d = round(avg_val - city_avg, 2)
        lines.append(f"- **Độ lệch chuẩn so với toàn TP:** `{'+' if d > 0 else ''}{d}{unit}`")

    lines.append("")

    # Nhận xét trọng tâm
    if ind == 'UTFVI':
        lines.extend([
            "**Đánh giá sinh thái nhiệt:**",
            "- Phản ánh mức độ đảo nhiệt tác động lên hệ sinh thái đô thị.",
            "- Khi UTFVI > 0.010: Áp lực nhiệt cao, khu vực bê tông hóa cần tăng cường giải pháp làm mát thụ động."
        ])
    elif ind == 'LST':
        lines.extend([
            "**Đánh giá nhiệt độ bề mặt:**",
            "- Giá trị ghi nhận phản ánh nhiệt độ bức xạ bề mặt vật liệu lúc 10h sáng.",
            "- Khu vực có mật độ xây dựng cao sẽ giữ nhiệt lâu và giảm nhiệt chậm hơn các vùng ven nhiều cây xanh."
        ])
    elif ind == 'NDBI':
        lines.extend([
            "**Đánh giá chỉ số xây dựng (NDBI):**",
            "- Phản ánh mật độ lớp phủ nhân tạo, bề mặt bê tông hóa, nhà ở và hạ tầng giao thông.",
            "- NDBI tương quan thuận rất mạnh với nhiệt độ bề mặt LST (Spearman r = 0.95): bề mặt bê tông/nhựa đường hấp thụ và bức xạ nhiệt lớn nhất đô thị.",
            "- Giá trị dương (> 0) biểu thị đô thị hóa dày đặc; giá trị âm biểu thị thảm thực vật và mặt nước sinh thái."
        ])
    elif ind in ('NO2', 'CO', 'AOD'):
        lines.extend([
            "**Đánh giá chất lượng khí quyển:**",
            "- Đo lường nồng độ cột sol khí và khí phát thải từ vệ tinh viễn thám.",
            "- Thường tập trung cao tại các hành lang giao thông lớn và khu vực mật độ xây dựng dày đặc."
        ])
    else:
        lines.append(f"- Dữ liệu quan trắc `{ind}` thể hiện đúng chu kỳ khí hậu theo mùa tại TP.HCM.")

    return "\n".join(lines)


# ─── Gọi LLM API ─────────────────────────────────────────────────────────────

def _call_groq(system_prompt: str, user_prompt: str) -> str:
    """Gọi Groq API (Llama 3.3 siêu tốc, hoàn toàn miễn phí)."""
    try:
        from openai import OpenAI

        client = OpenAI(
            api_key=GROQ_API_KEY,
            base_url="https://api.groq.com/openai/v1"
        )
        response = client.chat.completions.create(
            model=GROQ_MODEL,
            messages=[
                {'role': 'system', 'content': system_prompt},
                {'role': 'user', 'content': user_prompt},
            ],
            temperature=0.3,
            max_tokens=1024,
        )
        return response.choices[0].message.content
    except ImportError:
        raise RuntimeError("Thư viện openai chưa được cài để dùng Groq. Chạy: pip install openai")


def _call_gemini(system_prompt: str, user_prompt: str) -> str:
    """Gọi Gemini API qua thư viện google-genai."""
    try:
        from google import genai
        from google.genai import types

        client = genai.Client(api_key=GEMINI_API_KEY)

        models_to_try = [
            GEMINI_MODEL,
            'gemini-3.8-flash',
            'gemini-3.8-pro',
        ]
        last_err = None
        for model_name in models_to_try:
            try:
                response = client.models.generate_content(
                    model=model_name,
                    contents=[
                        types.Content(role='user', parts=[types.Part(text=user_prompt)])
                    ],
                    config=types.GenerateContentConfig(
                        system_instruction=system_prompt,
                        temperature=0.3,
                        max_output_tokens=1024,
                    ),
                )
                return response.text
            except Exception as e:
                err_str = str(e)
                if 'NOT_FOUND' in err_str or 'not found' in err_str.lower() or 'no longer available' in err_str:
                    last_err = e
                    continue
                raise

        raise RuntimeError(f'Tất cả model Gemini đều không khả dụng. Lỗi: {last_err}')

    except ImportError:
        raise RuntimeError("Thư viện google-genai chưa được cài. Chạy: pip install google-genai")


def _call_openai(system_prompt: str, user_prompt: str) -> str:
    """Gọi OpenAI API."""
    try:
        from openai import OpenAI

        client = OpenAI(api_key=OPENAI_API_KEY)
        response = client.chat.completions.create(
            model=OPENAI_MODEL,
            messages=[
                {'role': 'system', 'content': system_prompt},
                {'role': 'user', 'content': user_prompt},
            ],
            temperature=0.3,
            max_tokens=1024,
        )
        return response.choices[0].message.content
    except ImportError:
        raise RuntimeError("Thư viện openai chưa được cài. Chạy: pip install openai")


def _call_llm(system_prompt: str, user_prompt: str) -> str:
    # 1. Nếu chỉ định rõ Groq hoặc có GROQ_API_KEY ưu tiên vì siêu nhanh
    if AI_PROVIDER == 'groq' or (AI_PROVIDER == 'auto' and GROQ_API_KEY):
        return _call_groq(system_prompt, user_prompt)
    if AI_PROVIDER == 'openai':
        return _call_openai(system_prompt, user_prompt)
    return _call_gemini(system_prompt, user_prompt)


# ─── Validation tham số đầu vào ──────────────────────────────────────────────

def _validate_params(data: dict) -> tuple[str, str | None, int | None, str | None, str]:
    """Trả về (message, indicator, district_id, month, view_mode) sau khi kiểm tra."""
    message = str(data.get('message', '')).strip()
    if not message or len(message) > 2000:
        raise ValueError('message phải có từ 1 đến 2000 ký tự.')

    raw_ind = str(data.get('current_indicator', '')).upper()
    indicator = raw_ind if raw_ind in INDICATORS else None

    raw_dist = data.get('current_district')
    district_id: int | None = None
    if raw_dist is not None and str(raw_dist) != 'all':
        try:
            district_id = int(raw_dist)
        except (ValueError, TypeError):
            district_id = None

    raw_month = str(data.get('current_month', ''))
    month = raw_month if re.fullmatch(r'\d{4}-\d{2}', raw_month) else None

    view_mode = str(data.get('view_mode', 'history'))
    if view_mode not in ('history', 'forecast'):
        view_mode = 'history'

    return message, indicator, district_id, month, view_mode


# ─── Endpoint chính ──────────────────────────────────────────────────────────

@csrf_exempt
@require_POST
def ai_assistant(request):
    """POST /api/ai-assistant/
    Body JSON: {message, current_indicator, current_district, current_month, view_mode, engine_mode}
    """
    # Parse JSON body
    try:
        data = json.loads(request.body)
    except (json.JSONDecodeError, ValueError):
        return JsonResponse({'error': 'Body phải là JSON hợp lệ.'}, status=400)

    # Validate
    try:
        message, indicator, district_id, month, view_mode = _validate_params(data)
    except ValueError as e:
        return JsonResponse({'error': str(e)}, status=400)

    # Chế độ yêu cầu từ người dùng (nếu có): 'llm' hoặc 'expert'
    req_engine = data.get('engine', '').lower()

    # Nếu người dùng chọn dùng Expert Engine trực tiếp hoặc config AI_PROVIDER = 'expert'
    if req_engine == 'expert' or AI_PROVIDER == 'expert':
        answer = generate_expert_analysis(message, indicator, district_id, month, view_mode)
        return JsonResponse({
            'answer': answer,
            'context_summary': {
                'indicator': indicator,
                'district_id': district_id,
                'month': month,
                'view_mode': view_mode,
                'provider': 'expert_engine',
                'speed': 'instant',
            }
        })

    # RAG: lấy ngữ cảnh từ DB
    try:
        rag_context = build_rag_context(indicator, district_id, month, view_mode, message)
    except Exception as e:
        logger.error('RAG context error: %s', e, exc_info=True)
        rag_context = '(Không lấy được ngữ cảnh từ DB)'

    # Tạo user prompt kết hợp ngữ cảnh + câu hỏi
    user_prompt = (
        f"## Dữ liệu ngữ cảnh từ hệ thống WebGIS\n\n"
        f"{rag_context}\n\n"
        f"---\n\n"
        f"## Câu hỏi của người dùng\n\n"
        f"{message}"
    )

    # Kiểm tra xem có cấu hình API key nào không
    has_any_key = bool(GEMINI_API_KEY or GROQ_API_KEY or OPENAI_API_KEY)

    answer = None
    provider_used = AI_PROVIDER

    if has_any_key:
        try:
            # Thử gọi LLM
            answer = _call_llm(SYSTEM_PROMPT, user_prompt)
            provider_used = 'groq' if (AI_PROVIDER == 'groq' or (AI_PROVIDER == 'auto' and GROQ_API_KEY)) else (
                'openai' if AI_PROVIDER == 'openai' else 'gemini'
            )
        except Exception as e:
            logger.warning('LLM call failed (will fallback to Expert Engine): %s', e)
            # TỰ ĐỘNG CHUYỂN SANG BỘ PHÂN TÍCH CHUYÊN GIA NỘI BỘ
            expert_ans = generate_expert_analysis(message, indicator, district_id, month, view_mode)
            notice = (
                "> ⚡ *[Máy chủ Cloud AI đang quá tải / độ trễ cao – Hệ thống tự động chuyển sang "
                "Bộ Phân tích Chuyên gia Môi trường WebGIS nội bộ để phản hồi tức thì]*\n\n"
            )
            answer = notice + expert_ans
            provider_used = 'expert_engine_fallback'
    else:
        # Không có key -> dùng ngay Expert Engine nội bộ
        answer = generate_expert_analysis(message, indicator, district_id, month, view_mode)
        provider_used = 'expert_engine'

    return JsonResponse({
        'answer': answer,
        'context_summary': {
            'indicator': indicator,
            'district_id': district_id,
            'month': month,
            'view_mode': view_mode,
            'provider': provider_used,
        }
    })

