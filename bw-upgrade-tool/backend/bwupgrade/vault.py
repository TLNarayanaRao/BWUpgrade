"""Passwords that a person enters once. Each one is encrypted for the Windows account that runs the tool."""
import json
import threading
from pathlib import Path

from .plan import StepError
from .records import protect, unprotect


class Vault:
    def __init__(self, folder):
        self.file, self.lock = Path(folder) / "secrets.json", threading.Lock()

    def _load(self):
        return json.loads(self.file.read_text()) if self.file.exists() else {}

    def names(self):
        return sorted(self._load())

    def set(self, name, text):
        with self.lock:
            tmp = self.file.with_suffix(".tmp")
            tmp.touch(mode=0o600)
            tmp.write_text(json.dumps({**self._load(), name: protect(text)}))
            tmp.replace(self.file)

    def get(self, name):
        """The secret, or an empty text if there is none."""
        saved = self._load().get(name)
        try:
            return unprotect(saved) if saved else ""
        except (OSError, ValueError):
            raise StepError("A saved password cannot be read. Another Windows account or computer saved it. Enter it again.") from None
