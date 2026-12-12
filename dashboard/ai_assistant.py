# ==========================================================================================
# FILE: dashboard/ai_assistant.py   -   TRỢ LÝ AI (khung chat góc phải WebGIS), địa chỉ POST /api/ai-assistant/
# Luồng: ai_assistant() nhận câu hỏi -> _validate_params() -> build_rag_context() lấy số liệu THẬT từ CSDL
#        -> gọi mô hình ngôn ngữ (_call_llm: Gemini/Groq/OpenAI, cần khóa API trong biến môi trường)
#        -> không có khóa / lỗi thì dùng generate_expert_analysis() (trả lời theo luật viết sẵn, không cần Internet).
# Giao diện khung chat: dashboard/static/dashboard/ai-assistant.js
# [SUA-AI] Đổi nhà cung cấp AI: biến môi trường AI_PROVIDER; đổi cách AI trả lời: sửa SYSTEM_PROMPT.
# ==========================================================================================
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

from .api import (INDICATORS, SMALL_DISTRICT_CELLS, app_meta, classify_utfvi, districts, enabled_indicators,
                  rows, scalar)

logger = logging.getLogger(__name__)

# ─── Hằng số cấu hình ───────────────────────────────────────────────────────

# Cấu hình nhà cung cấp AI và khóa API (đọc từ biến môi trường, KHÔNG ghi khóa thẳng vào code)
AI_PROVIDER = os.environ.get('AI_PROVIDER', 'auto').lower()   # 'auto', 'gemini', 'groq', 'openai', 'expert'
GEMINI_API_KEY = os.environ.get('GEMINI_API_KEY', '')
GROQ_API_KEY = os.environ.get('GROQ_API_KEY', '')
OPENAI_API_KEY = os.environ.get('OPENAI_API_KEY', '')

GEMINI_MODEL = os.environ.get('GEMINI_MODEL', 'gemini-3.8-flash')
GROQ_MODEL = os.environ.get('GROQ_MODEL', 'llama-3.3-70b-versatile')
OPENAI_MODEL = os.environ.get('OPENAI_MODEL', 'gpt-4o-mini')

# Bảng tra tên chỉ số đầy đủ (để nhận diện trong câu hỏi tự do)
# [SUA-CHI-SO] Các cách người dùng gọi tên chỉ số trong câu hỏi -> mã chỉ số
IND_ALIASES = {
    'lst': 'LST', 'nhiệt độ bề mặt': 'LST', 'nhiet do be mat': 'LST',
    'ndvi': 'NDVI', 'thực vật': 'NDVI', 'thuc vat': 'NDVI', 'cây xanh': 'NDVI',
    'ndbi': 'NDBI', 'xây dựng': 'NDBI', 'xay dung': 'NDBI', 'bê tông': 'NDBI', 'be tong': 'NDBI', 'mật độ xây dựng': 'NDBI',
    'tvdi': 'TVDI', 'hạn khô': 'TVDI', 'han kho': 'TVDI',
    'utfvi': 'UTFVI', 'đảo nhiệt': 'UTFVI', 'dao nhiet': 'UTFVI', 'sinh thái nhiệt': 'UTFVI',
    'no2': 'NO2', 'nitơ': 'NO2', 'nito': 'NO2',
    # 'CO' viết thường dễ trùng chữ "có"/"co" nên chỉ nhận khi viết HOA (xem _extract_indicator_from_text)
    'cacbon oxit': 'CO', 'carbon monoxide': 'CO',
    'aod': 'AOD', 'bụi': 'AOD', 'sol khí': 'AOD', 'sương mù': 'AOD',
    't2m': 'T2M', 'nhiệt độ không khí': 'T2M', 'nhiet do khong khi': 'T2M',
    'precip': 'PRECIP', 'lượng mưa': 'PRECIP', 'luong mua': 'PRECIP', 'mưa': 'PRECIP',
}

_DISTRICT_NAME_MAP: dict[str, int] = {}

# Tên 6 mức UTFVI (giống chú giải bản đồ). Giá trị thật đọc từ app_meta['utfvi_class_names'].
UTFVI_DEFAULT_NAMES = ['Không', 'Yếu', 'Trung bình', 'Mạnh', 'Rất mạnh', 'Cực mạnh']


# Bỏ dấu tiếng Việt để so khớp chữ (vd 'Quận 1' == 'quan 1')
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
            short_name = re.sub(r'^(quận|huyện|thành phố|tp\.?)\s*', '', raw_name).strip()
            if short_name and short_name != raw_name:
                # "TP Thủ Đức" còn được gọi là "thành phố Thủ Đức", "tp. Thủ Đức"
                if raw_name.startswith(('tp', 'thành phố')):
                    for pre in ('thành phố ', 'tp ', 'tp.', 'tp. '):
                        _DISTRICT_NAME_MAP[pre + short_name] = did
                        _DISTRICT_NAME_MAP[_strip_accents(pre + short_name)] = did
                # Tên ngắn là SỐ ("1", "10") thì KHÔNG nhận một mình, vì sẽ trùng với "4 tháng", "năm 2026"...
                # Chỉ nhận khi có tiền tố: "quận 1", "q1", "q.1", "q 1"
                if not short_name.isdigit():
                    _DISTRICT_NAME_MAP[short_name] = did
                    _DISTRICT_NAME_MAP[_strip_accents(short_name)] = did
                # Hỗ trợ dạng viết tắt như "q.tân bình", "q tân bình", "q1"
                for s in {short_name, _strip_accents(short_name)}:
                    _DISTRICT_NAME_MAP[f"q {s}"] = did
                    _DISTRICT_NAME_MAP[f"q.{s}"] = did
                    _DISTRICT_NAME_MAP[f"q{s}"] = did


# ─── Trích xuất ngữ cảnh từ câu hỏi ────────────────────────────────────────

# Đoán chỉ số / quận được nhắc tới trong câu hỏi
def _extract_indicator_from_text(text: str) -> str | None:
    """Nhận diện chỉ số được đề cập trong câu hỏi (khớp nguyên từ, ưu tiên cụm dài hơn)."""
    low = text.lower()
    best = None   # (vị trí, -độ dài, chỉ số): chỉ số được nhắc SỚM nhất trong câu
    for alias, ind in IND_ALIASES.items():
        m = re.search(r'(?<!\w)' + re.escape(alias) + r'(?!\w)', low)
        if m:
            key = (m.start(), -len(alias), ind)
            if best is None or key < best:
                best = key
    # CO: chỉ nhận khi viết HOA nguyên từ ("CO", "khí CO") để không nhầm với "có"/"co"
    m = re.search(r'(?<!\w)CO(?!\w)', text)
    if m and (best is None or m.start() < best[0]):
        return 'CO'
    return best[2] if best else None


def _extract_district_from_text(text: str) -> int | None:
    """Nhận diện tên quận/huyện trong câu hỏi."""
    dids = _extract_districts_from_text(text)
    return dids[0] if dids else None


def _extract_districts_from_text(text: str) -> list[int]:
    """Nhận diện tất cả các quận/huyện được nhắc tới trong câu hỏi (dùng cho so sánh)."""
    _ensure_district_map()
    low = text.lower()
    taken = [False] * len(low)          # ký tự đã thuộc về một tên quận dài hơn
    hits: list[tuple[int, int]] = []    # (vị trí trong câu, district_id)
    # Duyệt tên dài trước; khớp NGUYÊN TỪ để "quận 1" không khớp trong "quận 10".
    # Phần chữ đã khớp được đánh dấu để tên ngắn ("thủ đức") không khớp lại bên trong tên dài ("thành phố thủ đức").
    for name, did in sorted(_DISTRICT_NAME_MAP.items(), key=lambda x: -len(x[0])):
        for m in re.finditer(r'(?<!\w)' + re.escape(name) + r'(?!\w)', low):
            if any(taken[m.start():m.end()]):
                continue
            for i in range(m.start(), m.end()):
                taken[i] = True
            hits.append((m.start(), did))
    # Giữ thứ tự xuất hiện trong câu (để bảng so sánh đúng thứ tự người dùng gõ)
    found: list[int] = []
    for _, did in sorted(hits):
        if did not in found:
            found.append(did)
    return found


