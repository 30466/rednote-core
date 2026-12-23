# rednote-core 阶段进度与测试清单

本文档记录当前两阶段改造的运行命令、已经验证的功能和仍需实测的问题。只有经过真实小红书页面运行验证的功能才标记为完成。

## 环境与 CLI

```bash
# 安装并同步依赖
uv sync

# 检查 Playwright 和实际可启动的浏览器
uv run python -m playwright --version
uv run python source/core/browser_runtime.py

# 仅在自检失败或需要安装配套版本时运行以下两行
uv run python -m playwright install chromium
uv run python source/core/browser_runtime.py

# 验证已有登录态；失效时打开项目隔离浏览器扫码
uv run python rednote.py login

# 默认让项目隔离浏览器直连，不继承终端代理
uv run python rednote.py export '小红书号'

# 如需显式允许使用终端或系统代理
REDNOTE_DIRECT=0 uv run python rednote.py export '小红书号'
```

启动顺序为配套 Chromium → 其他缓存版本（修订号降序）→ 系统 Chrome。自检使用临时配置，显示 `Browser OK` 即启动成功。登录和采集默认使用项目隔离目录 `Volume/playwright-profile/`，不连接日常 Chrome。

## 第一阶段：作品数据爬取

### 运行命令

```bash
# 默认模式：导出完整作品摘要清单，不逐篇打开详情
uv run python rednote.py export '谭思慧'
uv run python rednote.py export '819540154'
uv run python rednote.py export 'https://www.xiaohongshu.com/user/profile/作者ID?xsec_token=...'

# 逐篇抓取标题、正文、标签、发布时间和互动统计等详情
uv run python rednote.py export '819540154' --details

# 限量验证；0 或不传 --limit 表示不限制
uv run python rednote.py export '819540154' --limit 10 --summary-only
uv run python rednote.py export '819540154' --limit 3 --details

# 自定义隔离 profile 或输出目录
uv run python rednote.py export '819540154' \
  --profile-dir Volume/playwright-profile \
  --data-dir data
```

输出文件：

```text
data/{作者昵称}/{作者内部ID}_{保存时间}.json
data/{作者昵称}/{作者内部ID}_{保存时间}.csv
```

### 已完成并验证

- [x] 支持完整主页 URL、精确昵称和唯一小红书号；遇到完全同名账号时停止并列出候选小红书号。
- [x] 验证服务端登录态，失效时使用项目隔离浏览器扫码登录。
- [x] 抓取首屏和 `user_posted` 分页结构化数据，按作品 ID 去除置顶重复项。
- [x] 根据 `hasMore` 自主决定是否继续分页；只有3篇作品且没有分页请求的账号可正确结束。
- [x] 页面水合后只解包所需 Vue Ref 字段，不再序列化完整响应式依赖图。
- [x] 默认摘要清单与显式 `--details` 详情抓取分离。
- [x] JSON/CSV 不保存容易过期的 `xsec_token` 和 CDN 媒体地址。
- [x] 显示账号解析、分页数量、浏览器切换、文件写入和总耗时。
- [x] Playwright 清理操作带超时保护，避免浏览器窗口关闭后 Python 进程无限等待。
- [x] 小红书号 `819540154`：首次验证 154/154，耗时 20 分 32 秒。修复详情页 `new Set([])` 解析后再次验证 169/169，失败 0，未执行 0，耗时 23 分 12 秒。
- [x] 小红书号 `11519961936`：完整清单3条；完整详情3/3成功、失败0、未执行0，总耗时30秒。

### 详情采集速度测试

使用 `uv run python rednote.py export '819540154' --details`。只调整随机篇间等待的目标均值，固定页面等待 1.5 秒，随机分布参数 sigma 为 0.6，最低间隔 0.5 秒。每篇耗时按整次命令总耗时除以作品数计算。

| 篇间均值 | 完成 / 总数 | 失败 / 未执行 | 总耗时 | 每篇耗时 | 日志中的验证提示 |
| --- | --- | --- | --- | --- | --- |
| 6 秒 | 169/169 | 0/0 | 23 分 12 秒 | 8.24 秒 | 未见 |
| 3 秒 | 169/169 | 0/0 | 13 分 58 秒 | 4.96 秒 | 未见 |
| 2 秒 | 169/169 | 0/0 | 11 分 5 秒 | 3.93 秒 | 未见 |
| 1.5 秒（跑完的一次） | 169/177 | 8/0 | 10 分 48 秒 | 3.66 秒 | 本次未见，另三次中断 |

3 秒组比 6 秒组少用 9 分 14 秒（39.8%）。2 秒组比 3 秒组少用 2 分 53 秒（20.6%）。前三组各有一次完整实测，尚不能判断长期稳定性。第四轮后恢复第三轮的 2 秒均值。

### 第四轮异常与待测试问题

- [ ] 排查主页首屏与分页合并时出现同标题不同 ID 的情况。第四轮有一次首屏合并后为 68 条（通常为 60），最终 177 条。成功的 169 个 ID 与第三轮完全一致。其余 8 条均为 `detail_unavailable`，各自与一条成功作品的标题（去首尾空白）和 ID 前 8 位相同。原始响应未留存，暂不按标题合并，以免误删同名作品。
- [ ] 检查验证期间的异常处理。另三次在第 144、1、20 篇提示登录或验证，随后分别出现页面跳转销毁执行上下文、等待超时、页面或浏览器关闭。无法从日志确定是否与日常浏览器同时使用有关。

- [ ] 在逐篇详情过程中真实触发登录失效或验证码，验证程序能否保持当前页面且不主动刷新；人工扫码/验证后，应稳定识别恢复后的登录态、重试当前作品并继续剩余清单。当前等待上限为300秒。第四轮已出现验证提示，人工验证后成功续跑仍待确认。

复现时记录：触发的作品序号、页面 URL、页面显示的验证类型、人工操作前后等待时间、是否自动继续、最终各 `detail_status` 数量和总耗时。

## 第二阶段：媒体下载（尚未测试）

第二阶段复用第一阶段的隔离浏览器读取单篇结构化详情，再把媒体地址交给上游下载器。当前代码入口已经存在，但图文、视频和 Live Photo 尚未进行完整真实下载测试。

```bash
# 只解析并打印一篇作品详情，不下载
uv run python rednote.py detail '完整作品URL'

# 下载一篇作品的图片、视频或 Live Photo
uv run python rednote.py download '完整作品URL'

# 指定下载目录
uv run python rednote.py download '完整作品URL' --output downloads

# 可选：显式提供网页版 Cookie 给媒体下载器
uv run python rednote.py download '完整作品URL' \
  --cookie 'a1=...; web_session=...' \
  --output downloads
```

### 待测试

- [ ] 单篇图文作品的全部图片下载。
- [ ] 单篇视频作品的视频、封面以及可获得的最高画质/音质。
- [ ] 单篇 Live Photo 的图片与动态文件下载。
- [ ] 登录态与游客态媒体质量是否一致。
- [ ] 下载失败、重试、已有文件跳过和断点续传行为。
- [ ] 第一、二阶段串联：从 JSON/CSV 筛选作品，再逐篇调用下载命令。

第二阶段单篇能力验证稳定后，再编写 Agent Skill 负责筛选规则、并发数量、失败重试和批量下载报告；core 不固化特定批量筛选规则。
