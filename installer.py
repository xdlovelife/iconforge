# -*- coding: utf-8 -*-
"""图标工坊 IconForge 安装程序（黑苹果毛玻璃自绘 UI）"""
import ctypes
import io
import os
import shutil
import subprocess
import sys
import winreg
from pathlib import Path

from PIL import Image, ImageEnhance, ImageFilter
from PyQt6.QtCore import QBuffer, QByteArray, QIODevice, QObject, QRect, QThread, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QFont, QIcon, QPainter, QPixmap
from PyQt6.QtWidgets import (QApplication, QFileDialog, QHBoxLayout, QLabel, QLineEdit,
                             QProgressBar, QPushButton, QVBoxLayout, QWidget)

APP_TITLE = "图标工坊 IconForge"
APP_VER = "1.0"
EXE_NAME = "图标工坊.exe"
REG_KEY = r"Software\Microsoft\Windows\CurrentVersion\Uninstall\IconForge"
CREATE_NO_WINDOW = 0x08000000


def res_path(rel: str) -> Path:
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    return Path(base) / rel


def default_dir() -> Path:
    lad = os.environ.get("LOCALAPPDATA") or str(Path.home())
    return Path(lad) / "Programs" / "IconForge"


def _decode(raw: bytes) -> str:
    for enc in ("utf-8", "gbk", "cp936", "mbcs"):
        try:
            return raw.decode(enc)
        except Exception:
            continue
    return raw.decode("utf-8", "replace")


def run_hidden(args):
    si = subprocess.STARTUPINFO()
    si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    si.wShowWindow = subprocess.SW_HIDE
    p = subprocess.run(args, capture_output=True, timeout=300,
                       startupinfo=si, creationflags=CREATE_NO_WINDOW)
    return p.returncode, _decode(p.stdout or b""), _decode(p.stderr or b"")


def self_blur_backdrop(rect: QRect, radius: int = 26, darken: float = 0.55,
                       painter_win=None):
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


def sh_notify(paths=()):
    try:
        SHCNE_ASSOCCHANGED = 0x08000000
        SHCNF_IDLIST = 0x0000
        ctypes.windll.shell32.SHChangeNotify(SHCNE_ASSOCCHANGED, SHCNF_IDLIST, None, None)
    except Exception:
        pass


def installed_exe() -> Path | None:
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, REG_KEY) as k:
            loc, _ = winreg.QueryValueEx(k, "InstallLocation")
        p = Path(loc) / EXE_NAME
        return p if p.exists() else None
    except Exception:
        return None


def make_shortcut(lnk: Path, target: Path):
    ps = (
        "$s=(New-Object -ComObject WScript.Shell).CreateShortcut('%s');"
        "$s.TargetPath='%s';$s.WorkingDirectory='%s';$s.IconLocation='%s';$s.Save()"
        % (str(lnk), str(target), str(target.parent), str(target))
    )
    run_hidden(["powershell", "-NoProfile", "-NonInteractive", "-Command", ps])


def desktop_dir() -> Path:
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                            r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders") as k:
            v, _ = winreg.QueryValueEx(k, "Desktop")
        return Path(os.path.expandvars(v))
    except Exception:
        return Path.home() / "Desktop"


def start_menu_dir() -> Path:
    return Path(os.environ["APPDATA"]) / "Microsoft" / "Windows" / "Start Menu" / "Programs"


def hook_seelen_icon(exe: Path) -> str:
    """Seelen UI 的 dock 不会自己读 exe 图标（会显示成系统空白图标），
    往它的图标包里写一条显式映射；没装 Seelen 就什么都不做。"""
    try:
        pack = Path(os.environ["APPDATA"]) / "com.seelen.seelen-ui" / "iconpacks" / "macos-squircle"
        meta = pack / "metadata.yml"
        if not meta.exists():
            return ""
        src = res_path("app.png")
        if not src.exists():
            return ""
        shutil.copy2(src, pack / "iconforge.png")
        lines = meta.read_text(encoding="utf-8").splitlines()
        if not any(l.strip().startswith("entries:") for l in lines):
            lines.insert(0, "entries:")
        key = str(exe).lower()
        hit = None
        for i, ln in enumerate(lines):
            if ln.strip().startswith("path:") and ln.split(":", 1)[1].strip().strip("'\"").lower() == key:
                hit = i
                break
        if hit is not None:
            for j in range(hit, min(hit + 4, len(lines))):
                if lines[j].strip().startswith("base:"):
                    lines[j] = "      base: iconforge.png"
                    break
        else:
            lines += ["  - type: unique",
                      f"    path: '{exe}'",
                      "    icon:",
                      "      base: iconforge.png",
                      "      mask: null"]
        meta.write_text("\n".join(lines) + "\n", encoding="utf-8")
        slu = Path(os.environ.get("LOCALAPPDATA", "")) / "Microsoft/WindowsApps"
        for c in slu.glob("Seelen.SeelenUI_*"):
            exe_slu = c / "slu.exe"
            if exe_slu.exists():
                run_hidden([str(exe_slu), "restart"])
                break
        return "已写入 Seelen 图标包"
    except Exception as e:
        return "Seelen 图标包写入跳过（%s）" % e


