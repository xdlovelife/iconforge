# 图标工坊 · IconForge

给 Windows 换图标的桌面小工具：**拖图进来 → 满铺裁切真圆角 → 出多尺寸 ICO → 直接写进程序 exe**。
界面是 macOS 深色「黑苹果」毛玻璃风格（红绿灯、圆角、抓屏高斯模糊当窗口底），单文件夹 exe，处理时不弹控制台。

![主界面](screenshot-main.png)

## 下载

- 安装包（推荐）：[IconForgeSetup.exe](https://github.com/xdlovelife/iconforge/releases/latest/download/IconForgeSetup.exe)
- 免安装版：[iconforge-1.0.0-win64-portable.zip](https://github.com/xdlovelife/iconforge/releases/latest/download/iconforge-1.0.0-win64-portable.zip)
- 全部版本见 [Releases](https://github.com/xdlovelife/iconforge/releases)

## 能做什么

- **满铺不留白 + 真圆角**：先裁掉四周全透明留白，再按比例压圆角，透明底输出，四角真透明（不是画个白角盖住）
- **多尺寸 ICO**：16 / 24 / 32 / 48 / 64 / 128 / 256 一次生成
- **直接替换程序图标**：用 Win32 `UpdateResource` 把 ICO 写进目标 exe 的图标资源，原 exe 备份为 `*.bak-icon`
- **路径匹配不到也能选**：从开始菜单 + 桌面快捷方式解析出可替换的程序列表，带图标预览、搜索、按图片名自动预勾选
- **写入 Seelen UI 图标包**：生成 `metadata.yml` 条目并重载 Seelen（`slu.exe resource load icon-pack` / `slu.exe restart`）
- **从 macosicons.com 搜图**：站内匿名搜索接口，直接下载 `.icns` 里最大尺寸的 PNG 当素材

## 为什么"写进 exe 了但图标没变"（这里踩过三个坑）

1. **图标组不止一个**。微信 `Weixin.exe` 的图标实际放在**字符串名 + 中文语言**的组 `IDI_ICON1 / 2052` 里，只改最小数字组 `1 / 0` 会「校验通过但显示不变」。本工具会枚举全部图标组，写最小数字组 + 所有字符串组，并在写完后逐个读回校验条目数。
2. **桌面被重定向**。桌面在 `D:\Desktop` 时，只扫 `%USERPROFILE%\Desktop` 的刷新通知等于没发。本工具从注册表 `User Shell Folders` 读真实桌面目录（外加公共桌面）。
3. **快捷方式自己另指定了图标**。`xxx.lnk` 的 IconLocation 若指向某个 `.ico`，优先级高于 exe，换 exe 永远不会变。本工具会检测出来并提示「要不要改回跟随程序图标」。

## 安装（推荐）

下载 `IconForgeSetup.exe`（约 90MB，单文件安装包）双击运行：

- 选安装位置（默认 `%LOCALAPPDATA%\Programs\IconForge`）
- 自动创建桌面 / 开始菜单快捷方式，并登记到「设置 → 应用 → 已安装的应用」
- 已安装时窗口里会直接出现「卸载」，卸载会清掉目录、快捷方式和注册表项

也可以用免安装版：解压 `图标工坊-win64.zip`，双击 `图标工坊.exe`。

## 使用

1. 双击 `图标工坊.exe`
2. 选圆角比例（默认 22.5% Mac 标准）与尺寸
3. 把图片 / 文件夹 / exe 拖到左侧，或点「从 macOSicons 找图标」
4. 二选一：
   - **裁切圆角 → 输出到原目录**：只出 PNG/ICO，不动程序
   - **替换程序图标（选择程序）**：勾选目标程序后直接写进 exe（程序在运行会先问你是否关掉它）

还原：把同目录下的 `xxx.exe.bak-icon` 改回 `xxx.exe` 覆盖即可。

## 从源码运行 / 打包

```powershell
python -m pip install PyQt6 Pillow pyinstaller
python iconforge.py
```

打包成单文件夹 exe（不弹控制台，图标用 `app.ico`）：

```powershell
python -m PyInstaller --noconfirm --clean --onedir --windowed `
  --icon app.ico --name 图标工坊 --add-data "app.ico;." iconforge.py
```

> 打包前先 `Remove-Item Env:HTTP_PROXY, Env:HTTPS_PROXY`，否则 PyInstaller 可能报代理相关的 SSL 错误；
> 覆盖已安装目录前要先把正在运行的旧 exe 结束掉。

打包安装程序（`installer.py`，把上面 `dist\图标工坊` 整个目录当 payload 塞进去，单文件 windowed）：

```powershell
python -m PyInstaller --noconfirm --clean --onefile --windowed `
  --icon app.ico --name IconForgeSetup `
  --add-data "app.png;." --add-data "app.ico;." `
  --add-data "dist\图标工坊;payload" installer.py
```

## 环境

- Windows 10 / 11（用到 `UpdateResource`、`SHChangeNotify`、`PrivateExtractIcons`）
- Python 3.11+（实测 3.13）、PyQt6、Pillow
- 可选：Seelen UI 2.x（写入图标包功能）；Clash 之类系统代理（macosicons 搜索需要）

## 已知限制

- 替换图标需要目标程序未运行（本工具会提示并可选自动关闭）
- macosicons 用的是站点前端匿名接口，可能变动；官方 API 需要 `x-api-key`（免费 50 次/月），可放在 `%APPDATA%\图标工坊\macosicons.json` 的 `api_key`
- 有数字签名的程序改完图标签名会失效，系统可能提示"未知发布者"

## 许可

个人自用工具，随意取用。
