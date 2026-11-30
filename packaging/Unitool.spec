from importlib.metadata import distribution
from pathlib import Path, PureWindowsPath
import sys


package_dir = Path(SPECPATH)
pyinstaller = distribution('PyInstaller')
bootloader_license = next(
    pyinstaller.locate_file(path) for path in pyinstaller.files if path.name == 'COPYING.txt'
)

a = Analysis(
    [str(package_dir / 'launcher.py')],
    pathex=[str(package_dir.parent)],
    datas=[
        (str(package_dir / 'licenses' / '*.txt'), 'licenses'),
        (str(Path(sys.base_prefix) / 'LICENSE.txt'), 'licenses/CPython'),
        (str(bootloader_license), 'licenses/PyInstaller'),
    ],
    excludes=['PySide6.QtNetwork'],
)

# Qt's hooks also collect optional plugins and dependencies of those plugins.
# Unitool uses desktop widgets, the Windows platform plugin, and the native style.
qt_runtime = {
    'msvcp140.dll', 'msvcp140_1.dll', 'msvcp140_2.dll',
    'vcruntime140.dll', 'vcruntime140_1.dll', 'pyside6.abi3.dll',
    'qt6core.dll', 'qt6gui.dll', 'qt6widgets.dll',
    'qtcore.pyd', 'qtgui.pyd', 'qtwidgets.pyd',
    'plugins/platforms/qwindows.dll', 'plugins/styles/qmodernwindowsstyle.dll',
}


def keep_qt_entry(entry):
    parts = PureWindowsPath(entry[0]).parts
    if not parts or parts[0].lower() != 'pyside6':
        return True
    return '/'.join(parts[1:]).lower() in qt_runtime


a.binaries = [entry for entry in a.binaries if keep_qt_entry(entry)]
a.datas = [entry for entry in a.datas if keep_qt_entry(entry)]

pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name='Unitool',
          console=False, upx=False)
coll = COLLECT(exe, a.binaries, a.datas, name='Unitool', upx=False)
