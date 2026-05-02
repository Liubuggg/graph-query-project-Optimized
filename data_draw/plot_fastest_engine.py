import pandas as pd
import matplotlib.pyplot as plt
import numpy as np

# ==================== 配置 ====================
plt.rcParams['font.sans-serif'] = ['SimHei', 'Arial Unicode MS', 'DejaVu Sans']
plt.rcParams['axes.unicode_minus'] = False
plt.rcParams['figure.dpi'] = 150
plt.rcParams['savefig.dpi'] = 300
plt.rcParams['font.size'] = 9

# ==================== 读取数据 ====================
df = pd.read_excel('result.xlsx', sheet_name='Sheet1')
df_clean = df[df['time'] != '/'].copy()
df_clean['time'] = df_clean['time'].astype(float)

# 引擎顺序和基础配色（沿用之前的）
engines = ['naive', 'frontier', 'hybrid', 'labelindex', 'optimized', 'async']
engine_labels = ['Naive', 'Frontier', 'Hybrid', 'LabelIndex', 'Optimized', 'Async']
base_colors = ['#82afda', '#8dcec8', '#9bbf8a', '#add3e2', '#3480b8', '#c2bdde']

# 三个数据集信息
datasets = [
    {'key': 'livejournal', 'name': 'LiveJournal', 'queries': ['Q1','Q2','Q3','Q4','Q5','Q6','Q7']},
    {'key': 'lubm',       'name': 'LUBM',       'queries': ['Q1','Q2','Q3','Q4','Q5','Q6','Q7']},
    {'key': 'patents',    'name': 'Patents',    'queries': ['Q1','Q2','Q3','Q4','Q5','Q6','Q7','Q8']}
]

# ==================== 准备每个查询的最快引擎 ====================
fastest = {}  # {(dataset, query): engine}
for ds in datasets:
    ds_key = ds['key']
    subset = df_clean[df_clean['dataset'] == ds_key]
    for q in ds['queries']:
        q_data = subset[subset['query'] == q]
        if not q_data.empty:
            min_row = q_data.loc[q_data['time'].idxmin()]
            fastest[(ds_key, q)] = min_row['engine']
        else:
            fastest[(ds_key, q)] = None

# ==================== 绘图函数 ====================
def plot_with_highlight(ax, ds_key, ds_name, query_list):
    subset = df_clean[df_clean['dataset'] == ds_key]
    x = np.arange(len(query_list))
    width = 0.14  # 每组内单个柱子的宽度

    # 先绘制所有柱子，非最快柱子使用半透明，最快柱子最后绘制并加粗边框
    for i, eng in enumerate(engines):
        times = []
        for q in query_list:
            row = subset[(subset['engine'] == eng) & (subset['query'] == q)]
            if not row.empty:
                times.append(row['time'].values[0])
            else:
                times.append(0)

        offset = (i - len(engines)/2 + 0.5) * width
        is_fastest = [fastest.get((ds_key, q)) == eng for q in query_list]

        # 绘制非最快柱子（半透明，正常边框）
        normal_times = [t if not f else 0 for t, f in zip(times, is_fastest)]
        ax.bar(x + offset, normal_times, width,
               color=base_colors[i], alpha=0.35, edgecolor='white', linewidth=0.3, zorder=1)

        # 绘制最快柱子（不透明，加粗边框，提高zorder使其显示在最前）
        fast_times = [t if f else 0 for t, f in zip(times, is_fastest)]
        ax.bar(x + offset, fast_times, width,
               color=base_colors[i], alpha=1.0, edgecolor='black', linewidth=1.0, zorder=2)

    ax.set_ylabel('执行时间 (ms)')
    ax.set_title(f'{ds_name} 数据集', fontsize=11, pad=25)
    ax.set_xticks(x)
    ax.set_xticklabels(query_list)
    ax.set_axisbelow(True)
    ax.grid(axis='y', linestyle='--', alpha=0.5)

    # 在最快柱子上方标注引擎简称
    for j, q in enumerate(query_list):
        eng = fastest.get((ds_key, q))
        if eng:
            # 找到该查询下最快引擎的时间
            row = subset[(subset['engine'] == eng) & (subset['query'] == q)]
            if not row.empty:
                t = row['time'].values[0]
                # 计算该引擎柱子的x位置
                i = engines.index(eng)
                offset = (i - len(engines)/2 + 0.5) * width
                bar_x = x[j] + offset
                ax.text(bar_x, t + max(subset[subset['query'] == q]['time'].max() for q in query_list)*0.01,
                        engine_labels[i], ha='center', va='bottom', fontsize=7, fontweight='bold')

# ==================== 创建子图并绘制合并大图 ====================
fig, axes = plt.subplots(1, 3, figsize=(15, 5))
fig.suptitle('图5-13 各数据集执行时间对比（最快引擎高亮）', fontsize=13, y=1.02)

for ax, ds_info in zip(axes, datasets):
    plot_with_highlight(ax, ds_info['key'], ds_info['name'], ds_info['queries'])

# 图例：只显示引擎颜色，不区分是否最快（因为最快已用边框强调）
handles = [plt.Rectangle((0,0),1,1, color=base_colors[i]) for i in range(len(engines))]
fig.legend(handles, engine_labels, loc='upper center', ncol=6, bbox_to_anchor=(0.5, 0.915), fontsize=8)

plt.tight_layout()
plt.subplots_adjust(top=0.85)
fig.savefig('execution_time_highlight_fastest.png', bbox_inches='tight')
plt.close(fig)

print("高亮最快引擎的对比图已生成：execution_time_highlight_fastest.png")