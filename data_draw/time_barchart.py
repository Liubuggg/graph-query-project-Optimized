from pathlib import Path
import pandas as pd
import matplotlib.pyplot as plt
import numpy as np
from matplotlib.gridspec import GridSpec

plt.rcParams['font.sans-serif'] = ['SimHei', 'Arial Unicode MS', 'DejaVu Sans']
plt.rcParams['axes.unicode_minus'] = False
plt.rcParams['figure.dpi'] = 150
plt.rcParams['savefig.dpi'] = 300
plt.rcParams['font.size'] = 9

# 
# 数据读取：按脚本所在目录找文件
# 
base_dir = Path(__file__).resolve().parent

# 如果 result.xlsx 和这个脚本在同一个 data_draw 目录下，用这一行
excel_path = base_dir / 'result.xlsx'

# 如果 result.xlsx 在项目根目录，而脚本在 data_draw 目录下，
# 就把上一行改成下面这一行：
# excel_path = base_dir.parent / 'result.xlsx'

df = pd.read_excel(excel_path, sheet_name='Sheet1')
df_clean = df[df['time'] != '/'].copy()
df_clean['time'] = df_clean['time'].astype(float)

# 
# 基本配置
# 
engines = ['naive', 'delta', 'frontier', 'labelindex', 'optimized', 'graphframes']
engine_labels = ['Naive', 'Delta', 'Frontier', 'LabelIndex', 'DFI-RPQ', 'GraphFrames']
colors = ['#82afda', '#8dcec8', '#9bbf8a', '#add3e2', '#3480b8', '#c2bdde']

datasets = [
    {'key': 'livejournal', 'name': 'LiveJournal', 'queries': ['Q1', 'Q2', 'Q3', 'Q4', 'Q5', 'Q6', 'Q7']},
    {'key': 'lubm',        'name': 'LUBM',        'queries': ['Q1', 'Q2', 'Q3', 'Q4', 'Q5', 'Q6', 'Q7']},
    {'key': 'patents',     'name': 'Patents',     'queries': ['Q1', 'Q2', 'Q3', 'Q4', 'Q5', 'Q6', 'Q7', 'Q8']}
]

def plot_dataset(ax, ds_key, ds_name, query_list):
    subset = df_clean[df_clean['dataset'] == ds_key]

    x = np.arange(len(query_list))
    width = 0.13

    for i, eng in enumerate(engines):
        times = []
        for q in query_list:
            row = subset[(subset['engine'] == eng) & (subset['query'] == q)]
            times.append(row['time'].values[0] if not row.empty else 0)

        offset = (i - len(engines) / 2 + 0.5) * width
        ax.bar(
            x + offset,
            times,
            width,
            label=engine_labels[i],
            color=colors[i]
        )

    ax.set_ylabel('Execution time (ms)')
    ax.set_xlabel(f'{ds_name}', fontsize=11, labelpad=10)

    # 防止 x 轴标签和数据集名称挤在一起
    ax.tick_params(axis='x', pad=15)

    ax.set_xticks(x)
    ax.set_xticklabels(query_list)

    ax.legend(
        loc='lower center',
        bbox_to_anchor=(0.5, 1.02),
        fontsize=8,
        ncol=3,
        frameon=False
    )

    ax.set_axisbelow(True)
    ax.grid(axis='y', linestyle='--', alpha=0.5)

# 
# 两排布局：
# 第一排：LUBM + Patents
# 第二排：LiveJournal（跨两列）
# 同时把第二排高度调高一点，避免太扁
# 
fig = plt.figure(figsize=(14, 8.8))

gs = GridSpec(
    2, 2,
    figure=fig,
    height_ratios=[1.0, 1.22],   # 第二排稍高一些，LiveJournal 不会显得太扁
    width_ratios=[1, 1],
    hspace=0.58,
    wspace=0.25
)

ax_lubm = fig.add_subplot(gs[0, 0])
ax_patents = fig.add_subplot(gs[0, 1])
ax_livejournal = fig.add_subplot(gs[1, :])

plot_dataset(ax_lubm, datasets[1]['key'], datasets[1]['name'], datasets[1]['queries'])
plot_dataset(ax_patents, datasets[2]['key'], datasets[2]['name'], datasets[2]['queries'])
plot_dataset(ax_livejournal, datasets[0]['key'], datasets[0]['name'], datasets[0]['queries'])

fig.suptitle('Execution Time Comparison Across Datasets', fontsize=13, y=0.985)

# 给顶部标题和图例留点空间
plt.tight_layout(rect=[0, 0, 1, 0.965])

fig.savefig('all_datasets_time_comparison.png', bbox_inches='tight')

# 
# 单独保存每个数据集
# ==========
for ds_info in datasets:
    fig_single, ax_single = plt.subplots(figsize=(8, 5))
    plot_dataset(ax_single, ds_info['key'], ds_info['name'], ds_info['queries'])

    ax_single.set_title(f'{ds_info["name"]} Execution Time', fontsize=12, pad=25)
    fig_single.tight_layout()
    fig_single.subplots_adjust(top=0.80)

    fig_single.savefig(f'{ds_info["key"]}_time.png', bbox_inches='tight')
    plt.close(fig_single)

plt.close(fig)
print("Time comparison charts saved.")