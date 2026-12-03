"""What one request may change: the scenes the user's message names, and how often each may change. Plain rules over
the message and the scene list as it was when the message came in (no model, no Node), so they are easy to test."""

import re


class RequestScope:
    """The rules for one user message. Each check returns "" when allowed, else why not and what to do instead
    (it goes back to the model as the tool's result)."""

    def __init__(self, user_text: str = "", start: list[str] | None = None):
        self.user_text = user_text  # the message being answered
        self.start: list[str] = list(start or [])  # scene ids when the message came in: the numbering it refers to
        self.edits: dict[str, int] = {}  # changes per scene id in this request

    # One request may change a scene at most this often. Seen: an agent rewrote one scene ten times because the
    # problem the look named (a ghosted marquee style) was not something its rewrite could change.
    MAX_EDITS_PER_SCENE = 2

    def quoted(self) -> list[str]:
        """Words the user put in quotes: they appear in the scene word for word."""
        return [q.strip() for q in re.findall(r"[\"“]([^\"”]{3,})[\"”]", self.user_text)]

    def named(self) -> list[int]:
        """Scene numbers the user's message names ("Scene 1: ...", "scenes 2 and 3"), as numbered when it was sent."""
        out: list[int] = []
        for m in re.finditer(r"\bscenes?\s+((?:\d+\s*(?:,|and|&|or)?\s*)+)", self.user_text, re.I):
            out += [int(x) for x in re.findall(r"\d+", m.group(1))]
        return sorted(set(out))

    def in_scope(self, sid: str) -> str:
        """A request about named scenes changes only those (seen: asked to put a logo on scene 1, a 4B agent rebuilt
        it as an animation and added four scenes, each step answering the review of the last). "" when allowed."""
        named = self.named()
        ids = {self.start[n - 1] for n in named if 0 < n <= len(self.start)}
        if not ids or sid in ids:
            return ""
        return (f"Not done: the user asked only about scene{'s' if len(named) > 1 else ''} {', '.join(map(str, named))}. "
                "Leave every other scene as it is; finish that request or answer the user.")

    def add_allowed(self, after: int) -> str:
        """Adding a scene in a request about named scenes: only when the user asked to add one, next to a named scene."""
        named = self.named()
        if not named:
            return ""
        asked = re.search(r"\b(add|insert|new scene|another scene)\b", self.user_text, re.I)
        if asked and (after in named or after + 1 in named):
            return ""
        return (f"Not done: the user asked to change scene{'s' if len(named) > 1 else ''} {', '.join(map(str, named))}, "
                "not to add a scene. Change that scene with edit_scene, change_template or change_picture, or answer the user.")

    def delete_allowed(self, sid: str) -> str:
        """Deleting a scene: only one the user named, and only when they asked to delete or remove it (seen: asked to
        switch scene 12 to another template, the agent deleted it and added a new one, which never arrived)."""
        if stop := self.in_scope(sid):
            return stop
        if self.named() and not re.search(r"\b(delete|remove|drop|cut)\b", self.user_text, re.I):
            return "Not done: the user did not ask to delete a scene. Change it with edit_scene or change_template, or answer the user."
        return ""

    def whole_video_allowed(self) -> str:
        """Length and full rewrites change every scene: not in a request about named scenes."""
        named = self.named()
        return "" if not named else (f"Not done: the user asked about scene{'s' if len(named) > 1 else ''} "
                                     f"{', '.join(map(str, named))} only, not the whole video.")

    def edit_allowed(self, sid: str, n: int) -> str:
        """"" when scene `sid` (number n) may be changed again in this request, else why not and what to do instead."""
        if stop := self.in_scope(sid):
            return stop
        if self.edits.get(sid, 0) >= self.MAX_EDITS_PER_SCENE:
            return (f"Scene {n} was already changed {self.edits[sid]} times in this request and that did not fix it. Do not change it "
                    "again the same way: try a different kind of fix (another picture with change_picture, another template with "
                    "change_template, a different style), move on to other scenes, or answer the user and say what is left.")
        self.edits[sid] = self.edits.get(sid, 0) + 1
        return ""