UNINSTALL_PS1 = r'''# 图标工坊 IconForge 卸载脚本（由安装程序生成，请勿手改）
$ErrorActionPreference = 'SilentlyContinue'
$dir = Split-Path -Parent $MyInvocation.MyCommand.Path
$name = '图标工坊'
Get-Process -Name '图标工坊' | Stop-Process -Force
$shell = New-Object -ComObject WScript.Shell
foreach ($lnk in @(
    (Join-Path ([Environment]::GetFolderPath('Desktop')) "$name.lnk"),
    (Join-Path ([Environment]::GetFolderPath('Programs')) "$name.lnk"),
    (Join-Path ([Environment]::GetFolderPath('Programs')) "卸载 $name.lnk")
)) { if (Test-Path -LiteralPath $lnk) { Remove-Item -LiteralPath $lnk -Force } }
Remove-Item -Path 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\IconForge' -Recurse -Force
Start-Sleep -Milliseconds 400
Set-Location $env:TEMP
Remove-Item -LiteralPath $dir -Recurse -Force
'''


class Worker(QObject):
    progress = pyqtSignal(int, str)
    done = pyqtSignal(bool, str)

    def __init__(self, target: Path, desktop_lnk: bool, menu_lnk: bool):
        super().__init__()
        self.target = target
        self.desktop_lnk = desktop_lnk
        self.menu_lnk = menu_lnk

    def run(self):
        try:
            self.progress.emit(3, "检查正在运行的程序…")
            run_hidden(["powershell", "-NoProfile", "-NonInteractive", "-Command",
                        "Get-Process -Name '图标工坊' -ErrorAction SilentlyContinue | Stop-Process -Force"])
            src = res_path("payload")
            if not src.exists():
                self.done.emit(False, "安装包内容缺失（payload 未打包）")
                return

            files = [p for p in src.rglob("*")]
            total = max(1, len(files))
            self.target.mkdir(parents=True, exist_ok=True)
            for i, f in enumerate(files, 1):
                rel = f.relative_to(src)
                dst = self.target / rel
                if f.is_dir():
                    dst.mkdir(parents=True, exist_ok=True)
                else:
                    dst.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(f, dst)
                    if str(rel).lower().endswith(".exe") or i % 6 == 0:
                        pct = 5 + int(i * 78 / total)
                        self.progress.emit(pct, f"写入 {rel}")
            self.progress.emit(85, "写入卸载程序…")
            (self.target / "uninstall.ps1").write_text(UNINSTALL_PS1, encoding="utf-8-sig")

            exe = self.target / EXE_NAME
            self.progress.emit(89, "创建快捷方式…")
            if self.desktop_lnk:
                make_shortcut(desktop_dir() / "图标工坊.lnk", exe)
            if self.menu_lnk:
                make_shortcut(start_menu_dir() / "图标工坊.lnk", exe)
                make_shortcut(start_menu_dir() / "卸载 图标工坊.lnk", self.target / "uninstall.ps1")

            self.progress.emit(92, "适配 Seelen 桌面 dock 图标…")
            hook_seelen_icon(exe)

            self.progress.emit(94, "登记到「应用和功能」…")
            with winreg.CreateKey(winreg.HKEY_CURRENT_USER, REG_KEY) as k:
                size = sum(f.stat().st_size for f in self.target.rglob("*") if f.is_file()) // 1024
                vals = {
                    "DisplayName": APP_TITLE,
                    "DisplayVersion": APP_VER,
                    "Publisher": "xdlovelife",
                    "DisplayIcon": str(exe),
                    "InstallLocation": str(self.target),
                    "UninstallString": 'powershell -NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File "%s"'
                                       % (self.target / "uninstall.ps1"),
                    "NoModify": 1,
                    "NoRepair": 1,
                    "EstimatedSize": size,
                }
                for name, v in vals.items():
                    if isinstance(v, int):
                        winreg.SetValueEx(k, name, 0, winreg.REG_DWORD, v)
                    else:
                        winreg.SetValueEx(k, name, 0, winreg.REG_SZ, v)
            sh_notify()
            self.progress.emit(100, "安装完成")
            self.done.emit(True, str(exe))
        except Exception as e:
            self.done.emit(False, "安装失败：%s" % e)


