"""Per-engine capture while a move is outstanding.

Process the original UCI line before any storage truncation. The persisted
format has always capped a diagnostic line at 4,096 characters. Apply that
limit to the *copy* held in memory as well, and make any clipping visible.
"""
from collections import deque
from heapq import merge

LINE_LIMIT=4096
HISTORY_LIMIT=256


class DiagnosticLog:
    def __init__(self,capacity=HISTORY_LIMIT):
        self.capacity=capacity
        self.priority=deque()
        self.routine=deque()
        self.last_loss=[0,0]
        self.clear()

    def clear(self):
        self.priority.clear()
        self.routine.clear()
        self.counter=self.clipped=self.dropped=self.pipe_loss=0

    def overflow(self,dropped,stderr=False):
        previous=self.last_loss[stderr]
        self.pipe_loss+=max(0,dropped-previous)
        self.last_loss[stderr]=dropped

    def append(self,line):
        ordinary=line.startswith('< info ') and not line.startswith('< info string ')
        self.counter+=1
        if len(self.priority)+len(self.routine)>=self.capacity:
            self.dropped+=1
            if self.routine:self.routine.popleft()
            elif ordinary:return
            else:self.priority.popleft()
        if len(line)>LINE_LIMIT:
            line=line[:LINE_LIMIT]
            self.clipped+=1
        (self.routine if ordinary else self.priority).append((self.counter,line))

    def __iter__(self):
        if self.dropped or self.clipped or self.pipe_loss:
            yield (f'# UCI capture limits · {self.dropped} earlier lines omitted · '
                   f'{self.clipped} lines clipped to {LINE_LIMIT} characters · '
                   f'{self.pipe_loss} queued lines dropped')
        for _,line in merge(self.priority,self.routine):
            yield line

    def __len__(self):
        return len(self.priority)+len(self.routine)+int(bool(self.dropped or self.clipped or self.pipe_loss))

    def __getitem__(self,index):
        return list(self)[index]
