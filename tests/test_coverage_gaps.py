"""Targeted tests for branches the main suites miss: dependency
installation, interactive password prompts, platform file-opening,
CLI plumbing, and the real installed entry points."""
import subprocess
import sys
from pathlib import Path

import pytest
from helpers import npages

from pdfworkbench import deps, utils
from pdfworkbench.cli import main
from pdfworkbench.errors import WorkbenchError
from pdfworkbench.pdfio import get_pdf_reader


def run(*argv):
    return main([str(a) for a in argv])


# ---------- deps.install ----------

def test_install_builds_pip_command(monkeypatch, capsys):
    calls = []
    monkeypatch.setattr(deps.subprocess, "check_call", lambda cmd: calls.append(cmd))
    monkeypatch.setattr(deps, "missing_required", lambda: [])
    deps.install(missing_only=False, upgrade=True, user_install=False,
                 include_optional=True)
    cmd = calls[0]
    assert cmd[:4] == [sys.executable, "-m", "pip", "install"]
    assert "--upgrade" in cmd and "--user" not in cmd
    assert any("pypdf" in part for part in cmd)
    assert any("pypdfium2" in part for part in cmd)
    assert "ready" in capsys.readouterr().out


def test_install_user_flag_default(monkeypatch):
    calls = []
    monkeypatch.setattr(deps.subprocess, "check_call", lambda cmd: calls.append(cmd))
    monkeypatch.setattr(deps, "missing_required", lambda: [])
    deps.install(missing_only=False)
    assert "--user" in calls[0]


def test_install_nothing_to_do(monkeypatch, capsys):
    monkeypatch.setattr(deps, "missing_required", lambda: [])
    deps.install(missing_only=True)
    assert "already installed" in capsys.readouterr().out


def test_install_pip_failure(monkeypatch):
    def boom(cmd):
        raise deps.subprocess.CalledProcessError(1, cmd)
    monkeypatch.setattr(deps.subprocess, "check_call", boom)
    with pytest.raises(WorkbenchError, match="pip install failed"):
        deps.install(missing_only=False)


def test_install_still_missing_after(monkeypatch):
    monkeypatch.setattr(deps.subprocess, "check_call", lambda cmd: None)
    monkeypatch.setattr(deps, "missing_required", lambda: ["pypdf"])
    with pytest.raises(WorkbenchError, match="Still missing"):
        deps.install(missing_only=True)


def test_cli_deps_install_path(monkeypatch, capsys):
    monkeypatch.setattr(deps, "install", lambda **kw: print("install-called", kw))
    assert run("deps", "--install", "--no-user-install") == 0
    out = capsys.readouterr().out
    assert "install-called" in out and "'user_install': False" in out


# ---------- interactive password prompt ----------

def test_password_prompt_success(encrypted_pdf, monkeypatch):
    monkeypatch.setattr("getpass.getpass", lambda prompt="": "hunter2")
    reader = get_pdf_reader(encrypted_pdf, ask_password=True)
    assert len(reader.pages) == 2


def test_password_prompt_blank_skips(encrypted_pdf, monkeypatch):
    monkeypatch.setattr("getpass.getpass", lambda prompt="": "")
    with pytest.raises(WorkbenchError, match="Skipped encrypted"):
        get_pdf_reader(encrypted_pdf, ask_password=True)


def test_password_prompt_wrong(encrypted_pdf, monkeypatch):
    monkeypatch.setattr("getpass.getpass", lambda prompt="": "nope")
    with pytest.raises(WorkbenchError, match="Wrong password"):
        get_pdf_reader(encrypted_pdf, ask_password=True)


def test_password_prompt_caches(encrypted_pdf, monkeypatch):
    asked = []
    monkeypatch.setattr("getpass.getpass",
                        lambda prompt="": asked.append(1) or "hunter2")
    cache = {}
    get_pdf_reader(encrypted_pdf, password_cache=cache, ask_password=True)
    get_pdf_reader(encrypted_pdf, password_cache=cache, ask_password=True)
    assert len(asked) == 1  # second open hits the cache


# ---------- open_default platform branches ----------

def test_open_default_linux(invoice_pdf, monkeypatch):
    launched = []
    monkeypatch.setattr(utils.sys, "platform", "linux")
    monkeypatch.setattr(utils.subprocess, "Popen", lambda cmd: launched.append(cmd))
    utils.open_default(invoice_pdf)
    assert launched[0][0] == "xdg-open"


def test_open_default_macos(invoice_pdf, monkeypatch):
    launched = []
    monkeypatch.setattr(utils.sys, "platform", "darwin")
    monkeypatch.setattr(utils.subprocess, "Popen", lambda cmd: launched.append(cmd))
    utils.open_default(invoice_pdf)
    assert launched[0][0] == "open"


