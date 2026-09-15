import matplotlib.pyplot as plt
import numpy as np

plt.rcParams['font.sans-serif'] = ['SimHei', 'Arial Unicode MS', 'DejaVu Sans']
plt.rcParams['axes.unicode_minus'] = False
plt.rcParams['figure.dpi'] = 150
plt.rcParams['savefig.dpi'] = 300
plt.rcParams['font.size'] = 9

#  LiveJournal Q3 
lj_iters = np.arange(1, 21)

# naive
lj_naive_msgs = [333395, 613246, 613246, 613244, 613246, 613246, 613246, 613246,
                 613245, 613246, 613245, 613246, 613245, 613246, 613245, 613246,
                 613245, 613246, 613246, 613245]
lj_naive_act  = [0, 224608, 343806, 343820, 343840, 343836, 343874, 343845, 343847,
                 343861, 343834, 343871, 343862, 343886, 343877, 343878, 343841,
                 343867, 343876, 343925]

# optimized
lj_opt_msgs  = [333294, 560289, 313850, 556890, 313442, 556876, 313447, 556876,
                313440, 556869, 313442, 556876, 313448, 556873, 313448, 556871,
                313447, 556875, 313447, 556875]
lj_opt_act   = [0, 222846, 312048, 211471, 310186, 211127, 309889, 211317,
                309882, 211392, 310098, 211092, 310113, 211190, 310057, 211126,
                310223, 211138, 309841, 211063]

#  Patents Q4 
pat_iters = np.arange(1, 5)

# naive
pat_naive_msgs = [999937, 999999, 999995, 1000000]
pat_naive_act  = [0, 611801, 612633, 612650]

# optimized
pat_opt_msgs  = [999893, 174564, 12933, 425]
pat_opt_act   = [0, 610931, 138945, 11679]

#  绘图 
colors = ["#6dc879", "#82afda"]
markers = ['o', 'v']
labels = ['Naive', 'DFI-RPQ']

fig, axes = plt.subplots(2, 2, figsize=(14, 9))

#  上行：LiveJournal Q3 
# 左：消息量
ax = axes[0, 0]
ax.plot(lj_iters, lj_naive_msgs, marker=markers[0], color=colors[0], linewidth=1.5, label=labels[0], markersize=5)
ax.plot(lj_iters, lj_opt_msgs,  marker=markers[1], color=colors[1], linewidth=1.5, label=labels[1], markersize=5)
ax.set_title('LiveJournal Q3 每轮消息量')
ax.set_xlabel('迭代轮次')
ax.set_ylabel('消息数量')
ax.grid(alpha=0.3)
ax.legend(fontsize=10)

# 右：活跃顶点数
ax = axes[0, 1]
ax.plot(lj_iters, lj_naive_act, marker=markers[0], color=colors[0], linewidth=1.5, label=labels[0], markersize=5)
ax.plot(lj_iters, lj_opt_act,  marker=markers[1], color=colors[1], linewidth=1.5, label=labels[1], markersize=5)
ax.set_title('LiveJournal Q3 每轮活跃顶点数')
ax.set_xlabel('迭代轮次')
ax.set_ylabel('活跃顶点数')
ax.grid(alpha=0.3)
ax.legend(fontsize=10)

#  下行：Patents Q4 
# 左：消息量
ax = axes[1, 0]
ax.plot(pat_iters, pat_naive_msgs, marker=markers[0], color=colors[0], linewidth=1.5, label=labels[0], markersize=6)
ax.plot(pat_iters, pat_opt_msgs,  marker=markers[1], color=colors[1], linewidth=1.5, label=labels[1], markersize=6)
ax.set_title('Patents Q4 每轮消息量')
ax.set_xlabel('迭代轮次')
ax.set_ylabel('消息数量')
ax.grid(alpha=0.3)
ax.legend(fontsize=10)

# 右：活跃顶点数
ax = axes[1, 1]
ax.plot(pat_iters, pat_naive_act, marker=markers[0], color=colors[0], linewidth=1.5, label=labels[0], markersize=6)
ax.plot(pat_iters, pat_opt_act,  marker=markers[1], color=colors[1], linewidth=1.5, label=labels[1], markersize=6)
ax.set_title('Patents Q4 每轮活跃顶点数')
ax.set_xlabel('迭代轮次')
ax.set_ylabel('活跃顶点数')
ax.grid(alpha=0.3)
ax.legend(fontsize=10)

plt.suptitle('图5-11 Naive与Optimized逐轮传播行为对比', fontsize=13, y=1.02)
plt.tight_layout()
plt.savefig('iteration_convergence.png', bbox_inches='tight')
plt.close()
print("图5-11 已保存为 iteration_convergence.png")