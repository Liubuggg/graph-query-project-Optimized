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

base_dir = Path(__file__).resolve().parent
excel_path = base_dir / 'result.xlsx'

df = pd.read_excel(excel_path, sheet_name='Sheet1')
df_clean = df[df['time'] != '/'].copy()
df_clean['time'] = df_clean['time'].astype(float)

engines = ['naive', 'delta', 'frontier', 'labelindex', 'optimized']
engine_labels = ['Naive', 'Delta', 'Frontier', 'LabelIndex', 'DFI-RPQ']
colors = ['#82afda', '#8dcec8', '#9bbf8a', '#c2bdde', '#3480b8']

datasets = [
    {'key': 'livejournal', 'name': 'LiveJournal', 'queries': ['Q1', 'Q2', 'Q3', 'Q4', 'Q5', 'Q6', 'Q7']},
    {'key': 'lubm',        'name': 'LUBM',        'queries': ['Q1', 'Q2', 'Q3', 'Q4', 'Q5', 'Q6', 'Q7']},
    {'key': 'patents',     'name': 'Patents',     'queries': ['Q1', 'Q2', 'Q3', 'Q4', 'Q5', 'Q6', 'Q7', 'Q8']}
]

# 找出每个查询的最快引擎
fastest = {}
for ds in datasets:
    subset = df_clean[df_clean['dataset'] == ds['key']]
    for q in ds['queries']:
        q_data = subset[subset['query'] == q]
        if not q_data.empty:
            fastest[(ds['key'], q)] = q_data.loc[q_data['time'].idxmin(), 'engine']

def plot_with_highlight(ax, ds_key, ds_name, query_list):
    subset = df_clean[df_clean['dataset'] == ds_key]
    x = np.arange(len(query_list))
    width = 0.13

    max_time = subset['time'].max() if not subset.empty else 0

    for i, eng in enumerate(engines):
        times = []
        for q in query_list:
            row = subset[(subset['engine'] == eng) & (subset['query'] == q)]
            times.append(row['time'].values[0] if not row.empty else 0)

        offset = (i - len(engines) / 2 + 0.5) * width
        is_fastest = [fastest.get((ds_key, q)) == eng for q in query_list]

        # 普通柱子
        normal_times = [t if not f else 0 for t, f in zip(times, is_fastest)]
        ax.bar(
            x + offset,
            normal_times,
            width,
            color=colors[i],
            alpha=0.35,
            edgecolor='white',
            linewidth=0.3,
            zorder=1
        )

        # 最快柱子
        fast_times = [t if f else 0 for t, f in zip(times, is_fastest)]
        ax.bar(
            x + offset,
            fast_times,
            width,
            color=colors[i],
            alpha=1.0,
            edgecolor='black',
            linewidth=1.0,
            zorder=2
        )

    ax.set_ylabel('Execution time (ms)')
    ax.set_xlabel(f'{ds_name}', fontsize=11, labelpad=8)
    ax.tick_params(axis='x', pad=12)

    ax.set_xticks(x)
    ax.set_xticklabels(query_list)

    ax.set_axisbelow(True)
    ax.grid(axis='y', linestyle='--', alpha=0.5)

    for j, q in enumerate(query_list):
        eng = fastest.get((ds_key, q))
        if eng:
            row = subset[(subset['engine'] == eng) & (subset['query'] == q)]
            if not row.empty:
                t = row['time'].values[0]
                i = engines.index(eng)
                offset = (i - len(engines) / 2 + 0.5) * width
                bar_x = x[j] + offset
                ax.text(
                    bar_x,
                    t + max_time * 0.01,
                    engine_labels[i],
                    ha='center',
                    va='bottom',
                    fontsize=7,
                    fontweight='bold'
                )

fig = plt.figure(figsize=(13.8, 9.2))

gs = GridSpec(
    2, 2,
    figure=fig,
    height_ratios=[1.0, 1.08],
    width_ratios=[1, 1],
    hspace=0.28,
    wspace=0.22
)

ax_lubm = fig.add_subplot(gs[0, 0])
ax_patents = fig.add_subplot(gs[0, 1])
ax_livejournal = fig.add_subplot(gs[1, :])

plot_with_highlight(ax_lubm, datasets[1]['key'], datasets[1]['name'], datasets[1]['queries'])
plot_with_highlight(ax_patents, datasets[2]['key'], datasets[2]['name'], datasets[2]['queries'])
plot_with_highlight(ax_livejournal, datasets[0]['key'], datasets[0]['name'], datasets[0]['queries'])

fig.suptitle('Execution Time with Fastest Engine Highlighted', fontsize=13, y=0.975)

handles = [plt.Rectangle((0, 0), 1, 1, color=colors[i]) for i in range(len(engines))]
fig.legend(
    handles,
    engine_labels,
    loc='upper center',
    ncol=5,
    bbox_to_anchor=(0.5, 0.935),
    fontsize=8,
    frameon=False
)

plt.tight_layout(rect=[0, 0, 1, 0.92])

fig.savefig('execution_time_highlight_fastest.png', bbox_inches='tight')
plt.close(fig)

print("Fastest engine highlighted chart saved.")