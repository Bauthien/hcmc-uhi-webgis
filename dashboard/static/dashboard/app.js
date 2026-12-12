// ==========================================================================================
// FILE: dashboard/static/dashboard/app.js   -   GIAO DIỆN WEBGIS (chạy trên TRÌNH DUYỆT)
// Vai trò : vẽ bản đồ (Leaflet), biểu đồ (Chart.js), bảng; lấy dữ liệu bằng cách gọi API ở dashboard/api.py.
// Được nạp bởi: dashboard/templates/dashboard/index.html (thẻ <script> cuối file).
// LUỒNG CHẠY: init() -> tải /api/meta/ -> dựng bộ lọc -> vẽ lưới -> refresh() -> renderMap()/refreshHistory()/...
// MỤC LỤC (tìm theo tên hàm):
//   Hằng số màu, chỉ số ........ PALETTES, IND_PALETTE, LEVEL_SEMANTICS, S (trạng thái)
//   Tiện ích ................... getJSON, fmt, ramp, table, pill, evalStatus (đánh giá mức), sensorInfo
//   Khởi tạo & sự kiện ......... updateIndicatorSelect, init, setupMonths, bindEvents, showTab, refresh
//   Tiêu đề ................... renderHeader
//   Bản đồ .................... initMap, drawGeometry, colorRange, renderMap, renderLegend
//   Thẻ số liệu & xếp hạng .... alertMetric, renderMetrics, renderRanking
//   Xuất CSV .................. exportCsv
//   Dòng thời gian & time-lapse  phaseOf, renderTimeline, setPlaying, stepPlay
//   Biểu đồ ................... lineChart, refreshHistory, refreshForecast, refreshValidation
//   Tab Giới thiệu ............ renderAbout
// DANH SÁCH CHỈ SỐ KHÔNG khai báo ở đây: lấy từ /api/meta/ (dashboard/api.py INDICATORS). Các bảng theo chỉ số
// trong file này (màu, ngưỡng, câu mô tả) chỉ là "tra cứu": xoá 1 chỉ số ở api.py thì các mục ở đây tự bị bỏ qua.
// ==========================================================================================
// app.js - giao diện WebGIS (theo bố cục bản Streamlit cũ): Leaflet + Chart.js, dữ liệu lấy từ API Django.
// Hình học ô lưới tải một lần; giá trị theo ô tải lại mỗi khi đổi bộ lọc.
(function () {
  'use strict';

  // [SUA-MAU] Bảng màu (9 sắc độ từ nhạt -> đậm, chuẩn ColorBrewer) dùng tô màu bản đồ
  const PALETTES = {
    YlOrRd: ['#ffffcc', '#ffeda0', '#fed976', '#feb24c', '#fd8d3c', '#fc4e2a', '#e31a1c', '#bd0026', '#800026'],
    YlGn: ['#ffffe5', '#f7fcb9', '#d9f0a3', '#addd8e', '#78c679', '#41ab5d', '#238443', '#006837', '#004529'],
    YlOrBr: ['#ffffe5', '#fff7bc', '#fee391', '#fec44f', '#fe9929', '#ec7014', '#cc4c02', '#993404', '#662506'],
    PuRd: ['#f7f4f9', '#e7e1ef', '#d4b9da', '#c994c7', '#df65b0', '#e7298a', '#ce1256', '#980043', '#67001f'],
    BuPu: ['#f7fcfd', '#e0ecf4', '#bfd3e6', '#9ebcda', '#8c96c6', '#8c6bb1', '#88419d', '#810f7c', '#4d004b'],
    Blues: ['#f7fbff', '#deebf7', '#c6dbef', '#9ecae1', '#6baed6', '#4292c6', '#2171b5', '#08519c', '#08306b'],
    diff: ['#053061', '#2166ac', '#4393c3', '#92c5de', '#d1e5f0', '#f7f7f7', '#fddbc7', '#f4a582', '#d6604d', '#b2182b', '#67001f'],
  };
  // [SUA-CHI-SO] [SUA-MAU] Mỗi chỉ số dùng bảng màu nào (vd LST dùng 'YlOrRd' vàng-cam-đỏ)
  const IND_PALETTE = { UTFVI: 'YlOrRd', LST: 'YlOrRd', NDVI: 'YlGn', NDBI: 'YlOrBr', TVDI: 'YlOrBr', NO2: 'PuRd', CO: 'PuRd', AOD: 'BuPu', T2M: 'YlOrRd', PRECIP: 'Blues' };
  // [SUA-MAU] 6 màu cho 6 mức UTFVI (xanh -> đỏ đậm)
  const CLASS_COLORS = ['#1a9850', '#a6d96a', '#fee08b', '#fdae61', '#f46d43', '#a50026'];
  // [SUA-CHI-SO] Chữ ở 2 đầu thanh chú giải màu: [ý nghĩa mức thấp, ý nghĩa mức cao]
  const LEVEL_SEMANTICS = {
    LST: ['Mát mẻ', 'Nóng gắt'], NDVI: ['Thảm xanh thưa', 'Xanh tươi dồi dào'], NDBI: ['Thảm xanh / Ít xây dựng', 'Bê tông hóa / Đô thị dày'], TVDI: ['Ẩm', 'Khô hạn'],
    NO2: ['Thấp', 'Cao'], CO: ['Thấp', 'Cao'], AOD: ['Quang đãng', 'Mù sol khí dày'], UTFVI: ['Sinh thái tốt', 'Đảo nhiệt gay gắt'],
    T2M: ['Mát', 'Nóng'], PRECIP: ['Ít mưa', 'Mưa nhiều'],
  };
  // [SUA-MAU] Màu các đường biểu đồ: cyan = dự báo, hist = lịch sử, clim = khí hậu, actual = thực tế
  const C = { cyan: '#0284c7', hist: '#64748b', clim: '#d97706', actual: '#e11d48', city: '#475569', grid: '#e2e8f0', text: '#64748b' };
  // Màu đường của từng năm ở biểu đồ 'So sánh các năm theo tháng'
  const YEAR_COLORS = ['#64748b', '#8b5cf6', '#10b981', '#f59e0b', '#f43f5e', '#0284c7', '#06b6d4'];
  const ALL = 'Toàn thành phố';

  // S = TRẠNG THÁI hiện tại của giao diện (chỉ số, quận, chế độ, tháng, tab...). Mọi hàm vẽ đều đọc S.
  // [SUA-CHI-SO] ind: 'LST' = chỉ số MẶC ĐỊNH khi mở trang. Nếu LST bị gỡ, hàm init() tự chuyển sang chỉ số đầu tiên
  // còn lại (xem dòng chú thích 'chỉ số mặc định đã bị admin gỡ') nên không lỗi. Muốn đổi mặc định: sửa 'LST' ở đây.
  const S = { ind: 'LST', district: null, mode: 'history', month: null, view: 'forecast', observedOnly: false, scale: 'auto', tab: 'map' };
  // mmyy('2025-12') -> '12/2025'
  const mmyy = (m) => (m ? `${m.slice(5, 7)}/${m.slice(0, 4)}` : '');
  // META = kết quả /api/meta/; IND = chỉ số theo id; DIST = quận theo id; CELL = ô lưới; V = giá trị tháng đang xem; PREV = tháng trước
  let META = null, IND = {}, DIST = {}, CELL = {}, V = null, PREV = null, lastRange = null;
  // Các đối tượng bản đồ Leaflet: bản đồ, lớp ô lưới, lớp ranh giới quận, khung chú giải
  let map = null, cellLayer = null, distLayer = null, legend = null;
  // charts = biểu đồ Chart.js đang vẽ; cache = kết quả API đã tải (không tải lại lần 2)
  const charts = {}, cache = {};
  // Trạng thái nút '▶ Phát chuỗi thời gian'
  let playing = false, playTimer = null;
  // Người dùng bật 'giảm chuyển động' trong hệ điều hành -> tắt hiệu ứng
  const REDUCED = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  const lastCount = {};          // giá trị cũ của thẻ số liệu, để chạy số từ giá trị cũ sang mới

  // ---------------- tiện ích ----------------
  // $('id') là viết tắt của document.getElementById('id')
  const $ = (id) => document.getElementById(id);
  // esc(): chống chèn mã HTML (XSS) khi đưa chữ vào trang
  const esc = (s) => String(s).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  // getJSON(url): gọi API (có lưu đệm); lỗi thì ném Error kèm thông báo của máy chủ
  async function getJSON(url) {
    if (cache[url]) return cache[url];
    const r = await fetch(url);
    const body = await r.json();
    if (!r.ok) throw new Error(body.error || r.statusText);
    cache[url] = body;
    return body;
  }
  // [SUA-CHI-SO] Số chữ số thập phân khi hiển thị từng chỉ số (không có trong danh sách -> 3)
  const prec = (ind) => ({ LST: 1, NO2: 1, CO: 1, UTFVI: 4, T2M: 1, PRECIP: 0 }[ind] ?? 3);
  // Các chỉ số thời tiết (nguồn ERA5-Land)
  const WEATHER = ['T2M', 'PRECIP'];
  // fmt(): định dạng số kiểu Việt Nam (dấu phẩy thập phân); không có số -> '—'
  function fmt(v, d) {
    if (v === null || v === undefined || Number.isNaN(v)) return '—';
    return Number(v).toLocaleString('vi-VN', { minimumFractionDigits: d, maximumFractionDigits: d });
  }
  const tiny = (v, d) => Math.abs(v) < 0.5 * 10 ** -d;          // làm tròn thành 0 ở d chữ số
  const sgn = (v, d) => (tiny(v, d) ? fmt(0, d) : (v > 0 ? '+' : '') + fmt(v, d));
  // Hậu tố đơn vị của chỉ số đang xem, vd ' °C'
  const unitSfx = () => (IND[S.ind].unit ? ' ' + IND[S.ind].unit : '');
  // qs({a: 1, b: 2}) -> 'a=1&b=2' (tạo chuỗi tham số URL)
  const qs = (p) => Object.entries(p).filter(([, v]) => v !== null && v !== undefined).map(([k, v]) => `${k}=${encodeURIComponent(v)}`).join('&');
  // mean = trung bình cộng; quantile = phân vị (dùng tính thang màu)
  const mean = (a) => (a.length ? a.reduce((x, y) => x + y, 0) / a.length : NaN);
  function quantile(sorted, q) {
    if (!sorted.length) return NaN;
    const p = (sorted.length - 1) * q, i = Math.floor(p);
    return sorted[i] + (sorted[Math.min(i + 1, sorted.length - 1)] - sorted[i]) * (p - i);
  }
  // hexToRgb + ramp: lấy màu trung gian trong bảng màu theo t (0 = nhạt nhất, 1 = đậm nhất)
  function hexToRgb(h) { const n = parseInt(h.slice(1), 16); return [n >> 16, (n >> 8) & 255, n & 255]; }
  function ramp(name, t) {
    const p = PALETTES[name];
    t = Math.min(1, Math.max(0, t)) * (p.length - 1);
    const i = Math.min(p.length - 2, Math.floor(t)), f = t - i;
    const a = hexToRgb(p[i]), b = hexToRgb(p[i + 1]);
    return `rgb(${a.map((x, k) => Math.round(x + (b[k] - x) * f)).join(',')})`;
  }
  // Các hàm nhỏ đọc trạng thái: tên khu vực, tham số quận, tên mức UTFVI, ô có thuộc quận đang chọn, có đang xem chênh lệch
  const districtName = () => (S.district === null ? ALL : DIST[S.district].name);
  const districtParam = () => (S.district === null ? 'all' : S.district);
  const classNames = () => META.meta.utfvi_class_names || [];
  const inScope = (cellId) => S.district === null || CELL[cellId].district_id === S.district;
  const isDiff = () => S.mode === 'forecast' && S.view === 'diff';
  const viewText = () => ({ forecast: 'Dự báo', climatology: 'Khí hậu theo tháng', diff: 'Chênh (dự báo - khí hậu)' }[S.view]);

  // table(cols, rows): tạo bảng HTML (dùng cho bảng xếp hạng, dự báo, kiểm định)
  function table(cols, rows, opts = {}) {
    const head = cols.map((c) => `<th>${esc(c.label)}</th>`).join('');
    const body = rows.map((r) => {
      const sel = opts.selected && opts.selected(r) ? ' is-selected' : '';
      const click = opts.rowId ? ` class="click${sel}" data-id="${opts.rowId(r)}"` : (sel ? ` class="${sel.trim()}"` : '');
      return `<tr${click}>` + cols.map((c) => `<td${c.num ? ' class="num"' : ''}>${c.html ? c.html(r) : esc(c.get(r))}</td>`).join('') + '</tr>';
    }).join('');
    return `<div class="table-shell"><table class="dark-table"><thead><tr>${head}</tr></thead><tbody>${body}</tbody></table></div>`;
  }
  // pill(): nhãn bo tròn có màu (status-low = xanh, status-mid = vàng, status-high = đỏ, định nghĩa trong app.css)
  const pill = (cls, text) => `<span class="status-pill ${cls}">${esc(text)}</span>`;

  // Nhãn độ tin cậy theo quy tắc của bảng reliability (Cell 24): chỉ NDVI, UTFVI, AOD, NDBI được coi là "Cải thiện"
  function relLabel(ind, pct) {
    if (pct === null || pct === undefined || Number.isNaN(pct)) return 'Chưa đủ dữ liệu';
    const can = ['NDVI', 'UTFVI', 'AOD', 'NDBI'].includes(ind);
    if (can && pct <= -5) return 'Cải thiện so với khí hậu';
    if (can && pct <= -2) return 'Cải thiện nhẹ';
    if (pct > 3) return 'Kém hơn khí hậu';
    return 'Tương đương khí hậu';
  }
  const REL_CLS = { 'Cải thiện so với khí hậu': 'status-low', 'Cải thiện nhẹ': 'status-low', 'Tương đương khí hậu': 'status-mid', 'Kém hơn khí hậu': 'status-high', 'Chưa đủ dữ liệu': 'status-mid' };

  // Phân loại hiển thị (ngưỡng tự đặt để đọc nhanh, không phải tiêu chuẩn môi trường)
  function evalStatus(ind, v) {
    if (v === null || Number.isNaN(v)) return ['status-mid', 'Chưa có dữ liệu', 'Chưa đủ dữ liệu cho thời điểm và khu vực này.'];
    const d = prec(ind), x = fmt(v, d);
    // [SUA-CHI-SO] Ngưỡng đánh giá: [ngưỡng trên, màu nhãn, chữ]. Vd LST <= 30 -> 'Nhiệt độ mát mẻ'; <= 35 -> 'bình thường'...
    const T = {
      LST: [[30, 'status-low', 'Nhiệt độ mát mẻ'], [35, 'status-low', 'Nhiệt độ bình thường'], [38, 'status-mid', 'Nhiệt độ khá cao'], [Infinity, 'status-high', 'Nhiệt độ rất cao']],
      TVDI: [[0.4, 'status-low', 'Độ ẩm dồi dào'], [0.6, 'status-mid', 'Khô hạn nhẹ'], [0.75, 'status-high', 'Khô hạn vừa'], [Infinity, 'status-high', 'Khô hạn nghiêm trọng']],
      NO2: [[35, 'status-low', 'NO₂ thấp'], [55, 'status-mid', 'NO₂ trung bình'], [75, 'status-mid', 'NO₂ khá cao'], [Infinity, 'status-high', 'NO₂ cao']],
      CO: [[30, 'status-low', 'CO thấp'], [38, 'status-mid', 'CO trung bình'], [Infinity, 'status-high', 'CO cao']],
      AOD: [[0.2, 'status-low', 'AOD thấp · Trời trong'], [0.3, 'status-mid', 'AOD trung bình'], [0.4, 'status-high', 'AOD khá cao'], [Infinity, 'status-high', 'AOD cao']],
    };
    // [SUA-CHI-SO] Câu mô tả chi tiết hiện trong khung 'Nhận định'
    const DESC = {
      LST: `Nhiệt độ bề mặt trung bình đạt ${x} °C (ảnh Landsat chụp khoảng 10 giờ sáng; nhiệt độ bề mặt cao hơn nhiệt độ không khí).`,
      TVDI: `Chỉ số hạn khô ${x}: càng gần 1 bề mặt càng khô, càng gần 0 càng ẩm.`,
      NO2: `Cột NO₂ tầng đối lưu trung bình ${x} µmol/m² (Sentinel-5P), là lượng trong cả cột khí quyển, không phải nồng độ mặt đất.`,
      CO: `Cột CO trung bình ${x} mmol/m² (Sentinel-5P), là lượng trong cả cột khí quyển, không phải nồng độ mặt đất.`,
      AOD: `Độ dày quang học sol khí ${x} (MODIS MAIAC), phản ánh lượng hạt lơ lửng trong cột khí quyển.`,
    };
    // Thời tiết ERA5-Land: không đặt ngưỡng đánh giá, chỉ mô tả
    if (ind === 'T2M') return ['status-neutral', `Nhiệt độ không khí ${x} °C`, `Nhiệt độ không khí trung bình tháng ở độ cao 2 m đạt ${x} °C (ERA5-Land, ô gốc khoảng 9 km nên ít khác biệt giữa các quận).`];
    if (ind === 'PRECIP') return ['status-neutral', `Lượng mưa ${x} mm`, `Tổng lượng mưa tháng ${x} mm (ERA5-Land, ô gốc khoảng 9 km).`];
    if (ind === 'UTFVI') {
      const k = classifyUtfvi(v), n = classNames()[k - 1];
      const cls = k <= 2 ? 'status-low' : k === 3 ? 'status-mid' : 'status-high';
      const lab = k <= 2 ? 'Sinh thái tốt' : k === 3 ? 'Sinh thái trung bình' : k <= 5 ? 'Cảnh báo nhiệt' : 'Báo động nhiệt';
      return [cls, `${lab} (${n})`, `UTFVI trung bình ${x}, mức "${n}". UTFVI so sánh LST của ô với LST trung bình toàn thành phố cùng tháng.`];
    }
    if (ind === 'NDVI') {
      if (v >= 0.45) return ['status-low', `Thảm xanh dồi dào (${x})`, `Độ phủ thực vật cao (NDVI ${x}).`];
      if (v >= 0.3) return ['status-mid', `Thảm xanh trung bình (${x})`, `Độ phủ thực vật trung bình (NDVI ${x}), xen kẽ mảng xanh và công trình.`];
      return ['status-high', `Thảm xanh thấp (${x})`, `Độ phủ thực vật thấp (NDVI ${x}); giá trị gần 0 hoặc âm thường là mặt nước hoặc bề mặt xây dựng.`];
    }
    if (ind === 'NDBI') {
      if (v >= 0.15) return ['status-high', `Bê tông hóa rất cao (${x})`, `Mật độ bề mặt nhân tạo và bê tông hóa dày đặc (NDBI ${x}); tương quan thuận mạnh r = 0,95 với nhiệt độ bề mặt LST.`];
      if (v >= 0.0) return ['status-mid', `Đô thị hóa trung bình (${x})`, `Khu vực đô thị hóa có xen kẽ cây xanh (NDBI ${x}).`];
      if (v >= -0.2) return ['status-low', `Mật độ xây dựng thấp (${x})`, `Khu vực nông thôn / vùng ven có nhiều mảng xanh và thảm thực vật (NDBI ${x}).`];
      return ['status-low', `Thảm xanh / Mặt nước (${x})`, `Khu vực rừng ngập mặn, sông ngòi hoặc thảm thực vật dày đặc (NDBI ${x}).`];
    }
    const hit = T[ind].find((t) => v <= t[0]);
    return [hit[1], `${hit[2]} (${x}${ind === 'LST' ? ' °C' : ''})`, DESC[ind]];
  }
  // Phân mức UTFVI 1..6 theo ngưỡng (giống classify_utfvi ở api.py)
  function classifyUtfvi(v) {
    let k = 1;
    (META.meta.utfvi_thresholds || []).forEach((t) => { if (v > t) k += 1; });
    return k;
  }
  // Phương pháp dự báo của tháng đang xem: XGBoost (tầm 1-4 tháng) hay khí hậu (tầm xa)
  const isClimMethod = () => V && V.method === 'climatology';
  const fcMethodText = () => (isClimMethod() ? `Đường cơ sở khí hậu · tầm ${V.horizon} tháng (độ tin cậy thấp)` : `Mô hình XGBoost · tầm ${V ? V.horizon : ''} tháng`);
  const fcMethodCls = () => (isClimMethod() ? 'status-mid' : 'status-cyan');
  // sensorInfo(): [nguồn vệ tinh, chất lượng dữ liệu, màu nhãn] cho khung 'Nhận định'
  function sensorInfo() {
    const ind = S.ind, hist = S.mode === 'history';
    if (IND[ind].landsat) {
      const bad = META.meta.months_without_landsat.includes(S.month);
      if (!hist) return ['Landsat 8/9 (TIRS & OLI)', fcMethodText(), fcMethodCls()];
      return bad ? ['Landsat 8/9 (TIRS & OLI)', 'Nội suy (không có ảnh sạch mây)', 'status-mid'] : ['Landsat 8/9 (TIRS & OLI)', 'Ảnh quan sát thật (1 km)', 'status-low'];
    }
    const sensor = ind === 'AOD' ? 'MODIS (MAIAC 1 km)' : WEATHER.includes(ind) ? 'ERA5-Land (tái phân tích, ~9 km)' : 'Sentinel-5P (TROPOMI)';
    const histText = WEATHER.includes(ind) ? 'Trung bình tháng (tái phân tích)' : 'Trung bình tháng từ vệ tinh';
    return hist ? [sensor, histText, 'status-low'] : [sensor, fcMethodText(), fcMethodCls()];
  }

  // ---------------- khởi tạo ----------------
  // [SUA-CHI-SO] Đổ danh sách chỉ số vào ô chọn 'Lớp dữ liệu' (lấy từ META.indicators = /api/meta/).
  // Chỉ số bị gỡ ở api.py hoặc ở trang quản trị sẽ tự biến mất khỏi danh sách này.
  function updateIndicatorSelect() {
    const isFc = S.mode === 'forecast';
    $('sel-indicator').innerHTML = META.indicators.map((i) => {
      // chỉ số admin không chọn dự báo: vẫn chọn được, bản đồ để trống và ghi "chưa dự báo" (không hiện số 0 giả)
      const label = esc(i.name) + (isFc && i.forecast === false ? ' (chưa dự báo)' : '');
      return `<option value="${i.id}"${i.id === S.ind ? ' selected' : ''}>${label}</option>`;
    }).join('');
  }

  // init(): CHẠY ĐẦU TIÊN khi mở trang (gọi ở cuối file)
  async function init() {
    // Cấu hình chung cho mọi biểu đồ Chart.js (màu chữ, màu lưới, phông chữ)
    Chart.defaults.color = C.text;
    Chart.defaults.borderColor = C.grid;
    Chart.defaults.font.family = "'Be Vietnam Pro', 'Segoe UI', sans-serif";

    // Tải thông tin chung: danh sách chỉ số, tháng, quận
    META = await getJSON('/api/meta/');
    META.indicators.forEach((i) => { IND[i.id] = i; });
    META.districts.forEach((d) => { DIST[d.id] = d; });
    // Mở sẵn theo địa chỉ, ví dụ /?indicator=T2M&mode=forecast&district=4#forecast
    const qp = new URLSearchParams(location.search);
    if (IND[qp.get('indicator')]) S.ind = qp.get('indicator');
    if (!IND[S.ind]) S.ind = META.indicators[0].id;      // chỉ số mặc định đã bị admin gỡ
    if (qp.get('mode') === 'forecast') {
      S.mode = 'forecast';
      document.querySelector('input[name=mode][value=forecast]').checked = true;
    }
    if (DIST[qp.get('district')]) S.district = Number(qp.get('district'));
    // Dựng nhãn, dòng thời gian, ô chọn chỉ số, ô chọn quận
    setupLabels();
    renderTimeline();
    updateIndicatorSelect();
    $('sel-district').innerHTML += META.districts.map((d) => `<option value="${d.id}">${esc(d.name)}</option>`).join('');
    if (S.district !== null) $('sel-district').value = String(S.district);
    // Tháng mặc định = tháng lịch sử mới nhất
    S.month = META.history_months[META.history_months.length - 1];
    // Cấu hình thanh trượt tháng, gắn sự kiện, mở tab theo địa chỉ (#forecast...), tạo bản đồ
    setupMonths();
    bindEvents();
    const tab = location.hash.slice(1);
    if (document.querySelector(`.tab[data-tab="${tab}"]`)) showTab(tab);
    initMap();
    renderAbout();

    // Tải hình học ô lưới + ranh giới quận (song song)
    const [cells, dists] = await Promise.all([getJSON('/api/cells/'), getJSON('/api/districts/')]);
    // Tính tâm của mỗi ô
    cells.features.forEach((f) => {
      const ring = f.geometry.coordinates[0];
      const xs = ring.map((p) => p[0]), ys = ring.map((p) => p[1]);
      CELL[f.properties.cell_id] = { ...f.properties, lon: (Math.min(...xs) + Math.max(...xs)) / 2, lat: (Math.min(...ys) + Math.max(...ys)) / 2 };
    });
    drawGeometry(cells, dists);
    // Vẽ dữ liệu lần đầu
    refresh();
  }

  // Danh sách tháng của chế độ hiện tại (lịch sử hoặc dự báo)
  function monthList() {
    return S.mode === 'history' ? META.history_months : META.forecast_months.map((f) => f.month);
  }
  // Cấu hình thanh trượt tháng theo chế độ
  function setupMonths() {
    const months = monthList();
    if (!months.includes(S.month)) S.month = S.mode === 'history' ? months[months.length - 1] : months[0];
    const r = $('rng-month');
    r.max = months.length - 1;
    r.value = months.indexOf(S.month);
    $('lbl-month').textContent = S.mode === 'history' ? 'Tháng' : 'Tháng dự báo';
    $('month-value').textContent = S.month;
    renderPhase();
  }

  // bindEvents(): GẮN SỰ KIỆN cho mọi nút / ô chọn. Mỗi thay đổi -> cập nhật S rồi gọi refresh()
  function bindEvents() {
    // Bấm tab (Bản đồ / Biểu đồ lịch sử / Dự báo / Kiểm định / Giới thiệu)
    document.querySelectorAll('.tab').forEach((b) => b.addEventListener('click', () => {
      history.replaceState(null, '', '#' + b.dataset.tab);
      showTab(b.dataset.tab);
      refresh();
    }));
    // Đổi chế độ Lịch sử <-> Dự báo
    document.querySelectorAll('input[name=mode]').forEach((r) => r.addEventListener('change', () => {
      S.mode = r.value;
      updateIndicatorSelect();
      setupMonths();
      refresh();
    }));
    // Đổi kiểu hiển thị dự báo và kiểu thang màu
    document.querySelectorAll('input[name=view]').forEach((r) => r.addEventListener('change', () => { S.view = r.value; refresh(); }));
    document.querySelectorAll('input[name=scale]').forEach((r) => r.addEventListener('change', () => { S.scale = r.value; refresh(); }));
    // Đổi chỉ số / đổi quận
    $('sel-indicator').addEventListener('change', (e) => { S.ind = e.target.value; refresh(); });
    $('sel-district').addEventListener('change', (e) => selectDistrict(e.target.value === 'all' ? null : Number(e.target.value)));
    let timerMonth = null;
    // Kéo thanh trượt tháng (chờ 70 ms mới tải để không gọi API liên tục)
    $('rng-month').addEventListener('input', (e) => {
      if (playing) setPlaying(false);
      const months = monthList();
      const idx = Number(e.target.value);
      if (idx >= 0 && idx < months.length) {
        S.month = months[idx];
        $('month-value').textContent = S.month;
        renderPhase();
        clearTimeout(timerMonth);
        timerMonth = setTimeout(() => refresh(), 70);
      }
    });
    $('rng-month').addEventListener('change', (e) => {
      clearTimeout(timerMonth);
      const months = monthList();
      const idx = Number(e.target.value);
      if (idx >= 0 && idx < months.length) {
        S.month = months[idx];
        $('month-value').textContent = S.month;
      }
      refresh();
    });
    // Tick 'chỉ ô quan sát thật', nút xuất CSV, nút phát, đóng hộp thoại đăng nhập
    $('chk-observed').addEventListener('change', (e) => { S.observedOnly = e.target.checked; refresh(); });
    $('btn-csv').addEventListener('click', exportCsv);
    $('btn-play').addEventListener('click', () => setPlaying(!playing));
    $('m-close').addEventListener('click', () => { $('auth-modal').hidden = true; });
    $('auth-modal').addEventListener('click', (e) => { if (e.target.id === 'auth-modal') $('auth-modal').hidden = true; });
    // Phím Esc đóng hộp thoại; phím cách = phát/dừng
    document.addEventListener('keydown', (e) => {
      if (e.key === 'Escape') $('auth-modal').hidden = true;
      if (e.key === ' ' && e.target === document.body) { e.preventDefault(); setPlaying(!playing); }
    });
    document.querySelectorAll('input[name=mode]').forEach((x) => x.addEventListener('change', () => setPlaying(false)));
    // Nút ☰ trên điện thoại: mở/đóng thanh bộ lọc
    $('menu-btn').addEventListener('click', () => $('sidebar').classList.toggle('open'));
  }

  // showTab(): hiện tab được chọn, ẩn các tab khác
  function showTab(tab) {
    S.tab = tab;
    document.querySelectorAll('.tab').forEach((x) => x.classList.toggle('active', x.dataset.tab === tab));
    document.querySelectorAll('.panel').forEach((p) => p.classList.toggle('active', p.id === 'tab-' + tab));
    if (tab === 'map' && map) { map.invalidateSize(); fitOnce(); }
  }

  // selectDistrict(): chọn quận (từ ô chọn, bấm lên bản đồ hoặc bấm dòng bảng xếp hạng)
  function selectDistrict(id) {
    S.district = id;
    $('sel-district').value = id === null ? 'all' : String(id);
    if (S.tab === 'map') zoomToScope();
    refresh();
  }

  // syncSidebar(): ẩn/hiện các ô trong thanh bên theo chế độ và chỉ số
  function syncSidebar() {
    const landsat = IND[S.ind].landsat, hist = S.mode === 'history';
    $('wrap-view').hidden = hist;
    $('wrap-observed').hidden = !hist;
    $('chk-observed').disabled = !landsat;
    $('wrap-scale').querySelectorAll('input').forEach((i) => { i.disabled = isDiff() || (S.ind === 'UTFVI' && !isDiff()); });
    $('side-warning').hidden = !(hist && landsat && META.meta.months_without_landsat.includes(S.month));
  }

  // Hiệu ứng 'Đang tải…'
  let busy = 0;
  function loading(on) {
    busy = Math.max(0, busy + (on ? 1 : -1));
    document.body.classList.toggle('is-loading', busy > 0);
    $('map-loading').hidden = !(busy > 0 && !playing);
  }
  // refresh(): HÀM TRUNG TÂM - tải giá trị mới rồi vẽ lại tab đang mở
  async function refresh() {
    syncSidebar();
    loading(true);
    try {
      await loadValues();
      renderPhase();
      renderHeader();
      // Tab nào thì gọi hàm vẽ tương ứng
      const jobs = { map: renderMap, history: refreshHistory, forecast: refreshForecast, validation: refreshValidation };
      if (jobs[S.tab]) await jobs[S.tab]();
    } catch (e) {
      console.error(e);
      const m = $('map-msg');
      m.textContent = 'Lỗi tải dữ liệu: ' + e.message;
      m.hidden = false;
    } finally {
      loading(false);
    }
  }

  // Tạo URL /api/values/ theo trạng thái hiện tại
  function valuesUrl(month) {
    const p = { mode: S.mode, indicator: S.ind, month };
    if (S.mode === 'forecast') p.view = S.view;
    if (S.mode === 'history' && S.observedOnly && IND[S.ind].landsat) p.observed_only = 1;
    return '/api/values/?' + qs(p);
  }
  // loadValues(): tải giá trị tháng đang chọn (+ khí hậu nếu xem dự báo, + tháng trước nếu xem lịch sử để so sánh)
  async function loadValues() {
    V = await getJSON(valuesUrl(S.month));
    PREV = null;
    if (S.mode === 'forecast' && S.view === 'forecast') {
      await getJSON(valuesUrl(S.month).replace('view=forecast', 'view=climatology'));   // để so với khí hậu
    }
    if (S.mode === 'history') {
      const i = META.history_months.indexOf(S.month);
      if (i > 0) PREV = await getJSON(valuesUrl(META.history_months[i - 1]));
    }
  }
  // noFc(): chỉ số này không được admin chọn dự báo; fcList(): danh sách chỉ số có dự báo; scoped(): giá trị trong khu vực đang chọn
  const noFc = () => S.mode === 'forecast' && IND[S.ind] && IND[S.ind].forecast === false;
  const fcList = () => META.indicators.filter((i) => i.forecast !== false).map((i) => i.id).join(', ') || 'không có';
  const scoped = (vals) => Object.entries(vals.values).filter(([c]) => inScope(c)).map(([, v]) => v);

  // ---------------- tiêu đề và khung nhận định ----------------
  // renderHeader(): vẽ tiêu đề lớn, dòng phụ, các nhãn và khung 'Nhận định' phía trên các tab
  function renderHeader() {
    const ind = IND[S.ind], d = prec(S.ind), u = unitSfx();
    const name = ind.name.endsWith(`(${S.ind})`) ? `${esc(ind.name.slice(0, -(S.ind.length + 2)))}<span>(${S.ind})</span>` : esc(ind.name);
    $('hero-title').innerHTML = name;
    const modeText = S.mode === 'history' ? phaseOf(S.month).text : `${viewText()} · ${fcMethodText()}`;
    $('hero-subtitle').innerHTML = `${S.month} &nbsp;·&nbsp; ${esc(districtName())} &nbsp;·&nbsp; ${modeText}`;

    const avg = mean(scoped(V));
    let st;
    if (isDiff()) {
      st = Number.isNaN(avg) ? ['status-cyan', 'Chưa có dữ liệu', 'Chưa đủ dữ liệu để tính chênh lệch.']
        : ['status-cyan', `${avg > 0 ? 'Cao hơn' : avg < 0 ? 'Thấp hơn' : 'Bằng'} khí hậu (${sgn(avg, d)}${u})`,
          'Giá trị đang xem là chênh lệch dự báo trừ khí hậu; số dương nghĩa là cao hơn mức khí hậu tham chiếu, không phải giá trị tuyệt đối của chỉ số.'];
    } else st = evalStatus(S.ind, avg);
    if (noFc()) st = ['status-mid', 'Chưa dự báo', `Quản trị viên chưa chọn dự báo chỉ số này (đang dự báo: ${fcList()}). Xem số liệu thật ở chế độ Lịch sử.`];

    let delta = '';
    if (S.mode === 'forecast' && S.view === 'forecast') {
      const clim = cache[valuesUrl(S.month).replace('view=forecast', 'view=climatology')];
      if (clim && !noFc()) {
        const dc = avg - mean(scoped(clim));
        delta = `<span class="hero-tag">Chênh lệch khí hậu: <strong>${sgn(dc, d)}${u}</strong> (${tiny(dc, d) ? 'xấp xỉ' : dc > 0 ? 'cao hơn' : 'thấp hơn'})</span>`;
      }
    } else if (PREV) {
      const dm = avg - mean(scoped(PREV));
      if (!Number.isNaN(dm)) delta = `<span class="hero-tag">So tháng trước (${PREV.month}): <strong>${sgn(dm, d)}${u}</strong> (${tiny(dm, d) ? 'không đổi' : dm > 0 ? 'tăng' : 'giảm'})</span>`;
    }
    $('hero-tags').innerHTML = pill(st[0], st[1]) + `<span class="hero-tag">Trung bình: <strong>${Number.isNaN(avg) ? '—' : fmt(avg, d) + u}</strong></span>` + delta;

    const [sensor, quality, qcls] = sensorInfo();
    $('insight').innerHTML = `<div class="insight-header">${pill(st[0], st[1])}${pill('status-cyan', 'Nguồn: ' + sensor)}${pill(qcls, quality)}</div>
      <strong>${S.mode === 'history' ? 'Hiện trạng' : 'Dự báo'} ${esc(ind.name)} tại ${esc(districtName())} (Tháng ${S.month})</strong><p>${esc(st[2])}</p>`;
  }

  // ---------------- bản đồ ----------------
  // initMap(): tạo bản đồ Leaflet.
  // [SUA-BAN-DO] setView([vĩ độ, kinh độ], mức phóng) = vị trí và mức phóng lúc mở trang
  function initMap() {
    map = L.map('map', { preferCanvas: true, zoomSnap: 0.25 }).setView([10.78, 106.7], 10);
    // Nền OpenStreetMap tiêu chuẩn (hoàn toàn miễn phí, không yêu cầu API key, hiển thị địa danh tiếng Việt rõ ràng)
    const osm = L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', {
      maxZoom: 19, referrerPolicy: 'strict-origin-when-cross-origin',
      attribution: '&copy; OpenStreetMap contributors' }).addTo(map);
    // Nền xám tối giản (Esri Gray Canvas - miễn phí, không cần API key, tối ưu cho hiển thị ô lưới nhiệt)
    const esriGray = L.tileLayer('https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/World_Light_Gray_Base/MapServer/tile/{z}/{y}/{x}', {
      maxZoom: 16, attribution: 'Tiles &copy; Esri &mdash; Esri, DeLorme, NAVTEQ' });
    // Nền địa hình (Esri World Topo Map - miễn phí, không cần API key)
    const esriTopo = L.tileLayer('https://server.arcgisonline.com/ArcGIS/rest/services/World_Topo_Map/MapServer/tile/{z}/{y}/{x}', {
      maxZoom: 19, attribution: 'Tiles &copy; Esri' });
    // [SUA-BAN-DO] Danh sách bản đồ nền cho người dùng chọn (nút lớp ở góc dưới phải). Thêm/bớt nền ở đây
    map._bases = {
      'OpenStreetMap (Chuẩn)': osm,
      'Bản đồ xám (Esri Canvas)': esriGray,
      'Bản đồ địa hình (Esri Topo)': esriTopo,
    };
    // Thước tỉ lệ, nút 'Tới khu vực', khung chú giải màu
    L.control.scale({ position: 'bottomleft' }).addTo(map);
    const locate = L.control({ position: 'topleft' });
    locate.onAdd = () => {
      const b = L.DomUtil.create('button', 'map-locate-control');
      b.type = 'button';
      b.innerHTML = '<span aria-hidden="true">⌖</span><span>Tới khu vực</span>';
      L.DomEvent.disableClickPropagation(b);
      L.DomEvent.on(b, 'click', zoomToScope);
      return b;
    };
    locate.addTo(map);
    legend = L.control({ position: 'topright' });
    legend.onAdd = () => L.DomUtil.create('div', 'map-legend');
    legend.addTo(map);
  }

  // drawGeometry(): vẽ 1.981 ô lưới (ban đầu trong suốt) + ranh giới quận; bấm 1 ô = chọn quận của ô đó
  function drawGeometry(cells, dists) {
    cellLayer = L.geoJSON(cells, {
      style: () => ({ stroke: false, fillOpacity: 0 }),
      onEachFeature: (f, layer) => {
        layer.on('click', () => selectDistrict(f.properties.district_id));
        layer.bindTooltip(() => cellTooltip(f.properties), { sticky: true });
      },
    }).addTo(map);
    // [SUA-MAU] Màu / độ dày đường ranh giới quận
    distLayer = L.geoJSON(dists, { interactive: false, style: () => ({ color: '#9fb3c8', weight: 0.6, fill: false, opacity: 0.45 }) }).addTo(map);
    L.control.layers(map._bases, { 'Giá trị theo ô (1 km)': cellLayer, 'Ranh giới quận/huyện': distLayer }, { position: 'bottomright' }).addTo(map);
    fitOnce();
  }

  // Phóng bản đồ vừa khung toàn TP hoặc quận đang chọn
  let fitted = false;
  function fitOnce() {
    if (fitted || !distLayer || S.tab !== 'map') return;
    zoomToScope();
    fitted = true;
  }
  function zoomToScope() {
    if (!distLayer) return;
    let b = distLayer.getBounds();
    if (S.district !== null) distLayer.eachLayer((l) => { if (l.feature.properties.district_id === S.district) b = l.getBounds(); });
    map.fitBounds(b, { padding: [28, 28], maxZoom: S.district === null ? 10.5 : 12 });
  }

  // Nội dung hiện khi rê chuột lên 1 ô
  function cellTooltip(p) {
    if (!V) return esc(p.district);
    const v = V.values[p.cell_id];
    let txt = v === undefined ? 'không có giá trị' : (isDiff() ? sgn(v, prec(S.ind)) : fmt(v, prec(S.ind))) + unitSfx();
    const k = V.classes && V.classes[p.cell_id];
    if (k) txt = `${classNames()[k - 1]} (UTFVI ${fmt(v, 4)})`;
    return `<b>${esc(p.district)}</b> — ${txt}`;
  }

  // colorRange(): khoảng giá trị để tô màu (Tự động: phân vị 1-99% của tháng; Cố định: theo toàn lịch sử)
  function colorRange() {
    const vals = scoped(V).sort((a, b) => a - b);
    if (isDiff()) {
      const abs = vals.map(Math.abs).sort((a, b) => a - b);
      const mx = Math.max(quantile(abs, 0.99) || 0, 1e-6);
      return { lo: -mx, hi: mx, label: 'Chênh lệch khí hậu' };
    }
    if (S.scale === 'fixed' || !vals.length) return { lo: V.range[0], hi: V.range[1], label: 'Chuẩn toàn bộ lịch sử' };
    let lo = quantile(vals, 0.01), hi = quantile(vals, 0.99);
    if (lo >= hi) { lo = vals[0]; hi = vals[vals.length - 1]; }
    if (lo >= hi) { const p = Math.max(Math.abs(lo) * 0.01, 1e-4); lo -= p; hi += p; }
    return { lo, hi, label: `Động tháng ${S.month}` };
  }

  // renderMap(): TÔ MÀU BẢN ĐỒ theo giá trị tháng đang xem, rồi vẽ chú giải, thẻ số liệu, bảng xếp hạng
  async function renderMap() {
    const useClasses = !!V.classes;
    const rg = useClasses ? null : colorRange();
    lastRange = rg;
    const pal = isDiff() ? 'diff' : IND_PALETTE[S.ind];
    const mapEl = $('map');
    if (!REDUCED && !mapEl.classList.contains('map-fading')) { mapEl.classList.add('map-fading'); void mapEl.offsetWidth; }
    // Tô màu từng ô: UTFVI dùng 6 màu theo mức; chỉ số khác lấy màu theo bảng màu. Ô ngoài quận đang chọn bị làm mờ (0.15)
    if (cellLayer) {
      cellLayer.setStyle((f) => {
        const id = f.properties.cell_id, v = V.values[id];
        if (v === undefined) return { stroke: false, fillOpacity: 0 };
        const col = useClasses ? CLASS_COLORS[(V.classes[id] || 1) - 1] : ramp(pal, (v - rg.lo) / (rg.hi - rg.lo));
        return { stroke: false, fillColor: col, fillOpacity: inScope(id) ? 0.85 : 0.15 };
      });
    }
    requestAnimationFrame(() => mapEl.classList.remove('map-fading'));
    $('map-month-badge').innerHTML = `<b>${mmyy(S.month)}</b><span>${esc(phaseOf(S.month).short)}</span>`;
    $('map-month-badge').className = 'map-month-badge ' + phaseOf(S.month).cls;
    // Đường ranh của quận đang chọn tô đậm màu cyan
    if (distLayer) {
      distLayer.setStyle((f) => (f.properties.district_id === S.district
        ? { color: C.cyan, weight: 2.4, fill: false, opacity: 1 }
        : { color: '#9fb3c8', weight: 0.6, fill: false, opacity: 0.45 }));
    }
    // Thông báo đặc biệt trên bản đồ (chưa dự báo, thiếu ảnh Landsat, ERA5 chưa phát hành...)
    const msg = $('map-msg');
    if (noFc()) {
      msg.textContent = `Chưa dự báo ${IND[S.ind].name}: quản trị viên chỉ chọn dự báo cho ${fcList()}. Bản đồ để trống (không phải giá trị 0). Chuyển sang chế độ Lịch sử để xem số liệu thật.`;
      msg.hidden = false;
    } else if (V.landsat_missing) {
      msg.textContent = V.n_cells === 0
        ? `Tháng ${S.month} không có ảnh Landsat đủ sạch mây. Bỏ chọn "Chỉ hiển thị ô có ảnh Landsat quan sát thật" để xem giá trị nội suy.`
        : `Tháng ${S.month} không có ảnh Landsat đủ sạch mây: giá trị đang hiển thị là nội suy.`;
      msg.hidden = false;
    } else if (V.era5_missing) {
      msg.textContent = `ERA5-Land chưa phát hành số liệu tháng ${mmyy(S.month)} (thường trễ 2–3 tháng): chỉ số này ghi "chưa có". Chuyển sang chế độ Dự báo để xem giá trị dự báo của tháng này.`;
      msg.hidden = false;
    } else if (S.mode === 'forecast' && V.has_forecast === false) {
      msg.textContent = `Tháng ${mmyy(S.month)} đã có số thật cho chỉ số này (xem ở chế độ Lịch sử); dự báo chỉ tính cho các tháng chưa có dữ liệu.`;
      msg.hidden = false;
    } else msg.hidden = true;

    // Khung giải thích phía trên bản đồ khi xem dự báo
    const info = $('map-info');
    if (S.mode === 'forecast' && V.reliability && !noFc()) {
      const r = V.reliability, valueDesc = { forecast: 'Dự báo mô hình', climatology: 'Khí hậu tham chiếu', diff: 'Chênh lệch dự báo − khí hậu' }[S.view];
      info.innerHTML = isClimMethod()
        ? `Đang xem <strong>${valueDesc} · ${esc(IND[S.ind].name)} · ${S.month} · ${esc(districtName())}</strong>. Tầm <strong>${V.horizon} tháng</strong> vượt quá tầm đã kiểm định của mô hình (1–${META.model_horizon} tháng) nên giá trị là <strong>đường cơ sở khí hậu</strong> (trung bình cùng tháng 2020–2025 của từng ô): <strong>độ tin cậy thấp</strong>, dùng để tham khảo xu hướng mùa.`
          + (isDiff() ? ' Vì dự báo ở tầm này <strong>chính bằng</strong> khí hậu, chênh lệch = <strong>0 ở mọi ô (màu trắng)</strong>: nghĩa là "không có tín hiệu bất thường", <strong>không phải thiếu dữ liệu</strong>.' : '')
        : `Đang xem <strong>${valueDesc} · ${esc(IND[S.ind].name)} · ${S.month} · ${esc(districtName())}</strong>. Mô hình <strong>XGBoost</strong>, tầm dự báo <strong>${V.horizon} tháng</strong>; độ tin cậy toàn thành phố tại tầm này: <strong>${esc(r.reliability)}</strong> (${sgn(r.vs_climatology_pct, 1)}% RMSE so với khí hậu; số âm nghĩa là tốt hơn).`;
      info.classList.toggle('warning', isClimMethod());
      info.hidden = false;
    } else info.hidden = true;

    renderLegend(rg, pal);
    renderMetrics();
    renderRanking();
  }

  // renderLegend(): vẽ CHÚ GIẢI MÀU ở góc trên phải bản đồ
  function renderLegend(rg, pal) {
    const el = legend.getContainer(), ind = IND[S.ind], d = prec(S.ind);
    const meta = (badge) => `<div class="map-legend-meta"><span>${S.month} · ${esc(districtName())}</span><span class="map-legend-badge">${esc(badge)}</span></div>`;
    if (V.classes) {
      const ks = Object.entries(V.classes).filter(([c]) => inScope(c)).map(([, k]) => k);
      const t = META.meta.utfvi_thresholds;
      const ranges = ['≤ 0', `0 – ${t[1]}`, `${t[1]} – ${t[2]}`, `${t[2]} – ${t[3]}`, `${t[3]} – ${t[4]}`, `> ${t[4]}`];
      el.innerHTML = `<div class="map-legend-title">Mức cảnh báo UTFVI</div>${meta('Phân cấp UTFVI')}<div class="map-legend-classes">` +
        classNames().map((n, i) => `<div class="map-legend-class"><div class="map-legend-class-left"><span class="map-legend-swatch" style="background:${CLASS_COLORS[i]}"></span><span>${esc(n)} <small>(${ranges[i]})</small></span></div>
          <span class="map-legend-pct">${ks.length ? fmt(ks.filter((k) => k === i + 1).length / ks.length * 100, 1) + '%' : '—'}</span></div>`).join('') + '</div>';
      return;
    }
    const tick = (v) => (tiny(v, d) ? 0 : v);             // tránh hiện "-0,0"
    const ticks = [0, 1, 2, 3, 4].map((i) => `<span>${fmt(tick(rg.lo + (rg.hi - rg.lo) * i / 4), d)}</span>`).join('');
    const sem = LEVEL_SEMANTICS[S.ind];
    const labels = isDiff() ? '<span>◀ Thấp hơn khí hậu</span><span>Chuẩn (0)</span><span>Cao hơn khí hậu ▶</span>'
      : `<span>◀ Thấp (${sem[0]})</span><span>Trung bình</span><span>Cao (${sem[1]}) ▶</span>`;
    const title = (isDiff() ? 'Chênh ' : '') + ind.name + (ind.unit ? ` (${ind.unit})` : '');
    el.innerHTML = `<div class="map-legend-title">${esc(title)}</div>${meta(rg.label)}<div class="map-legend-ticks">${ticks}</div>
      <div class="map-legend-gradient" style="background:linear-gradient(90deg,${PALETTES[pal].join(',')})"></div>
      <div class="map-legend-labels">${labels}</div><div class="map-legend-unit">Đơn vị: ${esc(ind.unit || 'không thứ nguyên')}</div>`;
  }

  // [SUA-CHI-SO] alertMetric(): thẻ số liệu thứ 3 'Tỉ lệ ô ...' - mỗi chỉ số có 1 ngưỡng riêng
  function alertMetric(vals, classes) {
    const share = (f) => (vals.length ? vals.filter(f).length / vals.length * 100 : 0);
    if (isDiff()) return ['Tỉ lệ ô cao hơn khí hậu', share((v) => v > 0), 'Tỉ lệ ô có chênh lệch dự báo − khí hậu dương.'];
    if (classes) return ['Tỉ lệ ô cảnh báo nhiệt', classes.length ? classes.filter((k) => k >= 4).length / classes.length * 100 : 0, 'Tỉ lệ ô ở mức UTFVI Mạnh, Rất mạnh hoặc Cực mạnh (mức 4–6).'];
    const cityMean = mean(Object.values(V.values));
    const metrics = {
      T2M: ['Tỉ lệ ô nóng hơn TB thành phố', share((v) => v > cityMean), 'Tỉ lệ ô có nhiệt độ không khí cao hơn trung bình toàn thành phố cùng tháng.'],
      PRECIP: ['Tỉ lệ ô mưa nhiều hơn TB thành phố', share((v) => v > cityMean), 'Tỉ lệ ô có lượng mưa cao hơn trung bình toàn thành phố cùng tháng.'],
      LST: ['Tỉ lệ ô nhiệt rất cao (>38°C)', share((v) => v > 38), 'Tỉ lệ ô có nhiệt độ bề mặt trên 38 °C.'],
      NDVI: ['Tỉ lệ ô thảm xanh thấp (<0.30)', share((v) => v < 0.3), 'Tỉ lệ ô có NDVI dưới 0,30.'],
      NDBI: ['Tỉ lệ ô bê tông hóa cao (>0)', share((v) => v > 0), 'Tỉ lệ ô có chỉ số xây dựng NDBI dương (mật độ công trình và bê tông hóa cao).'],
      TVDI: ['Tỉ lệ ô hạn vừa – nặng', share((v) => v >= 0.6), 'Tỉ lệ ô có TVDI từ 0,60 trở lên.'],
      NO2: ['Tỉ lệ ô NO₂ cao (>75)', share((v) => v > 75), 'Tỉ lệ ô có cột NO₂ trên 75 µmol/m².'],
      CO: ['Tỉ lệ ô CO cao (>38)', share((v) => v > 38), 'Tỉ lệ ô có cột CO trên 38 mmol/m².'],
      AOD: ['Tỉ lệ ô sol khí cao (>0.30)', share((v) => v > 0.3), 'Tỉ lệ ô có AOD trên 0,30.'],
      UTFVI: ['Tỉ lệ ô UTFVI dương', share((v) => v > 0), 'Tỉ lệ ô nóng hơn trung bình toàn thành phố.'],
    };
    return metrics[S.ind] || ['Tỉ lệ ô trên TB thành phố', share((v) => v > cityMean), 'Tỉ lệ ô có giá trị cao hơn trung bình toàn thành phố.'];
  }

  // metricCard(): mã HTML của 1 thẻ số liệu
  function metricCard(label, value, delta, deltaCls, help) {
    return `<div class="metric reveal"${help ? ` title="${esc(help)}"` : ''}><div class="metric-label">${esc(label)}${help ? ' ⓘ' : ''}</div>
      <div class="metric-value">${value}</div>${delta ? `<span class="metric-delta ${deltaCls}">${esc(delta)}</span>` : ''}</div>`;
  }

  // renderMetrics(): 4 thẻ số liệu dưới bản đồ (trung bình, biên độ, tỉ lệ cảnh báo, số ô)
  function renderMetrics() {
    const d = prec(S.ind), u = unitSfx();
    const all = Object.values(V.values), vals = scoped(V);
    const classes = V.classes ? Object.entries(V.classes).filter(([c]) => inScope(c)).map(([, k]) => k) : null;
    const cityMean = mean(all), areaMean = mean(vals);
    const range = vals.length ? `${fmt(Math.min(...vals), d)} — ${fmt(Math.max(...vals), d)}${u}` : '—';
    const [aLabel, aVal, aHelp] = alertMetric(vals, classes);
    const f = (v) => (Number.isNaN(v) ? '—' : isDiff() ? sgn(v, d) : countSpan(v, d, ''));
    const aShow = all.length ? countSpan(aVal, 1, '%') : '—';
    const fu = (v) => (Number.isNaN(v) ? '—' : f(v) + u);
    let html;
    // Chưa chọn quận: số liệu toàn TP; đã chọn quận: so sánh quận với toàn TP
    if (S.district === null) {
      let delta = null;
      if (S.mode === 'forecast' && S.view === 'forecast') {
        const clim = cache[valuesUrl(S.month).replace('view=forecast', 'view=climatology')];
        if (clim && all.length) delta = `${sgn(cityMean - mean(Object.values(clim.values)), d)}${u} so với khí hậu`;
      } else if (PREV) delta = `${sgn(cityMean - mean(Object.values(PREV.values)), d)}${u} so với ${PREV.month}`;
      html = metricCard('Trung bình toàn TP', fu(cityMean), delta, delta && delta.startsWith('-') ? 'delta-down' : 'delta-up')
        + metricCard('Biên độ dao động (Min — Max)', range)
        + metricCard(aLabel, aShow, null, '', aHelp)
        + metricCard('Số ô có dữ liệu', `${fmt(all.length, 0)} ô`, `${fmt(all.length / 1981 * 100, 0)}% lưới TP`, 'delta-off');
    } else {
      const diff = areaMean - cityMean;
      html = metricCard(`Trung bình ${districtName()}`, fu(areaMean), all.length ? `${sgn(diff, d)}${u} so với toàn TP` : null, diff < 0 ? 'delta-down' : 'delta-up')
        + metricCard('Trung bình toàn thành phố', fu(cityMean))
        + metricCard(aLabel, aShow, null, '', aHelp)
        + metricCard(`Biên độ ${districtName()}`, range, `${fmt(vals.length, 0)} ô (${fmt(vals.length / Math.max(all.length, 1) * 100, 1)}% TP)`, 'delta-off');
    }
    $('metrics').innerHTML = html;
    animateCounts($('metrics'));
  }

  // renderRanking(): BẢNG XẾP HẠNG QUẬN (tính ngay trên trình duyệt từ giá trị các ô)
  function renderRanking() {
    const d = prec(S.ind), u = unitSfx();
    const acc = {};
    Object.entries(V.values).forEach(([c, v]) => {
      const id = CELL[c].district_id, a = acc[id] || (acc[id] = { sum: 0, n: 0, strong: 0, nk: 0 });
      a.sum += v; a.n += 1;
      const k = V.classes && V.classes[c];
      if (k) { a.nk += 1; a.strong += k >= 4 ? 1 : 0; }
    });
    const rows = Object.entries(acc).map(([id, a]) => ({ id: Number(id), name: DIST[id].name, mean: a.sum / a.n, n: a.n, strong: a.nk ? a.strong / a.nk * 100 : null }))
      .sort((a, b) => b.mean - a.mean);
    const levels = { NDVI: { 'Rất cao': 'status-low', 'Cao': 'status-low', 'Trung bình': 'status-mid', 'Thấp': 'status-high' } };
    const lvCls = isDiff() ? null : (levels[S.ind] || { 'Rất cao': 'status-high', 'Cao': 'status-high', 'Trung bình': 'status-mid', 'Thấp': 'status-low' });
    // Mức tương đối theo thứ hạng: top 10% 'Rất cao', 10-35% 'Cao', 35-70% 'Trung bình', còn lại 'Thấp'
    rows.forEach((r, i) => {
      r.rank = i + 1;
      const p = i / rows.length;
      r.level = p < 0.1 ? 'Rất cao' : p < 0.35 ? 'Cao' : p < 0.7 ? 'Trung bình' : 'Thấp';
    });
    const showCls = !!V.classes;
    // [SUA-GIAO-DIEN] Các cột của bảng xếp hạng (xoá 1 phần tử { label: ... } để bỏ 1 cột)
    const cols = [
      { label: 'Xếp hạng', html: (r) => `<span class="rank-number${r.rank <= 3 ? ' is-top' : ''}">${String(r.rank).padStart(2, '0')}</span>` },
      { label: 'Khu vực', get: (r) => r.name + (DIST[r.id].n_cells < 10 ? ' *' : '') },
      { label: (isDiff() ? 'Chênh ' : 'Chỉ số ') + S.ind, num: true, get: (r) => (isDiff() ? sgn(r.mean, d) : fmt(r.mean, d)) },
      { label: 'Số ô', get: (r) => r.n },
    ];
    if (showCls) cols.push({ label: 'Tỉ lệ ô mức Mạnh trở lên (%)', get: (r) => fmt(r.strong, 1) });
    const mn = Math.min(...rows.map((x) => x.mean)), mx = Math.max(...rows.map((x) => x.mean));
    cols.push({ label: 'So sánh', html: (r) => `<div class="rank-bar"><span style="--w:${mx > mn ? Math.max(4, (r.mean - mn) / (mx - mn) * 100) : 50}%"></span></div>` });
    cols.push({ label: 'Mức tương đối', html: (r) => pill(lvCls ? lvCls[r.level] : 'status-cyan', r.level) });
    const opts = { rowId: (r) => r.id, selected: (r) => r.id === S.district };
    $('rank-top').innerHTML = table(cols, rows.slice(0, 5), opts);
    $('rank-all-summary').textContent = `Xem tất cả ${rows.length} quận / huyện`;
    $('rank-all').innerHTML = table(cols, rows, opts);
    $('rank-all-wrap').hidden = rows.length <= 5;
    document.querySelectorAll('#rank-top tr.click, #rank-all tr.click').forEach((tr) => tr.addEventListener('click', () => {
      const id = Number(tr.dataset.id);
      selectDistrict(S.district === id ? null : id);
    }));
    const sel = rows.find((r) => r.id === S.district);
    const co = $('rank-callout');
    if (sel) {
      co.innerHTML = `📍 Khu vực đang chọn: <strong>${esc(sel.name)}</strong> đang xếp hạng <strong>#${String(sel.rank).padStart(2, '0')}/${rows.length}</strong> với giá trị trung bình <strong>${isDiff() ? sgn(sel.mean, d) : fmt(sel.mean, d)}${u}</strong> (mức phân vị tương đối: <strong>${sel.level}</strong>).`;
      co.hidden = false;
    } else co.hidden = true;
    $('rank-caption').textContent = 'Quận có ít ô lưới (dưới 10 ô, đánh dấu *) thì giá trị trung bình dao động mạnh hơn và kém tin cậy.'
      + (WEATHER.includes(S.ind) ? ' Với T2M và lượng mưa (ERA5-Land, ô gốc khoảng 9 km), nhiều quận nội thành nằm chung một ô nên có giá trị bằng nhau; thứ hạng giữa các quận này không có ý nghĩa.' : '');
  }

  // ---------------- xuất CSV (máy chủ kiểm tra đăng nhập) ----------------
  // Hộp thoại yêu cầu đăng nhập khi bấm Xuất CSV mà chưa đăng nhập
  function authModal() {
    const next = encodeURIComponent(location.pathname + location.search + '#' + S.tab);
    $('m-login').href = `${document.body.dataset.login}?next=${next}`;
    $('m-signup').href = `${document.body.dataset.signup}?next=${next}`;
    $('auth-modal').hidden = false;
  }
  // toast(): thông báo nhỏ ở góc màn hình, tự ẩn sau 3,2 giây
  function toast(msg, cls = '') {
    const t = $('toast');
    t.className = 'toast ' + cls; t.textContent = msg; t.hidden = false;
    clearTimeout(t._h); t._h = setTimeout(() => { t.hidden = true; }, 3200);
  }
  // exportCsv(): gọi /api/export/ rồi tải file CSV về máy
  async function exportCsv() {
    if (!V) return;
    if (document.body.dataset.auth !== '1') return authModal();
    const p = { mode: S.mode, indicator: S.ind, month: S.month, district: districtParam() };
    if (S.mode === 'forecast') p.view = S.view;
    if (S.mode === 'history' && S.observedOnly && IND[S.ind].landsat) p.observed_only = 1;
    const r = await fetch('/api/export/?' + qs(p), { credentials: 'same-origin' });
    if (r.status === 401) return authModal();
    if (!r.ok) return toast('Không xuất được: ' + ((await r.json()).error || r.statusText), 'error');
    const blob = await r.blob();
    const name = (r.headers.get('Content-Disposition') || '').match(/filename="([^"]+)"/);
    const a = document.createElement('a');
    a.href = URL.createObjectURL(blob);
    a.download = name ? name[1] : `${S.ind}_${S.month}.csv`;
    a.click();
    URL.revokeObjectURL(a.href);
    toast(`Đã xuất ${r.headers.get('X-Rows') || ''} ô · ${S.ind} · ${S.month}`, 'ok');
  }

  // ---------------- giai đoạn dữ liệu & dòng thời gian ----------------
  // phaseOf(): giai đoạn của 1 tháng: lịch sử cố định / dữ liệu cập nhật / dự báo XGBoost / khí hậu
  const fcInfo = (m) => (META.forecast_months.find((x) => x.month === m) || {});
  function phaseOf(m) {
    if (S.mode === 'history') {
      return m <= META.train_end
        ? { cls: 'ph-train', short: 'Lịch sử cố định', text: `Lịch sử quan trắc (cố định ${mmyy(META.history_months[0])}–${mmyy(META.train_end)}, dùng huấn luyện)` }
        : { cls: 'ph-obs', short: 'Dữ liệu cập nhật', text: 'Dữ liệu quan trắc mới (admin cập nhật từ 01/2026)' };
    }
    const h = V && V.month === m && V.horizon ? V.horizon : fcInfo(m).horizon;
    return h && h > META.model_horizon
      ? { cls: 'ph-clim', short: `Khí hậu · tầm ${h}`, text: `Đường cơ sở khí hậu, tầm ${h} tháng` }
      : { cls: 'ph-xgb', short: `XGBoost · tầm ${h || ''}`, text: `Dự báo XGBoost, tầm ${h || ''} tháng` };
  }
  function renderPhase() {
    const ph = phaseOf(S.month);
    $('month-phase').className = 'month-phase ' + ph.cls;
    $('month-phase').textContent = ph.text;
  }
  // Nhãn chế độ ở thanh bên, vd 'Lịch sử 01/2020–12/2025'
  function setupLabels() {
    const hm = META.history_months, fm = META.forecast_months;
    $('lbl-mode-history').textContent = `Lịch sử ${mmyy(hm[0])}–${mmyy(hm[hm.length - 1])}`;
    $('lbl-mode-forecast').textContent = fm.length ? `Dự báo ${mmyy(fm[0].month)}–${mmyy(fm[fm.length - 1].month)}` : 'Dự báo';
  }
  // renderTimeline(): thanh dòng thời gian 4 màu phía trên các tab
  function renderTimeline() {
    const hm = META.history_months, fm = META.forecast_months, te = META.train_end;
    const nTrain = hm.filter((m) => m <= te).length, nObs = hm.length - nTrain;
    const nXgb = fm.filter((f) => f.horizon <= META.model_horizon).length, nClim = fm.length - nXgb;
    // độ rộng cố định theo giai đoạn (dễ đọc), số tháng thật ghi trong chữ
    const seg = (cls, n, title, sub) => (n ? `<div class="dt-seg ${cls}" style="flex:${n}" title="${esc(title)}: ${esc(sub)}"><b>${esc(title)}</b><span>${esc(sub)}</span></div>` : '');
    const obsSub = nObs ? `${mmyy(hm[nTrain])}–${mmyy(hm[hm.length - 1])} · ${nObs} tháng` : 'chưa có';
    $('data-timeline').innerHTML =
      seg('ph-train', 2.6, 'Lịch sử cố định', `${mmyy(hm[0])}–${mmyy(te)} · ${nTrain} tháng · huấn luyện`)
      + (nObs ? seg('ph-obs', 1.5, 'Dữ liệu 2026+', obsSub) : `<div class="dt-seg ph-obs is-empty" style="flex:1.5" title="Admin cập nhật từng tháng từ 01/2026"><b>Dữ liệu 2026+</b><span>chờ cập nhật</span></div>`)
      + seg('ph-xgb', nXgb ? 1.5 : 0, 'Dự báo XGBoost', nXgb ? `${mmyy(fm[0].month)}–${mmyy(fm[nXgb - 1].month)} · ${nXgb} tháng` : '')
      + seg('ph-clim', nClim ? 1.8 : 0, 'Khí hậu (tin cậy thấp)', nClim ? `${mmyy(fm[nXgb].month)}–${mmyy(fm[fm.length - 1].month)}` : '');
  }

  // ---------------- chuyển động: phát chuỗi thời gian ----------------
  // setPlaying(): bật/tắt time-lapse
  function setPlaying(on) {
    playing = on;
    const b = $('btn-play');
    b.classList.toggle('is-playing', on);
    b.textContent = on ? '❚❚ Dừng' : '▶ Phát chuỗi thời gian';
    clearTimeout(playTimer);
    if (on) {
      const months = monthList();
      if (months.indexOf(S.month) >= months.length - 1) gotoMonth(0);     // đang ở cuối: chạy lại từ đầu
      playTimer = setTimeout(stepPlay, 250);
    }
  }
  function gotoMonth(i) {
    const months = monthList();
    S.month = months[i];
    $('rng-month').value = i;
    $('month-value').textContent = S.month;
    renderPhase();
  }
  // stepPlay(): sang tháng kế tiếp, vẽ lại, hẹn giờ cho bước sau (tốc độ theo ô chọn Nhanh/Vừa/Chậm)
  async function stepPlay() {
    if (!playing) return;
    const months = monthList(), i = months.indexOf(S.month) + 1;
    if (i >= months.length) { setPlaying(false); return; }
    gotoMonth(i);
    const t0 = performance.now();
    await refresh();
    if (i + 1 < months.length) getJSON(valuesUrl(months[i + 1])).catch(() => {});    // tải trước tháng sau
    if (!playing) return;
    if (i >= months.length - 1) { setPlaying(false); return; }
    playTimer = setTimeout(stepPlay, Math.max(80, Number($('sel-speed').value) - (performance.now() - t0)));
  }

  // ---------------- chuyển động: số liệu chạy ----------------
  // Hiệu ứng số chạy từ giá trị cũ sang giá trị mới
  function countSpan(v, d, sfx) {
    if (v === null || v === undefined || Number.isNaN(v)) return '—';
    return `<span class="countup" data-to="${v}" data-dec="${d}" data-sfx="${esc(sfx)}">${fmt(v, d)}${esc(sfx)}</span>`;
  }
  function animateCounts(root) {
    root.querySelectorAll('.countup').forEach((el, k) => {
      const to = Number(el.dataset.to), d = Number(el.dataset.dec), sfx = el.dataset.sfx;
      const key = S.ind + '|' + k, from = lastCount[key] ?? to;
      lastCount[key] = to;
      if (REDUCED || from === to) return;
      const t0 = performance.now(), dur = 550;
      const tick = (t) => {
        const q = Math.min(1, (t - t0) / dur), e = 1 - Math.pow(1 - q, 3);
        el.textContent = fmt(from + (to - from) * e, d) + sfx;
        if (q < 1) requestAnimationFrame(tick);
      };
      requestAnimationFrame(tick);
    });
  }


  // ---------------- biểu đồ ----------------
  // Vạch dọc: tháng thiếu Landsat (xám, nét đứt) và tháng đang chọn (trắng)
  const markerPlugin = {
    id: 'markers',
    afterDatasetsDraw(chart, args, o) {
      const { ctx, chartArea: a, scales: { x } } = chart;
      const draw = (m, color, dash, w) => {
        const i = chart.data.labels.indexOf(m);
        if (i < 0) return;
        const px = x.getPixelForValue(i);
        ctx.save(); ctx.strokeStyle = color; ctx.lineWidth = w; ctx.setLineDash(dash);
        ctx.beginPath(); ctx.moveTo(px, a.top); ctx.lineTo(px, a.bottom); ctx.stroke(); ctx.restore();
      };
      (o.bad || []).forEach((m) => draw(m, 'rgba(160,170,180,.6)', [3, 3], 1));
      if (o.selected) draw(o.selected, 'rgba(241,248,255,.85)', [], 2);
    },
  };

  // lineChart(): vẽ 1 biểu đồ đường Chart.js (dùng chung cho mọi biểu đồ)
  function lineChart(id, labels, datasets, o = {}) {
    const d = prec(S.ind);
    if (charts[id]) charts[id].destroy();
    charts[id] = new Chart($(id), {
      type: 'line',
      data: { labels, datasets },
      plugins: [markerPlugin],
      options: {
        responsive: true, maintainAspectRatio: false,
        // Tháng không có số đo (vd không có ảnh Landsat sạch mây): KHÔNG để đứt khúc mà nối qua bằng đoạn chấm xám,
        // để đường liền mạch nhưng người xem vẫn biết đoạn đó không phải số đo thật.
        spanGaps: true,
        datasets: { line: { segment: {
          borderDash: (ctx) => (ctx.p0.skip || ctx.p1.skip ? [2, 4] : undefined),
          borderColor: (ctx) => (ctx.p0.skip || ctx.p1.skip ? 'rgba(148, 163, 184, .9)' : undefined),
        } } },
        // Chuyển động: các điểm hiện lần lượt từ trái sang phải; tắt khi đang phát time-lapse hoặc người dùng chọn giảm chuyển động
        animation: (REDUCED || playing) ? false : {
          duration: 650, easing: 'easeOutCubic',
          delay: (ctx) => (ctx.type === 'data' && ctx.mode === 'default' ? Math.min(ctx.dataIndex * 7, 600) + ctx.datasetIndex * 60 : 0),
        },
        interaction: { mode: 'index', intersect: false },
        elements: { point: { radius: 2.5 }, line: { borderWidth: 2, tension: 0.2 } },
        scales: {
          x: { grid: { color: C.grid }, ticks: { maxRotation: 0, autoSkip: true, maxTicksLimit: 14, callback: o.xLabel || ((v, i) => labels[i]) } },
          y: { grid: { color: C.grid }, title: { display: true, text: IND[S.ind].name + (IND[S.ind].unit ? ` (${IND[S.ind].unit})` : '') } },
        },
        plugins: {
          legend: { labels: { color: '#334155', usePointStyle: true, boxWidth: 8, filter: (it) => !it.text.startsWith('_') } },
          tooltip: { backgroundColor: '#ffffff', borderColor: '#cbd5e1', borderWidth: 1, titleColor: '#0f172a', bodyColor: '#334155',
            callbacks: { label: (it) => (it.dataset.label.startsWith('_') || it.parsed.y === null ? null : `${it.dataset.label}: ${fmt(it.parsed.y, d + 1)}${unitSfx()}`) } },
          markers: { bad: o.bad || [], selected: o.selected },
        },
      },
    });
  }

  // refreshHistory(): TAB 'BIỂU ĐỒ LỊCH SỬ' - đường lịch sử + đoạn dự báo, và biểu đồ so sánh các năm
  async function refreshHistory() {
    const [s, f] = await Promise.all([
      getJSON(`/api/series/?indicator=${S.ind}&district=${districtParam()}`),
      getJSON(`/api/forecast/?indicator=${S.ind}&district=${districtParam()}`),
    ]);
    const name = IND[S.ind].name;
    $('hist-title').textContent = `Biến động ${name} theo thời gian`;
    const fcMonths = f.forecast.map((r) => r.month), labels = s.months.concat(fcMonths);
    const padF = (a) => a.concat(fcMonths.map(() => null));
    const own = S.district === null ? s.city : s.district;
    const fcLine = new Array(s.months.length - 1).fill(null).concat([own[own.length - 1]], f.forecast.map((r) => r.forecast));
    const ds = [{ label: ALL, data: padF(s.city), borderColor: S.district === null ? C.hist : '#4d6a85', backgroundColor: S.district === null ? C.hist : '#4d6a85' }];
    if (S.district !== null) ds.push({ label: districtName(), data: padF(s.district), borderColor: '#a78bfa', backgroundColor: '#a78bfa' });
    const fcSpan = fcMonths.length ? `${mmyy(fcMonths[0])}–${mmyy(fcMonths[fcMonths.length - 1])}` : '';
    const histEnd = mmyy(s.months[s.months.length - 1]);
    if (fcMonths.length) ds.push({ label: `Dự báo ${fcSpan}`, data: fcLine, borderColor: C.cyan, backgroundColor: C.cyan, borderDash: [4, 4] });
    lineChart('chart-history', labels, ds, { bad: s.months_without_landsat, selected: S.month });
    $('hist-note').textContent = IND[S.ind].landsat
      ? `Trung bình chỉ tính trên ô có quan sát Landsat thật (tháng không có ảnh sạch mây thì không có số đo). Đoạn chấm xám nối qua và vạch xám dọc: tháng không có ảnh Landsat sạch mây (không phải số đo thật); nét đứt cyan: dự báo ${fcSpan} (1–4 tháng đầu: XGBoost; xa hơn: khí hậu, độ tin cậy thấp); vạch sáng: tháng đang chọn.`
      : WEATHER.includes(S.ind)
        ? `Đường nét liền: ERA5-Land (tái phân tích khí hậu) 2020–${histEnd}; nét đứt cyan: dự báo ${fcSpan}; vạch sáng: tháng đang chọn. ERA5-Land có ô gốc khoảng 9 km nên khác biệt giữa các quận rất nhỏ.`
        : `Đường nét liền: quan trắc vệ tinh 2020–${histEnd}; nét đứt cyan: dự báo ${fcSpan}; vạch sáng: tháng đang chọn. NO₂, CO, AOD là lượng trong cột khí quyển, nên đọc theo mùa và theo vùng.`;

    // So sánh các năm theo tháng
    const byYear = {};
    s.months.forEach((m, i) => { const [y, mo] = m.split('-'); (byYear[y] = byYear[y] || new Array(12).fill(null))[Number(mo) - 1] = own[i]; });
    const selYear = S.month.slice(0, 4), selMo = S.month.slice(5, 7);
    const yds = Object.keys(byYear).sort().map((y, i) => ({
      label: y, data: byYear[y], borderColor: YEAR_COLORS[i % YEAR_COLORS.length], backgroundColor: YEAR_COLORS[i % YEAR_COLORS.length],
      borderWidth: y === selYear ? 3.5 : 1.6, pointRadius: y === selYear ? 3 : 1.5, order: y === selYear ? 0 : 1,
    }));
    yds.forEach((x) => { if (x.label !== selYear) { x.borderColor += '8c'; } });
    const mlabels = ['01', '02', '03', '04', '05', '06', '07', '08', '09', '10', '11', '12'];
    lineChart('chart-years', mlabels, yds, { selected: selMo, xLabel: (v, i) => `T${i + 1}` });
    $('years-note').textContent = `Đường đậm: năm ${selYear} (năm của tháng đang chọn); vạch sáng: tháng ${Number(selMo)}. ${S.district === null ? 'Toàn thành phố' : districtName()}.`;
  }

  // refreshForecast(): TAB 'DỰ BÁO' - biểu đồ dự báo, bảng các tháng, bảng độ tin cậy, nhận định
  async function refreshForecast() {
    const f = await getJSON(`/api/forecast/?indicator=${S.ind}&district=${districtParam()}`);
    const d = prec(S.ind), u = unitSfx(), ind = IND[S.ind];
    // Chỉ số không được chọn dự báo -> hiện thông báo thay cho biểu đồ
    if (!f.forecast.length) {
      const avail = META.indicators.filter((i) => i.forecast !== false).map((i) => i.id).join(', ');
      $('fc-title').textContent = `Dự báo ${ind.name}`;
      $('fc-sub').textContent = 'Chỉ số này hiện không được chọn dự báo';
      if (charts['chart-forecast']) { charts['chart-forecast'].destroy(); delete charts['chart-forecast']; }
      $('fc-note').textContent = '';
      $('fc-table').innerHTML = `<div class="callout">Quản trị viên chỉ chọn dự báo cho: <b>${esc(avail || 'không chỉ số nào')}</b>. `
        + 'Chọn một chỉ số trong danh sách đó ở ô "Lớp dữ liệu" để xem dự báo. Lịch sử của chỉ số này vẫn xem được ở tab Biểu đồ lịch sử.</div>';
      $('rel-table').innerHTML = ''; $('fc-notes').innerHTML = '';
      return;
    }

    $('fc-title').textContent = `Dự báo ${ind.name}`;
    $('fc-sub').textContent = `Lịch sử gần đây, dự báo và khí hậu tham chiếu · ${districtName()}`;
    const fm = f.forecast.map((r) => r.month), labels = f.history.months.concat(fm);
    const nH = f.history.months.length, pad = (a) => new Array(nH).fill(null).concat(a);
    const last = f.history.values[nH - 1];
    // Biểu đồ: lịch sử (xám), dải sai số, dự báo (cyan nét đứt), khí hậu (cam)
    lineChart('chart-forecast', labels, [
      { label: 'Lịch sử', data: f.history.values.concat(fm.map(() => null)), borderColor: C.hist, backgroundColor: C.hist },
      { label: '_lower', data: pad(f.forecast.map((r) => r.lower)), borderColor: 'transparent', pointRadius: 0, fill: false },
      { label: 'Khoảng sai số (theo ô)', data: pad(f.forecast.map((r) => r.upper)), borderColor: 'transparent', backgroundColor: 'rgba(22,200,244,.16)', pointRadius: 0, fill: '-1' },
      { label: 'Dự báo', data: new Array(nH - 1).fill(null).concat([last], f.forecast.map((r) => r.forecast)), borderColor: C.cyan, backgroundColor: C.cyan, borderDash: [6, 4] },
      { label: 'Khí hậu', data: pad(f.forecast.map((r) => r.climatology)), borderColor: C.clim, backgroundColor: C.clim, borderDash: [2, 3] },
    ], { selected: S.month, bad: ind.landsat ? META.meta.months_without_landsat : [] });
    $('fc-note').textContent = 'Dải cyan: ' + f.interval_note + ' Đường cyan nối mốc cuối của lịch sử sang các tháng dự báo; vạch sáng: tháng đang chọn.';

    $('fc-table-sub').textContent = `Giá trị dự báo, khí hậu đối sánh và khoảng sai số · ${districtName()}`;
    // Bảng tổng hợp các tháng dự báo
    $('fc-table').innerHTML = table([
      { label: 'Tháng', get: (r) => r.month },
      { label: 'Tầm dự báo', get: (r) => `${r.horizon} tháng` },
      { label: 'Phương pháp', html: (r) => (r.method === 'climatology' ? pill('status-neutral', 'Khí hậu · tin cậy thấp') : pill('status-cyan', 'XGBoost')) },
      { label: 'Giá trị dự báo', num: true, get: (r) => fmt(r.forecast, d) },
      { label: 'Khí hậu', num: true, get: (r) => fmt(r.climatology, d) },
      { label: 'Chênh lệch', num: true, get: (r) => sgn(r.forecast - r.climatology, d) },
      { label: 'Khoảng sai số [thấp — cao]', get: (r) => `${fmt(r.lower, d)} — ${fmt(r.upper, d)}` },
      { label: 'Mức đánh giá', html: (r) => { const s = evalStatus(S.ind, r.forecast); return pill(s[0], s[1]); } },
    ], f.forecast, { selected: (r) => r.month === S.month });

    $('rel-sub').textContent = `${ind.name} · đánh giá gộp toàn thành phố · áp dụng cùng cho khu vực đang xem: ${districtName()}`;
    const selH = S.mode === 'forecast' ? (META.forecast_months.find((x) => x.month === S.month) || {}).horizon : null;
    // Bảng độ tin cậy theo tầm 1-4 tháng
    $('rel-table').innerHTML = table([
      { label: 'Dự báo trước (tháng)', get: (r) => r.horizon },
      { label: 'Độ tin cậy', html: (r) => pill(REL_CLS[r.reliability] || 'status-mid', r.reliability) },
      { label: 'RMSE mô hình', num: true, get: (r) => fmt(r.rmse_model, d + 2) },
      { label: 'RMSE khí hậu', num: true, get: (r) => fmt(r.rmse_climatology, d + 2) },
      { label: 'So khí hậu (%)', num: true, get: (r) => sgn(r.vs_climatology_pct, 2) },
    ], f.reliability, { selected: (r) => r.horizon === selH });

    const cur = f.forecast.find((r) => r.month === S.month) || f.forecast[0];
    const diff = cur.forecast - cur.climatology;
    // [SUA-CHI-SO] Ngưỡng coi là 'xấp xỉ khí hậu' của từng chỉ số
    const near = { UTFVI: 0.001, NDVI: 0.001, NDBI: 0.005, TVDI: 0.001, AOD: 0.001, T2M: 0.1, PRECIP: 2 }[S.ind] ?? 0.2;
    const note = Math.abs(diff) < near
      ? `Dự báo ${S.ind} tháng ${cur.month} tại ${districtName()} xấp xỉ mức khí hậu (${fmt(cur.forecast, d)}${u} so với ${fmt(cur.climatology, d)}${u}).`
      : `Dự báo ${S.ind} tháng ${cur.month} tại ${districtName()} đạt ${fmt(cur.forecast, d)}${u}, ${diff > 0 ? 'cao hơn' : 'thấp hơn'} mức khí hậu ${fmt(Math.abs(diff), d)}${u}.`;
    // [SUA-CHI-SO] Câu cảnh báo riêng cho từng chỉ số (khung màu vàng ở tab Dự báo)
    const warn = {
      CO: 'Mức cải thiện của CO ở dự báo 2–3 tháng (−32%, −34%) là bất thường và không ổn định qua các giai đoạn kiểm thử, không được coi là năng lực dự báo.',
      AOD: 'AOD chỉ tốt hơn khí hậu ở dự báo 1 tháng, mức nhỏ; chuỗi AOD có bước nhảy đầu 2022 chưa rõ nguyên nhân.',
      LST: 'LST: mô hình ngang khí hậu; phần lớn sai số là lệch chung của cả thành phố theo tháng, không dự báo được.',
      NO2: 'NO₂: mô hình ngang hoặc kém khí hậu và dự báo thấp ở các tháng có giá trị cao.',
      TVDI: 'TVDI: mô hình chỉ nhỉnh hơn khí hậu ở dự báo 1 tháng.',
      UTFVI: 'UTFVI: cải thiện so với khí hậu chủ yếu ở dự báo 1 tháng và ở khác biệt giữa các ô.',
      NDVI: 'NDVI là chỉ số mô hình tốt hơn khí hậu rõ nhất; R² cao một phần vì khí hậu đã giải thích phần lớn biến động.',
      NDBI: 'NDBI: mô hình tốt hơn khí hậu ở dự báo 1 tháng (−5,6% RMSE kiểm thử 2026); bề mặt xây dựng thay đổi chậm nên dự báo bám sát khí hậu.',
      T2M: 'T2M: mô hình ngang khí hậu ở dự báo 1 tháng và kém hơn rõ ở 2–4 tháng; dừng sớm thường chỉ giữ 1–3 cây, tức mô hình gần như trở về khí hậu.',
      PRECIP: 'Lượng mưa: mô hình không tốt hơn khí hậu ở giai đoạn nào (kiểm thử 2026 kém hơn 21,8%); lượng mưa tháng gần như không dự báo được từ dữ liệu quá khứ.',
    }[S.ind];
    let fold = '';
    const bt = (META.meta.weather_backtest || []).filter((x) => x.indicator === S.ind);
    if (bt.length) {
      fold = '<div class="section-title"><div><h2>Đánh giá 4 giai đoạn (dự báo trước 1 tháng)</h2><p>Kiểm thử lần lượt 2023, 2024, 2025 và 1–8/2026, mỗi lần huấn luyện bằng dữ liệu trước đó</p></div></div>'
        + table([
          { label: 'Giai đoạn', get: (r) => r.fold },
          { label: 'So khí hậu (%)', num: true, get: (r) => sgn(r.vs_climatology_pct, 1) },
          { label: 'Tháng thắng khí hậu', get: (r) => `${r.wins}/${r.months}` },
          { label: 'Số cây (dừng sớm)', get: (r) => r.trees },
        ], bt);
    }
    $('fc-notes').innerHTML = `<div class="callout warning"><strong>Nhận định ${S.ind} (${cur.month}).</strong> ${esc(note)} ${esc(warn)}</div>
      <div class="callout"><strong>Cách diễn giải.</strong> Dự báo cuốn chiếu: ${f.issued ? `lập từ dữ liệu đến ${mmyy(f.issued)}; ` : ''}1–${f.model_horizon} tháng đầu dùng XGBoost, các tháng xa hơn là đường cơ sở khí hậu (độ tin cậy thấp). Khi có số thật của tháng mới, dự báo được làm lại tự động. Với phần lớn chỉ số, dự báo gần với khí hậu theo tháng. Mô hình thể hiện tốt hơn khác biệt không gian giữa các khu vực (NDVI, UTFVI) so với biến động chung của toàn thành phố.</div>` + fold;
  }

  // refreshValidation(): TAB 'KIỂM ĐỊNH DỰ BÁO' - so sánh thực tế / mô hình / khí hậu
  async function refreshValidation() {
    const v = await getJSON(`/api/validation/?indicator=${S.ind}&district=${districtParam()}`);
    const d = prec(S.ind), ind = IND[S.ind], m = v.metrics;

    $('val-title').textContent = `Kiểm định dự báo · ${ind.name}`;
    const empty = !v.months.length;
    $('val-empty').hidden = !empty;
    $('val-body').hidden = empty;
    if (empty) {
      $('val-sub').textContent = `Đối chiếu dự báo trước 1 tháng với số thật · ${districtName()}`;
      $('val-empty').innerHTML = `<div class="empty-icon">⌛</div><strong>Chưa có tháng nào để kiểm định</strong>`
        + `<p>Lịch sử ${mmyy(META.history_months[0])}–${mmyy(META.train_end)} dùng để huấn luyện nên không dùng để kiểm định. Mỗi khi quản trị viên cập nhật một tháng mới (từ 01/2026), dự báo đã lập trước đó cho tháng ấy sẽ được đối chiếu với số thật và hiện ở đây.</p>`
        + `<p class="muted">Kết quả đánh giá khi xây dựng mô hình (4 giai đoạn 2023–2026) xem ở tab Dự báo → "Độ tin cậy dự báo theo tầm".</p>`;
      return;
    }
    const valSpan = v.months.length ? `${mmyy(v.months[0])}–${mmyy(v.months[v.months.length - 1])}` : '';
    $('val-sub').textContent = `Tháng ${valSpan} · So sánh thực tế quan trắc, mô hình và khí hậu · ${districtName()}`;
    lineChart('chart-validation', v.months, [
      { label: 'Thực tế', data: v.actual, borderColor: C.actual, backgroundColor: C.actual },
      { label: 'Mô hình', data: v.forecast, borderColor: C.cyan, backgroundColor: C.cyan },
      { label: 'Khí hậu', data: v.climatology, borderColor: C.clim, backgroundColor: C.clim },
    ], { selected: v.months.includes(S.month) ? S.month : null });
    $('val-note').textContent = `Kiểm định dự báo trước 1 tháng, ${valSpan} (${v.months.length} tháng; mỗi tháng mới có số thật được tự động thêm vào); dùng ${fmt(m.n, 0)} cặp ô–tháng. Vạch sáng đánh dấu tháng đang chọn nếu thuộc giai đoạn kiểm định.`;
    const maePct = m.mae_clim ? (m.mae_model / m.mae_clim - 1) * 100 : null;
    const lab = relLabel(S.ind, m.vs_climatology_pct);
    $('val-metrics').innerHTML =
      metricCard('RMSE mô hình (theo ô)', fmt(m.rmse_model, d + 2), `${sgn(m.vs_climatology_pct, 2)}% so với khí hậu`, m.vs_climatology_pct < 0 ? 'delta-up' : 'delta-down')
      + metricCard('MAE mô hình (theo ô)', fmt(m.mae_model, d + 2), maePct === null ? null : `${sgn(maePct, 2)}% so với khí hậu`, maePct < 0 ? 'delta-up' : 'delta-down')
      + metricCard('Đánh giá so với khí hậu', `<span style="font-size:1.25rem">${esc(lab)}</span>`, `R² mô hình ${fmt(m.r2_model, 3)} · khí hậu ${fmt(m.r2_clim, 3)}`, 'delta-off');
    $('val-table-sub').textContent = `Sai số thực tế so với mô hình và khí hậu theo từng tháng · ${districtName()}`;
    const rows = v.months.map((mo, i) => {
      const pct = v.rmse_clim[i] ? (v.rmse_model[i] / v.rmse_clim[i] - 1) * 100 : null;
      return { mo, a: v.actual[i], f: v.forecast[i], c: v.climatology[i], rm: v.rmse_model[i], rc: v.rmse_clim[i], pct, n: v.n[i] };
    });
    $('val-table').innerHTML = table([
      { label: 'Tháng', get: (r) => r.mo },
      { label: 'Thực tế', num: true, get: (r) => fmt(r.a, d + 1) },
      { label: 'Dự báo mô hình', num: true, get: (r) => fmt(r.f, d + 1) },
      { label: 'Khí hậu', num: true, get: (r) => fmt(r.c, d + 1) },
      { label: 'RMSE mô hình', num: true, get: (r) => fmt(r.rm, d + 2) },
      { label: 'RMSE khí hậu', num: true, get: (r) => fmt(r.rc, d + 2) },
      { label: 'So khí hậu (%)', num: true, get: (r) => sgn(r.pct, 2) },
      { label: 'Số ô', get: (r) => fmt(r.n, 0) },
    ], rows, { selected: (r) => r.mo === S.month });
    $('val-table-note').textContent = (ind.landsat ? 'Chỉ tính các ô-tháng có quan sát Landsat sạch mây thật. ' : '')
      + `Kết quả theo từng tháng (${v.months.length} tháng) dao động mạnh khi số tháng còn ít; không chọn hay loại tháng dựa trên bảng này.`;
  }

  // ---------------- giới thiệu ----------------
  // renderAbout(): TAB 'GIỚI THIỆU & CƠ CHẾ' - sơ đồ 5 bước, bảng phân cấp UTFVI, thông tin CSDL
  async function renderAbout() {
    const hm = META.history_months, fm = META.forecast_months, te = META.train_end, H = META.model_horizon;
    const lastObs = hm[hm.length - 1], fEnd = fm.length ? fm[fm.length - 1].month : '';
    const step = (n, cls, title, body) => `<div class="flow-step ${cls}"><div class="flow-num">${n}</div><div><strong>${title}</strong><p>${body}</p></div></div>`;
    $('about-flow').innerHTML =
      step(1, 'ph-train', `Lịch sử cố định ${mmyy(hm[0])}–${mmyy(te)}`, 'Dữ liệu vệ tinh đã làm sạch; dùng để huấn luyện 40 mô hình XGBoost (10 chỉ số × tầm 1–4 tháng) một lần duy nhất. Không ai sửa được giai đoạn này.')
      + step(2, 'ph-obs', `Dữ liệu cập nhật từ 01/2026${lastObs > te ? ` (đang có đến ${mmyy(lastObs)})` : ''}`, 'Quản trị viên bấm "Cập nhật tháng" hoặc tải CSV: hệ thống làm sạch đúng quy tắc 2020–2025, ghi CSDL, bản đồ – biểu đồ – bảng tự cập nhật. ERA5-Land phát hành trễ thì T2M, mưa ghi "chưa có".')
      + step(3, 'ph-xgb', `Dự báo 1–${H} tháng tới: XGBoost`, 'Đặc trưng lấy từ dữ liệu mới nhất (tháng trước, cùng kỳ năm trước, trung bình 3 tháng, ô lân cận…) → mô hình dự báo phần lệch so với khí hậu của từng ô.')
      + step(4, 'ph-clim', `Từ tháng thứ ${H + 1} đến ${mmyy(fEnd)}: đường cơ sở khí hậu`, 'Trung bình cùng tháng 2020–2025 của từng ô; ghi rõ "độ tin cậy thấp". Quản trị viên chọn được dự báo đến tháng nào (trang Dự báo theo yêu cầu).')
      + step('↻', 'ph-loop', 'Cuốn chiếu tự động', 'Khi tháng dự báo có số thật: số thật thay dự báo → dự báo cũ được đối chiếu vào tab Kiểm định → dự báo lại các tháng sau từ dữ liệu mới. Lặp lại mỗi tháng (nút bấm hoặc lịch tự động).');
    const t = META.meta.utfvi_thresholds || [], n = classNames();
    const ranges = n.map((_, i) => (i === 0 ? `≤ ${t[0]}` : i === n.length - 1 ? `> ${t[i - 1]}` : `${t[i - 1]} - ${t[i]}`));
    $('utfvi-table').innerHTML = table([
      { label: 'Mức', html: (r) => `<span class="swatch" style="background:${CLASS_COLORS[r.i]}"></span>${esc(r.n)}` },
      { label: 'Khoảng UTFVI', get: (r) => r.r },
    ], n.map((x, i) => ({ i, n: x, r: ranges[i] })));
    try {
      const h = await getJSON('/api/health/');
      $('about-health').textContent = `PostgreSQL ${h.postgresql} · PostGIS ${h.postgis}; ${fmt(h.rows.observation, 0)} dòng quan trắc, ${fmt(h.rows.forecast, 0)} dòng dự báo; API Django, giao diện Leaflet + Chart.js.`;
    } catch (e) { /* không bắt buộc */ }
  }

  // Khởi động ứng dụng; lỗi thì hiện thông báo trên bản đồ
  init().catch((e) => { console.error(e); $('map-msg').textContent = 'Lỗi tải dữ liệu: ' + e.message; $('map-msg').hidden = false; });
})();
