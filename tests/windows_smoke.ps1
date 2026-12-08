#Requires -Version 7.4

param(
    [Parameter(Mandatory = $true)]
    [string]$WheelDirectory
)

$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $true
Set-StrictMode -Version Latest

if (-not $IsWindows -or -not $env:RUNNER_TEMP -or -not $env:pythonLocation) {
    throw 'This smoke test requires the native Windows runner and setup-python.'
}
$wheels = @(Get-ChildItem -LiteralPath $WheelDirectory -Filter 'pdf_workbench-*.whl' -File)
if ($wheels.Count -ne 1) {
    throw "Expected one freshly built PDF Workbench wheel, found $($wheels.Count)."
}
$wheel = $wheels[0]
$hash = (Get-FileHash -LiteralPath $wheel.FullName -Algorithm SHA256).Hash
Write-Host "Wheel: $($wheel.Name)  SHA-256: $hash"

$env:PYTHONHOME = $null
$env:PYTHONPATH = $null
$env:PYTHONNOUSERSITE = '1'

$scratch = Join-Path $env:RUNNER_TEMP "PDF Workbench smoke $([guid]::NewGuid().ToString('N'))"
$null = New-Item -ItemType Directory -Path $scratch
$venv = Join-Path $scratch 'clean venv'
$outside = Join-Path $scratch 'unrelated working directory'
$null = New-Item -ItemType Directory -Path $outside
$env:PDF_WORKBENCH_CONFIG = Join-Path $scratch 'no config.json'

$basePython = Join-Path $env:pythonLocation 'python.exe'
& $basePython -I -m venv $venv
$venvPython = Join-Path $venv 'Scripts\python.exe'
& $venvPython -I -m pip --isolated --disable-pip-version-check --no-input install $wheel.FullName
& $venvPython -I -m pip --isolated --disable-pip-version-check check

# Use pip's Windows console launcher, not run.py or an import from the checkout.
$console = Join-Path $venv 'Scripts\pdf-workbench.exe'
Push-Location -LiteralPath $outside
try {
    $cover = 'Smoke cover.pdf'
    & $console cover --title 'Native Windows smoke' -o $cover
    $report = & $console info $cover --json
    $info = ConvertFrom-Json -InputObject ($report -join [Environment]::NewLine)
    if ($info.pages -ne 1) {
        throw "Expected a one-page PDF cover, found $($info.pages) pages."
    }
    # Capture expected CLI errors in the child so unexpected native failures
    # still terminate this PowerShell script. Run outside the checkout.
    @'
from pathlib import Path
import re
import subprocess
import sys

from pypdf import PdfReader, PdfWriter
from reportlab.pdfgen.canvas import Canvas

packet = Path("Size limit packet.pdf")
canvas = Canvas(str(packet), pageCompression=0, invariant=1)
widths = [201, 202, 203]
for width, length in zip(widths, [5500, 5500, 12000]):
    canvas.setPageSize((width, 300))
    canvas.drawString(10, 10, "x" * length)
    canvas.showPage()
canvas.save()

def split(destination, cap_bytes, *options):
    return subprocess.run(
        [sys.argv[1], "split", str(packet), "--max-mb", str(cap_bytes / 1048576),
         "-O", str(destination), *options],
        capture_output=True, text=True, errors="replace", timeout=30,
    )

# At 8 KiB the first two pages each fit but not together; page three cannot
# fit even alone. This catches writers that publish early parts before failing.
sentinel = b"keep the existing split output"
for overwrite in (False, True):
    dest = Path("existing parts" if overwrite else "new parts")
    protected = dest / f"{packet.stem}_part01.pdf"
    if overwrite:
        dest.mkdir()
        protected.write_bytes(sentinel)
    result = split(dest, 8192, *(["--overwrite"] if overwrite else []))
    assert result.returncode != 0, f"Impossible split reported success: {result.stdout}"
    assert re.search(r"\bpage\s+3\b", result.stderr, re.I), result.stderr
    assert re.search(r"limit|exceed|size|fit|bytes", result.stderr, re.I), result.stderr
    assert "Traceback" not in result.stderr, result.stderr
    contents = list(dest.iterdir()) if dest.exists() else []
    assert contents == ([protected] if overwrite else []), contents
    if overwrite:
        assert protected.read_bytes() == sentinel, "Existing part was overwritten"

# A larger limit must succeed, returning every page in order and no part
# over the requested number of actual bytes on disk.
dest = Path("valid parts")
cap = 16384
result = split(dest, cap)
assert result.returncode == 0, result.stderr
parts = sorted(dest.glob("*.pdf"))
assert len(parts) >= 2, parts
seen = []
for part in parts:
    assert 0 < part.stat().st_size <= cap, (part, part.stat().st_size, cap)
    with part.open("rb") as source:
        seen.extend(int(page.mediabox.width) for page in PdfReader(source).pages)
assert seen == widths, seen

# The chosen output directory holds the source under the *second* generated
# chapter's name. Reject before either clobbering chapter one or the source.
chapter_dir = Path("chapter collision")
chapter_dir.mkdir()
source = chapter_dir / "02_Beta.pdf"
prior = chapter_dir / "01_Alpha.pdf"
prior.write_bytes(sentinel)
writer = PdfWriter()
for width in (401, 402, 403):
    writer.add_blank_page(width=width, height=500)
writer.add_outline_item("Alpha", 0)
writer.add_outline_item("Beta", 2)
with source.open("wb") as stream:
    writer.write(stream)
original = source.read_bytes()

def split_chapters(output):
    return subprocess.run(
        [sys.argv[1], "split", str(source), "--by-bookmarks", "-O", str(output), "--overwrite"],
        capture_output=True, text=True, errors="replace", timeout=30,
    )

result = split_chapters(chapter_dir)
assert result.returncode != 0, "Split reported success despite the source collision"
assert re.search(r"source|input", result.stderr, re.I), result.stderr
assert "Traceback" not in result.stderr, result.stderr
assert source.read_bytes() == original, "Split replaced the source PDF"
assert prior.read_bytes() == sentinel, "Split overwrote an earlier part before rejecting the source"
assert set(chapter_dir.iterdir()) == {source, prior}

# Identical generated names one directory away are unrelated outputs and can
# still be overwritten. Read back both chapter contents from the installed CLI.
other = Path("other chapter outputs")
other.mkdir()
for name in (source.name, prior.name):
    (other / name).write_bytes(sentinel)
result = split_chapters(other)
assert result.returncode == 0, result.stderr
assert {p.name for p in other.iterdir()} == {prior.name, source.name}
for name, expected in ((prior.name, [401, 402]), (source.name, [403])):
    with (other / name).open("rb") as stream:
        assert [int(p.mediabox.width) for p in PdfReader(stream).pages] == expected
assert source.read_bytes() == original
'@ | & $venvPython -I - $console
    Write-Host 'Native console smoke passed: cover, bounded split, and safe split overwrite.'
} finally {
    Pop-Location
}
