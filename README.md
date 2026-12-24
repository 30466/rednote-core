# rednote-core

用小红书号、昵称或主页链接导出笔记清单，筛选后再下载普通图片、视频和实况照片。第一阶段只写 JSON 和 CSV，第二阶段按笔记逐篇下载。也可以直接下载一篇已知完整链接的笔记。

[English](README_EN.md) · [项目 Skill](.agents/skills/rednote-core/SKILL.md) · [测试记录](TODO.md)

## 在项目中使用 Skill

仓库自带 [`.agents/skills/rednote-core/SKILL.md`](.agents/skills/rednote-core/SKILL.md)。在 Codex 中打开本仓库作为工作目录，在对话里用 `$rednote-core` 指定技能。它随仓库分发，无需复制到个人技能目录。如果客户端没有列出该技能，可以直接让 Agent 阅读这个文件，按里面的步骤操作。

可以分两次发送下面的请求。第一次拿到清单后，先核对账号、数量和详情完成情况。

> $rednote-core 先检查浏览器环境，用小红书号 819540154 导出全部笔记详情。告诉我成功和失败数量，先不要下载。

> $rednote-core 用刚才那份 JSON，筛出 2026 年 3 月正文或标签含“旅行”的笔记，只下载视频和封面，逐篇处理。最后告诉我文件位置和失败项。

也可以直接在终端使用下列命令。所有命令都在仓库根目录执行。

## 安装与检查浏览器

