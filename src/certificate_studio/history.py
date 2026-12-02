"""Bounded layout snapshots; no text, image bytes or intermediate mouse events."""
from copy import deepcopy
from .persistence import diagram_only


class History:
    def __init__(self):
        self.layouts = {}

    def record(self, identity, config, effects=None):
        snapshot = (diagram_only(config), deepcopy(effects or {}))
        states, cursor = self.layouts.get(identity, ([], -1))
        if cursor >= 0 and states[cursor] == snapshot:
            return
        states = states[:cursor+1] + [snapshot]
        states = states[-51:]
        self.layouts[identity] = states, len(states)-1

    def available(self, identity, direction):
        states, cursor = self.layouts.get(identity, ([], -1))
        return 0 <= cursor+direction < len(states)

    def restore(self, identity, direction):
        if not self.available(identity, direction):
            raise ValueError('No history in this direction')
        states, cursor = self.layouts[identity]
        cursor += direction
        self.layouts[identity] = states, cursor
        return deepcopy(states[cursor])