# ─── RAG: Truy vấn dữ liệu từ PostgreSQL ────────────────────────────────────

def _r4(v, nd: int = 4):
    """Làm tròn số từ CSDL; giữ None là None (KHÔNG coi 0 là thiếu số)."""
    return round(float(v), nd) if v is not None else None


def _signed(v) -> str:
    """Số có dấu +/- phía trước (dùng cho cột chênh lệch)."""
    return f"+{v}" if v is not None and v > 0 else f"{v}"


def _reliability_label(r: dict) -> str:
    """Nhãn độ tin cậy: ưu tiên nhãn trong bảng reliability, không có thì tự suy từ % so với khí hậu."""
    if r.get('reliability'):
        return r['reliability']
    pct = r.get('vs_climatology_pct')
    if pct is None:
        return 'Chưa có số đánh giá'
    if pct < -5:
        return 'Cải thiện'
    if pct < 3:
        return 'Tương đương'
    return 'Kém hơn khí hậu'


def _utfvi_level(v: float | None) -> str | None:
    """Tên mức UTFVI (6 mức) theo ngưỡng trong app_meta."""
    if v is None:
        return None
    meta = app_meta()
    thresholds = meta.get('utfvi_thresholds', [0, 0.005, 0.01, 0.015, 0.02])
    names = meta.get('utfvi_class_names', UTFVI_DEFAULT_NAMES)
    k = sum(1 for t in thresholds if v > t)
    return names[min(k, len(names) - 1)]

# Các hàm _get_*: truy vấn CSDL lấy số liệu thật (hiện trạng, dự báo, độ tin cậy, xếp hạng, thông tin quận)
def _get_current_stats(indicator: str, district_id: int | None, month: str,
                       view_mode: str = 'history') -> dict:
    """Trung bình, min, max của tháng đang chọn.
    - Chế độ Lịch sử: bảng observation (chỉ số Landsat chỉ lấy ô quan sát thật).
    - Chế độ Dự báo: bảng forecast (tháng dự báo không có trong observation).
    Có district_id thì chỉ tính trong quận đó; quận không có số liệu thì trả {} (KHÔNG lấy số toàn TP thay vào)."""
    if not indicator or indicator not in enabled_indicators() or not month:
        return {}
    spec = INDICATORS[indicator]
    col = spec['col']
    join = 'JOIN grid_cell c ON c.cell_id = t.cell_id' if district_id is not None else ''
    where_d = 'AND c.district_id = %s' if district_id is not None else ''
    params_d = [district_id] if district_id is not None else []

    try:
        if view_mode == 'forecast':
            rs = rows(
                f'SELECT avg(t.forecast) AS avg_val, min(t.forecast) AS min_val, max(t.forecast) AS max_val, '
                f'count(*) AS n, min(t.horizon) AS horizon FROM forecast t {join} '
                f'WHERE t.indicator = %s AND t.target_month::text LIKE %s {where_d}',
                [indicator, f'{month}%'] + params_d
            )
            source = 'forecast'
        else:
            observed_filter = 'AND t.observed' if spec['landsat'] else ''
            rs = rows(
                f'SELECT avg(t.{col}) AS avg_val, min(t.{col}) AS min_val, max(t.{col}) AS max_val, '
                f'count(t.{col}) AS n FROM observation t {join} '
                f'WHERE t.obs_month::text LIKE %s {observed_filter} {where_d}',
                [f'{month}%'] + params_d
            )
            source = 'observation'
        if rs and rs[0]['avg_val'] is not None:
            r = rs[0]
            out = {'avg': float(r['avg_val']), 'min': float(r['min_val']),
                   'max': float(r['max_val']), 'n': r['n'], 'source': source}
            if source == 'observation' and spec['landsat']:
                out['n_observed'] = r['n']           # đã lọc observed nên n = số ô quan sát thật
            if source == 'forecast':
                out['horizon'] = r['horizon']
            if district_id is not None:
                out['district_id'] = district_id
            return out
    except Exception as e:
        logger.warning('RAG stats error: %s', e)
    return {}


def _get_forecast_data(indicator: str, district_id: int | None) -> list[dict]:
    """Dự báo hiện hành (cuốn chiếu: 1-4 tháng XGBoost, xa hơn là khí hậu) với khoảng sai số."""
    if not indicator or indicator not in enabled_indicators():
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
        # Dùng "is not None": giá trị 0 (UTFVI, NDBI, lượng mưa...) là số hợp lệ, không phải "không có số"
        return [{'month': str(r['target_month'])[:7],
                 'horizon': r['horizon'],
                 'forecast': _r4(r['forecast']),
                 'lower': _r4(r['lower']),
                 'upper': _r4(r['upper']),
                 'climatology': _r4(r['climatology'])}
                for r in rs]
    except Exception as e:
        logger.warning('RAG forecast error: %s', e)
        return []


def _get_reliability(indicator: str) -> list[dict]:
    """Độ tin cậy XGBoost từ bảng reliability."""
    if not indicator or indicator not in enabled_indicators():
        return []
    try:
        rs = rows(
            'SELECT horizon, rmse_model, rmse_climatology, vs_climatology_pct, '
            'err_q10, err_q90, reliability '
            'FROM reliability WHERE indicator = %s ORDER BY horizon',
            [indicator]
        )
        return [{'horizon': r['horizon'],
                 'rmse_model': _r4(r['rmse_model']),
                 'rmse_climatology': _r4(r['rmse_climatology']),
                 'vs_climatology_pct': _r4(r['vs_climatology_pct'], 2),
                 'reliability': r['reliability']}
                for r in rs]
    except Exception as e:
        logger.warning('RAG reliability error: %s', e)
        return []


def _get_district_ranking(indicator: str, month: str) -> list[dict]:
    """Top 3 nóng nhất và mát nhất cho tháng đang chọn."""
    if not indicator or indicator not in enabled_indicators():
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


# _resolve_target(): chỉ số / quận mà câu hỏi thực sự hỏi tới. Dùng CHUNG cho Cloud AI và bộ phân tích nội bộ
# để hai chế độ hiểu câu hỏi giống nhau. Câu hỏi nhắc rõ chỉ số/quận thì ưu tiên câu hỏi, không thì lấy bộ lọc.
def _resolve_target(question: str, indicator: str | None, district_id: int | None,
                    history: list[dict] | None = None):
    """Trả (chỉ số, quận chính, danh sách quận được nhắc trong câu).
    Câu nối tiếp ("còn Quận 3 thì sao?") mà không nhắc chỉ số/quận thì lấy theo câu hỏi trước của người dùng."""
    q_ind = _extract_indicator_from_text(question)
    named = _extract_districts_from_text(question)
    if is_follow_up(question):
        for prev in _previous_user_messages(history):
            if q_ind is None:
                q_ind = _extract_indicator_from_text(prev)
            if not named:
                named = _extract_districts_from_text(prev)
            if q_ind is not None and named:
                break
    q_ind = q_ind or indicator
    if q_ind not in enabled_indicators():      # chỉ số đã gỡ (api.py hoặc trang quản trị) -> coi như chưa chọn
        q_ind = indicator if indicator in enabled_indicators() else None
    q_did = named[0] if named else district_id
    return q_ind, q_did, named


# ─── Lịch sử hội thoại ───────────────────────────────────────────────────────

