# FILE: scripts/ve_luoi_1km.py - script phụ vẽ hình lưới 1 km cho báo cáo (không thuộc web)
# ve_luoi_1km.py - Vẽ Hình 2.2.2: lưới phân tích 1 km (1.981 ô) tô màu theo quận, huyện.
# Dữ liệu: dashboard_data/cells.csv (cell_id, lon, lat, district_vi) do notebook Colab xuất ra
# khi đóng gói dữ liệu cho web (cell 24). Chạy:  python scripts/ve_luoi_1km.py
from pathlib import Path
import pandas as pd
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt

ROOT = Path(__file__).resolve().parents[1]
cells = pd.read_csv(ROOT / 'dashboard_data' / 'cells.csv')
out = ROOT / 'outputs' / 'hinh_bao_cao' / 'h0_luoi_1km.png'

plt.rcParams['font.family'] = 'Times New Roman'
fig, ax = plt.subplots(figsize=(6, 7), dpi=200)
colors = list(plt.get_cmap('tab20').colors) + list(plt.get_cmap('Dark2').colors)   # đủ 22 màu khác nhau
names = sorted(cells.district_vi.unique())
for i, name in enumerate(names):
    g = cells[cells.district_vi == name]
    ax.scatter(g.lon, g.lat, s=9, marker='s', color=colors[i], linewidths=0)

# chỉ ghi nhãn các đơn vị lớn (các quận nội thành quá nhỏ để ghi tên)
for name, g in cells.groupby('district_vi'):
    if len(g) >= 30:
        label = (name.replace('Huyện ', '').replace('Quận ', 'Q. ')
                 .replace('Q. Bình Thạnh', 'Bình Thạnh'))
        ax.text(g.lon.mean(), g.lat.mean(), label, fontsize=8, ha='center', va='center',
                bbox=dict(boxstyle='round,pad=0.15', fc='white', ec='none', alpha=0.6))

ax.set_xlabel('Kinh độ (°E)'); ax.set_ylabel('Vĩ độ (°N)')
ax.set_aspect('equal')
ax.spines[['top', 'right']].set_visible(False)
n_o = f'{len(cells):,}'.replace(',', '.')
ax.text(0.02, 0.02, f'{n_o} ô lưới 1 km, {len(names)} quận/huyện\n(các quận nội thành nhỏ không ghi nhãn)',
        transform=ax.transAxes, fontsize=8, color='#7a869a')
fig.tight_layout()
out.parent.mkdir(parents=True, exist_ok=True)
fig.savefig(out)
print('Đã lưu', out)
