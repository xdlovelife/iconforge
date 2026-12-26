# -*- coding: utf-8 -*-
"""图标工坊 · 黑玻璃版（PyQt6）
满铺裁切 + 真圆角 + 多尺寸 ICO + 写入 Seelen 图标包并重载
界面：macOS 深色毛玻璃（DWM 真高斯模糊 + 圆角 + 红绿灯）
所有外部调用（PowerShell / slu）全部静默，不弹控制台。

用法：
  双击                → 开界面
  把文件拖到 exe 上    → 静默批量处理，处理完自动退出
"""
import io
import os
import sys
import ctypes
import json
import shutil
import struct
import threading
import subprocess
import urllib.error
import urllib.request
from ctypes import wintypes
from pathlib import Path

from PyQt6.QtCore import (Qt, QSize, QPoint, QRect, QObject, pyqtSignal, QTimer,
                          QByteArray, QBuffer, QIODevice)
from PyQt6.QtGui import QIcon, QPixmap, QColor, QPainter, QPainterPath
from PyQt6.QtWidgets import (QApplication, QWidget, QVBoxLayout, QHBoxLayout, QLabel,
                             QListWidget, QListWidgetItem, QComboBox, QCheckBox,
                             QPushButton, QPlainTextEdit, QFileDialog, QAbstractItemView,
                             QSizeGrip, QDialog, QLineEdit, QFrame, QMessageBox)

from PIL import Image, ImageDraw, ImageFilter, ImageEnhance

APP_TITLE = "图标工坊"
IMAGE_EXT = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif", ".tif", ".tiff"}
SEELEN_PACK = Path(os.environ["APPDATA"]) / "com.seelen.seelen-ui" / "iconpacks" / "macos-squircle"
SLU_CANDIDATES = [
    Path(os.environ.get("LOCALAPPDATA", "")) / "Microsoft/WindowsApps/Seelen.SeelenUI_p6yyn03m1894e/slu.exe",
    Path(os.environ.get("LOCALAPPDATA", "")) / "Microsoft/WindowsApps/slu.exe",
]

CREATE_NO_WINDOW = 0x08000000


# ---------------------------------------------------------------- 静默执行
class _RunResult:
    def __init__(self, code, out, err):
        self.returncode = code
        self.stdout = out
        self.stderr = err


def _decode(raw: bytes) -> str:
    """静默启动的 powershell 输出是系统 OEM 编码（中文机是 GBK），逐级兜底解码"""
    for enc in ("utf-8", "gbk", "cp936", "mbcs"):
        try:
            return raw.decode(enc)
        except Exception:
            continue
    return raw.decode("utf-8", "replace")


def run_hidden(args) -> _RunResult:
    """不弹任何控制台窗口地跑外部命令"""
    si = subprocess.STARTUPINFO()
    si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    si.wShowWindow = subprocess.SW_HIDE
    p = subprocess.run(args, capture_output=True, timeout=180,
                       startupinfo=si, creationflags=CREATE_NO_WINDOW)
    return _RunResult(p.returncode, _decode(p.stdout or b""), _decode(p.stderr or b""))


# ---------------------------------------------------------------- 毛玻璃
def self_blur_backdrop(rect: QRect, radius: int = 26, darken: float = 0.55,
                       painter_win=None) -> QPixmap | None:
    """抓取屏幕 rect → 高斯模糊 → 压暗，做窗口自己的玻璃底（不依赖 DWM，效果稳定）"""
    try:
        screen = QApplication.primaryScreen()
        if painter_win is not None:
            painter_win.setWindowOpacity(0.0)
            QApplication.processEvents()
        pm = screen.grabWindow(0, rect.x(), rect.y(), rect.width(), rect.height())
        if painter_win is not None:
            painter_win.setWindowOpacity(1.0)
        if pm.isNull():
            return None
        ba = QByteArray()
        buf = QBuffer(ba)
        buf.open(QIODevice.OpenModeFlag.WriteOnly)
        pm.toImage().save(buf, "PNG")
        buf.close()
        im = Image.open(io.BytesIO(bytes(ba))).convert("RGB")
        im = im.filter(ImageFilter.GaussianBlur(radius))
        im = ImageEnhance.Brightness(im).enhance(darken)
        im = Image.blend(im, Image.new("RGB", im.size, (14, 14, 18)), 0.22)
        tmp = io.BytesIO()
        im.save(tmp, format="PNG")
        pm2 = QPixmap()
        pm2.loadFromData(tmp.getvalue(), "PNG")
        return pm2
    except Exception:
        return None


def round_region(hwnd, w, h, radius=18):
    try:
        rgn = ctypes.windll.gdi32.CreateRoundRectRgn(0, 0, w + 1, h + 1, radius, radius)
        ctypes.windll.user32.SetWindowRgn(int(hwnd), rgn, True)
    except Exception:
        pass


# ---------------------------------------------------------------- 图像处理
def _round_mask(size: int, radius_ratio: float, ss: int = 4) -> Image.Image:
    big = size * ss
    m = Image.new("L", (big, big), 0)
    d = ImageDraw.Draw(m)
    r = int(round(big * radius_ratio))
    if r <= 0:
        d.rectangle([0, 0, big - 1, big - 1], fill=255)
    else:
        d.rounded_rectangle([0, 0, big - 1, big - 1], radius=r, fill=255)
    return m.resize((size, size), Image.LANCZOS)


def trim_transparent(im: Image.Image, thresh: int = 8) -> Image.Image:
    """裁掉四周全透明的留白（macOS 系图标自带边距，不裁会显得缩了一圈）"""
    if im.mode != "RGBA":
        return im
    a = im.getchannel("A")
    box = a.point(lambda v: 255 if v > thresh else 0).getbbox()
    if not box:
        return im
    # 只裁掉明显的透明边，别把半透明阴影也削掉
    l, t, r, b = box
    if (r - l) < 16 or (b - t) < 16:
        return im
    return im.crop(box)


def round_image(src: Path, out_size: int, radius_ratio: float, trim: bool = True) -> Image.Image:
    """cover 铺满（居中裁方形）+ 透明圆角"""
    im = Image.open(src)
    if im.mode != "RGBA":
        im = im.convert("RGBA")
    if trim:
        im = trim_transparent(im)
    w, h = im.size
    side = min(w, h)
    im = im.crop(((w - side) // 2, (h - side) // 2, (w - side) // 2 + side, (h - side) // 2 + side))
    im = im.resize((out_size, out_size), Image.LANCZOS)
    out = Image.new("RGBA", (out_size, out_size), (0, 0, 0, 0))
    out.paste(im, (0, 0), _round_mask(out_size, radius_ratio))
    return out


def save_ico(img: Image.Image, dst: Path):
    img.save(dst, format="ICO",
             sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])


def icon_for_exe(exe: Path) -> Image.Image | None:
    """取 exe 图标（静默 PowerShell）"""
    ps = r'''
Add-Type -AssemblyName System.Drawing
Add-Type -Namespace W -Name IconX -MemberDefinition @'
[DllImport("shell32.dll", CharSet=CharSet.Unicode)]
public static extern uint ExtractIconEx(string file, int index, IntPtr[] large, IntPtr[] small, uint n);
[DllImport("user32.dll")] public static extern bool DestroyIcon(IntPtr h);
'@
$p = "__EXE__"
$l = New-Object IntPtr[] 1
$s = New-Object IntPtr[] 1
$n = [W.IconX]::ExtractIconEx($p, 0, $l, $s, 1)
if ($n -gt 0 -and $l[0] -ne [IntPtr]::Zero) {
  $ico = [System.Drawing.Icon]::FromHandle($l[0])
  $bmp = $ico.ToBitmap()
  $bmp.Save("__OUT__", [System.Drawing.Imaging.ImageFormat]::Png)
  $bmp.Dispose(); $ico.Dispose()
  [W.IconX]::DestroyIcon($l[0]) | Out-Null
  "OK"
} else { "EMPTY" }
'''
    out = Path(os.environ.get("TEMP", ".")) / "_ifg_iconx.png"
    script = ps.replace("__EXE__", str(exe)).replace("__OUT__", str(out))
    try:
        r = run_hidden(["powershell", "-NoProfile", "-NonInteractive", "-Command", script])
        if "OK" in (r.stdout or "") and out.exists() and out.stat().st_size > 200:
            im = Image.open(out).convert("RGBA")
            out.unlink(missing_ok=True)
            return im
    except Exception:
        pass
    return None


# ---------------------------------------------------------------- 直接替换 exe 图标
RT_ICON, RT_GROUP_ICON = 3, 14
LOAD_LIBRARY_AS_DATAFILE = 0x00000002

_k32 = ctypes.WinDLL("kernel32", use_last_error=True)
_ENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, ctypes.c_void_p, ctypes.c_void_p,
                               ctypes.c_void_p, ctypes.c_void_p)
_ENUMLANGPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, ctypes.c_void_p, ctypes.c_void_p,
                                   ctypes.c_void_p, wintypes.WORD, ctypes.c_void_p)

_k32.LoadLibraryExW.restype = ctypes.c_void_p
_k32.LoadLibraryExW.argtypes = [wintypes.LPCWSTR, ctypes.c_void_p, wintypes.DWORD]
_k32.FreeLibrary.argtypes = [ctypes.c_void_p]
_k32.BeginUpdateResourceW.restype = ctypes.c_void_p
_k32.BeginUpdateResourceW.argtypes = [wintypes.LPCWSTR, wintypes.BOOL]
_k32.UpdateResourceW.restype = wintypes.BOOL
_k32.UpdateResourceW.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p,
                                 wintypes.WORD, ctypes.c_void_p, wintypes.DWORD]
