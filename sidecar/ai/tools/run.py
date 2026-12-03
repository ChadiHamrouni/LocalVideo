"""One agent run: the actions it took (shown under the reply), the scene numbering its tool calls use, and the rules
of the request it answers (scope.py)."""

import threading

from ..core import node
from .scope import RequestScope


class Run:
    def __init__(self, pid: str, user_text: str = ""):
        self.pid = pid
        self.done: list[str] = []  # what happened, shown as the action list under the reply
        # Scene numbers in one model turn refer to the list as the model saw it, even when several calls in
        # that turn delete or move scenes: numbers resolve against this snapshot of scene ids.
        self.snapshot: list[str] = []
        self.lock = threading.Lock()  # tool calls run one at a time
        self.scope = RequestScope(user_text)
        self._started = False

    def take_snapshot(self) -> None:
        self.snapshot = [s["id"] for s in node.project(self.pid)["scenes"]]
        if not self._started:  # the numbering the user's message refers to
            self.scope.start, self._started = list(self.snapshot), True
