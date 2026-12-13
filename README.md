<div align="center">
<img src="logo.png" alt="早柚核心适配器（GsCore）" width="160" />
<h1>早柚核心适配器（GsCore）</h1>
<p><a href="CHANGELOG.md"><img src="https://img.shields.io/badge/version-v0.6.1-blue.svg" alt="version v0.6.1" /></a></p>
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
| `/切换身份` | 所有人 | 在「真实 QQ」与「OpenID」之间互切自己的官机身份：默认真实 QQ（复用 OneBot 绑定），每发一次即切换，切到 OpenID 则按原官机账号上报。切换后记住、重启仍生效 |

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

| 配置项 | 类型 | 默认值 | 说明 |
|---|---|---|---|
| 解析真实 QQ / 群号（`OFFICIAL_RESOLVE_IDENTITY`） | `bool` | `true` | 有管理员确认的 OpenID→QQ / 群号映射时，按真实 QQ / 群号上报 core（复用 onebot 绑定）；关闭或没有映射则按 OpenID 上报。不再自动回退成 OpenID |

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

- **官方机器人下「我的绑定怎么没了」**：身份解析会把官机消息转到真实 QQ / 群号名下；只绑在 OpenID 名下的老数据不会自动迁移，需要在真实 QQ 下重新绑定一次（或临时关掉 `OFFICIAL_RESOLVE_IDENTITY` 继续用 OpenID）。
- **官机消息显示的还是 OpenID**：说明这个用户/群没有在 QQ 官机增强面板确认映射（或群未配对），此时按 OpenID 上报；去面板确认映射即可。
- **官机里查不到我的数据**：说明你在真 QQ 名下有映射、但 core 里没有这个 QQ 的数据；此时回复里会提示「发送『切换身份』切换」，切到 OpenID 即用回原官机账号。
- **命中前缀的消息 AstrBot 还在回答**：确认前缀写在了 `GSCORE_ONLY_PREFIXES` 里，且没有开 `GSCORE_ONLY_PREFIXES_STRICT` 导致反向行为。

### 鸣谢

基于 [KimigaiiWuyi](https://github.com/KimigaiiWuyi) 的 [astrbot_plugin_gscore_adapter](https://github.com/KimigaiiWuyi/astrbot_plugin_gscore_adapter) 二次开发，沿用原项目许可（详见 `LICENSE`）。本项目仅供学习使用，请勿用于商业用途。
