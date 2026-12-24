---
name: rednote-core
description: 使用本仓库 rednote.py 检查 Playwright 和小红书登录，按小红书号、昵称或主页 URL 导出笔记 JSON/CSV，按时间、正文和标签筛选，串行下载普通图片、视频及封面或实况照片。适用于小红书、RedNote、XHS 的作者采集、媒体预览、单篇下载和清单批量下载。
---

# rednote-core

从本文件向上三级进入包含 `rednote.py` 和 `pyproject.toml` 的仓库根目录。先判断用户要导出清单、预览、筛选还是下载。只有筛选或汇总需求时直接读取已有文件。要求先看清单时，返回候选和数量后停下。不要因已有全量清单而扩大用户指定的下载范围。

## 环境与登录

首次使用或环境变化时检查 Python 3.12+、uv 和桌面环境。在仓库根目录运行以下命令。已有依赖时可跳过同步。

```bash
uv sync
uv run python -m playwright --version
uv run python source/core/browser_runtime.py
```

版本命令只验证 Playwright 控制库。自检使用临时配置显示 `Browser OK`，不读取账号，终端“已启动”指明实际程序。自检与业务命令都按三个步骤启动。

1. 查找并尝试当前 Playwright 配套的完整 Chromium 二进制文件。
2. 缺失或启动失败时，按修订号从高到低尝试当前缓存内其余完整 Chromium。headless shell 不满足可见窗口要求。
3. 前两步均不可用时尝试系统 Google Chrome，依然使用隔离配置。登录失效或网页报错时不要切换浏览器。

缺少控制库时执行 `uv sync`。如果没有可用程序或需要安装配套版本，用相同环境下载再验证。若设置了 `PLAYWRIGHT_BROWSERS_PATH`，保持安装、自检、业务命令的值一致。

```bash
uv run python -m playwright install chromium
uv run python source/core/browser_runtime.py
```

Linux 缺系统库时可用 `uv run python -m playwright install --with-deps chromium`，可能需要管理员权限。自检成功但业务启动失败时，检查隔离目录是否被另一命令占用。

用 `uv run python rednote.py login` 验证会话。有效时自动退出，需要扫码时由用户在当前隔离窗口完成。默认登录等待 180 秒，可传 `--timeout 300`。默认目录 `Volume/playwright-profile/`，自定义时各命令沿用同一 `--profile-dir`。只使用项目 Playwright，避免连接日常 Chrome。默认直连，用户需要代理时设置 `REDNOTE_DIRECT=0`。不输出或保存到报告中的内容包括 Cookie、签名网址和 xsec_token。

## 第一阶段 · 作者清单

```bash
uv run python rednote.py export '小红书号或精确昵称'
uv run python rednote.py export '完整作者主页URL' --details
uv run python rednote.py export '小红书号' --details --limit 3
```

- 按需选一条。已知小红书号时优先使用它。遇到同名候选时列出各自小红书号，等待用户指定。保留完整 URL 的查询参数。
- CLI 通过隔离浏览器定位账号，读取主页首屏并滚动收集分页响应，按笔记 ID 去重。默认摘要不逐篇读取，正文、标签、日期筛选用 `--details`。仅在用户需要样本时加 `--limit`。不要将受限、分页未完成或中断的结果报告为全集。
- 读取终端给出的实际 JSON 和 CSV 路径。默认在 `data/昵称/`，可传 `--data-dir`。优先使用明确指定的快照。若用户要求完整详情，核对作者 ID、`detail_run.requested`、`complete == note_count == len(notes)`、失败和未执行均为零、各项 `detail_status == "complete"`。最新快照可能中断，选用历史结果时说明其时间和覆盖范围。
- 遇到验证时请用户在当前窗口处理，不刷新或另开进程。详情等待上限为 300 秒。超时、关闭或限流时保留已写文件并报告中断位置。

检查终端中的异号映射与证据不足提示。优先沿用原 --data-dir 供同作者历史详情核对。若仍有疑似异号，保留原快照并报告 ID，不自行按标题或 ID 前缀合并。下载时优先选已确认成功的详情快照。

## 第二阶段 · 筛选与串行下载

单篇输入完整笔记链接或已导出的 24 位 `note_id`。默认从 `data/*/*.json` 找作者，自定义清单用 `--from-json` 明确指定。作者小红书号不能替代笔记 ID。

```bash
uv run python rednote.py media '笔记ID' --from-json '清单.json' --json
uv run python rednote.py download '完整笔记URL'
uv run python rednote.py download '笔记ID' --kind video
uv run python rednote.py batch-download '清单.json' --year 2026 --month 3 --kind live
uv run python rednote.py batch-download '筛选后.json' --kind photo --output downloads
```

三条媒体命令共享筛选规则。默认全部。按用户意图选择一个参数。

| 需求 | 参数 |
| --- | --- |
| 所有媒体 | 省略参数或 `--kind all` |
| 仅普通图片，排除封面和实况 | `--kind photo` |
| 视频正片及封面，排除实况 | `--kind video` |
| 仅实况，每张保存静态和动态文件 | `--kind live` |
| 只取静态文件，包括封面与实况静态图 | `--images-only` |
| 只取视频文件，包括实况动态部分，不取封面 | `--videos-only` |

正式 batch-download 命令在上一篇处理结束后固定等待 2 秒再解析下一篇，无需外部脚本。第一阶段详情导出的篇间等待为平均 2 秒的随机值。中断后复核上一篇和中断篇，清单存在单个文件不能证明整篇完整。遇到请求频繁或账号异常立即停止，不自动重启。

混合图集按媒体筛选。若用户要求整篇必须全是实况或全是普通图片，先用 `media --json` 查看未筛选的 `items`，整篇符合才下载。不要单凭摘要的 `type` 推断实况。

- 批量接收第一阶段 JSON。年月按 `published_at` 筛选，月份需带年份。`--limit` 在媒体分类前限制笔记数。需要恰好 N 篇匹配作品时逐篇预览计数。
- 关键词按用户指定的 `title`、`description`、`tags` 匹配，按 `note_id` 去重，保留顺序。另存派生 JSON，保留原 `profile` 和笔记字段，用匹配项替换 `notes`，同步 `note_count` 和对应详情统计。保留原始快照，零命中时停止，不回退到全量下载。
- 只串行执行，优先一次调用 `batch-download`。每篇即时解析、下载完再处理下一篇。CLI 在内存中复用主页令牌，媒体地址失效时尝试重新解析一次。不要预存 CDN 链接，不要并发打开同一浏览器配置。
- 可恢复的单篇失败应列出笔记 ID 和原因。排除问题后仅重试失败项一次，重复失败或出现登录验证时停下报告。默认核对字节数和 SHA-256 并跳过已完成文件，有强 ETag 和 Range 支持时可续传。仅用户要求重下时用 `--force`。
- 输出在 `downloads/昵称/北京时间_笔记ID/`。普通图和封面用 `post_p1`，实况配对用 `post_lp1`，视频用正文或标题加时间和发布人。结合终端和账号目录 `download-manifest.json` 汇报本次完成、校验跳过、无匹配、失败项和路径。历史清单总数不能当作本次新增数。
