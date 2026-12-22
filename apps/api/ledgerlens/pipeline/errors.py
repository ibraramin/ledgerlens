class PipelineError(Exception):
    """Structured, expected pipeline failure (becomes document.status = failed)."""

    def __init__(self, code: str, message: str, *, permanent: bool = True) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.permanent = permanent