# [SUA-AI] Số lượt hội thoại gần nhất được dùng (1 lượt = 1 câu hỏi + 1 câu trả lời) và độ dài tối đa mỗi tin
HISTORY_MAX_MESSAGES = 8
HISTORY_MAX_CHARS = 1500

# Dấu hiệu câu hỏi nối tiếp câu trước (viết có dấu và không dấu)
_FOLLOW_UP_STARTS = ('còn ', 'thế còn', 'vậy còn', 'thế thì', 'vậy thì', 'the con', 'vay con')
_FOLLOW_UP_PHRASES = ('thì sao', 'thi sao', 'ở đó', 'o do', 'chỗ đó', 'cho do', 'quận đó', 'quan do',
                      'khu vực đó', 'khu vuc do', 'chỉ số đó', 'chi so do', 'tương tự', 'tuong tu',
                      'như vậy', 'như trên', 'nhu tren')


def is_follow_up(text: str) -> bool:
    """Câu hỏi có đang nói tiếp câu trước không (chỉ nhận dấu hiệu rõ, để câu hỏi mới không bị kéo theo câu cũ)."""
    low = text.strip().lower()
    return low.startswith(_FOLLOW_UP_STARTS) or any(p in low for p in _FOLLOW_UP_PHRASES)


def _previous_user_messages(history: list[dict] | None):
    """Các câu hỏi trước của người dùng, mới nhất trước."""
    return [h['content'] for h in reversed(history or []) if h['role'] == 'user']


def _intent_text(message: str, history: list[dict] | None) -> str:
    """Câu dùng để đoán Ý ĐỊNH (dự báo, sức khỏe, so sánh...). Câu nối tiếp thì ghép thêm câu hỏi gốc
    gần nhất không phải câu nối tiếp, vd "Dự báo Gò Vấp?" rồi "còn Quận 3 thì sao?" vẫn là hỏi dự báo."""
    if not is_follow_up(message):
        return message
    for prev in _previous_user_messages(history):
        if not is_follow_up(prev):
            return f"{message}\n{prev}"
    return message


def _clean_history(raw) -> list[dict]:
    """Kiểm tra lịch sử gửi lên: chỉ giữ {role: user|assistant, content: chuỗi}, cắt ngắn, tối đa N tin gần nhất."""
    if not isinstance(raw, list):
        return []
    out = []
    for h in raw[-HISTORY_MAX_MESSAGES:]:
        if not isinstance(h, dict) or h.get('role') not in ('user', 'assistant'):
            continue
        content = str(h.get('content') or '').strip()
        if content:
            out.append({'role': h['role'], 'content': content[:HISTORY_MAX_CHARS]})
    return out


# build_rag_context(): gom số liệu thật thành đoạn văn bản gửi kèm câu hỏi cho AI (RAG)
def build_rag_context(indicator: str, district_id: int | None, month: str,
                      view_mode: str, question: str, history: list[dict] | None = None) -> str:
    """Tổng hợp ngữ cảnh RAG thành văn bản để đưa vào prompt."""

    q_ind, q_did, named = _resolve_target(question, indicator, district_id, history)
    # Tháng của chế độ Dự báo là tháng tương lai -> số liệu lấy từ bảng forecast
    mo = month or (None if view_mode == 'forecast' else _latest_month())

    meta = app_meta()
    dist_info = _get_district_info(q_did)
    sections = []

    # 1. Thông tin bộ lọc hiện tại (và phần câu hỏi đã ghi đè bộ lọc)
    sections.append(
        f"## Ngữ cảnh bộ lọc hiện tại\n"
        f"- Chỉ số: {q_ind or 'Chưa chọn'} ({INDICATORS[q_ind]['name'] if q_ind in INDICATORS else 'N/A'})"
        + (" (lấy theo câu hỏi, khác bộ lọc)" if q_ind and indicator and q_ind != indicator else '') + "\n"
        f"- Khu vực: {dist_info['name']} ({dist_info['n_cells']} ô 1 km)"
        + (" (lấy theo câu hỏi, khác bộ lọc)" if q_did != district_id else '') + "\n"
        f"- Tháng: {mo or 'Chưa chọn'}" + (" (tháng dữ liệu mới nhất, bộ lọc chưa chọn tháng)" if mo and not month else '') + "\n"
        f"- Chế độ: {'Lịch sử' if view_mode == 'history' else 'Dự báo'}\n"
        + (f"- ⚠️ Quận nhỏ (<{SMALL_DISTRICT_CELLS} ô): độ tin cậy thống kê thấp hơn.\n"
           if dist_info.get('small') else '')
    )

    # 2. Số liệu tháng đang chọn: khu vực chính, các quận khác được nhắc trong câu, và toàn TP để đối chiếu
    if q_ind and mo:
        spec = INDICATORS[q_ind]
        d = spec['decimals'] + 2
        kind = 'Dự báo' if view_mode == 'forecast' else 'Số liệu quan trắc'
        targets = [q_did] + [x for x in named if x != q_did]
        if q_did is not None:
            targets.append(None)                     # thêm toàn TP để so sánh
        for did in targets:
            stats = _get_current_stats(q_ind, did, mo, view_mode)
            name = _get_district_info(did)['name']
            lines = [f"## {kind} {q_ind} tháng {mo} – {name}"]
            if not stats:
                lines.append("- Không có số liệu cho khu vực/tháng này.")
            else:
                lines.append(f"- Trung bình: {round(stats['avg'], d)} {spec['unit']}")
                lines.append(f"- Min: {round(stats['min'], d)} {spec['unit']}")
                lines.append(f"- Max: {round(stats['max'], d)} {spec['unit']}")
                if q_ind == 'UTFVI':
                    lines.append(f"- Mức UTFVI của giá trị trung bình: {_utfvi_level(stats['avg'])}")
                if 'n_observed' in stats:
                    lines.append(f"- Số ô quan sát thật Landsat: {stats['n_observed']}")
                if 'horizon' in stats:
                    lines.append(f"- Tầm dự báo: H+{stats['horizon']}"
                                 + (" (XGBoost)" if stats['horizon'] <= 4 else " (đường cơ sở khí hậu)"))
            sections.append('\n'.join(lines))

    # 3. Dự báo hiện hành
    if q_ind:
        fc = _get_forecast_data(q_ind, q_did)
        if fc:
            spec = INDICATORS[q_ind]
            lines = [f"## Dự báo {q_ind} ({fc[0]['month']} → {fc[-1]['month']}; 1–4 tháng đầu XGBoost, xa hơn khí hậu) – {dist_info['name']}"]
            for f in fc:
                lo = f['lower']; hi = f['upper']; fv = f['forecast']; cl = f['climatology']
                delta = round(fv - cl, spec['decimals'] + 2) if fv is not None and cl is not None else None
                lines.append(
                    f"- {f['month']} (H+{f['horizon']}): Dự báo={fv} {spec['unit']}"
                    + (f" [Q10={lo}, Q90={hi}]" if lo is not None and hi is not None else '')
                    + (f" | Khí hậu={cl}" if cl is not None else '')
                    + (f" | Chênh={_signed(delta)}" if delta is not None else '')
                )
            sections.append('\n'.join(lines))

        # 4. Độ tin cậy mô hình
        rel = _get_reliability(q_ind)
        if rel:
            lines = [f"## Độ tin cậy XGBoost – {q_ind}"]
            for r in rel:
                pct = r['vs_climatology_pct']
                lines.append(
                    f"- H+{r['horizon']}: RMSE mô hình={r['rmse_model']}, "
                    f"RMSE khí hậu={r['rmse_climatology']}, "
                    f"So khí hậu={_signed(pct)}% → {_reliability_label(r)}"
                )
            sections.append('\n'.join(lines))

    # 5. Xếp hạng quận (chỉ khi toàn TP, tháng lịch sử)
    if q_did is None and q_ind and mo and view_mode == 'history':
        rank = _get_district_ranking(q_ind, mo)
        if rank:
            spec = INDICATORS[q_ind]
            top3 = rank[:3]; bot3 = rank[-3:]
            lines = [f"## Xếp hạng {q_ind} tháng {mo} (toàn TP)"]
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
    class_names = meta.get('utfvi_class_names', UTFVI_DEFAULT_NAMES)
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

