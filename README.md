<div align="center">
<img src="logo.png" alt="早柚核心适配器（GsCore）" width="160" />
<h1>早柚核心适配器（GsCore）</h1>
<p><a href="CHANGELOG.md"><img src="https://img.shields.io/badge/version-v0.6.0-blue.svg" alt="version v0.6.0" /></a></p>
<p><strong>用于链接SayuCore（早柚核心）的适配器！适用于多种游戏功能, 原神、星铁、绝区零、鸣潮、雀魂等游戏的最佳工具箱！</strong></p>
<p><sub>多平台消息互通 &nbsp;&nbsp; 消息段完整转换 &nbsp;&nbsp; 群事件上报 &nbsp;&nbsp; 官方机器人身份解析</sub></p>
<p><strong>中文</strong> &nbsp;/&nbsp; <a href="README_en.md">English</a></p>
</div>

> [!IMPORTANT]
> 本插件不能开箱即用，需要先安装并配置好[早柚核心](https://docs.sayu-bot.com/)（gsuid_core）。
> 用 Docker 部署 core 时，务必确认填对了 core 的地址与端口——连接不上多半是这两项的问题，可用 `/连接 core` 重试。

## 功能

把 AstrBot 收到的消息转给[早柚核心](https://docs.sayu-bot.com/)（gsuid_core）处理，再把 core 的回复发回各平台——同一个 core，多个平台共用一套绑定与插件。

- **多平台**：QQ（OneBot / 官方机器人）、Telegram、Discord、飞书、微信等，取决于你装了哪些 AstrBot 平台适配器。
- **消息段完整转换**：文本、图片、语音、视频、文件、`@`、引用回复、合并转发、卡片消息都能双向传递；合并转发在 OneBot 端走原生转发，其它平台自动展开成多条。
- **群事件上报**：进群、退群、戳一戳这类事件单独上报给 core，可被 core 插件监听到。
- **撤回与禁言**：core 请求撤回、禁言时会调用对应平台的接口；需要回执的发送会返回平台真实消息 ID。
- **指令前缀控制**：命中配置前缀的消息只交给 core，不再让 AstrBot 的大模型抢答；其余消息照常由 AstrBot 处理。
- **QQ 官方机器人身份解析**：装了 [QQ 官机增强](https://github.com/Railgun19457/astrbot_plugin_qq_official_plus) 并由管理员确认映射后，官方机器人的消息按真实 QQ / 群号进入 core，直接复用你已有的绑定，不必在官机下再绑一次。

## 指令

| 指令 | 权限 | 说明 |
|---|---|---|
| `/连接 core` | 管理员 | 手动重连 core。连接失败排查完网络后用它重试，不必重启 AstrBot |

`/连接core`、`/链接core` 为兼容保留的旧写法。

## 配置

配置在 AstrBot 的插件配置页里按三组展示。

### 连接设置

| 配置项 | 类型 | 默认值 | 说明 |
|---|---|---|---|
| 地址（`IP`） | `string` | `localhost` | core 的地址，两台机器时改成 core 的实际 IP |
| 端口（`PORT`） | `string` | `8765` | core 的端口 |
| 机器人标识（`BOT_ID`） | `string` | `AstrBot` | 向 core 注册自身的标识，多开时区分 |
| 鉴权 Token（`WS_TOKEN`） | `string` | 空 | core 开启鉴权时填同一个值 |
| 最大重试次数（`MAX_RETRY_TIMES`） | `int` | `30` | 断线后的重试上限，`-1` 为无限重试 |

### 消息转发

| 配置项 | 类型 | 默认值 | 说明 |
|---|---|---|---|
| 只转发命中前缀的消息（`GSCORE_ONLY_PREFIXES_STRICT`） | `bool` | `false` | 打开后**只**转发命中前缀的消息，其余交回 AstrBot |
| 转发前缀（`GSCORE_ONLY_PREFIXES`） | `list` | 空 | 判定为 core 指令的前缀，如 `core`、`gs`、`sr`、`ww`；纯前缀匹配、忽略大小写 |

### QQ 官方机器人身份映射

整组默认折叠，不开也不影响其它功能——官方机器人消息按 OpenID 走。

<details>
<summary>官方机器人身份映射（5 项）</summary>

| 配置项 | 类型 | 默认值 | 说明 |
|---|---|---|---|
| 解析真实 QQ / 群号（`OFFICIAL_RESOLVE_IDENTITY`） | `bool` | `true` | 把官方机器人的 OpenID 换成真实 QQ / 群号 |
| 未绑定自动回退（`OFFICIAL_IDENTITY_FALLBACK`） | `bool` | `true` | 切换后 core 回「未绑定」时，改用 OpenID 重试一次 |
| 未绑定关键词（`OFFICIAL_FALLBACK_PATTERNS`） | `list` | `未绑定`、`尚未绑定`、`请先绑定`、`绑定uid`、`not bound`、`bind first` | 命中任一即触发回退；插件文案不同时补充 |
| 不回退的指令前缀（`OFFICIAL_FALLBACK_DENY_PREFIXES`） | `list` | `绑定`、`切换`、`删除`、`解绑`、`签到` | 这些指令不做回退，避免重复执行 |
| 回退缓存时长（`OFFICIAL_FALLBACK_TTL`） | `int` | `600` | 回退命中后，该用户多久内直接按 OpenID 上报（秒） |

</details>

## 其它

### 相关文档

- [早柚核心文档首页](https://docs.sayu-bot.com/)
- [快速开始：安装 core](https://docs.sayu-bot.com/Started/InstallCore.html)
- [core 支持的平台适配器](https://docs.sayu-bot.com/LinkBots/AdapterList.html)
- [core 插件市场](https://docs.sayu-bot.com/PluginsList.html)
- 官方机器人身份解析还需要 [QQ 官机增强](https://github.com/Railgun19457/astrbot_plugin_qq_official_plus)

### 升级说明

配置按「连接设置 / 消息转发 / QQ 官方机器人身份映射」分组后，**从旧版本升级需要重新填写连接参数（IP、PORT、WS_TOKEN 等）**：AstrBot 会按新的配置结构重建配置，旧值不会自动带过来。降级回旧版本同样会重置配置。

### 常见问题

- **官方机器人下「我的绑定怎么没了」**：身份解析会把消息转到真实 QQ / 群号下，历史数据仍在原来的 OpenID 名下。可以先用 `OFFICIAL_IDENTITY_FALLBACK` 让插件自动回退，或把 `OFFICIAL_RESOLVE_IDENTITY` 关掉。
- **官机消息第一条回复变慢了**：身份解析失败回退时，同一条消息会被重试一次，之后一段时间内该用户直接按 OpenID 走，不再变慢。
- **命中前缀的消息 AstrBot 还在回答**：确认前缀写在了 `GSCORE_ONLY_PREFIXES` 里，且没有开 `GSCORE_ONLY_PREFIXES_STRICT` 导致反向行为。

### 鸣谢

基于 [KimigaiiWuyi](https://github.com/KimigaiiWuyi) 的 [astrbot_plugin_gscore_adapter](https://github.com/KimigaiiWuyi/astrbot_plugin_gscore_adapter) 二次开发，沿用原项目许可（详见 `LICENSE`）。本项目仅供学习使用，请勿用于商业用途。
