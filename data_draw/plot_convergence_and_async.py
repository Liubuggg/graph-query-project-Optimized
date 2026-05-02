import matplotlib.pyplot as plt
import numpy as np

plt.rcParams['font.sans-serif'] = ['SimHei', 'Arial Unicode MS', 'DejaVu Sans']
plt.rcParams['axes.unicode_minus'] = False
plt.rcParams['figure.dpi'] = 150
plt.rcParams['savefig.dpi'] = 300
plt.rcParams['font.size'] = 9

# ==================== 硬编码数据 ====================

# ---------- Frontier 数据 ----------
# LiveJournal Q1 (Frontier)
lj_iter = list(range(1, 22))
lj_frontier = [399441,133196,170555,82203,108214,86074,166031,172540,87686,103081,
               74111,157726,129429,111003,133623,155105,70560,157538,159108,174075,130911]
lj_messages = [0,333403,280446,275006,273935,273916,273916,273916,273916,273916,
               273916,273916,273916,273916,273916,273916,273916,273916,273916,273916,273916]
lj_active = [0,222544,409261,369985,365744,364795,365013,365531,364342,364538,
             364734,365015,364907,365149,364752,364959,365123,365028,365326,365650,365947]

# LUBM Q3 (Frontier)
lubm_iter = [1,2,3]
lubm_frontier = [199246,37934,19978]
lubm_messages = [0,583189,84407]
lubm_active = [0,47207,67695]

# Patents Q3 (Frontier)
pat_iter = [1,2,3,4,5]
pat_frontier = [561448,420778,135075,10865,406]
pat_messages = [0,1000000,174590,12933,425]
pat_active = [0,608508,748384,150295,12092]

# ---------- Async 数据 ----------
# LiveJournal Q1
lj_workers = ['W0','W1','W2','W3']
lj_loads = [1998376, 1988027, 1985346, 1989692]
lj_queues = [198545, 211993, 307276, 387872]

# LUBM Q3
lubm_workers = ['W0','W1','W2','W3']
lubm_loads = [576502, 577638, 577630, 577478]
lubm_queues = [1169268, 1227143, 1176889, 1244065]

# Patents Q3
pat_workers = ['W0','W1','W2','W3']
pat_loads = [1156230, 1157781, 1154550, 1157754]
pat_queues = [746554, 751157, 751314, 750134]

# ==================== 图5-16 Frontier收敛过程 (三子图，双Y轴) ====================
fig, axes = plt.subplots(1, 3, figsize=(16, 4.8))

datasets_front = [
    (lj_iter, lj_frontier, lj_messages, lj_active, 'LiveJournal Q1'),
    (lubm_iter, lubm_frontier, lubm_messages, lubm_active, 'LUBM Q3'),
    (pat_iter, pat_frontier, pat_messages, pat_active, 'Patents Q3')
]

for ax, (x, front, msg, act, title) in zip(axes, datasets_front):
    # 左Y轴：frontier_size 和 messages（折线）
    ax.plot(x, front, marker='o', color='#8dcec8', linewidth=1.5, label='Frontier Size')
    ax.plot(x, msg, marker='s', color='#3480b8', linewidth=1.5, label='Messages')
    ax.set_xlabel('迭代轮次')
    ax.set_ylabel('Frontier 规模 / 消息数', color='#1f5f8f')
    ax.tick_params(axis='y', labelcolor='#1f5f8f')
    ax.grid(axis='y', linestyle='--', alpha=0.4)

    # 右Y轴：activeVertices（虚线）
    ax2 = ax.twinx()
    ax2.plot(x, act, marker='^', linestyle='--', color='#c2bdde', linewidth=1.5, label='Active Vertices')
    ax2.set_ylabel('活跃顶点数', color='#7b5ea7')
    ax2.tick_params(axis='y', labelcolor='#7b5ea7')

    ax.set_title(title, fontsize=11, pad=12)

    # 合并图例
    lines1, labels1 = ax.get_legend_handles_labels()
    lines2, labels2 = ax2.get_legend_handles_labels()
    ax.legend(lines1 + lines2, labels1 + labels2, loc='upper right', fontsize=8)

plt.suptitle('图5-16 Frontier引擎收敛过程对比', fontsize=13, y=1.02)
plt.tight_layout()
plt.savefig('frontier_convergence_3in1.png', bbox_inches='tight')
plt.close()

import matplotlib.pyplot as plt
import numpy as np

plt.rcParams['font.sans-serif'] = ['SimHei', 'Arial Unicode MS', 'DejaVu Sans']
plt.rcParams['axes.unicode_minus'] = False
plt.rcParams['figure.dpi'] = 150
plt.rcParams['savefig.dpi'] = 300
plt.rcParams['font.size'] = 9

# ==================== 硬编码数据 ====================

# ---------- Frontier 数据 ----------
lj_iter = list(range(1, 22))
lj_frontier = [399441,133196,170555,82203,108214,86074,166031,172540,87686,103081,
               74111,157726,129429,111003,133623,155105,70560,157538,159108,174075,130911]
lj_messages = [0,333403,280446,275006,273935,273916,273916,273916,273916,273916,
               273916,273916,273916,273916,273916,273916,273916,273916,273916,273916,273916]
lj_active = [0,222544,409261,369985,365744,364795,365013,365531,364342,364538,
             364734,365015,364907,365149,364752,364959,365123,365028,365326,365650,365947]

lubm_iter = [1,2,3]
lubm_frontier = [199246,37934,19978]
lubm_messages = [0,583189,84407]
lubm_active = [0,47207,67695]

