"""User-facing errors for PDF Workbench."""


class WorkbenchError(Exception):
    """Raised for expected, user-correctable problems (bad input, missing
    file, unreadable document). The CLI and menu print these without a
    traceback."""