class InstallerWin(QWidget):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("图标工坊 安装程序")
        self.setWindowFlags(Qt.WindowType.FramelessWindowHint | Qt.WindowType.Window)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.resize(600, 386)
        self.setWindowIcon(QIcon(str(res_path("app.ico"))))
        self._bg = None
        self.drag_from = None
        self.thread = None
        self.worker = None
        self.target_exe = None

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        lay.addWidget(self._titlebar())

        body = QWidget()
        body.setObjectName("body")
        lay.addWidget(body, 1)
        b = QVBoxLayout(body)
        b.setContentsMargins(26, 8, 26, 22)
        b.setSpacing(12)

        head = QHBoxLayout()
        head.setSpacing(14)
        ic = QLabel()
        pm = QPixmap(str(res_path("app.png")))
        if not pm.isNull():
            ic.setPixmap(pm.scaled(64, 64, Qt.AspectRatioMode.KeepAspectRatio,
                                   Qt.TransformationMode.SmoothTransformation))
        head.addWidget(ic)
        col = QVBoxLayout()
        col.setSpacing(3)
        t = QLabel(APP_TITLE)
        t.setObjectName("h1")
        col.addWidget(t)
        sub = QLabel("把图标裁成真圆角、生成 ICO、直接替换程序与快捷方式图标")
        sub.setObjectName("dim")
        col.addWidget(sub)
        head.addLayout(col, 1)
        b.addLayout(head)

        b.addWidget(self._sep())

        row = QHBoxLayout()
        row.setSpacing(8)
        lbl = QLabel("安装位置")
        lbl.setObjectName("dim")
        row.addWidget(lbl)
        self.path = QLineEdit(str(default_dir()))
        self.path.setReadOnly(False)
        row.addWidget(self.path, 1)
        btn = QPushButton("浏览")
        btn.clicked.connect(self.pick_dir)
        row.addWidget(btn)
        b.addLayout(row)

        self.bar = QProgressBar()
        self.bar.setTextVisible(False)
        self.bar.setFixedHeight(6)
        self.bar.setRange(0, 100)
        self.bar.setValue(0)
        b.addWidget(self.bar)

        self.log = QLabel("点「安装」，文件会装到上面的位置，并自动建桌面和开始菜单快捷方式。")
        self.log.setObjectName("dim")
        self.log.setWordWrap(True)
        self.log.setMinimumHeight(46)
        self.log.setAlignment(Qt.AlignmentFlag.AlignTop)
        b.addWidget(self.log, 1)

        foot = QHBoxLayout()
        foot.setSpacing(10)
        self.un_btn = QPushButton("卸载")
        self.un_btn.clicked.connect(self.do_uninstall)
        foot.addWidget(self.un_btn)
        foot.addStretch(1)
        self.run_btn = QPushButton("启动图标工坊")
        self.run_btn.setObjectName("primary")
        self.run_btn.clicked.connect(self.launch)
        self.run_btn.hide()
        foot.addWidget(self.run_btn)
        self.go = QPushButton("安装")
        self.go.setObjectName("primary")
        self.go.setMinimumWidth(110)
        self.go.clicked.connect(self.start)
        foot.addWidget(self.go)
        self.cancel = QPushButton("关闭")
        self.cancel.clicked.connect(self.close)
        foot.addWidget(self.cancel)
        b.addLayout(foot)

        self.setStyleSheet(STYLE)
        self.sync_state()

    # ---------------------------------------------------------------- UI
    def _titlebar(self):
        bar = QWidget()
        bar.setFixedHeight(40)
        h = QHBoxLayout(bar)
        h.setContentsMargins(14, 0, 14, 0)
        h.setSpacing(8)
        for color, tip, slot in (("#ff5f57", "关闭", self.close),):
            p = QPushButton()
            p.setFixedSize(12, 12)
            p.setCursor(Qt.CursorShape.PointingHandCursor)
            p.setToolTip(tip)
            p.setStyleSheet("QPushButton{background:%s;border:none;border-radius:6px;}"
                            "QPushButton:hover{background:%s;}" % (color, color))
            p.clicked.connect(slot)
            h.addWidget(p)
        h.addStretch(1)
        title = QLabel("图标工坊 安装程序")
        title.setStyleSheet("color:#c9c9d1;font-size:13px;font-weight:600;background:transparent;")
        h.addWidget(title)
        h.addStretch(1)
        holder = QWidget()
        holder.setFixedWidth(12)
        h.addWidget(holder)
        self._titlebar_widget = bar
        return bar

    def _sep(self):
        s = QWidget()
        s.setFixedHeight(1)
        s.setStyleSheet("background:rgba(255,255,255,0.08);")
        return s

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self.drag_from = e.globalPosition().toPoint() - self.frameGeometry().topLeft()

    def mouseMoveEvent(self, e):
        if self.drag_from is not None and (e.buttons() & Qt.MouseButton.LeftButton):
            self.move(e.globalPosition().toPoint() - self.drag_from)

    def mouseReleaseEvent(self, e):
        self.drag_from = None

    def paintEvent(self, e):
        if self._bg is None:
            self._bg = self_blur_backdrop(self.frameGeometry(), 30, 0.5, self)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        rect = self.rect().adjusted(1, 1, -1, -1)
        if self._bg is not None:
            rgn = QRect(0, 0, rect.width(), rect.height())
            p.save()
            path_pm = self._bg.copy(rgn)
            p.setClipRect(rect)
            p.drawPixmap(rect, path_pm)
            p.restore()
        p.setBrush(QColor(16, 16, 20, 205))
        p.setPen(QColor(255, 255, 255, 28))
        p.drawRoundedRect(rect, 16, 16)
        round_region(int(self.winId()), self.width(), self.height(), 34)

    def showEvent(self, e):
        super().showEvent(e)
        self._bg = None
        self.update()

    def moveEvent(self, e):
        super().moveEvent(e)
        self._bg = None
        round_region(int(self.winId()), self.width(), self.height(), 34)

    # ---------------------------------------------------------------- 动作
    def sync_state(self):
        ex = installed_exe()
        self.un_btn.setVisible(bool(ex))
        if ex:
            self.log.setText("检测到已安装：%s\n可以直接「安装」覆盖升级，或用「卸载」清理。" % ex)
            self.path.setText(str(ex.parent))

    def pick_dir(self):
        d = QFileDialog.getExistingDirectory(self, "选择安装目录", str(Path(self.path.text())))
        if d:
            self.path.setText(d)

    def start(self):
        target = Path(self.path.text().strip() or default_dir())
        self.go.setEnabled(False)
        self.run_btn.hide()
        self.bar.setValue(0)
        self.log.setText("准备安装…")
        self.thread = QThread(self)
        self.worker = Worker(target, True, True)
        self.worker.moveToThread(self.thread)
        self.thread.started.connect(self.worker.run)
        self.worker.progress.connect(self.on_progress)
        self.worker.done.connect(self.on_done)
        self.thread.start()

    def on_progress(self, pct, msg):
        self.bar.setValue(pct)
        self.log.setText(msg)

    def on_done(self, ok, info):
        self.bar.setValue(100 if ok else 0)
        self.go.setEnabled(True)
        self.thread.quit()
        self.thread.wait(2000)
        if ok:
            self.target_exe = Path(info)
            self.log.setText("安装完成 ✓\n%s\n桌面和开始菜单都能找到「图标工坊」。" % info)
            self.run_btn.show()
            self.un_btn.show()
            self.go.hide()
        else:
            self.log.setText(info)

    def launch(self):
        if self.target_exe and Path(self.target_exe).exists():
            subprocess.Popen([str(self.target_exe)], cwd=str(Path(self.target_exe).parent),
                             creationflags=CREATE_NO_WINDOW)

    def do_uninstall(self):
        ps = Path(self.path.text()) / "uninstall.ps1"
        if ps.exists():
            subprocess.Popen(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass",
                              "-WindowStyle", "Hidden", "-File", str(ps)],
                             creationflags=CREATE_NO_WINDOW)
            self.log.setText("已开始卸载，几秒后目录会被删除。")
            self.un_btn.hide()
            self.run_btn.hide()
        else:
            self.log.setText("没找到卸载脚本，可能没有安装在这里。")


