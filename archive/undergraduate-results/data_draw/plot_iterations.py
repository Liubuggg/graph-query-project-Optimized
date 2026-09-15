import pandas as pd
import matplotlib.pyplot as plt
import numpy as np

plt.rcParams['font.sans-serif'] = ['SimHei', 'Arial Unicode MS', 'DejaVu Sans']
plt.rcParams['axes.unicode_minus'] = False
plt.rcParams['figure.dpi'] = 150
plt.rcParams['savefig.dpi'] = 300
plt.rcParams['font.size'] = 10

df = pd.read_excel('result.xlsx', sheet_name='Sheet1')
# 全部6个引擎
all_engines = ['naive', 'delta', 'frontier', 'labelindex', 'optimized', 'graphframes']
engine_labels = ['Naive', 'Delta', 'Frontier', 'LabelIndex', 'DFI-RPQ', 'GraphFrames']
colors_all = ['#82afda', '#8dcec8', '#9bbf8a', '#add3e2', '#3480b8', '#c2bdde']

df_sync = df[df['engine'].isin(all_engines)].copy()
df_sync['iterations'] = df_sync['iterations'].astype(int)

datasets = ['livejournal', 'lubm', 'patents']
dataset_names = ['LiveJournal', 'LUBM', 'Patents']
dataset_colors = ['#f0fbc8', '#acd6b4', '#78bbaf']

avg_iters = {eng: [] for eng in all_engines}
for eng in all_engines:
    for ds in datasets:
        subset = df_sync[(df_sync['engine'] == eng) & (df_sync['dataset'] == ds)]
        avg_iters[eng].append(subset['iterations'].mean())

x = np.arange(len(all_engines))
width = 0.2   
fig, ax = plt.subplots(figsize=(10, 6))
for i, (ds, ds_name) in enumerate(zip(datasets, dataset_names)):
    values = [avg_iters[eng][i] for eng in all_engines]
    offset = (i - len(datasets)/2 + 0.5) * width
    bars = ax.bar(x + offset, values, width, label=ds_name, color=dataset_colors[i], edgecolor='white')
    for bar, val in zip(bars, values):
        ax.text(bar.get_x() + bar.get_width()/2, bar.get_height() + 0.1, f'{val:.1f}',
                ha='center', va='bottom', fontsize=9)
ax.set_ylabel('Average number of iterations')
ax.set_xlabel('Engine')
ax.set_xticks(x)
ax.set_xticklabels(engine_labels)
# 图例
ax.legend(loc='lower center', bbox_to_anchor=(0.5, 1.02), ncol=3, fontsize=10)
ax.set_axisbelow(True)
ax.grid(axis='y', linestyle='--', alpha=0.5)

plt.subplots_adjust(top=0.90)
plt.savefig('avg_iterations_comparison.png', dpi=300, bbox_inches='tight')
plt.close()
print("Average iterations chart saved.")