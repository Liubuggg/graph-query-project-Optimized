import pandas as pd
import matplotlib.pyplot as plt
import numpy as np

# ==================== 配置 ====================
plt.rcParams['font.sans-serif'] = ['SimHei', 'Arial Unicode MS', 'DejaVu Sans']
plt.rcParams['axes.unicode_minus'] = False
plt.rcParams['figure.dpi'] = 150
plt.rcParams['savefig.dpi'] = 300
plt.rcParams['font.size'] = 10

# ==================== 读取数据 ====================
df = pd.read_excel('result.xlsx', sheet_name='Sheet1')
# 过滤掉 async（iterations 为 '/' 的行）
df_sync = df[df['iterations'] != '/'].copy()
df_sync['iterations'] = df_sync['iterations'].astype(int)

# 同步引擎列表
engines = ['naive', 'frontier', 'hybrid', 'labelindex', 'optimized']
engine_labels = ['Naive', 'Frontier', 'Hybrid', 'LabelIndex', 'Optimized']
# 三个数据集
datasets = ['livejournal', 'lubm', 'patents']
dataset_names = ['LiveJournal', 'LUBM', 'Patents']
# 数据集柱子的颜色（灰色调，便于区分）
dataset_colors = ['#f0fbc8', '#acd6b4', '#78bbaf'] 

# ==================== 计算各引擎在各数据集上的平均迭代轮数 ====================
avg_iters = {eng: [] for eng in engines}
for eng in engines:
    for ds in datasets:
        subset = df_sync[(df_sync['engine'] == eng) & (df_sync['dataset'] == ds)]
        avg = subset['iterations'].mean()
        avg_iters[eng].append(avg)

# ==================== 绘制分组柱状图 ====================
x = np.arange(len(engines))
width = 0.25  # 每组柱子的总宽度分配

fig, ax = plt.subplots(figsize=(10, 6))

for i, (ds, ds_name) in enumerate(zip(datasets, dataset_names)):
    values = [avg_iters[eng][i] for eng in engines]
    offset = (i - len(datasets)/2 + 0.5) * width
    bars = ax.bar(x + offset, values, width, label=ds_name,
                  color=dataset_colors[i], edgecolor='white', linewidth=0.5)
    # 在柱顶标注数值
    for bar, val in zip(bars, values):
        ax.text(bar.get_x() + bar.get_width()/2, bar.get_height() + max(values)*0.01,
                f'{val:.1f}', ha='center', va='bottom', fontsize=9)

ax.set_ylabel('平均迭代轮数')
ax.set_xlabel('引擎')
ax.set_title('图5-12 各数据集平均迭代轮次对比', fontsize=13, pad=20)
ax.set_xticks(x)
ax.set_xticklabels(engine_labels)
ax.legend(loc='upper right', fontsize=10)
ax.set_axisbelow(True)
ax.grid(axis='y', linestyle='--', alpha=0.5)

plt.tight_layout()
plt.savefig('avg_iterations_comparison.png', dpi=300, bbox_inches='tight')
plt.close()
print("图5-12 已保存为 avg_iterations_comparison.png")