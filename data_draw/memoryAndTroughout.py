import pandas as pd
import matplotlib.pyplot as plt
import numpy as np

plt.rcParams['font.sans-serif'] = ['SimHei', 'Arial Unicode MS', 'DejaVu Sans']
plt.rcParams['axes.unicode_minus'] = False
plt.rcParams['figure.dpi'] = 150
plt.rcParams['savefig.dpi'] = 300
plt.rcParams['font.size'] = 10

df = pd.read_excel('result.xlsx', sheet_name='Sheet1')
df_clean = df[df['time'] != '/'].copy()
df_clean['time'] = df_clean['time'].astype(float)

engines = ['naive', 'delta', 'frontier', 'labelindex', 'optimized', 'graphframes']
engine_labels = ['Naive', 'Delta', 'Frontier', 'LabelIndex', 'DFI-RPQ', 'GraphFrames']
colors = ['#82afda', '#8dcec8', '#9bbf8a', '#add3e2', '#3480b8', '#c2bdde']

datasets = [
    {'key': 'livejournal', 'name': 'LiveJournal'},
    {'key': 'lubm',       'name': 'LUBM'},
    {'key': 'patents',    'name': 'Patents'}
]

avg_throughput = {ds['key']: [] for ds in datasets}
avg_memory = {ds['key']: [] for ds in datasets}
for ds in datasets:
    subset = df_clean[df_clean['dataset'] == ds['key']]
    for eng in engines:
        eng_data = subset[subset['engine'] == eng]
        avg_throughput[ds['key']].append(eng_data['throughput'].mean())
        avg_memory[ds['key']].append(eng_data['memory'].mean())

def plot_metric(data_dict, ylabel, filename_suffix, is_integer=False):
    fig, axes = plt.subplots(1, 3, figsize=(15, 5))
    fig.suptitle(f'Average {filename_suffix} Comparison Across Datasets', fontsize=13, y=1.02)
    for idx, ds in enumerate(datasets):
        ax = axes[idx]
        values = data_dict[ds['key']]
        x = np.arange(len(engines))
        bars = ax.bar(x, values, color=colors, edgecolor='white', linewidth=0.5)
        ax.set_xticks(x)
        ax.set_xticklabels(engine_labels, rotation=30, ha='right')
        ax.set_ylabel(ylabel)
        ax.set_title(ds['name'], fontsize=11, pad=20)
        ax.set_axisbelow(True)
        ax.grid(axis='y', linestyle='--', alpha=0.5)
        for bar, val in zip(bars, values):
            if val > 0:
                text = f'{val:.0f}' if is_integer else f'{val:.1f}'
                ax.text(bar.get_x() + bar.get_width()/2, bar.get_height() + max(values)*0.01,
                        text, ha='center', va='bottom', fontsize=8)
    plt.tight_layout()
    plt.subplots_adjust(top=0.78)
    fig.savefig(f'all_datasets_avg_{filename_suffix}.png', bbox_inches='tight')
    for i, ds in enumerate(datasets):
        fig_s, ax_s = plt.subplots(figsize=(8, 5))
        values = data_dict[ds['key']]
        bars = ax_s.bar(np.arange(len(engines)), values, color=colors, edgecolor='white', linewidth=0.5)
        ax_s.set_xticks(np.arange(len(engines)))
        ax_s.set_xticklabels(engine_labels, rotation=30, ha='right')
        ax_s.set_ylabel(ylabel)
        ax_s.set_title(f'{ds["name"]} Average {filename_suffix}', fontsize=12, pad=20)
        ax_s.set_axisbelow(True)
        ax_s.grid(axis='y', linestyle='--', alpha=0.5)
        for bar, val in zip(bars, values):
            if val > 0:
                text = f'{val:.0f}' if is_integer else f'{val:.1f}'
                ax_s.text(bar.get_x() + bar.get_width()/2, bar.get_height() + max(values)*0.01,
                          text, ha='center', va='bottom', fontsize=8)
        fig_s.tight_layout()
        fig_s.savefig(f'{ds["key"]}_{filename_suffix}.png', bbox_inches='tight')
        plt.close(fig_s)
    plt.close(fig)

plot_metric(avg_throughput, 'Throughput (edges/s)', 'throughput', is_integer=True)
plot_metric(avg_memory, 'Memory (MB)', 'memory', is_integer=False)
print("Throughput and memory charts saved.")