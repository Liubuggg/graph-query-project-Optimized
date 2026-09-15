import pandas as pd
import matplotlib.pyplot as plt
import numpy as np

plt.rcParams['font.sans-serif'] = ['SimHei', 'Arial Unicode MS', 'DejaVu Sans']
plt.rcParams['axes.unicode_minus'] = False
plt.rcParams['figure.dpi'] = 150
plt.rcParams['savefig.dpi'] = 300
plt.rcParams['font.size'] = 9

#  数据读取与清洗（增强鲁棒性）
df = pd.read_excel('result.xlsx', sheet_name='Sheet1')
df_clean = df[df['time'] != '/'].copy()

# 将 messages 和 time 转为数值，转换失败的设为 NaN 并剔除
df_clean['messages'] = pd.to_numeric(df_clean['messages'], errors='coerce')
df_clean['time'] = pd.to_numeric(df_clean['time'], errors='coerce')
df_clean.dropna(subset=['messages', 'time'], inplace=True)

selected = ['naive', 'optimized', 'graphframes']
labels = ['Naive', 'DFI-RPQ', 'GraphFrames']
colors_sel = ["#f0fbc8", '#acd6b4', '#78bbaf']

datasets = [
    {'key': 'livejournal', 'name': 'LiveJournal', 'queries': ['Q1','Q2','Q3','Q4','Q5','Q6','Q7']},
    {'key': 'lubm',       'name': 'LUBM',       'queries': ['Q1','Q2','Q3','Q4','Q5','Q6','Q7']},
    {'key': 'patents',    'name': 'Patents',    'queries': ['Q1','Q2','Q3','Q4','Q5','Q6','Q7','Q8']}
]

#  柱状图绘制函数 
def plot_messages(ax, ds_key, ds_name, query_list):
    subset = df_clean[df_clean['dataset'] == ds_key]
    x = np.arange(len(query_list))
    width = 0.25
    for i, eng in enumerate(selected):
        msgs = []
        for q in query_list:
            vals = subset[(subset['engine'] == eng) & (subset['query'] == q)]['messages'].values
            msgs.append(vals[0] if len(vals) > 0 else 0)
        offset = (i - len(selected)/2 + 0.5) * width
        ax.bar(x + offset, msgs, width, label=labels[i], color=colors_sel[i])
    ax.set_ylabel('Number of messages')
    ax.set_title(f'{ds_name}', fontsize=11, pad=25)
    ax.set_xticks(x)
    ax.set_xticklabels(query_list)
    ax.legend(loc='lower center', bbox_to_anchor=(0.5, 1.02), fontsize=8, ncol=3, frameon=False)
    ax.set_ylim(bottom=0)    
    ax.set_axisbelow(True)
    ax.grid(axis='y', linestyle='--', alpha=0.5)

#  柱状图合并大图 
fig, axes = plt.subplots(1, 3, figsize=(15, 5))
fig.suptitle('Message Count Comparison', fontsize=13, y=1.02)
for ax, ds_info in zip(axes, datasets):
    plot_messages(ax, ds_info['key'], ds_info['name'], ds_info['queries'])
plt.tight_layout()
plt.subplots_adjust(top=0.72)
fig.savefig('all_datasets_messages3.png', bbox_inches='tight')
plt.close(fig)

#每个数据集单独保存柱状图 
for ds_info in datasets:
    fig_s, ax_s = plt.subplots(figsize=(8, 5))
    plot_messages(ax_s, ds_info['key'], ds_info['name'], ds_info['queries'])
    ax_s.set_title(f'{ds_info["name"]} Message Count', fontsize=12, pad=18)
    fig_s.tight_layout()
    fig_s.subplots_adjust(top=0.85)
    fig_s.savefig(f'{ds_info["key"]}_messages.png', bbox_inches='tight')
    plt.close(fig_s)

# 散点图
scatter_colors = ['#299d8f', '#e9c46a', '#d87659']
fig_sc, (ax1, ax2) = plt.subplots(1, 2, figsize=(12, 5))

# LiveJournal
sub_lj = df_clean[df_clean['dataset'] == 'livejournal']
for eng, col in zip(selected, scatter_colors):
    sub = sub_lj[sub_lj['engine'] == eng]
    ax1.scatter(sub['messages'], sub['time'], label=labels[selected.index(eng)],
                color=col, alpha=0.8, s=50)
ax1.set_xlabel('Number of messages')
ax1.set_ylabel('Execution time (ms)')
ax1.set_title('LiveJournal')
ax1.legend()
ax1.grid(alpha=0.3)

# LUBM
sub_lubm = df_clean[df_clean['dataset'] == 'lubm']
for eng, col in zip(selected, scatter_colors):
    sub = sub_lubm[sub_lubm['engine'] == eng]
    ax2.scatter(sub['messages'], sub['time'], label=labels[selected.index(eng)],
                color=col, alpha=0.8, s=50)
ax2.set_xlabel('Number of messages')
ax2.set_ylabel('Execution time (ms)')
ax2.set_title('LUBM')
ax2.legend()
ax2.grid(alpha=0.3)

plt.suptitle('Execution Time vs. Message Count', fontsize=13, y=1.02)
plt.tight_layout()
fig_sc.savefig('scatter_time_vs_messages31.png', dpi=300, bbox_inches='tight')
plt.close(fig_sc)

print("Messages and scatter charts saved.")