# [SUA-AI] SYSTEM_PROMPT: lời dặn cho AI (vai trò, kiến thức nền, quy tắc trả lời)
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
| 1 – Không | ≤ 0 | Không có đảo nhiệt, sinh thái mát mẻ |
| 2 – Yếu | 0 – 0.005 | Đảo nhiệt yếu, ít stress nhiệt |
| 3 – Trung bình | 0.005 – 0.010 | Đảo nhiệt vừa, cần lưu ý khi hoạt động ngoài trời buổi trưa |
| 4 – Mạnh | 0.010 – 0.015 | Cảnh báo: hạn chế ra ngoài 10h–15h, uống nhiều nước |
| 5 – Rất mạnh | 0.015 – 0.020 | Nguy hiểm: người già, trẻ em nên ở trong nhà mát |
| 6 – Cực mạnh | > 0.020 | Báo động: nguy cơ sốc nhiệt, tránh hoạt động ngoài trời |
Luôn dùng ĐÚNG tên mức như bảng trên (trùng chú giải bản đồ WebGIS).

**LST:** Ảnh Landsat chụp lúc ~10h sáng → LST cao hơn nhiệt độ không khí 5–15°C. Thời điểm nóng nhất trong ngày (~14–16h) có thể cao hơn 5–8°C nữa. Không phản ánh đảo nhiệt ban đêm (UHI nocturnal).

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
- Khi xây dựng mô hình (Colab), giai đoạn kiểm thử cuối chỉ có 8 tháng (1–8/2026) → kết quả dao động theo tháng; trên web, mỗi tháng admin cập nhật được tự đối chiếu thêm.
- Dự báo xa hơn 4 tháng chỉ là đường cơ sở khí hậu (độ tin cậy thấp).

### 5. Hội thoại nhiều lượt
- Các tin nhắn trước là lịch sử trò chuyện. Câu hỏi nối tiếp ("còn Quận 3 thì sao?") hiểu theo câu hỏi trước đó.
- Số liệu chỉ lấy từ phần "Dữ liệu ngữ cảnh" của câu hỏi MỚI NHẤT. Số trong các câu trả lời cũ có thể thuộc bộ lọc khác.

