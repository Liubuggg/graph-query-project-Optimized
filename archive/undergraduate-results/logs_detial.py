import os
import re
import pandas as pd

LOG_DIR = "/Users/liujiaxuan/graph-query-project/logs"  # 修改为你的日志文件夹路径
OUTPUT_DIR = "/Users/liujiaxuan/graph-query-project/parsed_logs"
os.makedirs(OUTPUT_DIR, exist_ok=True)

def parse_sync_log(content, filepath):
    """解析 GraphX 同步引擎日志，返回字典"""
    data = {'file': os.path.basename(filepath)}
    # 提取基础信息（与 Excel 对照，可选）
    m = re.search(r'Dataset\s*:\s*(.+?)\s*$', content, re.M)
    data['dataset'] = m.group(1).split('/')[-1] if m else ''
    m = re.search(r'Query\s*:\s*(\S+)', content)
    data['query'] = m.group(1) if m else ''
    m = re.search(r'Engine\s*:\s*(\S+)', content)
    data['engine'] = m.group(1) if m else ''
    m = re.search(r'Iterations:\s*(\d+)', content)
    data['iterations'] = int(m.group(1)) if m else None
    m = re.search(r'Messages:\s*(\d+)', content)
    data['messages'] = int(m.group(1)) if m else None
    m = re.search(r'Execution Time\(ms\):\s*(\d+)', content)
    data['time'] = int(m.group(1)) if m else None

    # 提取 Iteration Metrics 表格
    iter_section = re.search(r'===== Iteration Metrics =====\n(.*?)(?:\n\n|\Z)', content, re.S)
    if iter_section:
        lines = iter_section.group(1).strip().split('\n')[1:]  # 跳过表头
        iter_data = []
        for line in lines:
            parts = line.strip().split()
            if len(parts) >= 3:
                iter_data.append({
                    'iter': int(parts[0]),
                    'messages': int(parts[1]),
                    'active': int(parts[2])
                })
        if iter_data:
            df_iter = pd.DataFrame(iter_data)
            df_iter.to_csv(os.path.join(OUTPUT_DIR, f"{data['engine']}_{data['query']}_iter_metrics.csv"), index=False)

    # 提取 Frontier Statistics 表格
    front_section = re.search(r'===== Frontier Statistics =====\n(.*?)(?:\n\n|\Z)', content, re.S)
    if front_section:
        lines = front_section.group(1).strip().split('\n')[1:]
        front_data = []
        for line in lines:
            parts = line.strip().split()
            if len(parts) >= 2:
                front_data.append({'iter': int(parts[0]), 'frontier_size': int(parts[1])})
        if front_data:
            df_front = pd.DataFrame(front_data)
            df_front.to_csv(os.path.join(OUTPUT_DIR, f"{data['engine']}_{data['query']}_frontier.csv"), index=False)

    # 提取 Depth Histogram
    hist_section = re.search(r'===== Depth Histogram =====\n(.*?)(?:\n\n|\Z)', content, re.S)
    if hist_section:
        lines = hist_section.group(1).strip().split('\n')[1:]
        hist_data = []
        for line in lines:
            parts = line.strip().split()
            if len(parts) >= 2:
                hist_data.append({'depth': int(parts[0]), 'count': int(parts[1])})
        if hist_data:
            df_hist = pd.DataFrame(hist_data)
            df_hist.to_csv(os.path.join(OUTPUT_DIR, f"{data['engine']}_{data['query']}_depth_hist.csv"), index=False)

    return data

def parse_async_log(content, filepath):
    """解析 Async 引擎日志，返回字典"""
    data = {'file': os.path.basename(filepath)}
    m = re.search(r'Dataset\s*:\s*(.+?)\s*$', content, re.M)
    data['dataset'] = m.group(1).split('/')[-1] if m else ''
    m = re.search(r'Query\s*:\s*(\S+)', content)
    data['query'] = m.group(1) if m else ''
    data['engine'] = 'async'
    m = re.search(r'Messages:\s*(\d+)', content)
    data['messages'] = int(m.group(1)) if m else None
    m = re.search(r'Engine Execution Time\(ms\):\s*(\d+)', content)
    data['time'] = int(m.group(1)) if m else None

    # 通信统计
    m = re.search(r'Local Messages:\s*(\d+)', content)
    data['local_msgs'] = int(m.group(1)) if m else None
    m = re.search(r'Remote Messages:\s*(\d+)', content)
    data['remote_msgs'] = int(m.group(1)) if m else None
    m = re.search(r'Estimated Network Cost:\s*([\d\.]+)', content)
    data['net_cost'] = float(m.group(1)) if m else None

    # Worker Load
    load_lines = re.findall(r'Worker \d+ load: (\d+)', content)
    if load_lines:
        loads = [int(x) for x in load_lines]
        data['worker_loads'] = loads
        data['load_imbalance'] = max(loads) / min(loads) if min(loads) > 0 else None

    # Queue Stats
    queue_lines = re.findall(r'Worker \d+ max queue: (\d+)', content)
    if queue_lines:
        queues = [int(x) for x in queue_lines]
        data['max_queue'] = max(queues)
        data['avg_queue'] = sum(queues) / len(queues)

    # 保存为单独行记录（供汇总）
    return data

# 遍历日志目录
all_sync_summary = []
all_async_summary = []
for root, dirs, files in os.walk(LOG_DIR):
    for f in files:
        if f.endswith('.log'):
            path = os.path.join(root, f)
            with open(path, 'r', encoding='utf-8') as fp:
                content = fp.read()
            if 'async' in f.lower() or 'Async' in content:
                data = parse_async_log(content, path)
                all_async_summary.append(data)
            else:
                data = parse_sync_log(content, path)
                all_sync_summary.append(data)

# 汇总同步引擎的基础信息（可选，用于与Excel对照）
if all_sync_summary:
    pd.DataFrame(all_sync_summary).to_csv(os.path.join(OUTPUT_DIR, 'sync_summary.csv'), index=False)
if all_async_summary:
    df_async = pd.DataFrame(all_async_summary)
    # worker_loads 列是列表，需单独处理或展平
    df_async = df_async.drop(columns=['worker_loads'], errors='ignore')
    df_async.to_csv(os.path.join(OUTPUT_DIR, 'async_summary.csv'), index=False)

print(f"日志解析完成，过程数据保存至 {OUTPUT_DIR}")