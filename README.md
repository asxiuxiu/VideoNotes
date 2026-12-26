# 帧记 VideoNotes

> **每一帧精彩操作，都能一秒留下来。** 一款本地运行的跨平台视频学习笔记工具：网页课或本地视频看到关键处，按一下快捷键就能秒存「无遮挡原画截图 + 精确时间点 + 你的思考或疑问」，自动写成分类好的 Markdown 文件，随时一键跳回视频原位置。可直接放进 Obsidian 仓库使用。

## 为什么做这个东西

很多视频笔记工具喜欢在你网页右边塞一个常驻面板，或者自动帮你总结一大堆 AI 文本。帧记的思路相反：

- **平时画面绝对干净**：页面上没有任何常驻面板。只有你想记的时候按快捷键，浮框才弹出来；保存或按 Esc 后浮框消失并自动续播。
- **记疑问比自动总结更重要**：老师手速太快按了个键？一键记为「疑问」，带着截图和当时前后 30 秒字幕，攒起来一起问 AI，或者当场问。AI 的回答写回 `.md` 里，你自己手改的内容永远不会被覆盖。
- **网页视频和本地视频都能记**：B站 / YouTube 等网页视频走配套浏览器插件；本地存的教程视频继续用你的 PotPlayer（Windows）或 MPV（Windows / macOS / Linux）播放，不需要给播放器装任何插件。
- **数据完全是你的**：普通 `.md` 文件 + 每个分类包内的 `attachments/` 相对路径图片，没有专有数据库，无订阅、无月租。

## 核心功能

| 快捷键（默认，全部可自定义） | 功能 |
| --- | --- |
| `Ctrl+Alt+S` | **静默秒截**：不弹窗不暂停，原画截图和时间点直接存进笔记 |
| `Ctrl+Alt+N` | **浮框记笔记**：自动暂停并弹出置顶小窗（支持 -2s/-1s 微调重截、画箭头/方框/文字标注），写完回车自动续播 |
| `Ctrl+Alt+Q` | **浮框记疑问**：标记 `#疑问`，可当场问 AI，也可先攒起来以后批量解答 |
| `Ctrl+Alt+J` | **笔记速查**：网页里弹出本集笔记抽屉，或在桌面端打开笔记速查页；点蓝色时间戳直接跳回视频对应秒数 |

其他特性：

- **自动归包**：B站合集/多 P 课程按合集或课程名分包、单集视频按 UP 主（或标题，可在设置切换）分包、YouTube 按频道、本地视频按子文件夹分包。支持一键整理旧结构（整理前自动备份）。
- **AI 答疑不捆绑账号**：支持任意 OpenAI 兼容的视觉模型接口（Kimi、通义千问 VL、智谱 GLM-4V、OpenAI GPT、硅基流动等），API Key 只保存在你本机的系统配置目录里。
- **零 API 费用的 AI 路线**：不配任何 Key 也能把所有功能用满。在「AI 答疑中心」点「复制提示词给本地 AI 助手」，粘贴给 Kimi Code、Claude Code、Cursor 等能读写本地文件的 AI 编程助手，它会读取截图和字幕逐条解答并写回 `.md`。

## 架构组成

1. **Electron 桌面 App（主程序）**：工作台界面、5 步新手引导、无边框置顶悬浮笔记小窗、原生全局快捷键、系统托盘、原生文件夹/文件选择框，并负责拉起和关闭本地后台。支持开机自启（后台静默驻留托盘，不弹窗打扰）。
2. **Python 本地服务（`--server-only` 模式）**：只做本地存储、播放器控制（PotPlayer WM_COMMAND / MPV JSON IPC）和 AI 接口调用，监听在 `127.0.0.1`（默认端口 8765，被占用时自动尝试后续端口）。已加 Origin 校验，其他恶意网页无法跨域读取你的配置和 API Key。
3. **配套浏览器插件（项目自带，非第三方）**：只在你按快捷键时工作。软件会自动把插件文件同步到独立的系统用户目录（例如 Windows 的 `%APPDATA%\VideoNotes\extension`），你在浏览器里加载一次这个目录即可——之后移动或删除项目源码文件夹都不会弄坏已安装的插件。

---

## 从源码快速开始（推荐）

### 环境要求

- **Node.js 18+** 和 npm
- **Python 3.10+**（脚本会自动创建 `.venv` 虚拟环境并安装 Pillow 等依赖）
- **本地视频用户**：
  - Windows：已安装 PotPlayer（可选）或 MPV（可选）
  - macOS / Linux：安装 MPV（macOS: `brew install mpv`，Ubuntu/Debian: `sudo apt install mpv`）
- **网页视频用户**：Chrome / Edge / Brave 或其他 Chromium 内核浏览器（Firefox 暂不支持，因插件基于 Manifest V3 + Chrome 扩展接口编写）

### 一键安装并启动

Windows 双击或在终端运行：

```bat
scripts\setup_and_start.bat
```

macOS / Linux：

```bash
chmod +x scripts/setup_and_start.sh
./scripts/setup_and_start.sh
```