_k32.EndUpdateResourceW.restype = wintypes.BOOL
_k32.EndUpdateResourceW.argtypes = [ctypes.c_void_p, wintypes.BOOL]
_k32.EnumResourceNamesW.argtypes = [ctypes.c_void_p, ctypes.c_void_p, _ENUMPROC, ctypes.c_void_p]
_k32.EnumResourceLanguagesW.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p,
                                        _ENUMLANGPROC, ctypes.c_void_p]
_k32.FindResourceW.restype = ctypes.c_void_p
_k32.FindResourceW.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p]
_k32.FindResourceExW.restype = ctypes.c_void_p
_k32.FindResourceExW.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, wintypes.WORD]
_k32.LoadResource.restype = ctypes.c_void_p
_k32.LoadResource.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
_k32.SizeofResource.restype = wintypes.DWORD
_k32.SizeofResource.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
_k32.LockResource.restype = ctypes.c_void_p
_k32.LockResource.argtypes = [ctypes.c_void_p]


def _mid(v: int):
    """MAKEINTRESOURCE：整数资源 ID 当指针传"""
    return ctypes.c_void_p(int(v))


def _res_ids(path: Path, rtype: int):
    """列出 exe 里某类资源的整数 ID"""
    ids = []
    h = _k32.LoadLibraryExW(str(path), None, LOAD_LIBRARY_AS_DATAFILE)
    if not h:
        return ids

    def cb(hm, typ, name, lp):
        v = name or 0
        if v and v < 0x10000:
            ids.append(v)
        return True

    try:
        _k32.EnumResourceNamesW(h, _mid(rtype), _ENUMPROC(cb), None)
    finally:
        _k32.FreeLibrary(h)
    return ids


def _name_ptr(name):
    """资源名既可能是整数 ID，也可能是字符串名（如 IDI_ICON1）"""
    if isinstance(name, int):
        return ctypes.c_void_p(name)
    return ctypes.cast(ctypes.c_wchar_p(name), ctypes.c_void_p)


def _res_langs(path: Path, rtype: int, rid):
    langs = []
    h = _k32.LoadLibraryExW(str(path), None, LOAD_LIBRARY_AS_DATAFILE)
    if not h:
        return langs

    def cb(hm, typ, name, lang, lp):
        langs.append(int(lang))
        return True

    try:
        _k32.EnumResourceLanguagesW(h, _mid(rtype), _name_ptr(rid), _ENUMLANGPROC(cb), None)
    finally:
        _k32.FreeLibrary(h)
    return langs


def _group_targets(path: Path):
    """列出所有图标组 (名字, 语言)。有的程序把图标放在字符串名的组里并用中文语言，
    Windows 优先读它，只改数字组就会出现"提示成功但图标没变" """
    out = []
    h = _k32.LoadLibraryExW(str(path), None, LOAD_LIBRARY_AS_DATAFILE)
    if not h:
        return out
    names = []

    def cb(hm, typ, name, lp):
        v = name or 0
        if v < 0x10000:
            names.append(int(v))
        else:
            try:
                names.append(ctypes.wstring_at(v))
            except Exception:
                pass
        return True

    try:
        _k32.EnumResourceNamesW(h, _mid(RT_GROUP_ICON), _ENUMPROC(cb), None)
    finally:
        _k32.FreeLibrary(h)
    for nm in names:
        langs = _res_langs(path, RT_GROUP_ICON, nm) or [0]
        for lg in langs:
            out.append((nm, lg))
    return out


def _read_group_count(path: Path, gid) -> int:
    """读回 exe 里图标组的条目数，用来校验是否写成功"""
    langs = _res_langs(path, RT_GROUP_ICON, gid) or [0]
    h = _k32.LoadLibraryExW(str(path), None, LOAD_LIBRARY_AS_DATAFILE)
    if not h:
        return -1
    try:
        for lg in langs:
            res = _k32.FindResourceExW(h, _mid(RT_GROUP_ICON), _name_ptr(gid), lg)
            if not res:
                continue
            sz = int(_k32.SizeofResource(h, res))
            ptr = _k32.LockResource(_k32.LoadResource(h, res))
            if not ptr or sz < 6:
                continue
            return struct.unpack_from("<H", ctypes.string_at(ptr, 6), 4)[0]
        return -1
    finally:
        _k32.FreeLibrary(h)


def _ico_entries(data: bytes):
    """解析 .ico 文件成逐图数据（宽/高/色数/位深/像素块）"""
    if len(data) < 6 or data[:4] != b"\x00\x00\x01\x00":
        raise ValueError("不是有效的 ICO 文件")
    n = struct.unpack_from("<H", data, 4)[0]
    out = []
    for i in range(n):
        w, h, colors, _res, planes, bpp, size, off = struct.unpack_from("<BBBBHHII", data, 6 + i * 16)
        out.append((w, h, colors, planes, bpp, data[off:off + size]))
    if not out:
        raise ValueError("ICO 里没有图像")
    return out


def replace_exe_icon(exe: Path, ico: Path) -> str:
    """把 ico 直接写进 exe 的图标资源（原 exe 备份为 .bak-icon）
    必须覆盖 exe 里每一个图标组：微信这类程序把图标放在字符串名 + 中文语言的组里，
    只改数字组会出现"提示成功但图标没变"。"""
    exe, ico = Path(exe), Path(ico)
    imgs = _ico_entries(ico.read_bytes())

    used = _res_ids(exe, RT_ICON)
    base_id = (max(used) if used else 0) + 1

    targets = _group_targets(exe) or [(1, 0)]
    # 只改"程序主图标"那几个组：数字组取最小 ID（Windows 用它当程序图标），
    # 外加字符串名的组（微信的 IDI_ICON1 就是这种，不改它图标永远不变）
    ints = [t for t in targets if isinstance(t[0], int)]
    strs = [t for t in targets if not isinstance(t[0], int)]
    if ints:
        low = min(t[0] for t in ints)
        ints = [t for t in ints if t[0] == low]
    targets = ints + strs

    # GRPICONDIR 头 + 每项 14 字节
    body = b""
    for k, (w, h, colors, planes, bpp, payload) in enumerate(imgs):
        body += struct.pack("<BBBBHHIH", w, h, colors, 0, planes, bpp, len(payload), base_id + k)
    group = struct.pack("<HHH", 0, 1, len(imgs)) + body

    bak = exe.with_name(exe.name + ".bak-icon")
    if not bak.exists():
        shutil.copy2(exe, bak)

    hupd = _k32.BeginUpdateResourceW(str(exe), False)
    if not hupd:
        raise OSError(f"打不开 {exe.name}：文件被占用或没有写入权限")
    ok = True
    written = []
    try:
        for k, (_w, _h, _c, _p, _b, payload) in enumerate(imgs):
            if not _k32.UpdateResourceW(hupd, _mid(RT_ICON), _mid(base_id + k), 0,
                                        payload, len(payload)):
                ok = False
        for nm, lg in targets:
            if _k32.UpdateResourceW(hupd, _mid(RT_GROUP_ICON), _name_ptr(nm), lg,
                                    group, len(group)):
                written.append((nm, lg))
            else:
                ok = False
    finally:
        res = _k32.EndUpdateResourceW(hupd, not ok)
    if not ok or not res:
        raise OSError("写入图标资源失败（程序正在运行的话先退出再试）")

    bad = []
    for nm, lg in written:
        cnt = _read_group_count(exe, nm)
        if cnt != len(imgs):
            bad.append(f"{nm}/{lg} 读回 {cnt}")
    if bad:
        raise OSError("写入后校验失败：" + "，".join(bad))
    labels = "，".join(f"{nm}/{lg}" for nm, lg in written)
    return f"{exe.name} ← 图标已替换（{len(imgs)} 尺寸，写入 {len(written)} 组：{labels}）"


SHCNE_ASSOCCHANGED = 0x08000000
SHCNE_UPDATEITEM = 0x00002000
SHCNF_IDLIST = 0x0000
SHCNF_PATHW = 0x0005


def sh_notify(paths=()) -> None:
    """通知资源管理器：这些文件 + 全关联都变了，让它重新读图标（比只跑 ie4uinit 有效）"""
    try:
        _shell32 = ctypes.WinDLL("shell32", use_last_error=True)
        _shell32.SHChangeNotify.argtypes = [ctypes.c_long, ctypes.c_uint,
                                            ctypes.c_void_p, ctypes.c_void_p]
    except Exception:
        return
    for p in paths:
        try:
            _shell32.SHChangeNotify(SHCNE_UPDATEITEM, SHCNF_PATHW, str(p), None)
        except Exception:
            continue
    try:
        _shell32.SHChangeNotify(SHCNE_ASSOCCHANGED, SHCNF_IDLIST, None, None)
    except Exception:
        pass


def desktop_dirs():
    """真实桌面目录：很多人把桌面重定向到 D:\\Desktop，不能只认 %USERPROFILE%\\Desktop"""
    dirs = []
    try:
        import winreg
        k = winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                           r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders")
        v, _ = winreg.QueryValueEx(k, "Desktop")
        winreg.CloseKey(k)
        p = Path(os.path.expandvars(str(v)))
        if p.exists():
            dirs.append(p)
    except Exception:
        pass
    pub = os.environ.get("PUBLIC")
    if pub and (Path(pub) / "Desktop").exists():
        dirs.append(Path(pub) / "Desktop")
    up = os.environ.get("USERPROFILE")
    if up and (Path(up) / "Desktop").exists() and (Path(up) / "Desktop") not in dirs:
        dirs.append(Path(up) / "Desktop")
    return dirs


def desktop_lnks():
    """桌面上所有快捷方式，替换 exe 后要一并通知，否则桌面还是旧图标"""
    out = []
    for d in desktop_dirs():
        try:
            out.extend(d.glob("*.lnk"))
        except Exception:
            continue
    return out


