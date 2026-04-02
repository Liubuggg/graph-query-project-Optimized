# metrics.py

import time


class Metrics:

    def __init__(self):
        self.start_time = time.time()

        self.iterations = 0
        self.messages = 0
        self.path_count = 0
        self.longest = 0
        self.avg = 0
        self.total_time = 0

        self.iteration_metrics = []
        self.frontier_stats = []
        self.depth_hist = {}

    def record_depth(self, depth):
        if depth not in self.depth_hist:
            self.depth_hist[depth] = 0
        self.depth_hist[depth] += 1

    def finish(self):
        self.total_time = (time.time() - self.start_time) * 1000