脚本会自动完成：创建 `.venv` → 安装 `requirements.txt` → 安装 npm 依赖（若 `node_modules` 缺失）→ 启动 Electron 桌面 App。

### 手动命令启动（开发者）

```bash
# 1. Python 依赖（建议放进 .venv，桌面 App 会优先使用 .venv 里的 Python）
python -m venv .venv
.venv/Scripts/python -m pip install -r requirements.txt      # Windows
# source .venv/bin/activate && pip install -r requirements.txt  # macOS / Linux

# 2. Node 依赖并启动
npm install
npm start
# 若 Electron 二进制下载失败，可运行 python scripts/ensure_electron.py 重试
```

Windows 下还可以运行 `python scripts/create_desktop_shortcut.py` 创建桌面和开始菜单快捷方式。

---

## 两种视频场景怎么用

### 场景 A：看网页视频（需加载一次自带的浏览器插件）

1. 打开帧记桌面 App，进入「新手引导与产品介绍」第 4 步（或直接看首页状态卡里的链接）。
2. 在引导里选择你的浏览器（Chrome / Edge / Brave），一键打开扩展管理页；或在地址栏手动输入 `chrome://extensions`（Edge 为 `edge://extensions`，Brave 为 `brave://extensions`）。
3. 打开「开发者模式」开关。
4. 点「加载未打包的扩展程序」，加载引导里显示的 `extension` 目录（就是 `%APPDATA%\VideoNotes\extension` 或 macOS/Linux 对应用户目录下的 `VideoNotes/extension`；点引导里的「复制路径」或「在文件管理器中定位」最方便）。
5. 回到已经开着的 B站 / YouTube 视频页按 **F5 刷新**。

注意：

- B站番剧页（`/bangumi/`）播放器结构特殊，支持普通投稿视频页（`/video/BV...`）；YouTube 普通视频页支持。插件也支持绝大多数带 HTML5 `<video>` 的网页。
- 未登录 B站 时最高只能抓到 480p 原画（B站自身限制）；登录后在清晰度设置里切到 1080p 即可抓到高清帧。插件抓的是 `<video>` 解码原画，所以**不含弹幕**。
- 软件更新后若插件文件有变化，到扩展管理页点一下 VideoNotes 卡片上的「刷新」按钮即可更新。
- 浏览器插件连接不上本地服务时会自动在 `8765~8774` 端口寻找帧记后端；点浏览器工具栏上的扩展图标也能手动查看连接状态。

### 场景 B：看本地视频（无需装任何插件）

- **PotPlayer（Windows）**：直接打开视频播放即可，帧记自动检测并联动（后台免焦点截图、暂停、跳转）。
- **MPV（跨平台）**：MPV 必须带 `--input-ipc-server` 参数启动才能被外部程序控制。双击普通图标打开的 MPV 默认没有这个参数，帧记会在设置页和引导第 3 步提供两个一键方案：
  1. **以联动模式启动 MPV**：立即拉起一个带控制接口的 MPV。
  2. **让以后打开的 MPV 都支持联动**：在你的 `mpv.conf` 中追加一行 `input-ipc-server=...`（保留原有配置），以后正常双击打开 MPV 也能联动。
- 如果换电脑看同一批本地视频：在设置里把「本地视频根目录 `video_root`」指到这台电脑的视频总目录，`.md` 里只存相对路径，就能继续跳转。

---

## AI 答疑配置说明

### 方式 1：在工具里直接问（自配视觉模型 API Key）

在「设置 → AI 答疑模型」或新手引导第 5 步：

1. 点预设按钮（Kimi / 通义千问 VL / 智谱 GLM-4V / OpenAI / 硅基流动）自动填入 Base URL 和示例模型名，也可手填任何 OpenAI 兼容地址。
2. 填入你的 API Key 和支持图片输入的模型名，点「保存并测试能否看图」验证。
3. 可展开高级项填写「你的学习背景」（例如“零基础学 Blender”或“有程序基础”），AI 解释术语时会更贴合你的基础。

> **重要提醒**：DeepSeek 官方接口（`api.deepseek.com` 的 `deepseek-chat` / `deepseek-reasoner`）目前只支持文本、不能看图，不能用作截图答疑模型。如果你用第三方聚合网关提供的视觉模型，请确认模型名支持多模态输入，并在「额外请求头」里按网关要求填 JSON 头。

### 方式 2：不花 API 钱（交给本地 AI 编程助手）

在「AI 答疑中心」点「复制提示词给本地 AI 助手」，然后打开 Kimi Code / Claude Code / Cursor 新对话直接粘贴发送。助手会用工具读取笔记目录里的截图和字幕注释，把答案填回每条疑问的 `<!-- vn-ai-start -->` / `<!-- vn-ai-end -->` 区块之间。帧记的存储引擎只认锚点块，你在 Obsidian 里手写的内容一概不动。

## 数据存在哪里

