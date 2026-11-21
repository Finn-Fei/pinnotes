# -*- mode: python ; coding: utf-8 -*-
# 精简体：剔除 OpenSSL（libcrypto/libssl）与无用 Tcl 数据，便签不需要网络/加密
import os
import re

# 版本号单一来源：从 sticky_notes.pyw 的 APP_VERSION 读取，避免与源码漂移（03-W14）
_src = open(os.path.join(SPECPATH, 'sticky_notes.pyw'), encoding='utf-8').read()
APP_VERSION = re.search(r'APP_VERSION\s*=\s*"([^"]+)"', _src).group(1)

block_cipher = None

a = Analysis(
    ['sticky_notes.pyw'],
    pathex=[],
    binaries=[],
    datas=[('icon.png', '.'), ('icon.ico', '.')],
    hiddenimports=['pystray', 'pystray._win32', 'PIL.Image', 'PIL.ImageDraw',
                   'PIL.PngImagePlugin', 'PIL.IcoImagePlugin'],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        'numpy', 'pandas', 'matplotlib', 'scipy', 'sqlite3',
        'asyncio', 'multiprocessing', 'concurrent', 'unittest', 'doctest',
        'pydoc', 'pdb', 'distutils', 'setuptools', 'pip', 'test',
        'lib2to3', 'pkg_resources',
    ],
    noarchive=False,
    optimize=2,
)

# 剔除确定无用的二进制依赖（PyInstaller 二进制分析会因 ssl/hashlib 间接引入 OpenSSL）
def _keep_bin(entry):
    base = os.path.basename(entry[0]).lower()
    return not (base.startswith('libcrypto') or base.startswith('libssl'))

a.binaries = [b for b in a.binaries if _keep_bin(b)]

# 托盘图标只需 PNG/ICO 解码：剔除 PIL 里用不到的图片编解码扩展（体积大头）
DROP_PIL = ('_avif', '_webp', '_imagingcms', '_imagingmath', '_imagingmorph',
            '_imagingft', '_heif', '_j2k', '_openjpeg', '_raqm')
a.binaries = [b for b in a.binaries
              if not any(k in os.path.basename(b[0]).lower() for k in DROP_PIL)]
# PIL 纯 Python 插件同理，只保留 Ico/Png（其余解码器按需丢弃）
DROP_PIL_MODS = ('PIL.AvifImagePlugin', 'PIL.WebPImagePlugin', 'PIL.Jpeg2KImagePlugin',
                 'PIL.MpoImagePlugin', 'PIL.BlpImagePlugin', 'PIL.FliImagePlugin')
a.hiddenimports = [m for m in a.hiddenimports if m not in DROP_PIL_MODS]


# 剔除 Tcl 测试脚本与冗余编码表（保留中文 cp936/gbk）
KEEP_ENC = ('cp936.enc', 'gb2312.enc', 'gbk.enc', 'ascii.enc',
            'iso8859-1.enc', 'utf-8.enc', 'unicode.enc', 'cp1252.enc')


def _keep_data(entry):
    d = entry[0].replace(chr(92), '/').lower()
    if 'tcltest' in d or d.endswith('-test.tcl'):
        return False
    if '/encoding/' in d:
        return d.rsplit('/', 1)[-1] in KEEP_ENC
    return True


a.datas = [d for d in a.datas if _keep_data(d)]

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz, a.scripts, a.binaries, a.datas, [],
    name='钉子便签v%s' % APP_VERSION,
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    icon='icon.ico',
)
