"""Native cmd/py smoke for the two unmodified source launchers (hosted Windows only)."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
from contextlib import suppress
from pathlib import Path

PROBE = """
import importlib
import importlib.util
import json
import site
import sys

modules = ('pypdf', 'PIL', 'reportlab')
if sys.argv[1] == 'before':
    origins = {name: importlib.util.find_spec(name) is not None for name in modules}
else:
    origins = {name: importlib.import_module(name).__file__ for name in modules}
print(json.dumps({
    'executable': sys.executable,
    'version': sys.version_info[:2],
    'windows': sys.platform == 'win32',
    'user_site': site.getusersitepackages(),
    'user_site_enabled': site.ENABLE_USER_SITE,
    'user_site_active': site.getusersitepackages() in sys.path,
    'venv': sys.prefix != sys.base_prefix,
    'origins': origins,
}))
"""


def call_cmd(command, *, cwd, env, keys="", timeout=15, check=True):
    cmd = Path(env["SYSTEMROOT"]) / "System32" / "cmd.exe"
    # CMD handles /S /C quoting, not Python's usual Windows argv quoting.
    command_line = f'"{cmd}" /d /v:off /s /c "{command}"'
    # Files instead of pipes: descendants keeping inherited handles open
    # cannot make the parent hang while reading stdout after a timeout.
    with tempfile.TemporaryFile() as stdin, tempfile.TemporaryFile() as transcript:
        stdin.write(keys.replace("\n", "\r\n").encode("utf-8"))
        stdin.seek(0)
        child = subprocess.Popen(
            command_line, executable=str(cmd), cwd=cwd, env=env, stdin=stdin,
            stdout=transcript, stderr=subprocess.STDOUT,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        try:
            status = child.wait(timeout)
        except subprocess.TimeoutExpired as exc:
            with suppress(OSError, subprocess.TimeoutExpired):
                subprocess.run(
                    [str(cmd.with_name("taskkill.exe")), "/pid", str(child.pid), "/t", "/f"],
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=5, check=False,
                )
            if child.poll() is None:
                child.kill()
                child.wait(5)
            transcript.seek(0)
            output = transcript.read().decode("utf-8", errors="replace")
            raise RuntimeError(f"Timed out: {command}\n{output}") from exc
        transcript.seek(0)
        output = transcript.read().decode("utf-8", errors="replace")
    if status and check:
        raise RuntimeError(f"CMD exited {status}: {command}\n{output}")
    if not check:
        print(f"{command} finished (wrapper status {status}; checking output separately)")
    return output


def probe_state(source, env, phase, expected, base):
    output = call_cmd(f"py launcher_probe.py {phase}", cwd=source, env=env)
    try:
        observed = json.loads(output)
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"Unexpected {phase}-install py probe output:\n{output}") from exc
    selected = Path(observed["executable"])
    user_site = Path(observed["user_site"])
    if (
        selected.resolve() != expected.resolve()
        or observed["version"] != [3, 13]
        or not observed["windows"]
        or observed["user_site_enabled"] is not True
        or observed["venv"]
        or not user_site.is_relative_to(base)
    ):
        raise RuntimeError(f"py with run.py's shebang must select {expected}: {observed}")
    return observed, user_site


def smoke(scratch, expected):
    repo = Path(__file__).resolve().parents[1]
    source = scratch / "Source checkout"
    source.mkdir()
    outside = scratch / "Unrelated working directory"
    outside.mkdir()
    for name in ("run.py", "Install_Requirements.bat", "Run_PDF_Workbench.bat"):
        shutil.copyfile(repo / name, source / name)
    shutil.copytree(repo / "src", source / "src")
    shebang = (source / "run.py").read_text(encoding="utf-8").splitlines()[0]
    (source / "launcher_probe.py").write_text(f"{shebang}\n{PROBE}", encoding="utf-8")

    base = scratch / "Absent user base"
    env = dict(os.environ)
    for name in ("VIRTUAL_ENV", "PYTHONPATH", "PYTHONHOME", "PYTHONNOUSERSITE",
                 "PYLAUNCHER_DRYRUN", "PYLAUNCHER_DEBUG", "PYLAUNCHER_ALLOW_INSTALL",
                 "PIP_TARGET", "PIP_PREFIX"):
        env.pop(name, None)
    env.update(
        PYTHONUSERBASE=str(base), PYTHONUTF8="1", PYTHONUNBUFFERED="1",
        PY_PYTHON="3.13", PY_PYTHON3="3.13", PYLAUNCHER_NO_SEARCH_PATH="1",
        PIP_CONFIG_FILE=os.devnull, PIP_NO_INPUT="1", PIP_DISABLE_PIP_VERSION_CHECK="1",
        PDF_WORKBENCH_CONFIG=str(scratch / "No config.json"), NO_COLOR="1",
    )

    # Preflight both a spare key and EOF (Python's buffered input can read the spare key).
    preflight = outside / "Pause preflight.cmd"
    preflight.write_text("@echo off\npause\necho Pause returned\n", encoding="ascii")
    for keys in ("x\n", ""):
        pause = call_cmd(f'"{preflight}"', cwd=outside, env=env, keys=keys, timeout=5)
        if not pause.rstrip().endswith("Pause returned"):
            raise RuntimeError(f"Native CMD pause did not settle under redirection:\n{pause}")

    found = call_cmd("where.exe py", cwd=source, env=env).splitlines()
    if not found or Path(found[0]).suffix.lower() != ".exe":
        raise RuntimeError(f"Expected the real Windows py.exe first on CMD's path: {found}")
    print(f"Hosted launcher: {found[0]}")
    before, user_site = probe_state(source, env, "before", expected, base)
    if (
        base.exists() or user_site.exists() or before["user_site_active"]
        or any(before["origins"].values())
    ):
        raise RuntimeError(f"Test requires a truly absent user base and missing dependencies: {before}")
    print(f"Cold interpreter: {before['executable']}; absent user site: {user_site}")

    installer = source / "Install_Requirements.bat"
    installed = call_cmd(f'"{installer}"', cwd=outside, env=env, keys="x\n", timeout=220, check=False)
    print(installed)
    invocation = f"{before['executable']} -m pip install --user "
    if invocation not in installed or "Requirements are installed and ready." not in installed:
        raise RuntimeError("The original installer process did not report a successful cold install.")
    after, installed_site = probe_state(source, env, "after", expected, base)
    origins = after["origins"]
    if (
        installed_site != user_site or not after["user_site_active"]
        or not all(Path(origin).resolve().is_relative_to(user_site.resolve())
                   for origin in origins.values())
    ):
        raise RuntimeError(f"Fresh Python did not import from the isolated user site: {after}")
    print(f"Imported from isolated user site: {origins}")

    cover = outside / "Source launcher cover.pdf"
    title = "Native Windows source launcher"
    menu_keys = "\n".join(("cover", str(cover), title, "", "n", "q", "x", ""))
    launcher = source / "Run_PDF_Workbench.bat"
    menu = call_cmd(f'"{launcher}"', cwd=outside, env=env, keys=menu_keys, timeout=25, check=False)
    print(menu)
    if "[ready]" not in menu or "Done." not in menu or not cover.is_file():
        raise RuntimeError("The unmodified Run batch file did not complete the scripted menu cover action.")

    report = call_cmd(f'py run.py info "{cover}" --json', cwd=source, env=env)
    text = call_cmd(f'py run.py text "{cover}" --no-headers', cwd=source, env=env)
    if json.loads(report)["pages"] != 1 or title not in text:
        raise RuntimeError(f"Generated PDF readback did not match: {report}\n{text}")
    print("Native source launcher smoke passed: cold install, real menu, one-page PDF readback.")


if __name__ == "__main__":
    if sys.platform != "win32" or sys.version_info[:2] != (3, 13):
        raise SystemExit("Run this smoke test on the Windows 3.13 hosted runner.")
    base_python = Path(os.environ["pythonLocation"]) / "python.exe"
    with tempfile.TemporaryDirectory(prefix="PDF Workbench source ", dir=os.environ["RUNNER_TEMP"]) as path:
        smoke(Path(path), base_python)