准备 Python 3.12+、[uv](https://docs.astral.sh/uv/) 和可显示窗口的桌面环境。Playwright 控制库随项目依赖安装，浏览器可执行文件单独检查。

```bash
uv sync
uv run python -m playwright --version
uv run python source/core/browser_runtime.py
```

自检会用临时配置打开一个显示 `Browser OK` 的窗口，然后自动关闭。终端的“配套 Chromium”是预期路径，“已启动”才是实际选择。看到 `Browser OK` 和版本号就可以登录。自检不访问小红书，也不读取登录信息。

自检、登录、采集、下载共用三个启动步骤。

1. 查找并启动当前 Playwright 配套的完整 Chromium 二进制文件，名称可能是 Google Chrome for Testing。
2. 配套文件缺失或启动失败时，按修订号从高到低尝试同一缓存里的其他完整 Chromium。仅有 headless shell 无法打开可见窗口。
3. 缓存不可用时，最后尝试已安装的系统 Google Chrome。三步都失败时退出并提示安装。网页报错、登录失效或限流不会触发浏览器切换。

如果缺少 Playwright，先重新执行 `uv sync`。如果没有能启动的浏览器，或希望安装与当前 Playwright 匹配的版本，执行以下两行。

```bash
uv run python -m playwright install chromium
uv run python source/core/browser_runtime.py
```

Linux 缺少系统库时可用 `uv run python -m playwright install --with-deps chromium`，可能需要管理员权限。macOS 默认缓存为 `~/Library/Caches/ms-playwright`，Linux 为 `~/.cache/ms-playwright`，Windows 为 `%LOCALAPPDATA%\ms-playwright`。自定义缓存时，安装、自检和运行应使用相同的 `PLAYWRIGHT_BROWSERS_PATH`。

### 登录与隔离

```bash
uv run python rednote.py login
```

程序访问小红书检查当前会话。登录有效就退出，需要登录时在窗口内扫码。登录默认等待 180 秒，可用 `--timeout 300` 调整。即使用系统 Chrome，项目也只用独立的 `Volume/playwright-profile/`，不连接日常浏览器。换目录时，所有阶段都要传相同的 `--profile-dir`。同一目录一次运行一个命令。

默认使用直连。需要使用系统或环境代理时设置环境变量 `REDNOTE_DIRECT=0`。全局 VPN 或 TUN 路由可能仍会接管网络。

## 第一阶段 · 导出笔记

下列命令按需要选一条执行。默认导出摘要，想按正文、标签或发布时间筛选时直接使用 `--details`。

```bash
uv run python rednote.py export '819540154'
uv run python rednote.py export '精确昵称' --details
uv run python rednote.py export '完整作者主页URL' --details
uv run python rednote.py export '819540154' --details --limit 3
```

浏览器定位作者后读取主页首屏，滚动收集分页响应，按笔记 ID 去重。遇到同名账号会列出候选小红书号并停止。列表完成后，详情模式逐篇打开笔记。需要人工验证时请在当前窗口操作，详情阶段最多等待 300 秒。中断后请核对结果再使用。

- 输出在 `data/作者昵称/作者内部ID_保存时间.json` 和同名 CSV，可用 `--data-dir` 改目录。每次保留新快照，文件名时间为北京时间。
- 选清单时核对 `profile`、`note_count` 和 `detail_run`。需要完整详情时确认 `requested=true`、`complete=note_count`，且失败和未执行均为零。限量导出即使全部成功也只代表该子集。
- JSON 中的 `notes[].detail_status` 用于识别未完成的笔记。CSV 便于浏览，批量下载读取 JSON。第一阶段不保存临时令牌和媒体直链。

遇到同标题不同 ID 时，程序会在当前输出根目录查找同作者已成功读取的详情，按 ID 特征、标题和类型交叉核对。首次抓取没有历史记录时，只有同批次一条详情成功、另一条明确不可用且唯一匹配时才合并。终端显示“证据不足”时保留原记录，建议核对笔记链接或在账号正常时重新导出详情。不要只按标题删除记录。详见 [异号测试记录](TODO.md#第一阶段异号核对与离线回放)。

## 第二阶段 · 选择媒体并串行下载

`media`、`download` 和 `batch-download` 都支持以下选择。**下载只有串行模式**，一篇内按顺序保存文件，再处理下一篇。单篇媒体下载失败会报告失败，批量任务可继续后面的笔记。登录或人工验证中止时先处理会话。

| 需要的内容 | 参数 | 实际保存 |
| --- | --- | --- |
| 全部媒体 | 不加参数或 `--kind all` | 普通图、视频和封面、实况照片及动态文件 |
| 普通图片 | `--kind photo` | 排除视频封面和实况静态图 |
| 视频和封面 | `--kind video` | 正片及可用封面，排除实况动态文件 |
| 实况照片 | `--kind live` | 每张实况的静态图和动态文件配对保存 |
| 所有静态文件 | `--images-only` | 包括视频封面和实况静态图 |
| 所有视频文件 | `--videos-only` | 包括实况动态文件，不含封面 |

`batch-download` 在上一篇处理结束后固定等待 2 秒，再解析下一篇。首篇前、末篇后和同篇各文件之间不额外等待。第一阶段 `export --details` 保持平均 2 秒的随机篇间等待。检测到请求频繁或账号异常时停止，请先确认账号恢复。

混合图集按每张图片筛选。例如一篇含 11 张普通照片和 1 张实况照片，`--kind photo` 保存 11 张，`--kind live` 保存那 1 对。不匹配的笔记跳过。三种分类值 `photo/video/live` 与文件筛选开关不能混用。

[169 篇分段下载实测](TODO.md#2026-12-24-批量下载与中断恢复实测)共保存 2,251 个文件。固定间隔不能保证不会触发平台限制。

### 单篇预览与下载

用第一阶段的 `note_id` 或 `url`，程序在 `data/*/*.json` 中查找作者。自定义目录可用 `--from-json` 指定清单。没有本地记录时请从网页版复制完整笔记链接，保留查询参数并加引号。

```bash
uv run python rednote.py media '笔记ID' --json
uv run python rednote.py download '完整笔记URL'
uv run python rednote.py download '笔记ID' --kind video
uv run python rednote.py download '笔记ID' --kind live --from-json '清单.json'
```

`media` 预览媒体类型、尺寸和画质。只想读取单篇正文和互动数据时用 `uv run python rednote.py detail '完整笔记URL'`。

### 从第一阶段清单批量下载

```bash
uv run python rednote.py batch-download '清单.json' --limit 1
uv run python rednote.py batch-download '清单.json' --kind photo
uv run python rednote.py batch-download '清单.json' --year 2026 --month 3 --kind video
uv run python rednote.py batch-download '清单.json' --kind live
uv run python rednote.py batch-download '清单.json'
```

按清单顺序去重，年月读取 `published_at`，`--month` 必须搭配 `--year`。缺少日期时请先导出详情。`--limit` 限制进入详情解析的笔记数，在媒体类型筛选前生效。复杂条件可以让 Skill 筛选后另存一份 JSON。

### 链接、文件和重试

对于已导出的笔记 ID，隔离浏览器重新定位作者并核验 ID，在内存中保留本次主页返回的访问令牌。每篇在下载前即时解析。视频链接可能带短期签名。遇到 HTTP 401、402、403、404、410 等且备用地址不可用时，重新解析一次并匹配同一媒体。下载器不向 CDN 转发登录 Cookie，旧参数 `--cookie` 已停用。

图片优先按文件 ID 等原图候选地址获取，回退到网页链接时可能降分辨率。视频按像素数和码率选取详情提供的直连播放档，保留文件自带音轨。扩展名取自实际格式。实况的两个文件独立保存。下列为不同笔记的命名示例。

```text
downloads/账号昵称/
├── download-manifest.json
├── 2026-03-01_10-00-00_笔记ID/
│   ├── post_p1.heic
│   ├── post_lp2.jpg
│   └── post_lp2.mp4
└── 2026-03-02_12-00-00_另一笔记ID/
    ├── post_p1.webp
    └── 正文_2026-03-02_12-00-00_发布人.mp4
```

用 `--output` 更换下载根目录。目录时间取北京时间，缺失时用 `unknown-time`。视频名依次采用正文、标题或 `video`，清理路径字符，正文和发布人分别最多 120、60 个 UTF-8 字节。同名作者共用昵称目录，笔记 ID 区分作品。

下载先写 `.part`，有强 ETag 且服务器支持 Range 时尝试续传。重新执行会核对清单中的大小和 SHA-256，已完成文件通过校验后跳过。`--force` 强制重新下载。清单不存 Cookie 或临时 CDN 地址。断点续传和签名过期重试目前通过模拟测试，真实场景进度见 [TODO.md](TODO.md)。

## 项目来源与测试

本项目基于 [JoeanAmier/XHS-Downloader](https://github.com/JoeanAmier/XHS-Downloader)，沿用 [GPL-3.0](LICENSE)。请仅处理有权访问和保存的内容，遵守平台规则。运行 `uv run python -m unittest discover -s tests` 执行本地测试。
