import pandas as pd
import matplotlib.pyplot as plt
import seaborn as sns
import numpy as np

plt.rcParams['font.sans-serif'] = ['SimHei', 'Arial Unicode MS', 'DejaVu Sans']
plt.rcParams['axes.unicode_minus'] = False
plt.rcParams['figure.dpi'] = 150
plt.rcParams['savefig.dpi'] = 300
plt.rcParams['font.size'] = 10

df = pd.read_excel('result.xlsx', sheet_name='Sheet1')
df_gf = df[df['engine'] == 'graphframes'].copy()

# Heatmap: avg_states_per_vertex
pivot = df_gf.pivot(index='query', columns='dataset', values='avg_states_per_vertex')
pivot = pivot.reindex(sorted(pivot.index, key=lambda x: int(x[1:])))
pivot = pivot[['livejournal', 'lubm', 'patents']]
pivot_filled = pivot.fillna(0)
annot = pivot_filled.copy().astype(str)
for i in range(annot.shape[0]):
    for j in range(annot.shape[1]):
        if pivot_filled.iat[i,j] == 0 and pd.isna(pivot.iat[i,j]):
            annot.iat[i,j] = ''
        else:
            annot.iat[i,j] = f'{pivot_filled.iat[i,j]:.2f}'

plt.figure(figsize=(9, 6))
sns.heatmap(pivot_filled, annot=annot.values, fmt='', cmap='Blues', linewidths=0.5, linecolor='white',
            annot_kws={'size': 10, 'color': 'black'}, cbar_kws={'label': 'Avg states per vertex'})
plt.xticks(ticks=[0.5,1.5,2.5], labels=['LiveJournal','LUBM','Patents'], rotation=0)
plt.title('Average State Density (GraphFrames)')
plt.xlabel('Dataset')
plt.ylabel('Query')
plt.tight_layout()
plt.savefig('avg_states_heatmap.png', dpi=300, bbox_inches='tight')
plt.close()

# Bar chart: max_states_per_vertex
blue_colors = ['#225E93', '#6baed6', '#a6c8e4']
datasets_info = [('livejournal', 'LiveJournal'), ('lubm', 'LUBM'), ('patents', 'Patents')]
fig, axes = plt.subplots(1, 3, figsize=(15, 4))
for ax, (ds_key, ds_name), color in zip(axes, datasets_info, blue_colors):
    sub = df_gf[df_gf['dataset'] == ds_key][['query', 'max_states_per_vertex']]
    sub = sub.sort_values('query', key=lambda x: x.str[1:].astype(int))
    bars = ax.bar(sub['query'], sub['max_states_per_vertex'], color=color, edgecolor='white')
    ax.set_title(ds_name)
    ax.set_ylabel('Max states per vertex')
    ax.set_xlabel('Query')
    ax.grid(axis='y', linestyle='--', alpha=0.5)
    for bar, val in zip(bars, sub['max_states_per_vertex']):
        ax.text(bar.get_x() + bar.get_width()/2, bar.get_height() + 0.5,
                str(val), ha='center', va='bottom', fontsize=9)
plt.suptitle('Maximum States per Vertex (GraphFrames)')
plt.tight_layout()
plt.savefig('max_states_barchart.png', dpi=300, bbox_inches='tight')
plt.close()
print("State density and max states charts saved.")