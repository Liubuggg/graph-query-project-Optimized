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

# 定义引擎顺序和对应的显示名称、颜色（使用你指定的配色）
engines = ['naive', 'frontier', 'hybrid', 'labelindex', 'optimized', 'async']
engine_labels = ['Naive', 'Frontier', 'Hybrid', 'LabelIndex', 'Optimized', 'Async']
colors = ['#82afda', '#8dcec8', '#9bbf8a', '#add3e2', '#3480b8', '#c2bdde']

# 三个数据集信息
datasets = [
    {'key': 'livejournal', 'name': 'LiveJournal', 'queries': ['Q1','Q2','Q3','Q4','Q5','Q6','Q7']},
    {'key': 'lubm',       'name': 'LUBM',       'queries': ['Q1','Q2','Q3','Q4','Q5','Q6','Q7']},
    {'key': 'patents',    'name': 'Patents',    'queries': ['Q1','Q2','Q3','Q4','Q5','Q6','Q7','Q8']}
]

# ==================== 绘图函数 ====================
def plot_dataset(ax, ds_key, ds_name, query_list):
    """在给定的 ax 上绘制一个数据集的分组柱状图"""
    subset = df_clean[df_clean['dataset'] == ds_key]
    
    x = np.arange(len(query_list))
    width = 0.14
    
    for i, eng in enumerate(engines):
        times = []
        for q in query_list:
            row = subset[(subset['engine'] == eng) & (subset['query'] == q)]
            if not row.empty:
                times.append(row['time'].values[0])
            else:
                times.append(0)
        
        offset = (i - len(engines)/2 + 0.5) * width
        ax.bar(x + offset, times, width, label=engine_labels[i], color=colors[i])
    
    ax.set_ylabel('执行时间 (ms)')
    ax.set_title(f'{ds_name} 数据集', fontsize=11, pad=33)  # 增加标题与绘图区的间距
    ax.set_xticks(x)
    ax.set_xticklabels(query_list)
    # 关键修改：将图例放在标题上方（y 值调大），并改为水平居中
    ax.legend(loc='lower center', bbox_to_anchor=(0.5, 1), fontsize=8, ncol=3)
    ax.set_axisbelow(True)
    ax.grid(axis='y', linestyle='--', alpha=0.5)

# ==================== 创建子图并绘制合并大图 ====================
fig, axes = plt.subplots(1, 3, figsize=(15, 5))
fig.suptitle('图5-1 ~ 5-3 各数据集执行时间对比', fontsize=13, y=1.02)

for ax, ds_info in zip(axes, datasets):
    plot_dataset(ax, ds_info['key'], ds_info['name'], ds_info['queries'])

plt.tight_layout()
plt.subplots_adjust(top=0.70)  # 进一步压缩顶部，为标题和图例腾出空间
fig.savefig('all_datasets_time_comparison.png', bbox_inches='tight')

# ==================== 分别保存每个子图为单独文件 ====================
for i, ds_info in enumerate(datasets):
    fig_single, ax_single = plt.subplots(figsize=(8, 5))
    plot_dataset(ax_single, ds_info['key'], ds_info['name'], ds_info['queries'])
    ax_single.set_title(f'图5-{i+1} {ds_info["name"]} 执行时间对比', fontsize=12, pad=25)
    fig_single.tight_layout()
    fig_single.subplots_adjust(top=0.78)  # 单图顶部留白
    fig_single.savefig(f'{ds_info["key"]}_time.png', bbox_inches='tight')
    plt.close(fig_single)

plt.close(fig)
print("绘图完成！已生成 livejournal_time.png, lubm_time.png, patents_time.png 及合并大图。")