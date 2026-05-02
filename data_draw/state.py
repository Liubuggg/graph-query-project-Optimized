import pandas as pd
import matplotlib.pyplot as plt
import seaborn as sns
import numpy as np

# ==================== 配置 ====================
plt.rcParams['font.sans-serif'] = ['SimHei', 'Arial Unicode MS', 'DejaVu Sans']
plt.rcParams['axes.unicode_minus'] = False
plt.rcParams['figure.dpi'] = 150
plt.rcParams['savefig.dpi'] = 300
plt.rcParams['font.size'] = 10

# ==================== 读取数据 ====================
df = pd.read_excel('result.xlsx', sheet_name='Sheet1')
df_avg = df[df['engine'] == 'async'][['dataset', 'query', 'avg_states_per_vertex']].copy()

# ==================== 数据整理 ====================
pivot = df_avg.pivot(index='query', columns='dataset', values='avg_states_per_vertex')
pivot = pivot.reindex(sorted(pivot.index, key=lambda x: int(x[1:])))
dataset_order = ['livejournal', 'lubm', 'patents']
pivot = pivot.reindex(columns=dataset_order)

# 打印 pivot 检查数值
print("===== 数据透视表 =====\n", pivot.round(2))

# 用 0 填充 NaN，保证热力图单元格完整
pivot_filled = pivot.fillna(0)

# 构建标注文本数组：真实数值保留两位小数，0 替换为空字符串
annot_array = pivot_filled.copy().astype(str)
for i in range(annot_array.shape[0]):
    for j in range(annot_array.shape[1]):
        val = pivot_filled.iat[i, j]
        if val == 0 and pd.isna(pivot.iat[i, j]):  # 原本是 NaN 的位置
            annot_array.iat[i, j] = ''
        else:
            annot_array.iat[i, j] = f'{val:.2f}'

# ==================== 热力图 ====================
plt.figure(figsize=(9, 6))
ax = sns.heatmap(
    pivot_filled,
    annot=annot_array.values,   # 使用自定义标注
    fmt='',
    cmap='Blues',
    linewidths=0.5,
    linecolor='white',
    annot_kws={'size': 10, 'color': 'black'},
    cbar_kws={'label': '平均状态密度'}
)
ax.set_xticklabels(['LiveJournal', 'LUBM', 'Patents'], rotation=0)
plt.title('图5-14 各数据集查询平均状态密度热力图')
plt.xlabel('数据集')
plt.ylabel('查询')
plt.tight_layout()
plt.savefig('avg_states_heatmap.png', dpi=300, bbox_inches='tight')
plt.close()

# ==================== 最大状态数柱状图（三子图） ====================
blue_colors = ["#225E93", '#6baed6', '#a6c8e4']
datasets_info = [('livejournal', 'LiveJournal'), ('lubm', 'LUBM'), ('patents', 'Patents')]

fig, axes = plt.subplots(1, 3, figsize=(15, 4))
for ax, (ds_key, ds_name), color in zip(axes, datasets_info, blue_colors):
    sub = df[(df['dataset'] == ds_key) & (df['engine'] == 'async')][['query', 'max_states_per_vertex']].copy()
    sub = sub.sort_values('query', key=lambda x: x.str[1:].astype(int))
    bars = ax.bar(sub['query'], sub['max_states_per_vertex'], color=color, edgecolor='white')
    ax.set_title(ds_name)
    ax.set_ylabel('最大状态数')
    ax.set_xlabel('查询')
    ax.grid(axis='y', linestyle='--', alpha=0.5)
    for bar, val in zip(bars, sub['max_states_per_vertex']):
        ax.text(bar.get_x() + bar.get_width()/2, bar.get_height() + 0.5,
                f'{val}', ha='center', va='bottom', fontsize=9)

plt.suptitle('图5-15 各查询最大状态数对比')
plt.tight_layout()
plt.savefig('max_states_barchart.png', dpi=300, bbox_inches='tight')
plt.close()

print("热力图已保存为 avg_states_heatmap.png")
print("最大状态数柱状图已保存为 max_states_barchart.png")