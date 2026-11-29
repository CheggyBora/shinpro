# -*- mode: python ; coding: utf-8 -*-
from PyInstaller.utils.hooks import collect_data_files, collect_submodules

block_cipher = None

# Collect theme files for ttkthemes
ttkthemes_datas = collect_data_files('ttkthemes')

# Collect all SQLAlchemy dialects
sqlalchemy_hiddenimports = collect_submodules('sqlalchemy.dialects')

a = Analysis(
    ['main.py'],
    pathex=[],
    binaries=[],
    # Только файлы-ресурсы. Код программы PyInstaller сам кладёт внутрь
    # скомпилированным, а исходники рядом (.py) не кладём: программу
    # получают другие организации, и читать её код им незачем
    datas=[
        ('fonts', 'fonts'),
        # Логотип для чеков: без него PDF собирается без картинки
        ('assets', 'assets'),
        ('README_USER.txt', '.'),
        # Новый вид (страницы, стили) — webui/server.py отдаёт их из webui/static
        ('webui/static', 'webui/static'),
    ] + ttkthemes_datas,
    hiddenimports=[
        'sqlalchemy.ext.declarative',
        'sqlalchemy.sql.default_comparator',
        'sqlalchemy.dialects.sqlite',
        'sqlalchemy.dialects.sqlite.pysqlite',
        'tkinter',
        'tkinter.ttk',
        'ttkthemes',
        'reportlab',
        'reportlab.pdfgen',
        'reportlab.lib',
        'reportlab.lib.pagesizes',
        'reportlab.lib.units',
        'reportlab.platypus',
        'reportlab.pdfbase',
        'reportlab.pdfbase.ttfonts',

        # QR-код для телефонов мастеров. Рисуем матрицей на холсте,
        # поэтому картинок (PIL) не нужно — но сам модуль PyInstaller
        # не находит: его зовут только внутри функции
        'qrcode',
    ] + sqlalchemy_hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.zipfiles,
    a.datas,
    [],
    name='TireShop',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,  # No console window
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    # Логотип на файле программы и ярлыке (assets/app.ico, из logo.jpg;
    # в 16 и 24 точках — только шина: буквы там не читаются)
    icon='assets/app.ico',
)
