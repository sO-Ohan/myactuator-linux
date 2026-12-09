# PyInstaller spec: one self-contained folder holding both rmdsetup (CLI) and rmdsetup-gui.
# Run from the repo root: pyinstaller packaging/rmdsetup.spec
import os
root = os.path.dirname(SPECPATH)  # SPECPATH = packaging/
datas = [(os.path.join(root, 'rmdsetup/data/*.json'), 'rmdsetup/data')]
libusb = '/usr/lib/x86_64-linux-gnu/libusb-1.0.so.0'
bins = [(libusb, '.')] if os.path.exists(libusb) else []
skip = ['tkinter', 'PySide6.QtWebEngineCore', 'PySide6.QtWebEngineWidgets', 'PySide6.Qt3DCore',
        'PySide6.QtQuick', 'PySide6.QtQml', 'PySide6.QtMultimedia', 'PySide6.QtPdf']

a1 = Analysis([os.path.join(root, 'packaging/launch_cli.py')], pathex=[root], binaries=bins, datas=datas, excludes=skip)
a2 = Analysis([os.path.join(root, 'packaging/launch_gui.py')], pathex=[root], binaries=bins, datas=datas, excludes=skip,
              hiddenimports=['pyqtgraph', 'openpyxl', 'usb.backend.libusb1', 'serial'])
MERGE((a1, 'launch_cli', 'rmdsetup'), (a2, 'launch_gui', 'rmdsetup-gui'))
e1 = EXE(PYZ(a1.pure), a1.scripts, [], exclude_binaries=True, name='rmdsetup', console=True)
e2 = EXE(PYZ(a2.pure), a2.scripts, [], exclude_binaries=True, name='rmdsetup-gui', console=False)
COLLECT(e1, a1.binaries, a1.datas, e2, a2.binaries, a2.datas, name='rmdsetup')