def lnk_infos():
    """列出桌面快捷方式的目标与自定义图标（返回 [(lnk, target, icon_location)]）"""
    dirs = [str(d) for d in desktop_dirs()]
    if not dirs:
        return []
    ps = "$sh=New-Object -ComObject WScript.Shell;"
    for d in dirs:
        ps += (
            f"Get-ChildItem -LiteralPath '{d}' -Filter *.lnk -ErrorAction SilentlyContinue"
            "|%{$l=$sh.CreateShortcut($_.FullName);"
            "'{0}|||{1}|||{2}' -f $_.FullName,$l.TargetPath,$l.IconLocation};"
        )
    try:
        r = run_hidden(["powershell", "-NoProfile", "-NonInteractive", "-Command", ps])
    except Exception:
        return []
    out = []
    for line in r.stdout.splitlines():
        line = line.strip()
        if line.count("|||") == 2:
            lnk, target, icon = line.split("|||")
            if lnk.lower().endswith(".lnk"):
                out.append((lnk, target, icon))
    return out


def set_lnk_icon(lnk, icon: str) -> bool:
    ps = (
        "$sh=New-Object -ComObject WScript.Shell;"
        f"$l=$sh.CreateShortcut('{lnk}');$l.IconLocation='{icon}';$l.Save()"
    )
    try:
        run_hidden(["powershell", "-NoProfile", "-NonInteractive", "-Command", ps])
        return True
    except Exception:
        return False


def refresh_icon_cache(extra_paths=()) -> str:
    try:
        paths = [Path(p) for p in extra_paths] + desktop_lnks()
        sh_notify(paths)
        exe = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "ie4uinit.exe"
        if exe.exists():
            run_hidden([str(exe), "-show"])
        sh_notify(paths)
        return "已刷新图标缓存与桌面快捷方式"
    except Exception as e:
        return f"图标缓存刷新失败：{e}"


def procs_of(exe_name: str):
    """按映像名查正在跑的进程（tasklist 输出是 GBK，用 run_hidden 已兜底解码）"""
    try:
        r = run_hidden(["tasklist", "/FI", f"IMAGENAME eq {exe_name}", "/FO", "CSV", "/NH"])
    except Exception:
        return []
    rows = []
    for line in r.stdout.splitlines():
        line = line.strip()
        if not line or line.startswith("INFO:") or "信息:" in line:
            continue
        if exe_name.lower() in line.lower():
            rows.append(line)
    return rows


def kill_procs(exe_name: str) -> bool:
    try:
        run_hidden(["taskkill", "/F", "/IM", exe_name])
        return True
    except Exception:
        return False


# ---------------------------------------------------------------- macOSicons 图库
MACI_API = "https://api.macosicons.com/api/v1/search"
MACI_SITE_API = "https://macosicons.com/api/search"
MACI_SITE = "https://macosicons.com/zh/developers"
MACI_CFG = Path(os.environ.get("APPDATA", ".")) / "图标工坊" / "macosicons.json"
MACI_OUT = Path(os.environ.get("USERPROFILE", ".")) / "Pictures" / "macosicons"


def maci_load_key() -> str:
    try:
        return json.loads(MACI_CFG.read_text("utf-8")).get("api_key", "")
    except Exception:
        return ""


def maci_save_key(key: str):
    try:
        MACI_CFG.parent.mkdir(parents=True, exist_ok=True)
        MACI_CFG.write_text(json.dumps({"api_key": key}, ensure_ascii=False), "utf-8")
    except Exception:
        pass


def _win_proxies() -> dict:
    """读 Windows 系统代理（IE/Clash 那套），python 默认只看环境变量会漏掉它"""
    p = {}
    try:
        import winreg
        k = winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                           r"Software\Microsoft\Windows\CurrentVersion\Internet Settings")
        try:
            enable = winreg.QueryValueEx(k, "ProxyEnable")[0]
        except OSError:
            enable = 0
        if enable:
            try:
                server = str(winreg.QueryValueEx(k, "ProxyServer")[0])
            except OSError:
                server = ""
            if server:
                if "=" in server:
                    for part in server.split(";"):
                        sch, _, host = part.partition("=")
                        if sch.strip() and host.strip():
                            p[sch.strip().lower()] = host.strip()
                else:
                    for sch in ("http", "https"):
                        p[sch] = server
        winreg.CloseKey(k)
    except Exception:
        pass
    env = urllib.request.getproxies_environment()
    for sch in ("http", "https"):
        if env.get(sch):
            p[sch] = env[sch]
    return p


def _http_open(req, timeout: int = 30):
    proxies = _win_proxies()
    opener = urllib.request.build_opener(urllib.request.ProxyHandler(proxies))
    return opener.open(req, timeout=timeout)


def _http_get(url: str, timeout: int = 30) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "IconForge/1.0"})
    with _http_open(req, timeout=timeout) as r:
        return r.read()


