from pathlib import Path
import ctypes
from ctypes import wintypes
import hashlib
import json
import os
import subprocess
import tempfile
import time
import zipfile

root = Path(__file__).resolve().parents[1]
archive = root / "dist/Unitool-windows-x64-portable.zip"
destination = Path(tempfile.mkdtemp(prefix="portable-проверка ", dir=root / ".tmp"))
with zipfile.ZipFile(archive) as z:
    assert z.testzip() is None
    archived_files = {entry.filename for entry in z.infolist() if not entry.is_dir()}
    z.extractall(destination)
bundle = destination / "Unitool"
original = root / "dist/Unitool"
files = [p for p in original.rglob("*") if p.is_file()]
assert archived_files == {f"Unitool/{p.relative_to(original).as_posix()}" for p in files}
for path in files:
    assert hashlib.sha256(path.read_bytes()).digest() == hashlib.sha256((bundle / path.relative_to(original)).read_bytes()).digest()
assert (bundle / "_internal/python313.dll").is_file()
qt = bundle / "_internal/PySide6"
assert {p.name.lower() for p in qt.glob("Qt6*.dll")} == {
    "qt6core.dll", "qt6gui.dll", "qt6widgets.dll",
}
assert {p.relative_to(qt).as_posix().lower() for p in (qt / "plugins").rglob("*.dll")} == {
    "plugins/platforms/qwindows.dll", "plugins/styles/qmodernwindowsstyle.dll",
}
assert not (qt / "translations").exists()
for path in (
    "THIRD-PARTY.txt", "build-dependencies.txt", "_internal/licenses/LGPL-3.0.txt",
    "_internal/licenses/GPL-3.0.txt", "_internal/licenses/CPython/LICENSE.txt",
    "_internal/licenses/OpenSSL.txt", "_internal/licenses/PyInstaller/COPYING.txt",
):
    assert (bundle / path).is_file(), path
env = {key.upper(): value for key, value in os.environ.items()}
for key in list(env):
    if key.upper().startswith(("PYTHON", "QT_", "VIRTUAL_ENV")):
        del env[key]
env["PATH"] = str(Path(env["SYSTEMROOT"]) / "System32")
env["TEMP"] = env["TMP"] = str(root / ".tmp")
startup = subprocess.STARTUPINFO()
startup.dwFlags |= subprocess.STARTF_USESHOWWINDOW
startup.wShowWindow = 0
process = subprocess.Popen([str(bundle / "Unitool.exe")], cwd=destination, env=env, startupinfo=startup)
user32 = ctypes.WinDLL("user32", use_last_error=True)
callback_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
user32.EnumWindows.argtypes = [callback_type, wintypes.LPARAM]
user32.EnumChildWindows.argtypes = [wintypes.HWND, callback_type, wintypes.LPARAM]
user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
windows = []
seen_titles = set()
@callback_type
def child_text(hwnd, _):
    title = ctypes.create_unicode_buffer(16000)
    user32.GetWindowTextW(hwnd, title, 16000)
    if title.value:
        seen_titles.add(title.value)
    return True
@callback_type
def visit(hwnd, _):
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    if pid.value == process.pid:
        title = ctypes.create_unicode_buffer(1024)
        user32.GetWindowTextW(hwnd, title, 1024)
        seen_titles.add(title.value)
        if title.value == 'Unhandled exception in script':
            user32.EnumChildWindows(hwnd, child_text, 0)
        if title.value == "Unitool — перенос по списку":
            windows.append((hwnd, title.value))
    return True
try:
    deadline = time.monotonic() + 25
    while process.poll() is None and time.monotonic() < deadline and not windows:
        user32.EnumWindows(visit, 0)
        time.sleep(0.2)
    # Inspect the actual DLLs loaded by the EXE, not the test Python process.
    command = f"[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new(); (Get-Process -Id {process.pid}).Modules | Select-Object -ExpandProperty FileName | ConvertTo-Json"
    result = subprocess.check_output([str(Path(env['SYSTEMROOT']) / 'System32/WindowsPowerShell/v1.0/powershell.exe'), '-NoProfile', '-Command', command])
    modules = json.loads(result.decode('utf-8-sig'))
    (root / '.tmp/portable-modules.json').write_text(json.dumps(modules, ensure_ascii=False, indent=2), encoding='utf-8')
    assert windows, f"No application window found, exit={process.poll()}, titles={seen_titles}"
    python_dll = [p for p in modules if Path(p).name.lower() == 'python313.dll']
    assert len(python_dll) == 1
    assert Path(python_dll[0]).resolve().is_relative_to(bundle.resolve())
    assert not any('.venv' in p for p in modules)
    user32.PostMessageW(windows[0][0], 0x0010, 0, 0)  # WM_CLOSE
    assert process.wait(timeout=10) == 0
    report = {'archive_bytes': archive.stat().st_size, 'verified_files': len(files),
              'window': windows[0][1], 'exit_code': process.returncode,
              'bundled_python_dll': python_dll[0], 'sha256': hashlib.sha256(archive.read_bytes()).hexdigest()}
    (root / '.tmp/portable-verification.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps(report, ensure_ascii=False, indent=2))
finally:
    if process.poll() is None:
        process.kill()
        process.wait()
