# -*- mode: python ; coding: utf-8 -*-
from pathlib import Path

root = Path(SPECPATH).parent
icon = root / 'packaging' / 'acoustic.ico'
app_name = '温频可控声速测量系统'
a = Analysis(
    [str(root / 'run.py')],
    pathex=[str(root)],
    hiddenimports=[
        'analysis', 'analysis.pipeline', 'analysis.evaluate',
        'ui.analysis_panel', 'ui.guide', 'ui.matrix', 'ui.report_export',
        'core.app_log', 'core.startup_ui',
    ],
    datas=[
        (str(root / 'standards.json'), '.'),
        (str(root / 'login_assets' / '实验装置.png'), 'login_assets'),
        (str(icon), 'packaging'),
        (str(root / 'packaging' / 'fonts'), 'packaging/fonts'),
    ] + [
        (str(root / 'config' / f'wave_template_{frequency:.1f}khz.json'), 'config')
        for frequency in (1.0, 1.5, 2.0, 2.5, 3.0)
    ],
    hooksconfig={'matplotlib': {'backends': ['Qt5Agg']}},
    excludes=[
        'torch', 'tensorflow', 'onnxruntime', 'sklearn', 'pandas', 'IPython', 'notebook',
        'PyQt6', 'PySide6', 'PySide2', 'tkinter', 'pytest', 'sphinx', 'numba', 'h5py',
        'waveform_model.cnn_fitter', 'waveform_model.conditional_cnn',
        'lxml', 'PIL.AvifImagePlugin', 'PIL._avif', 'PIL._webp',
    ],
)

# 此程序使用 Qt Widgets 和 Matplotlib 的 CPU 画布，不加载 Qt Quick / WebGL。
unused = {
    'qwebgl.dll', 'Qt5Quick.dll', 'Qt5Qml.dll', 'Qt5QmlModels.dll', 'Qt5WebSockets.dll',
    'opengl32sw.dll', 'libGLESv2.dll', 'libEGL.dll', 'd3dcompiler_47.dll',
}
a.binaries = [entry for entry in a.binaries if Path(entry[0]).name not in unused]
a.datas = [entry for entry in a.datas if 'sample_data' not in Path(entry[0]).parts]
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, a.binaries, a.datas, [],
          name=app_name, icon=str(icon), console=False, upx=False)
