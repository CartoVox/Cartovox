"""Authored islands. A member can own several disconnected patches, never its neighbours."""
from dataclasses import dataclass
import re

import numpy as np


@dataclass
class Family:
    tags: np.ndarray
    names: list[str]

    @classmethod
    def empty(cls, shape):
        return cls(np.zeros(shape, np.int32), [''])

    def copy(self):
        return Family(self.tags.copy(), self.names.copy())

    def register(self, group, count):
        if not isinstance(group, str) or not re.fullmatch(r'[a-zA-Z0-9_-]{1,88}', group):
            raise ValueError('group')
        start = len(self.names)
        if group + ':1' in self.names:
            raise ValueError('duplicate_id')
        self.names.extend(f'{group}:{i+1}' for i in range(count))
        return start

    def duplicate(self, cells, group):
        # A subset can be copied too. Never attach it to the old chain.
        used = np.unique(self.tags[cells])
        used = used[used > 0]
        if len(used):
            offset = self.register(group, len(used))
            mask = cells & (self.tags != 0)
            self.tags[mask] = np.searchsorted(used, self.tags[mask]) + offset

    def groups(self, index):
        """Return component references only for groups safe to lift whole."""
        from .candidate_transforms import MAX_TARGETS
        groups = {}
        totals = np.bincount(self.tags.ravel(), minlength=len(self.names))
        for i, name in enumerate(self.names[1:], 1):
            key = name.split(':')[0]
            groups.setdefault(key, dict(id=key, members=[], parts=[], joined=False))['members'].append(
                dict(id=name, cells=int(totals[i])))
        if not groups:
            return []
        # Also count untagged land in a joined component. No bounding boxes.
        stride = len(self.names)
        owners = {}
        for pair in np.unique(index.labels.astype(np.int64) * stride + self.tags):
            label, tag = divmod(int(pair), stride)
            if label:
                owners.setdefault(label, set()).add(self.names[tag].split(':')[0])
        for label, names in owners.items():
            for group in names - {''}:
                row = groups[group]
                if len(names) != 1 or len(row['parts']) >= MAX_TARGETS:
                    row['joined'] = True
                else:
                    row['parts'].append(index.parts[label-1])
        return list(groups.values())