pat_iter = [1,2,3,4,5]
pat_frontier = [561448,420778,135075,10865,406]
pat_messages = [0,1000000,174590,12933,425]
pat_active = [0,608508,748384,150295,12092]

# ---------- Async 数据 ----------
lj_workers = ['W0','W1','W2','W3']
lj_loads = [1998376, 1988027, 1985346, 1989692]
lj_queues = [198545, 211993, 307276, 387872]

lubm_workers = ['W0','W1','W2','W3']
lubm_loads = [576502, 577638, 577630, 577478]
lubm_queues = [1169268, 1227143, 1176889, 1244065]

pat_workers = ['W0','W1','W2','W3']
pat_loads = [1156230, 1157781, 1154550, 1157754]
pat_queues = [746554, 751157, 751314, 750134]

# ==================== 图5-16 Frontier收敛过程 (修改配色) ====================
fig, axes = plt.subplots(1, 3, figsize=(16, 4.8))

datasets_front = [
    (lj_iter, lj_frontier, lj_messages, lj_active, 'LiveJournal Q1'),
    (lubm_iter, lubm_frontier, lubm_messages, lubm_active, 'LUBM Q3'),
    (pat_iter, pat_frontier, pat_messages, pat_active, 'Patents Q3')
]

for ax, (x, front, msg, act, title) in zip(axes, datasets_front):
    # 左Y轴：frontier_size (#7dc7db) 和 messages (#da5d5d) 折线
    ax.plot(x, front, marker='o', color='#da5d5d', linewidth=1.5, label='Frontier Size')
    ax.plot(x, msg, marker='s', color='#7dc7db', linewidth=1.5, label='Messages')
    ax.set_xlabel('迭代轮次')
    ax.set_ylabel('Frontier 规模 / 消息数', color='#1f5f8f')
    ax.tick_params(axis='y', labelcolor='#1f5f8f')
    ax.grid(axis='y', linestyle='--', alpha=0.4)

    # 右Y轴：activeVertices (#c2e1b5) 虚线
    ax2 = ax.twinx()
    ax2.plot(x, act, marker='^', linestyle='--', color='#c2e1b5', linewidth=1.5, label='Active Vertices')
    ax2.set_ylabel('活跃顶点数', color='#2a7a6f')
    ax2.tick_params(axis='y', labelcolor='#2a7a6f')

    ax.set_title(title, fontsize=11, pad=12)

    lines1, labels1 = ax.get_legend_handles_labels()
    lines2, labels2 = ax2.get_legend_handles_labels()
    ax.legend(lines1 + lines2, labels1 + labels2, loc='upper right', fontsize=8)

plt.suptitle('图5-16 Frontier引擎收敛过程对比', fontsize=13, y=1.02)
plt.tight_layout()
plt.savefig('frontier_convergence_3in1.png', bbox_inches='tight')
plt.close()

# ==================== 图5-17 Async Worker负载与队列 (四色柱、非零起点、加留白) ====================
fig, axes = plt.subplots(2, 3, figsize=(14, 6))

datasets_async = [
    (lj_workers, lj_loads, lj_queues, 'LiveJournal Q1'),
    (lubm_workers, lubm_loads, lubm_queues, 'LUBM Q3'),
    (pat_workers, pat_loads, pat_queues, 'Patents Q3')
]

# 四个Worker的独立颜色
worker_colors = ['#91A3BB', '#A0C1D4', '#B4CFE2', '#DAD8E5']

for col, (workers, loads, queues, title) in enumerate(datasets_async):
    # 上图：Worker Load
    ax_up = axes[0, col]
    bars = ax_up.bar(workers, loads, color=worker_colors, edgecolor='white', linewidth=0.5)
    ax_up.set_ylabel('处理消息总数')
    ax_up.set_title(title, fontsize=11)
    ax_up.grid(axis='y', linestyle='--', alpha=0.4)

    # 调整y轴范围：不从零开始，聚焦差异；顶部留白15%
    min_load = min(loads)
    max_load = max(loads)
    margin = (max_load - min_load) * 0.15
    ax_up.set_ylim(min_load - margin, max_load + margin * 1.5)

    for bar, val in zip(bars, loads):
        ax_up.text(bar.get_x() + bar.get_width()/2, bar.get_height() + (max_load - min_load)*0.02,
                   f'{val/1e6:.2f}M', ha='center', va='bottom', fontsize=8)

    # 下图：Max Queue
    ax_down = axes[1, col]
    bars_q = ax_down.bar(workers, queues, color=worker_colors, edgecolor='white', linewidth=0.5)
    ax_down.set_ylabel('最大队列长度')
    ax_down.set_xlabel('Worker')
    ax_down.grid(axis='y', linestyle='--', alpha=0.4)

    min_q = min(queues)
    max_q = max(queues)
    margin_q = (max_q - min_q) * 0.15
    ax_down.set_ylim(min_q - margin_q, max_q + margin_q * 1.5)

    for bar, val in zip(bars_q, queues):
        ax_down.text(bar.get_x() + bar.get_width()/2, bar.get_height() + (max_q - min_q)*0.02,
                     f'{val/1e3:.0f}K', ha='center', va='bottom', fontsize=8)

plt.suptitle('图5-17 Async引擎 Worker 负载与队列峰值', fontsize=13, y=1.02)
plt.tight_layout()
plt.savefig('async_worker_load_3in1.png', bbox_inches='tight')
plt.close()

print("两张图已生成：frontier_convergence_3in1.png 和 async_worker_load_3in1.png")