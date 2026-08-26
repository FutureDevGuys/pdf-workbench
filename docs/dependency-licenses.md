# Dependency licenses

PDF Workbench is dual-licensed under MIT or Apache-2.0. Its required direct dependencies use permissive licenses compatible with distribution under that choice: pypdf uses BSD-3-Clause, Pillow uses MIT-CMU, ReportLab uses a BSD license, and the cryptography dependency selected by `pypdf[crypto]` uses Apache-2.0 or BSD-3-Clause. The optional pypdfium2 renderer uses BSD-3-Clause and Apache-2.0 components and carries the applicable bundled dependency notices.

A release review inspects the dependency metadata from the clean build environment and the license files bundled into both the wheel and source distribution. A dependency with an unknown, copyleft, source-available, or otherwise incompatible license blocks publication until the repository license policy is deliberately updated.
