# -*- mode: python ; coding: utf-8 -*-
from pathlib import Path

root = Path(SPECPATH).parent
icon = root / 'packaging' / 'acoustic.ico'
app_name = '声速测量实验'
a = Analysis(
    [str(root / 'run.py')],
    pathex=[str(root)],
    datas=[
        (str(root / 'standards.json'), '.'),
        (str(root / 'login_assets' / '实验装置.png'), 'login_assets'),
        (str(root / 'config' / 'wave_template_*.json'), 'config'),
        (str(icon), 'packaging'),
    ],
    hooksconfig={'matplotlib': {'backends': ['Qt5Agg']}},
    excludes=[
        'torch', 'tensorflow', 'onnxruntime', 'sklearn', 'pandas', 'IPython', 'notebook',
        'PyQt6', 'PySide6', 'PySide2', 'tkinter', 'pytest', 'sphinx', 'numba', 'h5py',
        'waveform_model.cnn_fitter', 'waveform_model.conditional_cnn',
    ],
)
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name=app_name,
          icon=str(icon), console=False, upx=False)
coll = COLLECT(exe, a.binaries, a.datas, upx=False, name=app_name)