STYLE = """
QWidget { color:#e6e6ec; font-family:"Microsoft YaHei UI","Segoe UI"; font-size:13px; background:transparent; }
QLabel#h1 { font-size:20px; font-weight:700; color:#f6f6fa; }
QLabel#dim { color:#9a9aa6; font-size:12px; }
QLineEdit { background: rgba(255,255,255,0.07); border:1px solid rgba(255,255,255,0.10);
            border-radius:10px; padding:8px 10px; color:#f0f0f5; }
QLineEdit:focus { border-color:#0a84ff; }
QPushButton { background: rgba(255,255,255,0.08); border:1px solid rgba(255,255,255,0.10);
              border-radius:11px; padding:8px 18px; color:#eaeaf0; }
QPushButton:hover { background: rgba(255,255,255,0.15); }
QPushButton:disabled { color:#77777f; }
QPushButton#primary { background:#0a84ff; border-color:#0a84ff; color:#fff; font-weight:600; }
QPushButton#primary:hover { background:#2f97ff; }
QProgressBar { background: rgba(255,255,255,0.09); border:none; border-radius:3px; }
QProgressBar::chunk { background:#0a84ff; border-radius:3px; }
"""


def main():
    app = QApplication(sys.argv)
    app.setApplicationName("IconForge Setup")
    f = QFont("Microsoft YaHei UI", 9)
    app.setFont(f)
    w = InstallerWin()
    w.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
