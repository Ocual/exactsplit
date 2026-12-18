"""Structured errors. Every user-input failure is one of these; the CLI
turns them into a JSON object and exit code 2, never a traceback."""


class ExactSplitError(ValueError):
    def __init__(self, code, message, path=None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.path = path

    def to_dict(self):
        out = {"code": self.code, "message": self.message}
        if self.path is not None:
            out["path"] = self.path
        return {"error": out}