def test_open_default_windows(invoice_pdf, monkeypatch):
    launched = []
    monkeypatch.setattr(utils.sys, "platform", "win32")
    monkeypatch.setattr(utils.os, "startfile", lambda p: launched.append(p),
                        raising=False)
    utils.open_default(invoice_pdf)
    assert launched and launched[0].endswith("001_invoice.pdf")


def test_open_default_missing(tmp_path):
    with pytest.raises(WorkbenchError, match="missing file"):
        utils.open_default(tmp_path / "ghost.pdf")


def test_human_size_gb():
    assert utils.human_size(3 * 1024 ** 3) == "3.0 GB"


# ---------- CLI plumbing ----------

def test_cli_open_command(invoice_pdf, monkeypatch):
    opened = []
    monkeypatch.setattr(utils, "open_default", lambda p: opened.append(p))
    assert run("open", invoice_pdf) == 0
    assert opened


def test_cli_open_output_flag(invoice_pdf, tmp_path, monkeypatch):
    opened = []
    monkeypatch.setattr(utils, "open_default", lambda p: opened.append(p))
    out = tmp_path / "x.pdf"
    assert run("extract", invoice_pdf, "-p", "1", "-o", out,
               "--open-output", "--no-audit") == 0
    assert opened == [out]


def test_cli_menu_command(monkeypatch):
    from pdfworkbench import menu
    ran = []
    monkeypatch.setattr(menu, "run", lambda: ran.append(1))
    assert run("menu") == 0
    assert ran


def test_cli_no_args_opens_menu(monkeypatch):
    from pdfworkbench import menu
    ran = []
    monkeypatch.setattr(menu, "run", lambda: ran.append(1))
    assert main([]) == 0
    assert ran


def test_cli_keyboard_interrupt(monkeypatch, capsys):
    from pdfworkbench import menu
    def interrupted():
        raise KeyboardInterrupt
    monkeypatch.setattr(menu, "run", interrupted)
    assert main([]) == 130
    assert "Cancelled" in capsys.readouterr().out


def test_cli_extract_with_password(encrypted_pdf, tmp_path):
    out = tmp_path / "p.pdf"
    assert run("extract", encrypted_pdf, "-p", "1", "--password", "hunter2",
               "-o", out, "--no-audit") == 0
    assert npages(out) == 1


def test_cli_build_sort_by_order(assets, tmp_path):
    csv_out = tmp_path / "m.csv"
    run("manifest", assets, "-o", csv_out)
    out = tmp_path / "b.pdf"
    assert run("build", csv_out, "--sort-by-order", "-o", out, "--no-audit") == 0
    assert npages(out) == 19


def test_cli_scan_recursive(assets, tmp_path, capsys):
    nested = tmp_path / "outer"
    (nested / "inner").mkdir(parents=True)
    (nested / "inner" / "deep.pdf").write_bytes((assets / "001_invoice.pdf").read_bytes())
    assert run("scan", nested, "-r") == 0
    assert "deep.pdf" in capsys.readouterr().out


def test_cli_meta_clear(invoice_pdf, tmp_path):
    from pypdf import PdfReader
    titled = tmp_path / "t.pdf"
    run("meta", invoice_pdf, "--set", "title=Old", "--set", "author=Bob",
        "-o", titled)
    cleared = tmp_path / "c.pdf"
    assert run("meta", titled, "--clear", "--set", "title=New", "-o", cleared) == 0
    meta = PdfReader(str(cleared)).metadata
    assert meta.title == "New" and not meta.author


def test_cli_text_no_headers(invoice_pdf, capsys):
    assert run("text", invoice_pdf, "-p", "1-2", "--no-headers") == 0
    out = capsys.readouterr().out
    assert "----- Page" not in out and "INVOICE_P2" in out


def test_cli_batch_pagenum_and_crop(tmp_path):
    docs = [make_doc(tmp_path, i) for i in range(2)]
    assert run("batch", "pagenum", *docs, "--template", "{n}") == 0
    assert run("batch", "crop", *docs, "--margins", "0.5") == 0
    assert (tmp_path / "d0_numbered.pdf").exists()
    assert (tmp_path / "d0_cropped.pdf").exists()


def make_doc(tmp_path, i):
    from conftest import make_pdf
    return make_pdf(tmp_path / f"d{i}.pdf", 2, f"D{i}")


