# -*- mode: python ; coding: utf-8 -*-
from PyInstaller.utils.hooks import collect_data_files

datas = [
    ('swamn_logo.jpg', '.'),
    ('swamn_banner_logo.jpg', '.'),
    ('swamn_icon.ico', '.'),
    ('swamn_config.json', '.'),
]
datas += collect_data_files('folium')
datas += collect_data_files('branca')

hiddenimports = [
    'PyQt5.QtWebEngineWidgets',
    'PyQt5.QtWebEngineCore',
    'PyQt5.QtSvg',
    'folium',
    'branca',
    'requests',
]

excludes = [
    'torch',
    'torchvision',
    'torchaudio',
    'ultralytics',
    'cv2',
    'matplotlib',
    'scipy',
    'pandas',
    'tkinter',
    'IPython',
    'jupyter',
    'PyQt6',
    'PySide2',
    'PySide6',
]

a = Analysis(
    ['swamn_control_center.py'],
    pathex=[],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=excludes,
    noarchive=False,
    optimize=0,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='SWAMN_Control_Center',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=['swamn_icon.ico'],
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name='SWAMN_Control_Center',
)
