import sys
import os

block_cipher = None

a = Analysis(
    ['start_server.py'],
    pathex=['f:\\AI安全哨兵_最终可运行版'],
    binaries=[],
    datas=[
        ('templates', 'templates'),
        ('static', 'static'),
        ('samples', 'samples'),
        ('models', 'models'),
        ('yolov8n.pt', '.'),
    ],
    hiddenimports=[
        'numpy', 'cv2', 'flask', 'flask_cors', 'reportlab',
        'docx', 'openpyxl', 'Pillow', 'sqlite3', 'base64',
        'json', 'time', 'datetime', 'os', 'sys', 'threading',
        'tempfile', 'shutil', 'collections', 'io', 'math',
        'urllib.parse', 'werkzeug', 'jinja2', 'markupsafe',
        'itsdangerous', 'click', 'blinker', 'requests',
        'reportlab.lib.pagesizes', 'reportlab.lib.styles',
        'reportlab.platypus', 'reportlab.pdfbase',
        'reportlab.pdfbase.ttfonts', 'reportlab.pdfgen',
        'docx.shared', 'docx.enum.text', 'docx.enum.table',
        'openpyxl.styles', 'openpyxl.utils',
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=['runtime_hook.py'],
    excludes=[
        'tkinter', 'matplotlib', 'pandas', 'scipy',
        'numpy.testing', 'numpy.distutils', 'numpy.f2py',
        'PIL._imagingtk', 'PIL._imagingcms', 'PIL._imagingmath',
        'lxml.objectify', 'lxml.html', 'lxml.sax',
        'setuptools', 'pkg_resources', 'distutils',
        'unittest', 'pytest', 'doctest', 'pdb',
        'win32com', 'pywin32',
        'cryptography', 'pycparser', 'cffi',
        'multiprocessing', 'concurrent',
        'asyncio', 'tornado', 'gevent',
        'psycopg2', 'MySQLdb', 'sqlalchemy',
        'cv2.gapi', 'cv2.mat_wrapper', 'cv2.misc',
        'cv2.utils',
    ],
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
    name='AI安全哨兵',
    debug=False,
    bootloader_ignore_signals=False,
    strip=True,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=True,
    disable_windowed_traceback=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.zipfiles,
    a.datas,
    strip=True,
    upx=True,
    upx_exclude=[],
    name='AI安全哨兵',
)