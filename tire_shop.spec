# -*- mode: python ; coding: utf-8 -*-
from PyInstaller.utils.hooks import collect_data_files, collect_submodules

block_cipher = None

# Collect theme files for ttkthemes
ttkthemes_datas = collect_data_files('ttkthemes')

# Collect all SQLAlchemy dialects
sqlalchemy_hiddenimports = collect_submodules('sqlalchemy.dialects')

# Ключи проверки (30.11.2026): без них программа не поверит ни тарифу, ни
# обновлению — такую сборку раздавать нельзя
import re as _re
for _path, _hint in (('services/plan_key.py', 'tools/plan_key.py https://admin.rif-service.ru'),
                     ('services/release_key.py', 'tools/release_key.py init')):
    if not _re.search(r"PUBLIC_KEY = '[A-Za-z0-9+/=]{40,}'", open(_path, encoding='utf-8').read()):
        raise SystemExit(f'Нет ключа в {_path}. Сначала: python {_hint}')

import os as _os
_webui_modules = ['webui.' + _name[:-3] for _name in sorted(_os.listdir('webui'))
                  if _name.endswith('.py') and _name != '__init__.py']
_section_src = open('webui/server.py', encoding='utf-8').read()
_sections = _re.search(r'SECTION_MODULES = \(([^)]*)\)', _section_src).group(1)
for _name in _re.findall(r"'([a-z_]+)'", _sections):
    if 'webui.' + _name not in _webui_modules:
        raise SystemExit(f'Раздел webui/{_name}.py не найден — сборка без него ломает программу')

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
    ] + sqlalchemy_hiddenimports
      # Разделы нового вида подключаются по имени (webui/server.py,
      # SECTION_MODULES) — сам PyInstaller их не видит. Список — по файлам
      # папки: collect_submodules('webui') из процесса PyInstaller проекта
      # не видит и молча отдавал пустое — в сборке 01.12.2026 не оказалось
      # «Клиентов», «Сотрудников», «Кассы», «Отчётов» и др.
      + _webui_modules,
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
