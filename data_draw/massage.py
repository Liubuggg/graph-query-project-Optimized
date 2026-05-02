import pandas as pd
import matplotlib.pyplot as plt
import numpy as np

plt.rcParams['font.sans-serif'] = ['SimHei', 'Arial Unicode MS', 'DejaVu Sans']
plt.rcParams['axes.unicode_minus'] = False
plt.rcParams['figure.dpi'] = 150
plt.rcParams['savefig.dpi'] = 300
plt.rcParams['font.size'] = 9

df = pd.read_excel('result.xlsx', sheet_name='Sheet1')
df_clean = df[df['time'] != '/'].copy()
df_clean['messages'] = df_clean['messages'].astype(float)

# 只保留三类代表性引擎
selected = ['naive', 'optimized', 'async']
labels = ['Naive', 'Optimized', 'Async']
colors = ['#f0fbc8', '#acd6b4', '#78bbaf']  # 给定配色

datasets = [
    {'key': 'livejournal', 'name': 'LiveJournal', 'queries': ['Q1','Q2','Q3','Q4','Q5','Q6','Q7']},
    {'key': 'lubm',       'name': 'LUBM',       'queries': ['Q1','Q2','Q3','Q4','Q5','Q6','Q7']},
    {'key': 'patents',    'name': 'Patents',    'queries': ['Q1','Q2','Q3','Q4','Q5','Q6','Q7','Q8']}
]

def plot_messages(ax, ds_key, ds_name, query_list):
    subset = df_clean[df_clean['dataset'] == ds_key]
    x = np.arange(len(query_list))
    width = 0.25
    for i, eng in enumerate(selected):
        msgs = []
        for q in query_list:
            row = subset[(subset['engine'] == eng) & (subset['query'] == q)]
            if not row.empty:
                msgs.append(row['messages'].values[0])
            else:
                msgs.append(0)
        offset = (i - len(selected)/2 + 0.5) * width
        ax.bar(x + offset, msgs, width, label=labels[i], color=colors[i])
    ax.set_ylabel('消息数量')
    ax.set_title(f'{ds_name} 数据集', fontsize=11, pad=25)
    ax.set_xticks(x)
    ax.set_xticklabels(query_list)
    ax.legend(loc='lower center', bbox_to_anchor=(0.5, 1.0), fontsize=8, ncol=3)
    ax.set_axisbelow(True)
    ax.grid(axis='y', linestyle='--', alpha=0.5)

fig, axes = plt.subplots(1, 3, figsize=(15, 5))
fig.suptitle('图5-4 ~ 5-6 各数据集消息量对比', fontsize=13, y=1.02)
for ax, ds_info in zip(axes, datasets):
    plot_messages(ax, ds_info['key'], ds_info['name'], ds_info['queries'])
plt.tight_layout()
plt.subplots_adjust(top=0.72)
fig.savefig('all_datasets_messages.png', bbox_inches='tight')

for i, ds_info in enumerate(datasets):
    fig_single, ax_single = plt.subplots(figsize=(8, 5))
    plot_messages(ax_single, ds_info['key'], ds_info['name'], ds_info['queries'])
    ax_single.set_title(f'图5-{i+4} {ds_info["name"]} 消息量对比', fontsize=12, pad=25)
    fig_single.tight_layout()
    fig_single.subplots_adjust(top=0.80)
    fig_single.savefig(f'{ds_info["key"]}_messages.png', bbox_inches='tight')
    plt.close(fig_single)

# 散点图使用单独配色
#scatter_colors = ['#6a94ba', '#eca9aa', '#a3a4ca']

# ==================== 散点图：左右并排，LiveJournal单独，LUBM+Patents合并 ====================
scatter_colors = ['#299d8f', '#e9c46a', '#d87659']  # 新配色

fig_scatter, (ax1, ax2,) = plt.subplots(1, 2, figsize=(12, 5))

# ---- 左图：LiveJournal ----
sub_lj = df_clean[df_clean['dataset'] == 'livejournal']
for eng, col in zip(selected, scatter_colors):
    sub = sub_lj[sub_lj['engine'] == eng]
    ax1.scatter(sub['messages'], sub['time'], label=labels[selected.index(eng)], 
                color=col, alpha=0.8, s=50)
ax1.set_xlabel('消息数量')
ax1.set_ylabel('执行时间 (ms)')
ax1.set_title('LiveJournal 数据集')
ax1.legend()
ax1.grid(alpha=0.3)

# ---- 右图：LUBM + Patents ----
sub_other = df_clean[df_clean['dataset'].isin(['lubm'])]
for eng, col in zip(selected, scatter_colors):
    sub = sub_other[sub_other['engine'] == eng]
    ax2.scatter(sub['messages'], sub['time'], label=labels[selected.index(eng)], 
                color=col, alpha=0.8, s=50)
ax2.set_xlabel('消息数量')
ax2.set_ylabel('执行时间 (ms)')
ax2.set_title('LUBM 数据集')
ax2.legend()
ax2.grid(alpha=0.3)

# # ---- 右图：LUBM + Patents ----
# sub_other = df_clean[df_clean['dataset'].isin(['patents'])]
# for eng, col in zip(selected, scatter_colors):
#     sub = sub_other[sub_other['engine'] == eng]
#     ax3.scatter(sub['messages'], sub['time'], label=labels[selected.index(eng)], 
#                 color=col, alpha=0.8, s=50)
# ax3.set_xlabel('消息数量')
# ax3.set_ylabel('执行时间 (ms)')
# ax3.set_title(' Patents 数据集')
# ax3.legend()
# ax3.grid(alpha=0.3)

plt.suptitle('图5-7 消息量与执行时间散点图', fontsize=13, y=1.02)
plt.tight_layout()
fig_scatter.savefig('scatter_time_vs_messages_combined.png', dpi=300, bbox_inches='tight')
plt.close(fig_scatter)
print("合并散点图已生成：scatter_time_vs_messages_combined.png")

plt.close(fig)
print("消息量图表已生成。")