### 6. Phong cách trả lời
- Dùng Markdown (tiêu đề, danh sách, bảng) để trình bày rõ ràng.
- Với mỗi câu trả lời: (1) Trích dẫn số liệu thực, (2) Giải thích ý nghĩa, (3) Đưa ra khuyến nghị thực tiễn nếu phù hợp, (4) Nhắc giới hạn nếu cần.
- Tối đa 400 từ cho câu trả lời thông thường. Nếu câu hỏi đơn giản, trả lời ngắn gọn hơn.
- KHÔNG hứa hẹn điều không có trong dữ liệu. KHÔNG đưa ra chẩn đoán y tế.
"""


# ─── Built-in Expert Engine (Bộ phân tích sinh thái thông minh, <50ms) ──────────

# Tháng dữ liệu mới nhất
def _latest_month() -> str:
    """Tháng dữ liệu thật mới nhất trong CSDL (thay cho mốc cố định)."""
    try:
        v = scalar('SELECT max(obs_month) FROM observation')
        return v.strftime('%Y-%m') if v else '2025-12'
    except Exception:
        return '2025-12'


# Ngưỡng chênh lệch "rõ rệt" giữa một quận và toàn TP (theo đơn vị của từng chỉ số)
_NOTABLE_DIFF = {'LST': 1.5, 'T2M': 0.5, 'UTFVI': 0.005, 'NDVI': 0.05, 'NDBI': 0.05, 'TVDI': 0.05,
                 'AOD': 0.05, 'NO2': 5.0, 'CO': 1.0, 'PRECIP': 20.0}

_HEAT_INDS = ('LST', 'UTFVI')
_AIR_INDS = ('NO2', 'CO', 'AOD')


def _has_any(text: str, words) -> bool:
    return any(w in text for w in words)


def _fmt(v, unit: str = '', nd: int = 2) -> str:
    return f"`{round(v, nd)}{unit}`" if v is not None else "Chưa có số liệu"


# generate_expert_analysis(): trả lời theo luật viết sẵn khi không dùng được AI trực tuyến
def generate_expert_analysis(message: str, indicator: str | None, district_id: int | None,
                             month: str | None, view_mode: str, history: list[dict] | None = None) -> str:
    """Tự động phân tích dựa trên số liệu thực từ PostgreSQL, trả lời theo trọng tâm câu hỏi."""
    clean_msg = message.strip()
    low_msg = clean_msg.lower()
    n_words = len(low_msg.split())
    # Ý định (dự báo / sức khỏe / so sánh...) đoán từ câu hiện tại, câu nối tiếp thì thêm câu hỏi gốc trước đó.
    # Chào hỏi / cảm ơn vẫn xét riêng câu hiện tại (low_msg).
    intent = _intent_text(clean_msg, history).lower()

    # Tháng: bộ lọc chưa có tháng thì lấy tháng quan trắc mới nhất (khi đó là số liệu lịch sử)
    if month:
        mo = month
    else:
        mo, view_mode = _latest_month(), 'history'
    is_fc = view_mode == 'forecast'

    # Chỉ số + quận: câu hỏi nhắc rõ thì ưu tiên câu hỏi, không thì theo bộ lọc
    ind, target_did, named = _resolve_target(clean_msg, indicator, district_id, history)
    enabled = enabled_indicators()
    if ind not in enabled:
        # [SUA-CHI-SO] Mặc định LST; nếu LST bị tắt/gỡ thì lấy chỉ số đầu tiên còn bật
        ind = 'LST' if 'LST' in enabled else (enabled[0] if enabled else 'LST')
    spec = INDICATORS[ind]
    unit = f" {spec['unit']}" if spec['unit'] else ""
    nd = max(spec['decimals'], 2) if ind != 'UTFVI' else 4

    dist_info = _get_district_info(target_did)
    dist_name = dist_info['name']

    stats = _get_current_stats(ind, target_did, mo, view_mode)
    city_stats = _get_current_stats(ind, None, mo, view_mode) if target_did is not None else stats
    avg_val = stats.get('avg')
    city_avg = city_stats.get('avg')
    val_str = _fmt(avg_val, unit, nd)
    val_label = 'Giá trị dự báo' if is_fc else 'Giá trị quan trắc'
    level = _utfvi_level(avg_val) if ind == 'UTFVI' else None

    # ──────────────────────────────────────────────────────────────────────────
    # 1. Chào hỏi (chỉ câu ngắn, để "chào bạn, dự báo Quận 1 thế nào?" vẫn được trả lời nội dung)
    # ──────────────────────────────────────────────────────────────────────────
    greeting_patterns = [
        r'(?<!\w)(hello|helo|hi|chào|xin chào|alo|halo)(?!\w)',
        r'^(ê|ơi|alo bot)$'
    ]
    if n_words <= 4 and any(re.search(pat, low_msg) for pat in greeting_patterns):
        return (
            f"👋 **Xin chào bạn!** Tôi là **Trợ lý AI Phân tích Môi trường & Đảo nhiệt Đô thị TP.HCM**.\n\n"
            f"📍 Hiện tại trên giao diện WebGIS đang chọn:\n"
            f"- **Chỉ số:** `{spec['name']}`\n"
            f"- **Khu vực:** `{dist_name}`\n"
            f"- **Thời gian:** `Tháng {mo}`" + (" (dự báo)" if is_fc else "") + "\n"
            f"- **{val_label}:** {val_str}\n\n"
            f"Bạn có thể hỏi tôi, ví dụ:\n"
            f"- *Khu vực này hiện có nóng/ô nhiễm nguy hiểm không?*\n"
            f"- *Tại sao Tân Bình lại nóng hơn Cần Giờ?*\n"
            f"- *Dự báo các tháng tới ra sao?*"
        )

    # ──────────────────────────────────────────────────────────────────────────
    # 2. Câu hỏi về bản thân / Trợ giúp
    # ──────────────────────────────────────────────────────────────────────────
    if n_words <= 10 and _has_any(low_msg, ['bạn là ai', 'ban la ai', 'làm được gì', 'lam duoc gi',
                                            'hướng dẫn', 'huong dan', 'giúp gì', 'giup gi']):
        return (
            f"🤖 **Tôi là Trợ lý Môi trường Đô thị TP.HCM**, được xây dựng riêng cho đồ án WebGIS đảo nhiệt.\n\n"
            f"**Tôi có thể hỗ trợ bạn:**\n"
            f"- 📊 **Truy xuất số liệu thực:** {len(enabled)} chỉ số môi trường ({', '.join(enabled)}) trên lưới ô 1 km của các quận/huyện TP.HCM.\n"
            f"- 🔬 **Phân tích nguyên nhân không gian:** dựa trên tương quan Spearman giữa nhiệt độ bề mặt với mật độ xây dựng (r = +0.95) và cây xanh (r = −0.65).\n"
            f"- 📈 **Dự báo:** dự báo cuốn chiếu (1–4 tháng đầu XGBoost, xa hơn là đường cơ sở khí hậu) kèm khoảng [Q10–Q90] và sai số RMSE so với khí hậu.\n"
            f"- 💡 **Khuyến nghị thực tiễn:** gợi ý sinh hoạt ngoài trời theo 6 mức UTFVI."
        )

    # ──────────────────────────────────────────────────────────────────────────
    # 3. Lời cảm ơn / Tạm biệt (chỉ khi câu ngắn, tránh nuốt mất câu hỏi đi kèm)
    # ──────────────────────────────────────────────────────────────────────────
    if n_words <= 6 and _has_any(low_msg, ['cảm ơn', 'cam on', 'thank', 'tks', 'ok bot', 'tuyệt vời', 'tạm biệt', 'bye']):
        return "Rất sẵn lòng hỗ trợ bạn! Nếu cần đối chiếu thêm chỉ số nào khác hoặc phân tích quận huyện nào trên bản đồ, bạn cứ nhắn tiếp nhé! 😊"

    compare_words = ['so sánh', 'so sanh', 'so với', 'so voi', ' vs ', 'hơn', 'khác gì', 'khac gi', 'chênh']

    # ──────────────────────────────────────────────────────────────────────────
    # 4. So sánh trực tiếp 2 quận/huyện: nhắc tên 2 quận, hoặc 1 quận + có từ so sánh khi bộ lọc đang chọn quận khác
    # ──────────────────────────────────────────────────────────────────────────
    pair = None
    if len(named) >= 2:
        pair = (named[0], named[1])
    elif (len(named) == 1 and district_id is not None and named[0] != district_id
          and _has_any(f" {intent} ", compare_words)):
        pair = (named[0], district_id)
    if pair:
        did1, did2 = pair
        info1, info2 = _get_district_info(did1), _get_district_info(did2)
        v1 = _get_current_stats(ind, did1, mo, view_mode).get('avg')
        v2 = _get_current_stats(ind, did2, mo, view_mode).get('avg')

        lines = [
            f"### ⚖️ So sánh: {info1['name']} và {info2['name']} ({spec['name']} – Tháng {mo}{', dự báo' if is_fc else ''})",
            "",
            f"| Chỉ tiêu | {info1['name']} | {info2['name']} | Chênh lệch |",
            "|---|:---:|:---:|:---:|",
        ]
        if v1 is not None and v2 is not None:
            diff_val = round(v1 - v2, nd)
            lines.append(f"| **Trung bình {ind}** | `{round(v1, nd)}{unit}` | `{round(v2, nd)}{unit}` | `{_signed(diff_val)}{unit}` |")
        else:
            lines.append(f"| **Trung bình {ind}** | {_fmt(v1, unit, nd)} | {_fmt(v2, unit, nd)} | — |")
        if ind == 'UTFVI' and v1 is not None and v2 is not None:
            lines.append(f"| **Mức UTFVI** | {_utfvi_level(v1)} | {_utfvi_level(v2)} | — |")
        lines.append(f"| **Số ô lưới 1 km** | {info1['n_cells']} ô | {info2['n_cells']} ô | — |")
        lines.append("")

        if v1 is None or v2 is None:
            lines.append("- Một trong hai khu vực chưa có số liệu cho tháng này nên chưa kết luận được chênh lệch.")
        elif ind in _HEAT_INDS:
            hot, cool = (info1['name'], info2['name']) if v1 >= v2 else (info2['name'], info1['name'])
            lines.extend([
                "**🔍 Nhận định:**",
                f"- {hot} nóng hơn {cool}. Khu vực nóng hơn thường có tỷ lệ bề mặt không thấm (bê tông, mái tôn, đường nhựa) lớn hơn, tương quan với NDBI r = +0.95.",
                f"- Khu vực mát hơn thường có nhiều cây xanh (NDVI cao, r = −0.65) hoặc gần sông rạch, rừng.",
            ])
        else:
            hi_name = info1['name'] if v1 >= v2 else info2['name']
            lines.append(f"- {hi_name} có giá trị `{ind}` cao hơn. Chênh lệch phản ánh khác biệt về lớp phủ bề mặt, nguồn phát thải và vi khí hậu địa phương.")
        if ind in ('T2M', 'PRECIP'):
            lines.append("- ⚠️ T2M và lượng mưa (ERA5-Land) có độ phân giải gốc ~9–11 km nên chênh lệch giữa các quận rất nhỏ và không nên dùng để so sánh nội thành.")
        if info1['n_cells'] < SMALL_DISTRICT_CELLS or info2['n_cells'] < SMALL_DISTRICT_CELLS:
            lines.append(f"- ⚠️ Có quận nhỏ (< {SMALL_DISTRICT_CELLS} ô) nên trung bình kém tin cậy về thống kê.")
        return "\n".join(lines)

    # ──────────────────────────────────────────────────────────────────────────
    # 5. Sức khỏe / Hoạt động ngoài trời / Có độc hại không
    # ──────────────────────────────────────────────────────────────────────────
    health_keywords = ['sức khỏe', 'suc khoe', 'sức khoẻ', 'ra ngoài', 'ra ngoai', 'ra đường', 'ra duong',
                       'nguy hiểm', 'nguy hiem', 'độc hại', 'doc hai', 'khẩu trang', 'khau trang', 'hít thở', 'khí thở']
    if _has_any(intent, health_keywords):
        lines = [
            f"### 🛡️ Tác động sức khỏe & sinh hoạt: {dist_name} (Tháng {mo}{', dự báo' if is_fc else ''})",
            f"**Chỉ số đang xem:** {spec['name']} = {val_str}" + (f" → mức **{level}**" if level else ""),
            "",
        ]
        if ind in _HEAT_INDS:
            if ind == 'LST':
                lines.append(f"- Nhiệt độ bề mặt {val_str} đo lúc ~10h sáng. Mặt đường, mái tôn buổi chiều có thể nóng hơn nữa.")
            else:
                lines.append(f"- UTFVI {val_str} thuộc mức **{level or 'chưa xác định'}** trong thang 6 mức sinh thái nhiệt.")
            k = classify_utfvi(avg_val) if ind == 'UTFVI' else None
            if k is not None and k <= 2:
                lines.append("- Mức đảo nhiệt thấp, sinh hoạt ngoài trời bình thường. Vẫn nên tránh nắng gắt buổi trưa.")
            else:
                if k == 3:
                    lines.append("- Đảo nhiệt mức vừa: lưu ý khi hoạt động ngoài trời buổi trưa.")
                lines.extend([
                    "- **Khuyến cáo:** hạn chế hoạt động thể lực ngoài trời trong khung **11h00 – 15h00**.",
                    "- Người già, trẻ nhỏ, người làm việc ngoài trời nên uống đủ nước, tìm bóng râm, đội mũ nón.",
                    "- Trong nhà: che chắn cửa kính hướng Tây, dùng rèm cách nhiệt để giảm bức xạ nhiệt.",
                ])
        elif ind in _AIR_INDS:
            lines.extend([
                f"- Giá trị đo từ vệ tinh: {val_str}.",
                "- ⚠️ Đây là **hàm lượng toàn cột khí quyển** (Sentinel-5P/MODIS), không phải nồng độ không khí mặt đất mà người hít thở, nên không so trực tiếp với tiêu chuẩn WHO.",
                "- **Khuyến cáo:** khi đi qua tuyến giao thông đông, nút giao nội thành, nên đeo khẩu trang lọc bụi mịn (N95/KF94).",
            ])
        else:
            lines.append(f"- {spec['name']} ghi nhận {val_str}. Chỉ số này không phản ánh trực tiếp rủi ro sức khỏe. "
                         f"Muốn đánh giá nóng bức hãy chọn UTFVI/LST, muốn đánh giá không khí hãy chọn NO₂/CO/AOD.")
        return "\n".join(lines)

    # ──────────────────────────────────────────────────────────────────────────
    # 6. Giải thích nguyên nhân (theo nhóm chỉ số đang xem)
    # ──────────────────────────────────────────────────────────────────────────
    if _has_any(intent, ['nguyên nhân', 'nguyen nhan', 'tại sao', 'tai sao', 'vì sao', 'vi sao', 'do đâu', 'lý do', 'ly do']):
        lines = [f"### 🔍 Giải thích nguyên nhân: {spec['name']} tại {dist_name} (Tháng {mo})", ""]
        if ind in _AIR_INDS:
            lines.extend([
                "1. **Nguồn phát thải:** NO₂ và CO chủ yếu từ đốt nhiên liệu (xe máy, ô tô, công nghiệp). AOD tăng khi có bụi, khói, sol khí thứ cấp.",
                "2. **Mật độ đô thị:** giá trị thường cao dọc các hành lang giao thông lớn và khu dân cư, công nghiệp dày đặc.",
                "3. **Khí tượng:** gió yếu, mùa khô ít mưa làm khí thải tích tụ. Mùa mưa rửa trôi nên giá trị thường giảm.",
                "",
                "> ⚠️ Số liệu là hàm lượng cột khí quyển từ vệ tinh. Một phần thay đổi theo thời gian là do đổi phiên bản dữ liệu (vd AOD giảm đột ngột 01/2022), không phải môi trường thay đổi thật.",
            ])
        elif ind in ('T2M', 'PRECIP'):
            lines.extend([
                "- T2M và lượng mưa chủ yếu do **chu kỳ mùa** (mùa khô 12–4, mùa mưa 5–11) và hoàn lưu khí quyển khu vực.",
                "- Dữ liệu ERA5-Land có ô gốc ~9–11 km nên không phản ánh khác biệt giữa các quận nội thành.",
            ])
        else:
            lines.extend([
                "Theo tương quan Spearman trong đồ án:",
                "",
                "1. **Mật độ xây dựng (NDBI):** nhiệt độ bề mặt (LST) và UTFVI **tương quan thuận rất mạnh (r = +0.95)** với NDBI. Bê tông, nhựa đường, mái tôn hấp thụ nhiều bức xạ và giữ nhiệt lâu.",
                "2. **Thảm thực vật (NDVI):** LST **tương quan nghịch (r = −0.65)** với NDVI. Thiếu cây xanh và mặt nước làm giảm khả năng làm mát nhờ thoát hơi nước.",
                "3. **Phân bố không gian:** các quận nội thành đô thị hóa cao (Tân Bình, Tân Phú, Gò Vấp, Quận 10...) thường có LST cao hơn các huyện nhiều cây xanh, rừng ngập mặn (Cần Giờ, Củ Chi) khoảng **6–10°C**.",
                "",
                "> ⚠️ LST từ Landsat chụp lúc ~10h sáng nên không phản ánh đảo nhiệt ban đêm (khi khối bê tông tỏa nhiệt tích tụ).",
            ])
        if avg_val is not None:
            lines.append("")
            lines.append(f"**Số liệu tham chiếu:** {val_label.lower()} tại {dist_name} = {val_str}"
                         + (f", toàn TP = {_fmt(city_avg, unit, nd)}" if target_did is not None else "") + ".")
        return "\n".join(lines)

    # ──────────────────────────────────────────────────────────────────────────
    # 7. Dự báo xu hướng và độ tin cậy
    # ──────────────────────────────────────────────────────────────────────────
    if _has_any(intent, ['dự báo', 'du bao', 'xu hướng', 'xu huong', 'tương lai', 'tuong lai',
                          'tháng tới', 'thang toi', 'sắp tới', 'tin cậy', 'tin cay', 'rmse']):
        fc = _get_forecast_data(ind, target_did)
        rel = _get_reliability(ind)
        if not fc:
            return (f"### 📈 Dự báo {spec['name']} ({dist_name})\n\n"
                    f"- Hệ thống chưa có dự báo cho chỉ số `{ind}`. Admin có thể bật dự báo cho chỉ số này ở trang quản trị.")
        lines = [f"### 📈 Dự báo {fc[0]['month']} → {fc[-1]['month']} – {spec['name']} ({dist_name})", ""]
        lines.append("| Tháng | Dự báo | Phương pháp | Khoảng [Q10 – Q90] | Khí hậu | Chênh |")
        lines.append("|---|:---:|:---:|:---:|:---:|:---:|")
        for f in fc[:6]:                     # 6 tháng đầu; xa hơn là khí hậu
            fv = f"{round(f['forecast'], nd)}{unit}" if f['forecast'] is not None else "—"
            ci = (f"[{round(f['lower'], nd)} – {round(f['upper'], nd)}]{unit}"
                  if f['lower'] is not None and f['upper'] is not None else "—")
            cl = f"{round(f['climatology'], nd)}{unit}" if f['climatology'] is not None else "—"
            diff = ""
            if f['forecast'] is not None and f['climatology'] is not None:
                diff = f"{_signed(round(f['forecast'] - f['climatology'], nd))}{unit}"
            lines.append(f"| **{f['month']}** | {fv} | {'XGBoost' if f['horizon'] <= 4 else 'Khí hậu'} | {ci} | {cl} | {diff} |")
        lines.append("")
        if len(fc) > 6:
            lines.append(f"_Còn {len(fc) - 6} tháng nữa đến {fc[-1]['month']} (đường cơ sở khí hậu), xem tab Dự báo._")
            lines.append("")

        lines.append("**Độ tin cậy XGBoost (kiểm thử 01–08/2026 khi xây dựng mô hình):**")
        if rel:
            for r in rel:
                lines.append(f"- **H+{r['horizon']}:** RMSE mô hình `{r['rmse_model']}`, khí hậu `{r['rmse_climatology']}` "
                             f"(chênh `{_signed(r['vs_climatology_pct'])}%`) → {_reliability_label(r)}")
        else:
            lines.append("- Chưa có bảng đánh giá độ tin cậy cho chỉ số này.")
        lines.extend([
            "",
            "> 💡 RMSE âm so với khí hậu nghĩa là mô hình tốt hơn dự báo theo trung bình mùa. "
            "Với chỉ số mà mô hình chỉ tương đương hoặc kém khí hậu, nên đối chiếu thêm giá trị khí hậu trung bình tháng.",
        ])
        return "\n".join(lines)

    # ──────────────────────────────────────────────────────────────────────────
    # 8. So sánh với toàn thành phố
    # ──────────────────────────────────────────────────────────────────────────
    if _has_any(intent, ['so sánh', 'so sanh', 'toàn tp', 'toan tp', 'toàn thành phố', 'trung bình', 'trung binh']):
        if target_did is None:
            # Đang xem toàn TP: so "TP với TP" vô nghĩa -> đưa bảng xếp hạng quận
            lines = [f"### ⚖️ {spec['name']} toàn TP.HCM (Tháng {mo})", "",
                     f"- **Trung bình toàn TP:** {val_str}"]
            rank = _get_district_ranking(ind, mo) if not is_fc else []
            if rank:
                lines.append("")
                lines.append("**Cao nhất:** " + ", ".join(f"{r['name']} (`{r['val']}{unit}`)" for r in rank[:3]))
                lines.append("")
                lines.append("**Thấp nhất:** " + ", ".join(f"{r['name']} (`{r['val']}{unit}`)" for r in reversed(rank[-3:])))
            lines.append("")
            lines.append("💡 Chọn một quận/huyện trên bản đồ (hoặc gõ tên quận trong câu hỏi) để so sánh với trung bình toàn TP.")
            return "\n".join(lines)

        lines = [f"### ⚖️ So sánh {spec['name']} tại {dist_name} với toàn TP.HCM (Tháng {mo}{', dự báo' if is_fc else ''})", ""]
        if avg_val is not None and city_avg is not None:
            diff = round(avg_val - city_avg, nd)
            lines.extend([
                f"- **{dist_name}:** `{round(avg_val, nd)}{unit}`",
                f"- **Toàn TP.HCM:** `{round(city_avg, nd)}{unit}`",
                f"- **Chênh lệch:** `{_signed(diff)}{unit}` ({'cao hơn' if diff > 0 else 'thấp hơn' if diff < 0 else 'tương đương'} trung bình toàn thành phố).",
                "",
            ])
            thr = _NOTABLE_DIFF.get(ind, 0)
            if ind in ('T2M', 'PRECIP'):
                lines.append("🟡 **Nhận định:** ERA5-Land có ô gốc ~9–11 km nên chênh lệch giữa quận và toàn TP không có ý nghĩa không gian.")
            elif diff > thr:
                lines.append(f"🔴 **Nhận định:** {dist_name} cao hơn rõ rệt so với mặt bằng chung thành phố"
                             + (" và là điểm nóng đảo nhiệt cục bộ." if ind in _HEAT_INDS else "."))
            elif diff < -thr:
                lines.append(f"🟢 **Nhận định:** {dist_name} thấp hơn rõ rệt so với mặt bằng chung thành phố"
                             + (", vi khí hậu mát hơn nhờ cây xanh hoặc sông rạch." if ind in _HEAT_INDS else "."))
            else:
                lines.append(f"🟡 **Nhận định:** {dist_name} xấp xỉ mức trung bình toàn thành phố.")
        else:
            lines.append("- Chưa đủ số liệu để so sánh quận này với toàn thành phố cho tháng đang chọn.")

        if dist_info.get('small'):
            lines.append(f"\n> ⚠️ **Lưu ý thống kê:** {dist_name} nhỏ (< {SMALL_DISTRICT_CELLS} ô lưới 1 km²), giá trị trung bình có thể dao động lớn.")
        return "\n".join(lines)

    # ──────────────────────────────────────────────────────────────────────────
    # 9. Mặc định: tóm tắt hiện trạng của chỉ số đang xem
    # ──────────────────────────────────────────────────────────────────────────
    lines = [
        f"### 📊 {spec['name']} tại {dist_name}",
        f"**Tháng {mo}{' (dự báo)' if is_fc else ''}** · **{val_label} trung bình:** {val_str}",
        "",
    ]
    if avg_val is None:
        lines.append("- Không có số liệu cho khu vực/tháng này"
                     + (" (tháng này không có ảnh Landsat quan sát thật)." if spec['landsat'] and not is_fc else "."))
    if stats.get('min') is not None and stats.get('max') is not None:
        lines.append(f"- **Khoảng giá trị trong khu vực:** `{round(stats['min'], nd)}` – `{round(stats['max'], nd)}{unit}`")
    if target_did is not None and city_avg is not None and avg_val is not None:
        d = round(avg_val - city_avg, nd)
        lines.append(f"- **Chênh lệch so với trung bình toàn TP:** `{_signed(d)}{unit}`")
    if stats.get('horizon') is not None:
        lines.append(f"- **Tầm dự báo:** H+{stats['horizon']} "
                     + ("(XGBoost)" if stats['horizon'] <= 4 else "(đường cơ sở khí hậu, độ tin cậy thấp)"))
    if level:
        lines.append(f"- **Mức cảnh báo UTFVI:** {level}")

    lines.append("")

    if ind == 'UTFVI':
        lines.extend([
            "**Đánh giá sinh thái nhiệt:**",
            "- UTFVI phản ánh mức độ đảo nhiệt tác động lên hệ sinh thái đô thị.",
            "- Khi UTFVI > 0.010 (mức Mạnh trở lên): áp lực nhiệt cao, cần tăng giải pháp làm mát thụ động (cây xanh, mái mát).",
        ])
    elif ind == 'LST':
        lines.extend([
            "**Đánh giá nhiệt độ bề mặt:**",
            "- Giá trị là nhiệt độ bức xạ bề mặt vật liệu lúc ~10h sáng, thường cao hơn nhiệt độ không khí 5–15°C.",
            "- Khu vực mật độ xây dựng cao giữ nhiệt lâu và nguội chậm hơn vùng ven nhiều cây xanh.",
        ])
    elif ind == 'NDVI':
        lines.extend([
            "**Đánh giá thảm thực vật:**",
            "- NDVI > 0.4: thảm xanh dày · 0.2–0.4: xen kẽ · < 0.2: đô thị hóa cao hoặc mặt nước.",
            "- NDVI tương quan nghịch với LST (r = −0.65): nhiều cây xanh thì bề mặt mát hơn.",
        ])
    elif ind == 'NDBI':
        lines.extend([
            "**Đánh giá chỉ số xây dựng (NDBI):**",
            "- Phản ánh mật độ bề mặt nhân tạo: nhà ở, bê tông, hạ tầng giao thông.",
            "- NDBI tương quan thuận rất mạnh với LST (r = +0.95).",
            "- Giá trị dương: đô thị hóa dày đặc. Giá trị âm: thực vật và mặt nước.",
        ])
    elif ind == 'TVDI':
        lines.extend([
            "**Đánh giá hạn khô bề mặt:**",
            "- TVDI gần 1: bề mặt rất khô · gần 0: ẩm.",
        ])
    elif ind in _AIR_INDS:
        lines.extend([
            "**Đánh giá khí quyển:**",
            "- Hàm lượng toàn cột khí quyển đo từ vệ tinh, không phải nồng độ mặt đất.",
            "- Thường cao tại hành lang giao thông lớn và khu vực xây dựng dày đặc.",
        ])
    else:
        lines.extend([
            "**Lưu ý:**",
            f"- `{ind}` từ ERA5-Land (ô gốc ~9–11 km) chủ yếu theo chu kỳ mùa, gần như không khác nhau giữa các quận.",
        ])
    if dist_info.get('small'):
        lines.append(f"- ⚠️ {dist_name} nhỏ (< {SMALL_DISTRICT_CELLS} ô) nên trung bình kém tin cậy về thống kê.")

    return "\n".join(lines)


# ─── Gọi LLM API ─────────────────────────────────────────────────────────────

# Các hàm _call_*: gọi API của từng nhà cung cấp AI; _call_llm chọn nhà cung cấp theo AI_PROVIDER
def _chat_messages(system_prompt: str, user_prompt: str, history: list[dict] | None) -> list[dict]:
    """Danh sách tin nhắn kiểu OpenAI/Groq: system, các lượt trước, rồi câu hỏi hiện tại (kèm số liệu RAG)."""
    return ([{'role': 'system', 'content': system_prompt}]
            + [{'role': h['role'], 'content': h['content']} for h in (history or [])]
            + [{'role': 'user', 'content': user_prompt}])


def _call_groq(system_prompt: str, user_prompt: str, history: list[dict] | None = None) -> str:
    """Gọi Groq API (Llama 3.3 siêu tốc, hoàn toàn miễn phí)."""
    try:
        from openai import OpenAI

        client = OpenAI(
            api_key=GROQ_API_KEY,
            base_url="https://api.groq.com/openai/v1"
        )
        response = client.chat.completions.create(
            model=GROQ_MODEL,
            messages=_chat_messages(system_prompt, user_prompt, history),
            temperature=0.3,
            max_tokens=1024,
        )
        return response.choices[0].message.content
    except ImportError:
        raise RuntimeError("Thư viện openai chưa được cài để dùng Groq. Chạy: pip install openai")


def _call_gemini(system_prompt: str, user_prompt: str, history: list[dict] | None = None) -> str:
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
                    # Gemini gọi câu trả lời của trợ lý là role 'model'
                    contents=[
                        types.Content(role='model' if h['role'] == 'assistant' else 'user',
                                      parts=[types.Part(text=h['content'])])
                        for h in (history or [])
                    ] + [types.Content(role='user', parts=[types.Part(text=user_prompt)])],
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


def _call_openai(system_prompt: str, user_prompt: str, history: list[dict] | None = None) -> str:
    """Gọi OpenAI API."""
    try:
        from openai import OpenAI

        client = OpenAI(api_key=OPENAI_API_KEY)
        response = client.chat.completions.create(
            model=OPENAI_MODEL,
            messages=_chat_messages(system_prompt, user_prompt, history),
            temperature=0.3,
            max_tokens=1024,
        )
        return response.choices[0].message.content
    except ImportError:
        raise RuntimeError("Thư viện openai chưa được cài. Chạy: pip install openai")


_PROVIDERS = {
    'groq': (lambda: GROQ_API_KEY, _call_groq),
    'gemini': (lambda: GEMINI_API_KEY, _call_gemini),
    'openai': (lambda: OPENAI_API_KEY, _call_openai),
}


def _pick_provider() -> str | None:
    """Nhà cung cấp sẽ dùng: AI_PROVIDER chỉ định rõ (và có khóa), hoặc 'auto' = cái đầu tiên có khóa
    theo thứ tự Groq -> Gemini -> OpenAI. Không có khóa phù hợp thì trả None (dùng bộ phân tích nội bộ)."""
    if AI_PROVIDER in _PROVIDERS:
        return AI_PROVIDER if _PROVIDERS[AI_PROVIDER][0]() else None
    for name, (key, _) in _PROVIDERS.items():
        if key():
            return name
    return None


def _call_llm(provider: str, system_prompt: str, user_prompt: str, history: list[dict] | None = None) -> str:
    answer = _PROVIDERS[provider][1](system_prompt, user_prompt, history)
    if not answer or not answer.strip():
        raise RuntimeError(f'{provider} trả về câu trả lời rỗng')
    return answer


# ─── Validation tham số đầu vào ──────────────────────────────────────────────

# _validate_params(): kiểm tra dữ liệu gửi lên (câu hỏi, chỉ số, quận, tháng, chế độ)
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

# ĐIỂM VÀO: POST /api/ai-assistant/ (khai báo ở dashboard/urls.py)
@csrf_exempt
@require_POST
def ai_assistant(request):
    """POST /api/ai-assistant/
    Body JSON: {message, current_indicator, current_district, current_month, view_mode, engine, history}
    history: [{role: 'user'|'assistant', content}] các lượt trước (cũ -> mới), không gồm câu hỏi hiện tại
    engine: 'auto' (Cloud AI nếu có khóa, lỗi thì nội bộ) | 'llm' (bắt buộc Cloud AI) | 'expert' (chỉ nội bộ)
    """
    # Parse JSON body (phải là một object, không phải mảng/chuỗi)
    try:
        data = json.loads(request.body)
    except (json.JSONDecodeError, ValueError, UnicodeDecodeError):
        return JsonResponse({'error': 'Body phải là JSON hợp lệ.'}, status=400)
    if not isinstance(data, dict):
        return JsonResponse({'error': 'Body phải là một đối tượng JSON.'}, status=400)

    # Validate
    try:
        message, indicator, district_id, month, view_mode = _validate_params(data)
    except ValueError as e:
        return JsonResponse({'error': str(e)}, status=400)

    req_engine = str(data.get('engine') or 'auto').lower()
    history = _clean_history(data.get('history'))
    summary = {'indicator': indicator, 'district_id': district_id, 'month': month, 'view_mode': view_mode}

    def expert(notice: str = '', provider: str = 'expert_engine'):
        try:
            ans = generate_expert_analysis(message, indicator, district_id, month, view_mode, history)
        except Exception as e:
            logger.error('Expert engine error: %s', e, exc_info=True)
            return JsonResponse({'error': 'Không truy xuất được dữ liệu để trả lời. Kiểm tra kết nối CSDL.'}, status=500)
        return JsonResponse({'answer': notice + ans, 'context_summary': {**summary, 'provider': provider}})

    # Người dùng chọn bộ phân tích nội bộ, hoặc cấu hình AI_PROVIDER = 'expert'
    if req_engine == 'expert' or AI_PROVIDER == 'expert':
        return expert()

    provider = _pick_provider()
    if provider is None:
        if req_engine == 'llm':
            # Người dùng chọn rõ Cloud AI mà máy chủ không có khóa -> báo cho họ biết, kèm câu trả lời nội bộ
            return expert("> ℹ️ *Máy chủ chưa cấu hình khóa API Cloud AI (GEMINI_API_KEY / GROQ_API_KEY / OPENAI_API_KEY) "
                          "nên câu trả lời dưới đây đến từ bộ phân tích nội bộ.*\n\n")
        return expert()

    # RAG: lấy ngữ cảnh từ DB
    try:
        rag_context = build_rag_context(indicator, district_id, month, view_mode, message, history)
    except Exception as e:
        logger.error('RAG context error: %s', e, exc_info=True)
        rag_context = '(Không lấy được ngữ cảnh từ CSDL. Hãy nói rõ với người dùng là hiện không truy xuất được số liệu.)'

    # Tạo user prompt kết hợp ngữ cảnh + câu hỏi
    user_prompt = (
        f"## Dữ liệu ngữ cảnh từ hệ thống WebGIS\n\n"
        f"{rag_context}\n\n"
        f"---\n\n"
        f"## Câu hỏi của người dùng\n\n"
        f"{message}"
    )

    try:
        answer = _call_llm(provider, SYSTEM_PROMPT, user_prompt, history)
    except Exception as e:
        logger.warning('LLM call failed (%s), fallback to Expert Engine: %s', provider, e)
        return expert("> ⚡ *Cloud AI hiện không phản hồi được, hệ thống tự chuyển sang "
                      "bộ phân tích nội bộ của WebGIS.*\n\n", 'expert_engine_fallback')

    return JsonResponse({'answer': answer, 'context_summary': {**summary, 'provider': provider}})
