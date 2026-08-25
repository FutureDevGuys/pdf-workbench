"""PDF Workbench - local PDF power tools.

Combine, split, reorder, rotate, stamp, secure, and inspect PDFs and
images entirely on your own machine. Usable as a CLI (``pdf-workbench``),
an interactive menu, or a Python library::

    from pdfworkbench import operations
    operations.combine_files([...], Path("out.pdf"))
"""

TOOL_NAME = "PDF Workbench"
__version__ = "1.1.0"

from .errors import WorkbenchError  # noqa: F401,E402
