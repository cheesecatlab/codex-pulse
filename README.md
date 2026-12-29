![Codex Pulse · 芝士猫的 Windows 额度助手](docs/assets/cover.png)

**简体中文** · [English](README.en.md)

# Codex Pulse · 桌面额度助手

在桌面浮窗里看 **Codex 剩余额度、重置倒计时和可用重置卡张数**。今天能用多少？浮窗会给出未来 24 小时的用量建议。例如周额度还剩 75%，5 天后刷新，建议用 15 个百分点。

自动监测 **Tibo 的重置预告、重置结果和赠卡公告**，通过 Server 酱绑定微信后，重要消息会推送到手机。还可以开启额度不足和恢复提醒，在看板登记重置卡到期时间后，可开启提前 24 小时提醒。

支持 Windows 和 macOS（测试版）。

**[↓ 下载 Windows x64 安装包](https://github.com/cheesecatlab/codex-pulse/releases/latest)** · [功能演示](docs/assets/demo.gif) · [反馈问题](https://github.com/cheesecatlab/codex-pulse/issues) · [MIT](LICENSE)

![小熊浮窗的额度与用量建议、Tibo 重置预告、重置卡到期时间和微信提醒设置，均为示例数据](docs/assets/demo.gif)

⭐ 想把这个工具收藏起来？点仓库右上角的 **Star**，以后就能在 GitHub 的 Stars 里找到它。

## 第一次用，只需三步

1. **下载安装**　从上方下载页的 Assets 里选择 `.msi`，双击安装。升级前先退出旧版。0.1.14 起，右键系统托盘图标并选择「退出 Codex Pulse」。
2. **打开浮窗**　安装完成后点「立即打开浮窗」。选了「稍后打开」也可以双击桌面的 **Codex Pulse Desktop**。本机 Codex 已登录且可读取时，会直接显示额度。
3. **按需登录**　如果看到「登录 Codex」，点一下，在浏览器的 OpenAI 官方页面完成登录。回到桌面，浮窗会自动显示套餐、剩余额度和重置倒计时。

**提前重置**　预告时间早于自然刷新、监控在线且读数有效时，助手会估算到预告时间的剩余额度。明确覆盖当前套餐和窗口时使用提前估算。适用范围待确认时，若短期余量充足，只建议维持当前节奏。明确属于其他套餐、预告超时或账号未刷新时，仍按自然周期计算。微信标题区分重置结果、预告、提议和赠卡公告，明确时区的预告换算为北京时间。赠卡请以个人实际到账为准。

**后台运行**　Windows 浮窗点 × 或按 Esc 会隐藏到托盘，仍在后台监控。双击托盘图标或桌面快捷方式恢复。右键托盘可打开看板或彻底退出。

**微信提醒**　在看板的微信推送设置里绑定 Server 酱。默认只推送新匹配的动态。可分别开启额度不足（20%、10%、5%，一次跨多档只提醒最低档）、额度恢复（过重置时间后确认余额回升）和台账重置卡到期（提前 24 小时）提醒。个人提醒会通过 Server 酱发送相关信息。电脑关机、休眠或应用退出时无法推送。发送失败后约 1、5、15 分钟各重试一次，过期消息不补发。

**到这里就可以用了。** 无需配置文件、API Key 或 Python。首次使用若缺少 Codex 命令行组件，应用会先征得同意，再从 OpenAI 官方仓库下载约 140 MB 并校验。

<details>
<summary>已经登录了 ChatGPT，为什么还要点一次登录？</summary>

浏览器和电脑上的 Codex 分别保存登录状态。从浮窗发起的[官方登录](https://developers.openai.com/codex/auth/)会连接本机 Codex，可能切换本机 Codex 的当前账号。请在官方页面选择正确的账号和工作区。不要在本工具里填写密码、粘贴验证码或上传凭证。若账号由组织管理、仅使用系统钥匙串或网络暂时不可用，可打开看板手动校准。

</details>

## 额度怎么分，卡什么时候用？

### 套餐和窗口

浮窗可并列展示两个窗口，完整数据在看板中。Plus 与 Business Standard 通常同时有 5 小时和 7 天限制，同一次任务可能消耗两者。各窗口有独立的百分比和重置时间，不能相加。短时额度紧张时，先看能否等自然刷新，仍要留意周额度。24 小时建议用量是对应窗口的百分点。

Pro 与 Business Premium 通常看周额度，Go 看月额度。Free、其他工作区和未知套餐以账号实际读数为准。软件不会依据名称推算未返回的额度、固定消息数、组织点数或模型专项限额。API 预算与订阅分开。重置卡优先使用官方数量，包括明确返回的 0 张。

参考 [OpenAI 用量说明](https://help.openai.com/en/articles/11369540-using-codex-with-your-chatgpt-plan) 和 [重置规则](https://help.openai.com/en/articles/20001498-how-resets-work-in-codex)。

| 你关心的事 | 看哪里 |
| --- | --- |
| 哪个窗口可能先用完？ | 看板按账号返回的窗口分别估算，浮窗优先提示紧张的窗口。 |
| 两天都是 15%，卡住了吗？ | 如果一天刚好用了 15 个百分点，剩下 60% 分给 4 天，每天仍是 15 个百分点。 |
| 要提前用重置卡吗？ | 预计提前耗尽时再考虑用卡。官方可用数量优先，本地台账可记来源、到期日和使用记录。兑换需要自己完成。 |
| Tibo 说的是赠卡还是重置？ | 雷达展示中文翻译、分类与原帖，可选微信提醒。第三方来源可能延迟，预告不会改变你的余额。 |

![额度、建议、台账和重置雷达，示例数据](docs/assets/dashboard.png)

## 安装前了解一下

这是芝士猫实验室开发的非官方开源工具。历史记录保存在本机。订阅查询使用本机 Codex 登录凭证向 ChatGPT 发起只读请求。雷达访问第三方公开源，公开帖子会发往 Google 翻译。微信推送需要自行配置。高级设置见下方折叠说明。

反馈问题时，请遮住账号、凭证和推送密钥。

<details>
<summary>Mac 测试版安装与限制</summary>

## macOS 测试版

1. 先在 Mac 上登录 Codex。打开 [Mac 构建页](https://github.com/cheesecatlab/codex-pulse/actions/workflows/mac.yml)，登录 GitHub，选择最近一次成功的运行。在 **Artifacts** 下，M 系列选 **ARM64**，Intel 选 **X64**。测试包保留 14 天。
2. 解压后打开 DMG，把 **Codex Pulse** 拖到「应用程序」。测试版仅做本机签名，未经 Apple 公证，系统可能拦截启动。请核对下载来源和随包 SHA-256，不要关闭系统安全保护。
3. 点击屏幕顶部的余量，选择显示或隐藏浮窗、置顶、更换背景、打开看板或退出。关闭浮窗后菜单栏仍在运行。需要随登录启动时，将应用加入系统的登录项。

安装版的配置和台账位于 `~/Library/Application Support/Codex Pulse/`，可将配置模板复制为此处的 `config.yaml`。自动读取依赖本机 Codex 的 `auth.json`。仅存放于钥匙串的登录信息暂不支持，可先用看板手动校准。Mac 与 Windows 版截图的界面略有差异。

在 Mac 上从源码运行时，请在仓库根目录使用 Python 3.12 虚拟环境，执行 `python -m pip install -r requirements.txt pyobjc-framework-Cocoa`，再运行 `python mac_app.py`。构建 DMG 时另装 PyInstaller，运行 `bash build_mac.sh`。构建会在临时目录中离线启动应用并校验示例读数。

</details>

<details>
<summary>高级选项与开发文档（普通用户可跳过）</summary>

## 安装与启动

### Windows 64 位安装包

下载 [Windows x64 安装包](https://github.com/cheesecatlab/codex-pulse/releases/latest)，双击下载的 .msi 文件安装，随后从桌面或开始菜单打开「Codex Pulse Desktop」。升级前先关闭旧版浮窗。程序内置 Python 运行环境，安装在当前用户目录，并在登录 Windows 时启动。首次运行可能需要等待几秒。可选的 ccusage 费用明细仍需 Node.js。

安装版的配置、台账和背景路径存放在 `%LOCALAPPDATA%\CodexPulse`，与源码目录独立。在 Windows「已安装的应用」中卸载后保留这些个人数据。安装版关闭浮窗会停止其内置服务。不要同时运行源码版与安装版，共用的端口和浮窗名称可能导致复用已运行的实例。

### 源码运行

Windows PowerShell 在项目目录执行（已安装 uv 时）：

```powershell
uv venv --python 3.12
uv pip install -r requirements.txt
.\.venv\Scripts\python.exe main.py
```

使用系统 Python 和 pip 时：

```sh
python -m venv .venv
# macOS / Linux
source .venv/bin/activate
# Windows PowerShell 用 .\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python main.py
```

打开 [本地看板](http://127.0.0.1:8765/)，Ctrl+C 停止服务。保持进程运行才能后台采集。只运行一个进程，不要公开端口。页面从 jsDelivr 加载 Tailwind 工具样式，断网时仍有内联布局。

## Windows 桌面浮窗

仅源码运行时可双击 `start-widget.cmd`，需要已安装 Python 3.10+（带 Tk）或 uv。安装依赖需要网络，安装过程会显示命令窗口。完成后请双击项目目录中的 `Codex Pulse.lnk`，直接打开浮窗。移动项目目录后重新运行安装脚本即可更新快捷方式。

点击「背景」或右键浮窗，选择本地 JPG、PNG 或 BMP 图片。也可按 Ctrl+B。图片居中裁剪并保留原亮度，文字颜色随背景明暗切换。仅在本机 widget.json 中保存路径，原图被移动时使用默认背景。选择「恢复默认背景」即可清除路径。

在已安装依赖的虚拟环境中运行 `pythonw -B widget.py`。浮窗会启动或复用本机看板，每 15 秒读取看板状态，后台采集仍遵循配置间隔。多窗口账号同时展示优先级最高的两个窗口。时间显示为天数和小时:分钟。

拖动标题或数字即可移动，位置、置顶和收起状态保存在本机 widget.json。点击「看板」或收起后的余量数字可打开网页。Ctrl+M 切换收起，Ctrl+O 打开网页，Esc 或 × 仅关闭浮窗，后台监控继续运行。

## 配置

无需配置即可启动。要自定义，将 config.example.yaml 复制为 config.yaml，修改后重启。缺失字段自动采用模板值。映射与列表整项替换。配置错误时停止启动，避免意外联网。

- **订阅**　先登录 Codex。读取 CODEX_HOME 或 ~/.codex/auth.json 的 tokens.access_token 和可选 account_id，仅向固定的 https://chatgpt.com/backend-api/wham/usage 发起只读查询。凭证过期请在 Codex 中重新登录。此接口可能变化。仅取 rate_limit 中的窗口，不混算专项模型限额。刷新失败时检查读数时间，过期读数会隐藏。
- **账号同步**　每 15 秒检查当前 Codex 登录身份变化，自动获取接口返回的 plan_type、额度窗口和重置卡 available_count。切换账号后按本地账号标识隔离历史、校准和台账。首次从旧版升级时已有历史归入当时登录的账号。机器本地的数据库和配置仍由同一 Windows 用户共享，不能用于多用户服务器。ccusage 可选明细按本机日志汇总。
- **账本**　浮窗与建议优先采用官方可用卡数，缺少官方数值才参考本地台账。手工登记不影响官方数量。
- **费用**　设置 ccusage: true 后，需有 Node.js 和 npx。执行 npx --yes ccusage@latest codex --json，首次可能联网下载并执行 npm 包，60 秒超时。本月费用是本地 Codex 日志的定价估算，不等于账单。纯 API 用户设置 monthly_budget_usd: 30 等正数即可启用，未取得订阅窗口时按本地自然月计算余额。费用预算不计赠卡或重置预告。
- **离线**　offline: true 停止后端联网和 npx 调用，使用手动校准。要单独禁用雷达，设置 rss_sources: {}。

### RSS 与提醒

默认每 5 分钟并行查询两条来源。公开动态用于查找预告，重置 RSS 主要用于补充重置记录。看板逐条显示最近成功检查时间（不是最近发帖时间）、错误类型和下次重试时间。单源异常时保留另一条来源；全部断开时仍可查看本地缓存，历史预告不计入当期建议。推送失败和订阅故障分开显示。

网络超时或临时服务端错误会在 1 秒后再试一次。持续故障按 1、2、4、8、15 分钟逐步退避，服务端指定的更长 Retry-After 优先。后台每 15 秒检查哪些来源到期，只向到期的来源发请求。退避状态保存在 SQLite，重启后保留。第三方服务没有可用性保证。

模板并行配置 [Tibo 公开消息](https://codex-reset.com/api/feed) 和 [重置 RSS](https://whenreset.dev/api/reset-feed)，按 X 帖子 ID 去重。两者均为第三方来源，可能延迟或遗漏。JSON 源标记过期或抓取超过 2 小时会提示故障。@OpenAI 可通过自选 RSSHub 添加。请勿将以下占位地址直接用于监控。

在看板的「设置微信推送」中打开 [Server 酱 Turbo](https://sct.ftqq.com/)，扫码绑定并在本机填写 SendKey。保存后新命中的公开帖子和链接将通过该服务推送。密钥明文保存在已忽略的 config.yaml 中，保存会重新格式化该文件。勾选「解除绑定」后保存可关闭 Server 酱。Windows 源码版使用 python launch.py 启动后台服务并打开看板，重启电脑后需再次启动。

```yaml
interval_minutes: 5
rss_sources:
  "@thsottiaux": https://rss.example.org/twitter/user/thsottiaux
  "@OpenAI": https://nitter.example.org/OpenAI/rss
keywords: [reset, quota, usage limit, rate limit, 重置, 额度]
apprise_urls:
  - "windows://"
```

浏览器打开源地址应返回 RSS 或 Atom XML。增加账号时加一行名称和完整订阅地址，删除该行可停用。应用无需 X API Key，上游路由是否可用由实例决定。普通关键词匹配忽略大小写，预告使用中英文时间词和重置词判断。人工核对账号范围与时间，公告不会增加个人余额。切换源后已保存的历史仍保留。

每轮发现新命中即尝试推送。优先通过帖子 ID 去重。超过 48 小时的历史消息只入库，无日期消息不参与决策。推送失败会提示，去重后不会重复补发。默认推送关闭。可按 [Apprise 文档](https://appriseit.com/) 配置 Windows、飞书、Telegram 和 Discord，格式见模板。仅向配置的目标发送公开动态内容和链接。

## 建议计算

每个周期独立计算，样本跨度至少 60 秒。剩余比例上升或刷新时间改变时开始新一段。消耗速度为下降的百分点除以小时数。多窗口优先显示预计最早耗尽的风险。

1. 优先检查是否提前耗尽。有卡则建议耗尽时使用，无卡则建议节省。
2. 距刷新超过 24 小时，按剩余百分比除以剩余天数分配未来 24 小时预算。预告仅作提示。
3. 仅在最后 24 小时内且预计刷新时还剩超过 20 个百分点时建议放开用。
4. 其他情况保持节奏。样本不足时显示采样提示。

在线时会将 Tibo 公开帖子文本提交给 Google 翻译，译文按帖子缓存在本地 SQLite。无法翻译时保留英文，下次采集重试。按原文判定赠卡，疑似消息需核实，公告不自动增加台账。offline 模式不调用在线翻译。

## 本地接口与测试

GET /api/status 和 /api/advice 读取状态与建议。POST 请求须携带 X-Pulse: 1，同源访问。时间戳为 Unix 秒。

| POST 路径 | JSON 参数 |
| --- | --- |
| /api/login | 默认 {}，仅用户同意下载官方组件时传入 {"download":true} |
| /api/refresh | {} |
| /api/calibrate | remaining_pct、reset_at |
| /api/resume | {} |
| /api/cards | source、可选 quantity 和 expires_at |
| /api/cards/{id}/use | {} |
| /api/cards/{id}/remove | {} |

运行 python -m pytest -q。测试通过临时数据库和模拟 RSS 完成，不兑换卡、不发送真实通知。请勿提交个人配置、数据库或凭证。

## 参考与许可

在 Windows x64 的 Python 3.12 虚拟环境中安装 requirements.txt 和 PyInstaller 6.22.3 后，运行 `python build_windows.py 路径`，即可在指定目录生成 MSI。构建时只打包程序、网页、配置模板和运行依赖。发布新版本需更新 build_windows.py 的 VERSION 和 PRODUCT，保留 UPGRADE。

- [CodexBar 的 OAuth 用量读取说明](https://github.com/steipete/CodexBar/blob/main/docs/codex-oauth.md)
- [ccusage](https://github.com/ccusage/ccusage) · [RSSHub](https://github.com/DIYgod/RSSHub) · [Apprise](https://github.com/caronc/apprise)
- [官方重置规则](https://help.openai.com/en/articles/20001498-how-resets-work-in-codex)

本项目使用 MIT 许可，各依赖遵循各自许可证。

</details>