def maci_search(query: str, key: str = "", limit: int = 18):
    """走站点自己的搜索接口（不需要 key）；失败且填了官方 key 就回落到官方 API"""
    body = json.dumps({"query": query,
                       "searchOptions": {"page": 1, "hitsPerPage": limit}}).encode("utf-8")
    req = urllib.request.Request(
        MACI_SITE_API, data=body, method="POST",
        headers={"Content-Type": "application/json",
                 "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)",
                 "Origin": "https://macosicons.com",
                 "Referer": "https://macosicons.com/zh"})
    try:
        with _http_open(req, timeout=30) as r:
            js = json.loads(r.read().decode("utf-8"))
        hits = [h for h in js.get("hits", [])
                if "parsefiles.back4app" not in str(h.get("lowResPngUrl") or "")]
        return hits
    except Exception as site_err:
        if not key:
            raise RuntimeError(f"站点搜索没通（{site_err}）——如果本站需要翻墙，先把代理打开")
    # 官方 API 兜底
    data = json.dumps({"query": query, "limit": limit}).encode("utf-8")
    req = urllib.request.Request(MACI_API, data=data, method="POST",
                                 headers={"Content-Type": "application/json",
                                          "x-api-key": key,
                                          "User-Agent": "IconForge/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            js = json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        if e.code in (401, 403):
            raise RuntimeError("key 不对，或者本月免费额度用完了（50 次/月）")
        if e.code == 429:
            raise RuntimeError("请求太频繁，歇一会儿再搜")
        raise RuntimeError(f"官方接口返回 HTTP {e.code}")
    except Exception as e:
        raise RuntimeError(f"连不上接口：{e}")
    return js.get("hits", [])


def icns_best_png(data: bytes) -> Image.Image:
    """从 .icns 里挑分辨率最高的那张 PNG"""
    if len(data) < 8 or data[:4] != b"icns":
        raise ValueError("不是 icns 文件")
    best, best_side, pos = None, 0, 8
    while pos + 8 <= len(data):
        size = int.from_bytes(data[pos + 4:pos + 8], "big")
        if size < 8 or pos + size > len(data):
            break
        chunk = data[pos + 8:pos + size]
        pos += size
        if chunk[:8] == b"\x89PNG\r\n\x1a\n":
            try:
                im = Image.open(io.BytesIO(chunk)).convert("RGBA")
            except Exception:
                continue
            side = min(im.size)
            if side > best_side:
                best, best_side = im, side
    if best is None:
        raise ValueError("icns 里没有内嵌 PNG")
    return best


def maci_fetch_icon(hit) -> Image.Image:
    """优先拿 icns（1024 源图），退而求其次用 256 的 low_res"""
    icns = hit.get("icnsUrl")
    if icns:
        try:
            return icns_best_png(_http_get(icns))
        except Exception:
            pass
    url = hit.get("lowResPngUrl") or hit.get("pngUrl")
    if not url:
        raise RuntimeError("这条没有可下载的图")
    return Image.open(io.BytesIO(_http_get(url))).convert("RGBA")


class _BG(QObject):
    """把网络请求丢到后台线程，别把界面卡住"""
    ok = pyqtSignal(object)
    err = pyqtSignal(str)

    def __init__(self, fn, parent=None):
        super().__init__(parent)
        self._fn = fn

    def start(self):
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self):
        try:
            self.ok.emit(self._fn())
        except Exception as e:
            self.err.emit(str(e))


class _Thumbs(QObject):
    """逐张把缩略图补上，别等全部下完才显示；解码和缩放全在后台线程做，主线程只贴小图"""
    one = pyqtSignal(int, object)
    done = pyqtSignal(int, int)

    def __init__(self, hits, parent=None):
        super().__init__(parent)
        self._hits = hits

    def start(self):
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self):
        from concurrent.futures import ThreadPoolExecutor, as_completed

        def fetch(i, h):
            raw = _http_get(h.get("lowResPngUrl") or "", timeout=12)
            im = Image.open(io.BytesIO(raw)).convert("RGBA")
            w, h2 = im.size
            side = min(w, h2)
            im = im.crop(((w - side) // 2, (h2 - side) // 2,
                          (w - side) // 2 + side, (h2 - side) // 2 + side))
            im = im.resize((88, 88), Image.LANCZOS)
            buf = io.BytesIO()
            im.save(buf, format="PNG")
            return i, buf.getvalue()

        ok = 0
        with ThreadPoolExecutor(max_workers=4) as ex:
            futs = [ex.submit(fetch, i, h) for i, h in enumerate(self._hits)]
            for f in as_completed(futs):
                try:
                    i, data = f.result()
                except Exception:
                    continue
                ok += 1
                self.one.emit(i, data)
        self.done.emit(len(self._hits), ok)


class MacIconsDialog(QDialog):
    """从 macosicons.com 搜图标 → 下载 → 进主列表"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("从 macOSicons 搜图标")
        self.setWindowFlags(Qt.WindowType.Dialog | Qt.WindowType.FramelessWindowHint
                            | Qt.WindowType.WindowStaysOnTopHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.resize(640, 620)
        self.paths = []
        self._hits = []
        self._jobs = []

        self.setStyleSheet("""
        QWidget { color:#e6e6ec; font-family:"Microsoft YaHei UI","Segoe UI"; font-size:13px; }
        #panel { background:#1b1b20; border:1px solid rgba(255,255,255,0.10); border-radius:16px; }
        QLineEdit { background: rgba(255,255,255,0.07); border:1px solid rgba(255,255,255,0.10);
                    border-radius:10px; padding:7px 10px; color:#f0f0f5; }
        QLineEdit:focus { border-color:#0a84ff; }
        QListWidget { background: rgba(0,0,0,0.25); border:1px solid rgba(255,255,255,0.07);
                      border-radius:12px; padding:6px; outline:none; }
        QListWidget::item { padding:4px; border-radius:10px; color:#dcdce4; font-size:12px; }
        QListWidget::item:hover { background: rgba(255,255,255,0.06); }
        QPushButton { background: rgba(255,255,255,0.08); border:1px solid rgba(255,255,255,0.10);
                      border-radius:11px; padding:8px 16px; color:#eaeaf0; }
        QPushButton:hover { background: rgba(255,255,255,0.14); }
        QPushButton:disabled { color:#7a7a84; }
        QPushButton#primary { background:#0a84ff; border-color:#0a84ff; color:#fff; font-weight:600; }
        QPushButton#primary:hover { background:#2f97ff; }
        QLabel#dim { color:#8e8e99; font-size:12px; background:transparent; }
        QLabel#err { color:#ff6b63; font-size:12px; background:transparent; }
        QScrollBar:vertical { background: transparent; width:8px; margin:4px; }
        QScrollBar::handle:vertical { background: rgba(255,255,255,0.18); border-radius:4px; min-height:26px; }
        QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height:0; }
        QListWidget::indicator { width:15px; height:15px; border-radius:5px;
                    border:1px solid rgba(255,255,255,0.22); background: rgba(255,255,255,0.06); }
        QListWidget::indicator:checked { background:#0a84ff; border-color:#0a84ff; }
        """)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        panel = QWidget()
        panel.setObjectName("panel")
        outer.addWidget(panel)
        lay = QVBoxLayout(panel)
        lay.setContentsMargins(16, 14, 16, 14)
        lay.setSpacing(9)

        title = QLabel("从 macOSicons 搜图标")
        title.setStyleSheet("font-size:14px;font-weight:600;background:transparent;")
        lay.addWidget(title)

        r0 = QHBoxLayout()
        r0.setSpacing(8)
        hintk = QLabel("免 key 直接搜（走站点自己的搜索）；站点不通时会自动用你存过的官方 key 兜底。")
        hintk.setObjectName("dim")
        hintk.setWordWrap(True)
        r0.addWidget(hintk, 1)
        lay.addLayout(r0)

        r1 = QHBoxLayout()
        r1.setSpacing(8)
        self.ed_q = QLineEdit()
        self.ed_q.setPlaceholderText("搜 App 名，比如 Chrome / Photoshop / 微信")
        self.ed_q.returnPressed.connect(self.do_search)
        r1.addWidget(self.ed_q, 1)
        self.btn_search = QPushButton("搜索")
        self.btn_search.clicked.connect(self.do_search)
        r1.addWidget(self.btn_search)
        lay.addLayout(r1)

        self.status = QLabel("免费额度每月 50 次请求；下载原图走的是图床，不占额度。")
        self.status.setObjectName("dim")
        self.status.setWordWrap(True)
        lay.addWidget(self.status)

        self.grid = QListWidget()
        self.grid.setViewMode(QListWidget.ViewMode.IconMode)
        self.grid.setResizeMode(QListWidget.ResizeMode.Adjust)
        self.grid.setMovement(QListWidget.Movement.Static)
        self.grid.setIconSize(QSize(64, 64))
        self.grid.setGridSize(QSize(122, 116))
        self.grid.setWordWrap(True)
        self.grid.setSpacing(2)
        self.grid.setUniformItemSizes(False)
        self.grid.setLayoutMode(QListWidget.LayoutMode.Batched)
        self.grid.setBatchSize(24)
        lay.addWidget(self.grid, 1)

        btns = QHBoxLayout()
        btns.setSpacing(8)
        btns.addStretch(1)
        cancel = QPushButton("取消")
        cancel.clicked.connect(self.reject)
        btns.addWidget(cancel)
        self.btn_get = QPushButton("下载选中 → 加入列表")
        self.btn_get.setObjectName("primary")
        self.btn_get.setEnabled(False)
        self.btn_get.clicked.connect(self.do_download)
        btns.addWidget(self.btn_get)
        lay.addLayout(btns)

    def showEvent(self, e):
        super().showEvent(e)
        if self.parent() is not None:
            pg = self.parent().frameGeometry()
            self.move(pg.x() + (pg.width() - self.width()) // 2,
                      pg.y() + (pg.height() - self.height()) // 2)
        self.raise_()
        self.activateWindow()

    def _set_status(self, text, err=False, restyle=True):
        self.status.setObjectName("err" if err else "dim")
        self.status.setText(text)
        if restyle:
            self.status.style().unpolish(self.status)
            self.status.style().polish(self.status)

    def do_search(self):
        q = self.ed_q.text().strip()
        if not q:
            self._set_status("先输入要搜的名字。", True)
            return
        key = maci_load_key()
        self.btn_search.setEnabled(False)
        self._set_status(f"搜「{q}」…")
        self.grid.clear()
        self.btn_get.setEnabled(False)

        def job():
            return maci_search(q, key)

        w = _BG(job, self)
        w.ok.connect(self._on_hits)
        w.err.connect(self._on_err)
        self._jobs.append(w)
        w.start()

    def _on_err(self, msg):
        self.btn_search.setEnabled(True)
        self._set_status(msg, True)

    def _on_hits(self, hits):
        self.btn_search.setEnabled(True)
        self._hits = list(hits)
        self.grid.setUpdatesEnabled(False)
        self.grid.clear()
        for h in self._hits:
            it = QListWidgetItem(str(h.get("appName", "?")))
            it.setSizeHint(QSize(112, 104))
            it.setToolTip(f"{h.get('appName','')}\n{h.get('category','')} · 下载 {h.get('downloads',0)} 次")
            it.setData(Qt.ItemDataRole.UserRole, h)
            it.setFlags(it.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            it.setCheckState(Qt.CheckState.Unchecked)
            self.grid.addItem(it)
        self.grid.setUpdatesEnabled(True)
        if not self._hits:
            self._set_status("没搜到，换个名字试试。", True)
            return
        n = len(self._hits)
        self._set_status(f"找到 {n} 个，正在加载预览 0/{n} …")
        self.btn_get.setEnabled(True)
        th = _Thumbs(self._hits, self)
        th.one.connect(self._on_thumb)
        th.done.connect(self._on_thumbs_done)
        self._jobs.append(th)
        th.start()

    def _on_thumb(self, idx, data):
        if 0 <= idx < self.grid.count() and data:
            pm = QPixmap()
            if pm.loadFromData(data):
                it = self.grid.item(idx)
                it.setIcon(QIcon(pm))
                self._set_status(f"找到 {len(self._hits)} 个，正在加载预览 {idx + 1}/{len(self._hits)} …",
                                 restyle=False)

    def _on_thumbs_done(self, total, ok):
        self._set_status(f"找到 {total} 个（缩略图 {ok} 张），勾选后点右下角下载。")

    def do_download(self):
        picks = []
        for i in range(self.grid.count()):
            it = self.grid.item(i)
            if it.checkState() == Qt.CheckState.Checked:
                picks.append(it.data(Qt.ItemDataRole.UserRole))
        if not picks:
            self._set_status("先勾一个图标。", True)
            return
        self.btn_get.setEnabled(False)
        self._set_status(f"下载 {len(picks)} 个…")

        def job():
            from concurrent.futures import ThreadPoolExecutor
            MACI_OUT.mkdir(parents=True, exist_ok=True)
            saved, lock = [], threading.Lock()

            def one(h):
                try:
                    im = maci_fetch_icon(h)
                except Exception:
                    return
                name = "".join(c if c.isalnum() or c in "-_" else "_"
                               for c in str(h.get("appName", "icon"))).strip("_") or "icon"
                with lock:
                    p = MACI_OUT / f"{name}.png"
                    n = 1
                    while p.exists():
                        p = MACI_OUT / f"{name}_{n}.png"
                        n += 1
                im.save(p)
                with lock:
                    saved.append(str(p))

            with ThreadPoolExecutor(max_workers=4) as ex:
                list(ex.map(one, picks))
            if not saved:
                raise RuntimeError("一个都没下下来，网络或图片地址有问题")
            return saved

        w = _BG(job, self)
        w.ok.connect(self._on_downloaded)
        w.err.connect(self._on_err)
        self._jobs.append(w)
        w.start()

    def _on_downloaded(self, paths):
        self.paths = paths
        self.accept()


# ---------------------------------------------------------------- Seelen
def find_slu() -> Path | None:
    for p in SLU_CANDIDATES:
        if p.exists():
            return p
    base = Path(os.environ.get("LOCALAPPDATA", "")) / "Microsoft/WindowsApps"
    if base.exists():
        for d in base.iterdir():
            if d.name.lower().startswith("seelen.seelenui") and d.is_dir():
                exe = d / "slu.exe"
                if exe.exists():
                    return exe
    return None


def reload_seelen() -> str:
    slu = find_slu()
    if not slu:
        return "找不到 slu.exe，跳过重载"
    logs = []
    try:
        run_hidden([str(slu), "resource", "load", "icon-pack", str(SEELEN_PACK)])
        logs.append("图标包已重新加载")
        run_hidden([str(slu), "restart"])
        logs.append("Seelen 已重启")
    except Exception as e:
        logs.append(f"重载失败: {e}")
    return " / ".join(logs)


def exe_map() -> dict:
    """程序名 → exe 路径（静默解析开始菜单与桌面快捷方式）"""
    ps = r'''
$ErrorActionPreference='SilentlyContinue'
$sh = New-Object -ComObject WScript.Shell
$dirs = @(
  "$env:APPDATA\Microsoft\Windows\Start Menu\Programs",
  "$env:ProgramData\Microsoft\Windows\Start Menu\Programs",
  "D:\Desktop",
  "$env:USERPROFILE\Desktop",
  "$env:PUBLIC\Desktop"
)
foreach ($d in $dirs) {
  if (Test-Path $d) {
    Get-ChildItem -LiteralPath $d -Recurse -Filter *.lnk -File | ForEach-Object {
      $t = $sh.CreateShortcut($_.FullName).TargetPath
      if ($t -and $t.ToLower().EndsWith('.exe')) { "$($_.BaseName)`t$t" }
    }
  }
}
'''
    result = {}
    try:
        r = run_hidden(["powershell", "-NoProfile", "-NonInteractive", "-Command", ps])
        for line in (r.stdout or "").splitlines():
            if "\t" in line:
                name, path = line.split("\t", 1)
                name, path = name.strip(), path.strip()
                if path.lower().endswith(".exe"):
                    result.setdefault(name.lower(), path)
                    result.setdefault(Path(path).stem.lower(), path)
    except Exception:
        pass
    return result


def ensure_metadata(pack: Path, entries: list[tuple[str, str]]) -> int:
    """往 metadata.yml 追加 unique 条目（同 path 则替换图标文件名）"""
    meta = pack / "metadata.yml"
    if not meta.exists():
        meta.write_text("entries:\n", encoding="utf-8")
    lines = meta.read_text(encoding="utf-8").splitlines()
    if not any(l.strip().startswith("entries:") for l in lines):
        lines.insert(0, "entries:")

    def norm(s: str) -> str:
        return s.strip().strip("'\"").lower()

    added = 0
    for exe_path, png_name in entries:
        idx = None
        for i, ln in enumerate(lines):
            if ln.strip().startswith("path:") and norm(ln.split(":", 1)[1]) == exe_path.lower():
                idx = i
                break
        if idx is not None:
            old = None
            for j in range(idx, min(idx + 4, len(lines))):
                if lines[j].strip().startswith("base:"):
                    old = lines[j].split(":", 1)[1].strip()
                    lines[j] = f"      base: {png_name}"
                    break
            if old and old != png_name:
                (pack / old).unlink(missing_ok=True)
            added += 1
            continue
        lines += ["  - type: unique",
                  f"    path: '{exe_path}'",
                  "    icon:",
                  f"      base: {png_name}",
                  "      mask: null"]
        added += 1
    meta.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return added


# ---------------------------------------------------------------- 控件
class TitleBar(QWidget):
    """macOS 风格标题栏：红绿灯 + 居中标题，可拖动，双击最大化"""
    def __init__(self, win):
        super().__init__(win)
        self.win_ = win
        self.setFixedHeight(40)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(14, 0, 14, 0)
        lay.setSpacing(8)

        dots = QHBoxLayout()
        dots.setSpacing(8)
        for color, tip, slot in (("#ff5f57", "关闭", win.close),
                                 ("#febc2e", "最小化", win.showMinimized),
                                 ("#28c840", "最大化", win.toggle_max)):
            b = QPushButton()
            b.setFixedSize(12, 12)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setToolTip(tip)
            b.setStyleSheet(f"QPushButton{{background:{color};border:none;border-radius:6px;}}"
                            f"QPushButton:hover{{background:{color};}}")
            b.clicked.connect(slot)
            dots.addWidget(b)
        lay.addLayout(dots)
        lay.addStretch(1)
        self.title = QLabel(APP_TITLE)
        self.title.setStyleSheet("color:#c9c9d1;font-size:13px;font-weight:600;background:transparent;")
        lay.addWidget(self.title)
        lay.addStretch(1)
        holder = QWidget()
        holder.setFixedWidth(12 * 3 + 8 * 2 + 2)
        lay.addWidget(holder)

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self.win_.drag_from = e.globalPosition().toPoint() - self.win_.frameGeometry().topLeft()

    def mouseMoveEvent(self, e):
        if getattr(self.win_, "drag_from", None) is not None and (e.buttons() & Qt.MouseButton.LeftButton):
            self.win_.move(e.globalPosition().toPoint() - self.win_.drag_from)

    def mouseReleaseEvent(self, e):
        self.win_.drag_from = None

    def mouseDoubleClickEvent(self, e):
        self.win_.toggle_max()


class DropList(QListWidget):
    dropped = pyqtSignal(list)

    def __init__(self):
        super().__init__()
        self.setAcceptDrops(True)
        self.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.setIconSize(QSize(38, 38))
        self.setDragDropMode(QAbstractItemView.DragDropMode.DropOnly)
        self.setSpacing(1)
        self.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)

    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()
        else:
            super().dragEnterEvent(e)

    def dragMoveEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()
        else:
            super().dragMoveEvent(e)

    def dropEvent(self, e):
        paths = [u.toLocalFile() for u in e.mimeData().urls() if u.toLocalFile()]
        if paths:
            self.dropped.emit(paths)
            e.acceptProposedAction()


# ---------------------------------------------------------------- 主窗
class AppPicker(QDialog):
    """选一个图标 → 勾选要替换的已安装程序"""

    def __init__(self, apps, images, preselect="", parent=None, mode="exe"):
        super().__init__(parent)
        self.setWindowTitle("选择要替换图标的程序")
        self.setWindowFlags(Qt.WindowType.Dialog | Qt.WindowType.FramelessWindowHint
                            | Qt.WindowType.WindowStaysOnTopHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.resize(560, 560)
        self.chosen = []
        self.picked_image = None
        self.mode = mode

        self.setStyleSheet("""
        QWidget { color:#e6e6ec; font-family:"Microsoft YaHei UI","Segoe UI"; font-size:13px; }
        #panel { background:#1b1b20; border:1px solid rgba(255,255,255,0.10); border-radius:16px; }
        QLineEdit { background: rgba(255,255,255,0.07); border:1px solid rgba(255,255,255,0.10);
                    border-radius:10px; padding:7px 10px; color:#f0f0f5; }
        QLineEdit:focus { border-color:#0a84ff; }
        QListWidget { background: rgba(0,0,0,0.25); border:1px solid rgba(255,255,255,0.07);
                      border-radius:12px; padding:4px; outline:none; }
        QListWidget::item { padding:5px 6px; border-radius:8px; color:#dcdce4; }
        QListWidget::item:hover { background: rgba(255,255,255,0.06); }
        QListWidget::item:selected { background: rgba(10,132,255,0.30); }
        QComboBox { background: rgba(255,255,255,0.07); border:1px solid rgba(255,255,255,0.10);
                    border-radius:10px; padding:6px 10px; color:#eaeaf0; }
        QComboBox QAbstractItemView { background:#2b2b31; color:#eaeaf0; border-radius:8px;
                    selection-background-color: rgba(10,132,255,0.55); }
        QPushButton { background: rgba(255,255,255,0.08); border:1px solid rgba(255,255,255,0.10);
                      border-radius:11px; padding:8px 16px; color:#eaeaf0; }
        QPushButton:hover { background: rgba(255,255,255,0.14); }
        QPushButton#primary { background:#0a84ff; border-color:#0a84ff; color:#fff; font-weight:600; }
        QPushButton#primary:hover { background:#2f97ff; }
        QLabel#dim { color:#8e8e99; font-size:12px; background:transparent; }
        QScrollBar:vertical { background: transparent; width:8px; margin:4px; }
        QScrollBar::handle:vertical { background: rgba(255,255,255,0.18); border-radius:4px; min-height:26px; }
        QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height:0; }
        QListWidget::indicator { width:15px; height:15px; border-radius:5px;
                    border:1px solid rgba(255,255,255,0.22); background: rgba(255,255,255,0.06); }
        QListWidget::indicator:hover { border-color: rgba(255,255,255,0.4); }
        QListWidget::indicator:checked { background:#0a84ff; border-color:#0a84ff; }
        """)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        panel = QWidget()
        panel.setObjectName("panel")
        outer.addWidget(panel)
        lay = QVBoxLayout(panel)
        lay.setContentsMargins(16, 14, 16, 14)
        lay.setSpacing(10)

        self.title_lbl = QLabel("选择要替换图标的程序")
        self.title_lbl.setStyleSheet("font-size:14px;font-weight:600;background:transparent;")
        lay.addWidget(self.title_lbl)

        r1 = QHBoxLayout()
        r1.setSpacing(8)
        lb = QLabel("图标")
        lb.setObjectName("dim")
        r1.addWidget(lb)
        self.cmb_img = QComboBox()
        for p in images:
            self.cmb_img.addItem(p.name, str(p))
        r1.addWidget(self.cmb_img, 1)
        lay.addLayout(r1)

        self.search = QLineEdit()
        self.search.setPlaceholderText("搜索程序名或路径…")
        self.search.textChanged.connect(self.filter_items)
        lay.addWidget(self.search)

        self.apps_list = QListWidget()
        self.apps_list.setIconSize(QSize(24, 24))
        self.apps_list.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        lay.addWidget(self.apps_list, 1)

        for name, path in apps:
            it = QListWidgetItem(name)
            it.setIcon(QIcon(path))
            it.setToolTip(path)
            it.setData(Qt.ItemDataRole.UserRole, path)
            it.setFlags(it.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            it.setCheckState(Qt.CheckState.Unchecked)
            self.apps_list.addItem(it)

        # 名字与图片名一致的先勾上；没有完全一致的就取最接近的一个，绝不把"微信"和"微信开发者工具"一起勾上
        key = preselect.lower().strip()
        if key:
            exact, fuzzy = [], []
            for i in range(self.apps_list.count()):
                it = self.apps_list.item(i)
                name = it.text().lower()
                path = it.data(Qt.ItemDataRole.UserRole).lower()
                stem = Path(it.data(Qt.ItemDataRole.UserRole)).stem.lower()
                if key in (name, stem):
                    exact.append(it)
                elif key in name or key in path:
                    fuzzy.append((len(name), it))
            if exact:
                for it in exact:
                    it.setCheckState(Qt.CheckState.Checked)
            elif fuzzy:
                fuzzy.sort(key=lambda t: t[0])
                fuzzy[0][1].setCheckState(Qt.CheckState.Checked)

        self.tip = QLabel("勾选的程序会直接把图标写进它的 exe（原图标备份为 *.bak-icon，程序需先退出）。")
        self.tip.setObjectName("dim")
        self.tip.setWordWrap(True)
        lay.addWidget(self.tip)

        btns = QHBoxLayout()
        btns.setSpacing(8)
        btns.addStretch(1)
        cancel = QPushButton("取消")
        cancel.clicked.connect(self.reject)
        btns.addWidget(cancel)
        b_exe = QPushButton("替换程序图标")
        b_exe.clicked.connect(lambda: self.accept_selection("exe"))
        b_seel = QPushButton("写入 Seelen 图标包")
        b_seel.clicked.connect(lambda: self.accept_selection("seelen"))
        if mode == "seelen":
            b_exe.setObjectName("plain")
            b_seel.setObjectName("primary")
            self.title_lbl.setText("选择要写入图标包的程序")
            self.tip.setText("勾选的程序会写进 Seelen 图标包（metadata 自动补条目，重名只替换）。")
        else:
            b_exe.setObjectName("primary")
        btns.addWidget(b_seel)
        btns.addWidget(b_exe)
        lay.addLayout(btns)

        self.search.setFocus()

    def showEvent(self, e):
        super().showEvent(e)
        # 居中到父窗口并压到最前，避免被主窗盖住
        if self.parent() is not None:
            pg = self.parent().frameGeometry()
            self.move(pg.x() + (pg.width() - self.width()) // 2,
                      pg.y() + (pg.height() - self.height()) // 2)
        self.raise_()
        self.activateWindow()

    def filter_items(self, text):
        t = text.strip().lower()
        for i in range(self.apps_list.count()):
            it = self.apps_list.item(i)
            hay = (it.text() + " " + it.data(Qt.ItemDataRole.UserRole)).lower()
            it.setHidden(bool(t) and t not in hay)

    def accept_selection(self, mode="exe"):
        self.chosen = []
        for i in range(self.apps_list.count()):
            it = self.apps_list.item(i)
            if it.checkState() == Qt.CheckState.Checked and not it.isHidden():
                self.chosen.append(it.data(Qt.ItemDataRole.UserRole))
        if not self.chosen:
            self.search.setPlaceholderText("还没勾选程序 —— 先勾一个再确定")
            self.search.setStyleSheet("border-color:#ff5f57;")
            return
        self.picked_image = self.cmb_img.currentData()
        self.mode = mode
        self.accept()


class Win(QWidget):
    EDGE = 6

    def __init__(self):
        super().__init__()
        self.setWindowFlags(Qt.WindowType.FramelessWindowHint | Qt.WindowType.Window)
        self.setWindowTitle(APP_TITLE)
        self.resize(920, 660)
        self.setMinimumSize(780, 540)
        self.drag_from = None
        self._resize_edge = None
        self._resize_start = None
        self._exe_map = None
        self._bg = None
        self._bg_timer = QTimer(self)
        self._bg_timer.setSingleShot(True)
        self._bg_timer.setInterval(80)
        self._bg_timer.timeout.connect(self.refresh_backdrop)
        self.setMouseTracking(True)
        self._build()
        self.setStyleSheet(self._qss())

    # ---------- 外观
    @staticmethod
    def _qss():
        return """
        QWidget { color:#e6e6ec; font-family:"Microsoft YaHei UI","Segoe UI"; font-size:13px; }
        QListWidget { background: rgba(255,255,255,0.045); border:1px solid rgba(255,255,255,0.08);
                      border-radius:16px; padding:6px; outline:none; }
        QListWidget::item { padding:6px; border-radius:10px; color:#dcdce4; }
        QListWidget::item:hover { background: rgba(255,255,255,0.06); }
        QListWidget::item:selected { background: rgba(10,132,255,0.32); color:#ffffff; }
        QPlainTextEdit { background: rgba(0,0,0,0.28); border:1px solid rgba(255,255,255,0.07);
                         border-radius:14px; padding:8px 10px; color:#a9a9b4;
                         font-family:Consolas,"Microsoft YaHei UI"; font-size:12px; }
        QComboBox { background: rgba(255,255,255,0.07); border:1px solid rgba(255,255,255,0.09);
                    border-radius:11px; padding:7px 12px; color:#eaeaf0; min-height:18px; }
        QComboBox:hover { background: rgba(255,255,255,0.11); }
        QComboBox::drop-down { border:none; width:20px; }
        QComboBox QAbstractItemView { background:#2b2b31; border:1px solid rgba(255,255,255,0.10);
                    border-radius:10px; padding:4px; color:#eaeaf0; outline:none;
                    selection-background-color: rgba(10,132,255,0.55); }
        QCheckBox { color:#d7d7de; spacing:8px; }
        QCheckBox::indicator { width:15px; height:15px; border-radius:5px;
                    border:1px solid rgba(255,255,255,0.22); background: rgba(255,255,255,0.06); }
        QCheckBox::indicator:hover { border-color: rgba(255,255,255,0.35); }
        QCheckBox::indicator:checked { background:#0a84ff; border-color:#0a84ff; }
        QPushButton { background: rgba(255,255,255,0.075); border:1px solid rgba(255,255,255,0.09);
                      border-radius:12px; padding:9px 14px; color:#e9e9f0; }
        QPushButton:hover { background: rgba(255,255,255,0.13); }
        QPushButton:pressed { background: rgba(255,255,255,0.06); }
        QPushButton#primary { background:#0a84ff; border:1px solid #0a84ff; color:#fff; font-weight:600; }
        QPushButton#primary:hover { background:#2f97ff; border-color:#2f97ff; }
        QPushButton#primary:pressed { background:#0069d9; }
        QPushButton#ghost { color:#9a9aa4; border:1px dashed rgba(255,255,255,0.16); background: transparent; }
        QPushButton#ghost:hover { color:#cfcfd8; border-color: rgba(255,255,255,0.28); }
        QPushButton#link { color:#5aa7ff; border:none; background:transparent; padding:2px 4px; font-size:12px; }
        QPushButton#link:hover { color:#88c0ff; text-decoration:underline; }
        QFrame#sep { background: rgba(255,255,255,0.16); border:none; }
        QLabel#hint { color:#8c8c96; font-size:12px; background: transparent; }
        QLabel#sect { color:#b6b6c0; font-size:12px; background: transparent; }
        QScrollBar:vertical { background: transparent; width:8px; margin:4px; }
        QScrollBar::handle:vertical { background: rgba(255,255,255,0.16); border-radius:4px; min-height:28px; }
        QScrollBar::handle:vertical:hover { background: rgba(255,255,255,0.28); }
        QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height:0; }
        QToolTip { background:#2b2b31; color:#e6e6ec; border:1px solid rgba(255,255,255,0.12); padding:4px 6px; }
        """

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        path = QPainterPath()
        path.addRoundedRect(0, 0, self.width(), self.height(), 18, 18)
        p.setClipPath(path)
        if self._bg is not None:
            p.drawPixmap(0, 0, self._bg.scaled(self.width(), self.height(),
                                               Qt.AspectRatioMode.IgnoreAspectRatio,
                                               Qt.TransformationMode.SmoothTransformation))
        else:
            p.fillRect(self.rect(), QColor(18, 18, 22))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(16, 16, 20, 140))          # 深色染色，压住背景亮度
        p.drawRect(self.rect())
        top = QPainterPath()
        top.addRoundedRect(0, 0, self.width(), 60, 18, 18)
        p.setBrush(QColor(255, 255, 255, 12))        # 顶部高光
        p.drawPath(top)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QColor(255, 255, 255, 30))          # 1px 白描边
        p.drawRoundedRect(QRect(0, 0, self.width() - 1, self.height() - 1), 18, 18)
        super().paintEvent(e)

    def refresh_backdrop(self):
        """抓当前窗口背后的屏幕 → 高斯模糊 → 当玻璃底（可见时先隐一帧再抓，保证抓到的是背后）"""
        g = self.frameGeometry()
        pm = self_blur_backdrop(g, radius=26, darken=0.80,
                                painter_win=self if self.isVisible() else None)
        if pm is not None:
            self._bg = pm
            self.update()

    def queue_backdrop(self):
        self._bg_timer.start()

    def moveEvent(self, e):
        super().moveEvent(e)
        self.queue_backdrop()

    # ---------- 布局
    def _build(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 8)
        root.setSpacing(0)

        self.bar = TitleBar(self)
        root.addWidget(self.bar)

        body = QVBoxLayout()
        body.setContentsMargins(18, 2, 18, 0)
        body.setSpacing(11)

        mid = QHBoxLayout()
        mid.setSpacing(14)

        left = QVBoxLayout()
        left.setSpacing(6)
        self.list = DropList()
        self.list.setMinimumWidth(470)
        self.list.dropped.connect(self.add_paths)
        ph = QListWidgetItem("把图片 / 文件夹 / exe 拖到这里（双击空白处选择文件）")
        ph.setFlags(Qt.ItemFlag.NoItemFlags)
        ph.setForeground(QColor("#7c7c88"))
        self.list.addItem(ph)
        self._placeholder = ph
        left.addWidget(self.list, 1)
        bottom = QHBoxLayout()
        bottom.setContentsMargins(2, 0, 0, 0)
        hint = QLabel("满铺不留白，圆角画进文件本身，四角透明。")
        hint.setObjectName("hint")
        bottom.addWidget(hint)
        bottom.addStretch(1)
        self.btn_clear = QPushButton("清空列表")
        self.btn_clear.setObjectName("link")
        self.btn_clear.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_clear.clicked.connect(self.clear_list)
        bottom.addWidget(self.btn_clear)
        self.btn_maci = QPushButton("从 macOSicons 找图标")
        self.btn_maci.setObjectName("link")
        self.btn_maci.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_maci.clicked.connect(self.open_macicons)
        bottom.addWidget(self.btn_maci)
        left.addLayout(bottom)
        mid.addLayout(left, 1)

        right = QVBoxLayout()
        right.setSpacing(9)

        r1 = QHBoxLayout()
        r1.setSpacing(10)
        lb1 = QLabel("圆角")
        lb1.setObjectName("sect")
        lb1.setFixedWidth(30)
        self.cmb_radius = QComboBox()
        self.cmb_radius.addItems(["22.5%（Mac）", "18%", "20%", "25%", "28%", "0%（直角）"])
        r1.addWidget(lb1)
        r1.addWidget(self.cmb_radius, 1)
        right.addLayout(r1)

        r2 = QHBoxLayout()
        r2.setSpacing(10)
        lb2 = QLabel("尺寸")
        lb2.setObjectName("sect")
        lb2.setFixedWidth(30)
        self.cmb_size = QComboBox()
        self.cmb_size.addItems(["256", "128", "512", "1024"])
        r2.addWidget(lb2)
        r2.addWidget(self.cmb_size, 1)
        right.addLayout(r2)

        self.chk_ico = QCheckBox("同时生成 ICO（16/24/32/48/64/128/256）")
        self.chk_ico.setChecked(True)
        right.addWidget(self.chk_ico)

        self.chk_reload = QCheckBox("写入图标包后自动重载 Seelen")
        self.chk_reload.setChecked(True)
        right.addWidget(self.chk_reload)

        right.addSpacing(4)
        self.btn_export = QPushButton("裁切圆角 → 输出到原目录")
        self.btn_export.setObjectName("primary")
        self.btn_export.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_export.clicked.connect(self.run_export)
        right.addWidget(self.btn_export)

        self.btn_pack = QPushButton("替换程序图标（选择程序）")
        self.btn_pack.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_pack.setToolTip("把图标直接写进目标程序的 exe，原图标备份为 *.bak-icon")
        self.btn_pack.clicked.connect(lambda: self.open_picker("exe"))
        right.addWidget(self.btn_pack)

        right.addSpacing(8)
        seclbl = QLabel("Seelen 桌面图标")
        seclbl.setObjectName("sect")
        right.addWidget(seclbl)

        self.btn_seelen = QPushButton("写入 Seelen 图标包")
        self.btn_seelen.setObjectName("ghost")
        self.btn_seelen.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_seelen.clicked.connect(lambda: self.open_picker("seelen"))
        right.addWidget(self.btn_seelen)

        self.btn_reload = QPushButton("重载 Seelen")
        self.btn_reload.setObjectName("ghost")
        self.btn_reload.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_reload.clicked.connect(self.do_reload)
        right.addWidget(self.btn_reload)
        right.addStretch(1)
        mid.addLayout(right)

        body.addLayout(mid, 1)

        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setFixedHeight(114)
        body.addWidget(self.log)
        root.addLayout(body)

        grow = QHBoxLayout()
        grow.setContentsMargins(0, 0, 8, 0)
        grow.addStretch(1)
        grip = QSizeGrip(self)
        grip.setFixedSize(14, 14)
        grow.addWidget(grip)
        root.addLayout(grow)

        self.logline("就绪。圆角比例与尺寸选好后，拖入文件即可。")
        self.logline(f"图标包目录：{SEELEN_PACK}")

    # ---------- 窗口行为
    def showEvent(self, e):
        super().showEvent(e)
        round_region(int(self.winId()), self.width(), self.height())
        if self._bg is None:
            self.queue_backdrop()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        round_region(int(self.winId()), self.width(), self.height())
        self.queue_backdrop()

    def toggle_max(self):
        self.showNormal() if self.isMaximized() else self.showMaximized()

    def _edge_at(self, pos: QPoint):
        w, h, m = self.width(), self.height(), self.EDGE
        left, right = pos.x() <= m, pos.x() >= w - m
        top, bottom = pos.y() <= m, pos.y() >= h - m
        if left and top:
            return "lt"
        if right and top:
            return "rt"
        if left and bottom:
            return "lb"
        if right and bottom:
            return "rb"
        if left:
            return "l"
        if right:
            return "r"
        if top:
            return "t"
        if bottom:
            return "b"
        return None

    def mouseMoveEvent(self, e):
        if self._resize_edge and self._resize_start:
            g = self._resize_start
            p = e.globalPosition().toPoint()
            dx, dy = p.x() - g["pos"].x(), p.y() - g["pos"].y()
            x, y, w, h = g["geo"]
            if "l" in self._resize_edge:
                x += dx
                w -= dx
            if "r" in self._resize_edge:
                w += dx
            if "t" in self._resize_edge:
                y += dy
                h -= dy
            if "b" in self._resize_edge:
                h += dy
            if w >= self.minimumWidth() and h >= self.minimumHeight():
                self.setGeometry(x, y, w, h)
            return
        edge = self._edge_at(e.position().toPoint())
        cursors = {"l": Qt.CursorShape.SizeHorCursor, "r": Qt.CursorShape.SizeHorCursor,
                   "t": Qt.CursorShape.SizeVerCursor, "b": Qt.CursorShape.SizeVerCursor,
                   "lt": Qt.CursorShape.SizeFDiagCursor, "rb": Qt.CursorShape.SizeFDiagCursor,
                   "rt": Qt.CursorShape.SizeBDiagCursor, "lb": Qt.CursorShape.SizeBDiagCursor}
        self.setCursor(cursors.get(edge, Qt.CursorShape.ArrowCursor))

    def mousePressEvent(self, e):
        edge = self._edge_at(e.position().toPoint())
        if edge and e.button() == Qt.MouseButton.LeftButton:
            self._resize_edge = edge
            self._resize_start = {"pos": e.globalPosition().toPoint(),
                                  "geo": (self.x(), self.y(), self.width(), self.height())}

    def mouseReleaseEvent(self, e):
        self._resize_edge = None
        self._resize_start = None

    def mouseDoubleClickEvent(self, e):
        self.pick_files()

    # ---------- 数据
    def logline(self, s):
        from datetime import datetime
        self.log.appendPlainText(f"[{datetime.now():%H:%M:%S}] {s}")

    def clear_list(self):
        self.list.clear()
        self.list.addItem(self._placeholder)

    def add_paths(self, paths):
        files = []
        for p in paths:
            pth = Path(p)
            if pth.is_dir():
                files += [f for f in pth.rglob("*")
                          if f.is_file() and (f.suffix.lower() in IMAGE_EXT or f.suffix.lower() == ".exe")]
            elif pth.is_file() and (pth.suffix.lower() in IMAGE_EXT or pth.suffix.lower() == ".exe"):
                files.append(pth)
        if not files:
            self.logline("没找到可用文件（支持图片与 exe）。")
            return
        for f in files:
            it = QListWidgetItem(f.name)
            if f.suffix.lower() == ".exe":
                it.setIcon(QIcon(str(f)))
            else:
                pm = QPixmap(str(f))
                if not pm.isNull():
                    it.setIcon(QIcon(pm.scaled(38, 38, Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                                               Qt.TransformationMode.SmoothTransformation)))
            it.setData(Qt.ItemDataRole.UserRole, str(f))
            it.setToolTip(str(f))
            self.list.addItem(it)
        if self._placeholder and self.list.row(self._placeholder) >= 0:
            self.list.takeItem(self.list.row(self._placeholder))
        self.logline(f"加入 {len(files)} 项。")

    def items(self):
        out = []
        for i in range(self.list.count()):
            p = self.list.item(i).data(Qt.ItemDataRole.UserRole)
            if p:
                out.append(Path(p))
        return out

    def radius(self):
        t = self.cmb_radius.currentText()
        if t.startswith("0"):
            return 0.0
        return float(t.split("（")[0].replace("%", "")) / 100.0

    # ---------- 处理
    def run_export(self):
        files = self.items()
        if not files:
            self.logline("列表是空的。")
            return
        size = int(self.cmb_size.currentText())
        r = self.radius()
        ok = 0
        for f in files:
            try:
                if f.suffix.lower() == ".exe":
                    im = icon_for_exe(f)
                    if im is None:
                        self.logline(f"跳过（取不到图标）：{f.name}")
                        continue
                    side = min(im.size)
                    im = im.crop(((im.width - side) // 2, (im.height - side) // 2,
                                  (im.width - side) // 2 + side, (im.height - side) // 2 + side))
                    im = im.resize((size, size), Image.LANCZOS)
                    out = Image.new("RGBA", (size, size), (0, 0, 0, 0))
                    out.paste(im, (0, 0), _round_mask(size, r))
                else:
                    out = round_image(f, size, r)
                base = f.stem
                png = f.parent / f"{base}_rounded.png"
                out.save(png)
                msg = f"{f.name} → {png.name}"
                if self.chk_ico.isChecked():
                    ico = f.parent / f"{base}_rounded.ico"
                    save_ico(out, ico)
                    msg += f" + {ico.name}"
                self.logline(msg)
                QApplication.processEvents()
                ok += 1
            except Exception as e:
                self.logline(f"失败 {f.name}: {e}")
        self.logline(f"完成 {ok}/{len(files)} 个。")
        if self.chk_reload.isChecked() and ok:
            self.run_pack(silent=True)

    def build_map(self):
        if self._exe_map is None:
            self.logline("解析开始菜单/桌面快捷方式…")
            QApplication.processEvents()
            self._exe_map = exe_map()
        return self._exe_map

    def open_picker(self, mode="exe"):
        """选择已安装程序：默认直接替换它的 exe 图标；mode='seelen' 时写图标包"""
        files = self.items()
        imgs = [f.parent / f"{f.stem}_rounded.png" for f in files]
        imgs = [p for p in imgs if p.exists()]
        if not imgs:
            imgs = [f for f in files if f.suffix.lower() in IMAGE_EXT]
        if not imgs:
            self.logline("先拖入图片并点「裁切圆角」生成圆角图，再来选程序。")
            return
        emap = self.build_map()
        uniq = {}
        for name, path in emap.items():
            if "卸载" in name or "uninstall" in path.lower() or "unins" in path.lower():
                continue
            if path.lower().startswith("c:\\windows"):
                continue
            uniq.setdefault(path, name)
        apps = sorted(((Path(p).stem, p) for p in uniq), key=lambda x: x[0].lower())
        self.logline(f"可选程序 {len(apps)} 个。")

        dlg = AppPicker(apps, imgs, preselect=imgs[0].stem.replace("_rounded", ""),
                        parent=self, mode=mode)
        if dlg.exec() != QDialog.DialogCode.Accepted or not dlg.chosen:
            self.logline("已取消。")
            return

        src = Path(dlg.picked_image)
        if dlg.mode == "seelen":
            if not SEELEN_PACK.exists():
                self.logline(f"图标包目录不存在：{SEELEN_PACK}")
                return
            safe = "".join(c if c.isalnum() or c in "-_" else "_" for c in src.stem.replace("_rounded", "")).lower()
            safe = safe or "icon"
            dst = SEELEN_PACK / f"{safe}.png"
            shutil.copyfile(src, dst)
            entries = [(p, dst.name) for p in dlg.chosen]
            n = ensure_metadata(SEELEN_PACK, entries)
            self.logline(f"写入图标包 {n} 条：{', '.join(Path(p).stem for p in dlg.chosen)} → {dst.name}")
            self.do_reload()
            return

        # ---- 直接把图标写进 exe
        r = self.radius()
        tmp_ico = Path(os.environ.get("TEMP", ".")) / "_ifg_replace.ico"
        try:
            base = round_image(src, 256, r)
            save_ico(base, tmp_ico)
        except Exception as e:
            self.logline(f"生成 ICO 失败：{e}")
            return
        ok = 0
        closed = []
        for p in dlg.chosen:
            ep = Path(p)
            try:
                running = procs_of(ep.name)
                if running:
                    ans = QMessageBox.question(
                        self, "程序正在运行",
                        f"{ep.name} 还有 {len(running)} 个进程在跑，图标写不进去。\n"
                        f"要现在关掉它再替换吗？（关闭后不会自动启动，你手动再开即可）",
                        QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                        QMessageBox.StandardButton.Yes)
                    if ans != QMessageBox.StandardButton.Yes:
                        self.logline(f"跳过 {ep.name}（正在运行）")
                        continue
                    kill_procs(ep.name)
                    closed.append(ep.name)
                    self.logline(f"已关闭 {ep.name}，稍候重试")
                    QApplication.processEvents()
                    import time as _t
                    for _ in range(20):
                        if not procs_of(ep.name):
                            break
                        _t.sleep(0.25)
                self.logline("替换中 … " + ep.name)
                QApplication.processEvents()
                try:
                    self.logline(replace_exe_icon(ep, tmp_ico))
                except OSError as e:
                    if "写入图标资源失败" in str(e) and procs_of(ep.name):
                        kill_procs(ep.name)
                        closed.append(ep.name)
                        import time as _t
                        _t.sleep(1.2)
                        self.logline(f"文件仍被占用，已强制关闭 {ep.name} 后重试")
                        self.logline(replace_exe_icon(ep, tmp_ico))
                    else:
                        raise
                ok += 1
            except Exception as e:
                self.logline(f"失败 {ep.name}：{e}")
            QApplication.processEvents()
        tmp_ico.unlink(missing_ok=True)
        if ok:
            self.logline(refresh_icon_cache([p for p in dlg.chosen]))
            # 快捷方式若单独指定了 .ico，exe 换完桌面也不会变，这里主动揪出来
            try:
                chosen = {str(Path(p)).lower() for p in dlg.chosen}
                bad = []
                for lnk, target, icon in lnk_infos():
                    if target.lower() not in chosen:
                        continue
                    icopath = icon.rsplit(",", 1)[0].strip().strip('"')
                    if icopath and icopath.lower() != target.lower() and Path(icopath).suffix.lower() in (".ico", ".png"):
                        bad.append((lnk, icopath))
                if bad:
                    names = "、".join(Path(b[0]).name for b in bad)
                    self.logline(f"{names} 自己另指定了图标文件，exe 换了桌面也不会变。")
                    ans = QMessageBox.question(
                        self, "桌面快捷方式没跟着变",
                        f"{names} 的图标被单独指向了 {Path(bad[0][1]).name}，"
                        "所以换 exe 图标它不会变。\n要不要把这些快捷方式改成跟随程序自身图标？",
                        QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                        QMessageBox.StandardButton.Yes)
                    if ans == QMessageBox.StandardButton.Yes:
                        for lnk, _ in bad:
                            set_lnk_icon(lnk, ",0")
                        self.logline(f"已把 {len(bad)} 个快捷方式改回跟随程序图标。")
                        refresh_icon_cache([b[0] for b in bad])
            except Exception as e:
                self.logline(f"检查桌面快捷方式时出错：{e}")
            if closed:
                self.logline(f"已结束的进程：{', '.join(sorted(set(closed)))}（需要时手动重新打开）")
            self.logline(f"完成 {ok}/{len(dlg.chosen)} 个程序图标。想还原就把同名 *.bak-icon 改回去覆盖。")
            # Seelen 桌面/任务栏图标是它自己渲染并缓存的，exe 换了还得让它重载才看得到新图标
            if self.chk_reload.isChecked():
                self.logline("桌面由 Seelen 渲染，顺手重载一次 Seelen 让它重读 exe 图标…")
                self.do_reload()
                self.logline("若桌面还是旧的：右键桌面→刷新，或按 F5 再等几秒。")
        else:
            self.logline("一个都没替换成功。程序在运行的话先退出它再试。")

    def run_pack(self, silent=False):
        files = self.items()
        if not files:
            if not silent:
                self.logline("列表是空的。")
            return
        if not SEELEN_PACK.exists():
            self.logline(f"图标包目录不存在：{SEELEN_PACK}")
            return
        emap = self.build_map()
        entries = []
        for f in files:
            stem = f.stem
            png_src = f.parent / f"{stem}_rounded.png"
            if not png_src.exists():
                continue
            exe_path = None
            if f.suffix.lower() == ".exe":
                exe_path = str(f)
            else:
                key = stem.lower()
                for cand in (key, key.replace("_rounded", ""), key.replace("图标", "")):
                    if cand in emap:
                        exe_path = emap[cand]
                        break
                if exe_path is None and "rounded" not in key:
                    for name, path in emap.items():
                        if key and key in name:
                            exe_path = path
                            break
            if not exe_path:
                if not silent:
                    self.logline(f"未匹配到程序：{f.name}（改成程序名再试）")
                continue
            dst = SEELEN_PACK / f"{stem.replace('_rounded', '')}.png"
            shutil.copyfile(png_src, dst)
            entries.append((exe_path, dst.name))
        if not entries:
            if not silent:
                self.logline("没有可写入的条目。")
            return
        n = ensure_metadata(SEELEN_PACK, entries)
        self.logline(f"写入图标包 {n} 条：{', '.join(p for _, p in entries)}")
        self.do_reload()

    def open_macicons(self):
        """从 macosicons.com 搜图标，下载到 Pictures\\macosicons 并加入列表"""
        dlg = MacIconsDialog(parent=self)
        if dlg.exec() != QDialog.DialogCode.Accepted or not dlg.paths:
            self.logline("已取消。")
            return
        self.add_paths(dlg.paths)
        self.logline(f"已下载 {len(dlg.paths)} 个图标 → {MACI_OUT}")
        self.logline("图已进列表：要落地就点「裁切圆角」出图，要换程序图标点「替换程序图标」最省事。")

    def do_reload(self):
        self.logline("重载 Seelen…（静默执行，不弹窗口）")
        QApplication.processEvents()
        self.logline(reload_seelen())

    def pick_files(self):
        files, _ = QFileDialog.getOpenFileNames(
            self, "选择图片 / exe", str(Path.home() / "Pictures"),
            "图片或程序 (*.png *.jpg *.jpeg *.webp *.bmp *.gif *.tif *.tiff *.exe)")
        if files:
            self.add_paths(files)


def main():
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    ico = Path(__file__).with_name("app.ico")
    if not ico.exists():
        ico = Path(getattr(sys, "_MEIPASS", ".")) / "app.ico"
    if ico.exists():
        app.setWindowIcon(QIcon(str(ico)))

    args = [a for a in sys.argv[1:] if Path(a).exists()]
    w = Win()
    if args:                       # 拖到 exe 上：静默处理完直接退出
        w.add_paths(args)
        w.run_export()
        return
    w.move(360, 200)
    w.refresh_backdrop()           # 显示前先抓干净的背景，避免闪一下
    w.show()
    app.exec()


if __name__ == "__main__":
    main()


