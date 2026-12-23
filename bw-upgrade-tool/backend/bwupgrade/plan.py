"""The pieces that every plan is made of."""


class Blocked(Exception):
    """A rule says no. The message is shown to the person as it is."""


class StepError(Exception):
    """A step did not do what it should. The message is shown to the person as it is."""


class Step:
    """One step of a run.

    phase groups steps into stages. A stage starts only when the one before it is done.
    Steps with different lanes in one stage run side by side.
    item is the server or domain that the step belongs to.
    """

    def __init__(self, key, label, fn, preview=(), app_id=None, phase=None, item=None, lane=None):
        self.key, self.label, self.fn, self.preview, self.app_id = key, label, fn, list(preview), app_id
        self.phase, self.item, self.lane = phase, item, lane

    def record(self):
        return {"key": self.key, "label": self.label, "app_id": self.app_id, "phase": self.phase, "item": self.item,
                "status": "pending", "log": [], "error": None, "started": None, "ended": None,
                "preview": [c.view() for c in self.preview]}