def test_cli_remove_blanks_all_blank(tmp_path, capsys):
    pytest.importorskip("pypdfium2")
    from reportlab.pdfgen import canvas as rl_canvas
    pdf = tmp_path / "allblank.pdf"
    c = rl_canvas.Canvas(str(pdf), pagesize=(612, 792))
    c.showPage()
    c.showPage()
    c.save()
    assert run("remove-blanks", pdf) == 1
    assert "refusing" in capsys.readouterr().err


def test_cli_ocr_with_fake_tool(invoice_pdf, tmp_path, monkeypatch):
    import os
    import stat
    fake = tmp_path / "ocrmypdf"
    fake.write_text("#!/bin/sh\ncp \"$4\" \"$5\"\n", encoding="utf-8")
    fake.chmod(fake.stat().st_mode | stat.S_IEXEC)
    monkeypatch.setenv("PATH", f"{tmp_path}{os.pathsep}{os.environ['PATH']}")
    out = tmp_path / "s.pdf"
    assert run("ocr", invoice_pdf, "-o", out) == 0
    assert npages(out) == 5


def test_render_encrypted_without_password(encrypted_pdf, tmp_path):
    pytest.importorskip("pypdfium2")
    from pdfworkbench.render import pdf_to_images
    with pytest.raises(WorkbenchError):
        pdf_to_images(encrypted_pdf, tmp_path / "x")


# ---------- real entry points (separate processes) ----------

def _bin(name: str) -> Path:
    return Path(sys.executable).parent / name


def test_console_script_subprocess():
    exe = _bin("pdf-workbench")
    if not exe.exists():
        pytest.skip("console script not installed in this environment")
    proc = subprocess.run([str(exe), "--version"], capture_output=True, text=True)
    assert proc.returncode == 0
    assert "PDF Workbench" in proc.stdout


def test_python_dash_m_subprocess(invoice_pdf, tmp_path):
    out = tmp_path / "m.pdf"
    proc = subprocess.run(
        [sys.executable, "-m", "pdfworkbench", "extract", str(invoice_pdf),
         "-p", "1", "-o", str(out), "--no-audit"],
        capture_output=True, text=True)
    assert proc.returncode == 0, proc.stderr
    assert out.exists()


def test_run_py_shim_subprocess():
    repo_root = Path(__file__).resolve().parents[1]
    proc = subprocess.run(
        [sys.executable, str(repo_root / "run.py"), "--version"],
        capture_output=True, text=True)
    assert proc.returncode == 0
    assert "PDF Workbench" in proc.stdout


# ---------- remaining reachable branches ----------

def test_visual_diff_resizes_mismatched_pages(invoice_pdf, tmp_path):
    pytest.importorskip("pypdfium2")
    from conftest import make_pdf

    from pdfworkbench.compare import render_visual_diffs
    a4_doc = make_pdf(tmp_path / "a4.pdf", 1, "OTHER", size=(595.276, 841.89))
    outs = render_visual_diffs(invoice_pdf, a4_doc, tmp_path / "d", [1])
    assert len(outs) == 1


def test_visual_diff_skips_out_of_range_pages(invoice_pdf, receipt_pdf, tmp_path):
    pytest.importorskip("pypdfium2")
    from pdfworkbench.compare import render_visual_diffs
    outs = render_visual_diffs(invoice_pdf, receipt_pdf, tmp_path / "d", [4, 5])
    assert outs == []  # receipt only has 3 pages


def test_forms_flatten_needs_modern_pypdf(form_pdf, tmp_path, monkeypatch):
    import inspect as real_inspect

    from pdfworkbench import forms

    original_signature = real_inspect.signature

    def old_signature(func):
        def stub(page, fields, flags=0, auto_regenerate=True):
            pass
        return original_signature(stub)

    monkeypatch.setattr(forms.inspect, "signature", old_signature)
    with pytest.raises(WorkbenchError, match="cannot flatten"):
        forms.fill_form(form_pdf, tmp_path / "x.pdf", {"full_name": "X"},
                        flatten=True)


def test_ocr_missing_input(tmp_path, monkeypatch):
    from pdfworkbench import ocr as ocr_mod
    monkeypatch.setattr(ocr_mod.shutil, "which", lambda name: "/usr/bin/true")
    with pytest.raises(WorkbenchError, match="PDF not found"):
        ocr_mod.ocr_pdf(tmp_path / "ghost.pdf", tmp_path / "o.pdf")


def test_config_non_dict_ignored(tmp_path, monkeypatch, capsys):
    cfg = tmp_path / "cfg.json"
    cfg.write_text("[1, 2, 3]", encoding="utf-8")
    monkeypatch.setenv("PDF_WORKBENCH_CONFIG", str(cfg))
    from pdfworkbench.config import DEFAULTS, load_config
    assert load_config() == DEFAULTS
    assert "JSON object" in capsys.readouterr().err
