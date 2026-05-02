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
df_clean = df[df['time'] != '/'].copy()
df_clean['time'] = df_clean['time'].astype(float)

# 引擎顺序与显示名称、配色
engines = ['naive', 'frontier', 'hybrid', 'labelindex', 'optimized', 'async']
engine_labels = ['Naive', 'Frontier', 'Hybrid', 'LabelIndex', 'Optimized', 'Async']
colors = ['#82afda', '#8dcec8', '#9bbf8a', '#add3e2', '#3480b8', '#c2bdde']

datasets = [
    {'key': 'livejournal', 'name': 'LiveJournal'},
    {'key': 'lubm',       'name': 'LUBM'},
    {'key': 'patents',    'name': 'Patents'}
]

# ==================== 计算平均吞吐量与平均内存 ====================
avg_throughput = {ds['key']: [] for ds in datasets}
avg_memory = {ds['key']: [] for ds in datasets}

for ds in datasets:
    ds_key = ds['key']
    subset = df_clean[df_clean['dataset'] == ds_key]
    for eng in engines:
        eng_data = subset[subset['engine'] == eng]
        tp_vals = eng_data['throughput'].values
        avg_tp = np.mean(tp_vals) if len(tp_vals) > 0 else 0
        avg_throughput[ds_key].append(avg_tp)
        mem_vals = eng_data['memory'].values
        avg_mem = np.mean(mem_vals) if len(mem_vals) > 0 else 0
        avg_memory[ds_key].append(avg_mem)

# ==================== 双y轴绘图函数（专用于吞吐量） ====================
def plot_dual_axis_throughput(ds_key, ds_name, values, filename):
    fig, ax_left = plt.subplots(figsize=(8, 5))
    ax_right = ax_left.twinx()

    x = np.arange(len(engines))
    width = 0.6  # 柱子宽度

    # 左侧轴：绘制前5个引擎
    left_indices = [0, 1, 2, 3, 4]
    left_values = [values[i] for i in left_indices]
    left_colors = [colors[i] for i in left_indices]
    bars_left = ax_left.bar(left_indices, left_values, width, color=left_colors, edgecolor='white', linewidth=0.5)

    # 右侧轴：绘制 async
    right_index = [5]
    right_values = [values[5]]
    right_colors = [colors[5]]
    bars_right = ax_right.bar(right_index, right_values, width, color=right_colors, edgecolor='white', linewidth=0.5)

    # 设置 x 轴
    ax_left.set_xticks(x)
    ax_left.set_xticklabels(engine_labels, rotation=30, ha='right')
    ax_left.set_xlabel('')

    # 设置左右 y 轴标签
    ax_left.set_ylabel('吞吐量 - 前五引擎 (messages/ms)')
    ax_right.set_ylabel('吞吐量 - Async (messages/ms)')

    # 调整左右 y 轴范围，使两组柱子的视觉高度相近（可根据数据自动调整）
    left_max = max(left_values)
    right_max = max(right_values)
    ax_left.set_ylim(0, left_max * 1.4)
    ax_right.set_ylim(0, right_max * 1.1)

    # 添加图例：左侧柱子图例
    lines_left, labels_left = ax_left.get_legend_handles_labels()
    lines_right, labels_right = ax_right.get_legend_handles_labels()
    # 自定义图例标签
    legend_labels = [engine_labels[i] for i in left_indices] + [engine_labels[5]]
    legend_handles = list(bars_left) + list(bars_right)
    ax_left.legend(legend_handles, legend_labels, loc='upper left', fontsize=9)

    ax_left.set_title(f'{ds_name} 数据集平均吞吐量对比 (双y轴)', fontsize=12, pad=15)
    ax_left.set_axisbelow(True)
    ax_left.grid(axis='y', linestyle='--', alpha=0.5)

    # 标注柱顶数值
    for bar, val in zip(bars_left, left_values):
        ax_left.text(bar.get_x() + bar.get_width()/2, bar.get_height() + left_max*0.01,
                     f'{val:.0f}', ha='center', va='bottom', fontsize=8, color='black')
    for bar, val in zip(bars_right, right_values):
        ax_right.text(bar.get_x() + bar.get_width()/2, bar.get_height() + right_max*0.01,
                      f'{val:.0f}', ha='center', va='bottom', fontsize=8, color='black')

    plt.tight_layout()
    fig.savefig(filename, bbox_inches='tight')
    plt.close(fig)

# ==================== 普通绘图函数（用于内存） ====================
def plot_metric_normal(metric_name, metric_label, ylabel, data_dict, filename_suffix):
    fig, axes = plt.subplots(1, 3, figsize=(15, 5))
    fig.suptitle(f'图5-11 ~ 5-13 各数据集平均{metric_label}对比', fontsize=13, y=1.02)

    for idx, ds in enumerate(datasets):
        ax = axes[idx]
        ds_key = ds['key']
        values = data_dict[ds_key]
        x = np.arange(len(engines))
        bars = ax.bar(x, values, color=colors, edgecolor='white', linewidth=0.5)
        ax.set_xticks(x)
        ax.set_xticklabels(engine_labels, rotation=30, ha='right')
        ax.set_ylabel(ylabel)
        ax.set_title(f'{ds["name"]} 数据集', fontsize=11, pad=20)
        ax.set_axisbelow(True)
        ax.grid(axis='y', linestyle='--', alpha=0.5)
        for bar, val in zip(bars, values):
            if val > 0:
                text = f'{val:.1f}'
                ax.text(bar.get_x() + bar.get_width()/2, bar.get_height() + max(values)*0.01,
                        text, ha='center', va='bottom', fontsize=8)

    plt.tight_layout()
    plt.subplots_adjust(top=0.78)
    fig.savefig(f'all_datasets_avg_{filename_suffix}.png', bbox_inches='tight')

    # 单独保存每个数据集
    for i, ds in enumerate(datasets):
        fig_single, ax_single = plt.subplots(figsize=(8, 5))
        ds_key = ds['key']
        values = data_dict[ds_key]
        x = np.arange(len(engines))
        bars = ax_single.bar(x, values, color=colors, edgecolor='white', linewidth=0.5)
        ax_single.set_xticks(x)
        ax_single.set_xticklabels(engine_labels, rotation=30, ha='right')
        ax_single.set_ylabel(ylabel)
        ax_single.set_title(f'图5-{11+i} {ds["name"]} 平均{metric_label}对比', fontsize=12, pad=20)
        ax_single.set_axisbelow(True)
        ax_single.grid(axis='y', linestyle='--', alpha=0.5)
        for bar, val in zip(bars, values):
            if val > 0:
                ax_single.text(bar.get_x() + bar.get_width()/2, bar.get_height() + max(values)*0.01,
                               f'{val:.1f}', ha='center', va='bottom', fontsize=8)
        fig_single.tight_layout()
        fig_single.savefig(f'{ds_key}_{filename_suffix}.png', bbox_inches='tight')
        plt.close(fig_single)
    plt.close(fig)

# ==================== 绘制吞吐量（双y轴） ====================
for ds in datasets:
    plot_dual_axis_throughput(ds['key'], ds['name'], avg_throughput[ds['key']],
                              f'{ds["key"]}_throughput_dualaxis.png')

# ==================== 绘制内存（普通坐标） ====================
plot_metric_normal('memory', '内存占用', '内存 (MB)', avg_memory, 'memory')

print("吞吐量（双y轴）与内存图表已生成。")