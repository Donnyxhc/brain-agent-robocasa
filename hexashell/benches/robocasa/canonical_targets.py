"""Episode-local canonical names, without object geometry or language-model calls."""
from __future__ import annotations

import re


def normalized(value):
    return re.sub(r"\s+", " ", str(value or "").strip().casefold().replace("_", " ").replace("-", " "))


class CanonicalTargets:
    def __init__(self):
        self.active = False
        self.targets = []
        self.names = {}
        self.aliases = {}

    def register(self, targets):
        """Reserve every initial target, even if no camera can locate it yet."""
        rows = []
        names = set()
        for i, target in enumerate(targets):
            label = target['label'].strip()
            key = normalized(label)
            if not key or key in names:
                raise ValueError('initial target names must be nonempty and distinct')
            names.add(key)
            aliases = target.get('aliases', [])
            if not isinstance(aliases, (list, tuple)) or len(aliases) > 16 or any(
                    not isinstance(a, str) or not a.strip() or len(a) > 160 for a in aliases):
                raise ValueError('aliases must be up to 16 short names')
            rows.append(dict(id=f'm{i + 1}', label=label, role=target['role'],
                             aliases=list(aliases), query=target.get('query', label)))
        if self.active:
            if rows != self.targets:
                raise ValueError('initial target list is already fixed for this episode')
            return self.targets
        self.active, self.targets = True, rows
        self.names = {normalized(row['label']): row['id'] for row in rows}
        for row in rows:
            for alias in [row['label'], row['query'], *row['aliases']]:
                self.aliases.setdefault(normalized(alias), set()).add(row['id'])
        return rows

    def lookup(self, name):
        key = normalized(name)
        if key in self.names:
            return self.names[key]
        found = self.aliases.get(key, set())
        if len(found) > 1:
            raise ValueError('ambiguous target alias; use its canonical label or memory_id')
        return next(iter(found), None)

    def resolve(self, *, label=None, memory_id=None, linked=None, hint=None):
        if not self.active:
            return memory_id or linked
        known = {row['id'] for row in self.targets}
        if memory_id is not None and memory_id not in known:
            raise ValueError('unknown memory_id; use an entry from the initial target list')
        # An explicit id resolves a shared detector phrase (e.g. two cups).
        # A conflicting canonical name still cannot overwrite another object.
        try:
            named = self.lookup(label) if label is not None else None
        except ValueError:
            if memory_id is None:
                raise
            named = None
        selected = memory_id or named or linked
        if selected is None and hint is not None and label is None:
            selected = self.lookup(hint)
        if selected is None:
            if label is not None:
                choices = ', '.join(f"{row['id']}={row['label']}" for row in self.targets)
                raise ValueError('unregistered target name; map this alias to the initial list with '
                                 f'memory_id (no new record created): {choices}')
            return None  # Unassigned perception can return geometry, but cannot create memory rows.
        if linked is not None and linked != selected:
            raise ValueError('this detection already belongs to a different memory_id')
        if named is not None and named != selected:
            raise ValueError('label and memory_id refer to different initial targets')
        return selected

    def canonical_label(self, memory_id):
        return self.targets[int(memory_id[1:]) - 1]['label']

    def associate_alias(self, memory_id, label):
        if label:
            self.aliases.setdefault(normalized(label), set()).add(memory_id)