- **你的笔记与图片**：你设置的 `notes_dir` 文件夹（默认是系统文档目录下的 `VideoNotes`，或你在引导/设置里指定的 Obsidian 子目录）。
- **软件配置（含 API Key）与运行状态**：保存在系统用户目录，**不在项目仓库里**，不会随 git 提交泄露：
  - Windows：`%APPDATA%\VideoNotes\config.json`
  - macOS：`~/Library/Application Support/VideoNotes/config.json`
  - Linux：`~/.config/VideoNotes/config.json`
- **自动整理备份**：执行「一键整理现有笔记归包」产生文件移动前，会先把旧目录完整复制到上述配置目录下的 `backups/` 里。

## 跨平台支持现状（如实说明）

| 能力 | Windows | macOS | Linux |
| --- | --- | --- | --- |
| 桌面工作台 / 引导 / 设置 | Electron（已实测） | Electron | Electron |
| 全局快捷键 | Electron `globalShortcut`（已实测） | Electron `globalShortcut`（未真机验证，首次可能需辅助功能授权） | Electron `globalShortcut`（X11 下可用，Wayland 下全局热键受系统限制） |
| 悬浮笔记小窗 / 标注器 | Electron BrowserWindow（已实测） | Electron BrowserWindow | Electron BrowserWindow |
| 开机自启 | Electron 原生登录项（`--hidden` 静默驻留） | Electron 原生登录项 | `~/.config/autostart/videonotes.desktop` |
| 本地视频 | PotPlayer / MPV | MPV（JSON IPC） | MPV（JSON IPC） |
| 网页视频 | Chromium 系 MV3 扩展（Chrome 实测通过） | Chromium 系 MV3 扩展 | Chromium 系 MV3 扩展 |

**验证状态**：目前完整实测环境为 Windows 11 + PotPlayer + Chrome（B站视频 + 本地视频）。macOS / Linux 代码路径已实现并做了跨平台隔离，但尚未在真实 Mac / Linux 机器上做全链路验证，欢迎提 Issue 反馈。

## 下载成品安装包（普通用户推荐，无需装 Python / Node）

到 GitHub Releases 页面下载最新版本：**https://github.com/asxiuxiu/VideoNotes/releases/latest**

| 你的电脑 | 下载文件 |
| --- | --- |
| Windows 10 / 11（64 位） | `VideoNotes-...-win-x64.exe`（NSIS 安装包，可选安装目录并创建桌面快捷方式），或 `...-portable.exe`（免安装便携版，双击即运行） |
| macOS（Apple 芯片 M1/M2/M3/M4） | `VideoNotes-...-mac-arm64.dmg` |
| macOS（Intel 芯片） | `VideoNotes-...-mac-x64.dmg` |
| Linux（x86_64） | `VideoNotes-...-linux-x86_64.AppImage`（赋执行权限 `chmod +x` 后直接运行） |

安装包内已用 PyInstaller 打包好独立后端 `VideoNotesServer`，**目标电脑完全不需要安装 Python 或 Node.js**。

> **关于未签名提示（开源个人项目默认不购买代码签名证书）**：
> - Windows 首次运行若弹出 SmartScreen「Windows 已保护你的电脑」：点「更多信息」→「仍要运行」。
> - macOS 首次打开 `.dmg` 里的 App 若提示无法验证开发者：在「应用程序」里右键点 `VideoNotes` →「打开」；或执行一次 `xattr -cr /Applications/VideoNotes.app`。
> - 换电脑同步：笔记选你的 Obsidian 仓库子文件夹即可随 Git 同步；AI 的 API Key 每台电脑首次在设置页填一次即可（只存本机）。浏览器插件每台电脑在引导第 4 步加载一次（插件目录由安装包自动维护在系统用户目录下）。

## 自己打包安装包（开发者）

安装 Python 与 Node.js 依赖后，一条命令先打独立后端再打安装包：

```bash
python -m pip install pyinstaller pillow
python scripts/build_backend.py       # 输出到 dist/backend-bin/VideoNotesServer
npx electron-builder --win --x64 --publish never   # Windows；macOS 用 --mac，Linux 用 --linux
# 或直接 npm run dist（predist 会自动先执行 build_backend.py）
```

本仓库已配置 GitHub Actions（`.github/workflows/release.yml`）：推送形如 `v1.0.0` 的 tag 会自动在 GitHub 云端并行构建 Windows x64、macOS arm64 / x64、Linux x64 四类安装包并上传到对应 Release。

## 仓库说明

- `desktop/`：Electron 主进程、预加载桥与图标
- `ui/`：桌面工作台与悬浮小窗前端（也支持用浏览器访问 `http://127.0.0.1:8765/` 做网页预览，网页预览模式下全局快捷键和系统目录选择框不可用）
- `core/`：Python 核心逻辑（Markdown 只追加存储、分包整理、PotPlayer/MPV 控制、AI 接口、协议）
- `extension/`：配套浏览器扩展源码（运行时自动同步到系统用户目录）
- `settings_ui/`、`control_panel.py`、`core/popup_ui.py` 等：早期非 Electron 模式遗留代码，主流程不再使用，保留用于兼容。
