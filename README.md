# Forza Horizon Livery Inspector

[中文](#中文) | [English](#english)

## 中文

这是一个非官方、完全本地、只读的 Forza Horizon 4/5/6 涂装（Livery）与
贴花组（LayerGroup）检查器。它读取用户明确选择的本地存档文件，按投影面导出
可移植 JSON，并提供不接触游戏进程的预览 GUI。

### 边界

- 只读取本地 `Livery` 和 `LayerGroup` 资源，不修改存档、游戏文件或运行中进程。
- 不联网，不上传文件，不访问任何线上服务。
- 只在用户选择的输出目录写入 JSON；预览缓存位于程序同级目录并可在 GUI 中清理。
- 不包含调校解析、存档写回、解锁、内存操作、数据库导出或原始数据流导出功能。
- 仓库不包含玩家存档、涂装成品、缩略图或其他用户生成内容。

导出的设计数据可能仍受原作者权利、平台条款或其他规则约束。工具保留它能够
观察到的创作者名称、XUID、原始锁定状态和内容哈希，但这些字段不是版权归属判定，
也不授予复制、发布或再利用权利。请勿删除来源信息，并仅处理你有权使用的内容。

### 安装与运行

需要 Python 3.11 或更高版本：

```powershell
python -m pip install -e .
python fh_livery_inspector_gui.py
```

GUI 可自动扫描常见的 `C:\XboxGames\GameSave\pgs`、`C:\XboxGame\GameSave`
以及 Microsoft Store / Steam 用户数据位置，也可以手动选择目录。

CLI：

```powershell
fh-livery-inspector scan "C:\XboxGames\GameSave\pgs"
fh-livery-inspector livery <Livery目录或.C_livery文件> -o <输出目录>
fh-livery-inspector layergroup <LayerGroup目录或.C_group文件> -o <输出目录>
```

### 输出结构

涂装按游戏投影面导出。FH4/FH5 使用 6 个面；FH6 最多使用 11 个面。空面会记录
在清单中但不会生成空 JSON。每个源图层始终对应一个输出图层；`data[5]` 使用
游戏内存的 skew 方向，内置预览器会在绘制时转换为显示坐标方向。超过默认
3,000 层的面会按原始顺序拆分。

```text
Livery_<id>_<time>/
|-- manifest.json
|-- provenance.json
`-- surfaces/
    |-- 00_front.json
    |-- 01_back.json
    `-- 03_left_part01.json
```

贴花组输出 `manifest.json`、`provenance.json` 和 `layergroup.json`。每个分面或
贴花组 JSON 内也嵌入最小来源信息，因此单独移动文件不会自然丢失来源。

这些坐标是投影面局部的、未裁剪的二维几何；完整车辆外观仍需要对应车型网格的
裁剪蒙版。JSON 的 `shapes` 数组在格式上兼容独立第三方项目 fh-painter，但本项目
不捆绑、不调用也不维护该项目。

### 构建 Windows EXE

```powershell
python -m pip install -r requirements-build.txt
.\tools\build_windows_exe.ps1
```

输出为 GUI `dist\FH-Livery-Inspector.exe` 和 CLI
`dist\FH-Livery-Inspector-CLI.exe`。仓库的 GitHub Actions 也可手动构建
Windows artifact。

许可与第三方署名见 [LICENSE](LICENSE) 和
[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。

## English

This is an unofficial, local-only, read-only inspector for Forza Horizon 4/5/6
Livery and LayerGroup save resources. It reads files explicitly selected by the
user, exports portable JSON by projection surface, and provides a preview GUI
that does not touch a running game process.

### Boundaries

- Reads only local `Livery` and `LayerGroup` resources. It does not modify saves,
  game files, or running processes.
- Performs no network requests, uploads, or online-service access.
- Writes JSON only to the chosen export directory. The GUI preview cache is next
  to the application and can be cleared from the GUI.
- Contains no tuning parser, save writer, unlock operation, memory operation,
  database extraction, or raw payload export.
- This repository contains no player saves, finished liveries, thumbnails, or
  other user-generated content.

Exported designs may remain subject to their creators' rights, platform terms,
or other rules. The tool preserves observed creator names, XUIDs, original lock
state, and content hashes where available. Those fields are not a determination
of copyright ownership and do not grant permission to copy, publish, or reuse a
design. Do not remove provenance, and process only content you are authorized to
use.

### Install and run

Python 3.11 or later is required:

```powershell
python -m pip install -e .
python fh_livery_inspector_gui.py
```

The GUI scans common `C:\XboxGames\GameSave\pgs`,
`C:\XboxGame\GameSave`, Microsoft Store, and Steam user-data locations, or a
directory can be selected manually.

CLI:

```powershell
fh-livery-inspector scan "C:\XboxGames\GameSave\pgs"
fh-livery-inspector livery <Livery-folder-or-.C_livery-file> -o <output-directory>
fh-livery-inspector layergroup <LayerGroup-folder-or-.C_group-file> -o <output-directory>
```

### Output layout

Liveries are exported by game projection surface. FH4/FH5 use six surfaces;
FH6 uses up to eleven. Empty surfaces remain listed in the manifest but do not
produce empty JSON files. Every source layer maps to exactly one output layer;
`data[5]` uses the game-memory skew direction, while the built-in preview converts
it to display coordinates while rendering. Surfaces over the default 3,000-shape
limit are split while preserving source order.

```text
Livery_<id>_<time>/
|-- manifest.json
|-- provenance.json
`-- surfaces/
    |-- 00_front.json
    |-- 01_back.json
    `-- 03_left_part01.json
```

A vinyl group produces `manifest.json`, `provenance.json`, and
`layergroup.json`. Every surface or group JSON also embeds minimal provenance,
so moving one file does not naturally strip its origin information.

Coordinates are unclipped, two-dimensional, projection-surface-local geometry.
A complete vehicle render still requires a car-specific mesh mask. The JSON
`shapes` array is format-compatible with the independent third-party fh-painter
project; this project does not bundle, invoke, or maintain fh-painter.

### Build the Windows executable

```powershell
python -m pip install -r requirements-build.txt
.\tools\build_windows_exe.ps1
```

The results are GUI `dist\FH-Livery-Inspector.exe` and CLI
`dist\FH-Livery-Inspector-CLI.exe`. The included GitHub Actions workflow can
also build Windows artifacts manually.

See [LICENSE](LICENSE) and [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) for
license and attribution details.
