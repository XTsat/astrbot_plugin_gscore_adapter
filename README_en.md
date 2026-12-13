<div align="center">
<img src="logo.png" alt="Gscore Adapter" width="160" />
<h1>Gscore Adapter</h1>
<p><a href="CHANGELOG.md"><img src="https://img.shields.io/badge/version-v0.6.1-blue.svg" alt="version v0.6.1" /></a></p>
<p><strong>An adapter for linking SayuCore (gsuid_core). One core for all your games: Genshin Impact, Honkai: Star Rail, Zenless Zone Zero, Wuthering Waves, Mahjong Soul and more.</strong></p>
<p><sub>Multi-platform messaging &nbsp;&nbsp; Full message conversion &nbsp;&nbsp; Group event reporting &nbsp;&nbsp; Official bot identity resolution</sub></p>
<p><a href="README.md">中文</a> &nbsp;/&nbsp; <strong>English</strong></p>
</div>

> [!IMPORTANT]
> This plugin is not plug-and-play: install and configure [gsuid_core](https://docs.sayu-bot.com/) first.
> When core runs in Docker, double-check the address and port you enter here — a wrong value is the usual cause of connection failures. `/连接 core` retries the connection.

## Features

Forwards every message AstrBot receives to [gsuid_core](https://docs.sayu-bot.com/), then sends core's replies back to the platform — one core, one set of bindings and plugins, shared across all platforms.

- **Multi-platform**: QQ (OneBot / official bot), Telegram, Discord, Lark, WeChat and more, depending on which AstrBot platform adapters you run.
- **Full message conversion**: text, images, voice, video, files, `@` mentions, quoted replies, merged forwards and card messages travel both ways. Merged forwards use native forwarding on OneBot and are expanded into separate messages elsewhere.
- **Group events**: joins, leaves and pokes are reported to core so core plugins can react to them.
- **Recall and mute**: core-initiated recalls and mutes call the platform API; sends that need a receipt return the platform's real message ID.
- **Prefix control**: messages matching a configured prefix go to core only, so AstrBot's LLM does not answer them; everything else is handled by AstrBot as usual.
- **Official bot identity resolution**: with [QQ Official Bot Plus](https://github.com/Railgun19457/astrbot_plugin_qq_official_plus) installed and mappings confirmed by an admin, messages from the official bot reach core under the real QQ / group number and reuse bindings you already have.

## Commands

| Command | Permission | Description |
|---|---|---|
| `/连接 core` | Admin | Reconnect to core manually after fixing a network problem, without restarting AstrBot |
| `/切换身份` | Everyone | Toggle your official-bot identity between real QQ (default, reuses OneBot bindings) and OpenID (the original official-bot account). Each call flips it; the choice is remembered across restarts |

`/连接core` and `/链接core` are kept as legacy aliases.

## Configuration

Settings are grouped into three sections on AstrBot's plugin configuration page.

### Connection

| Key | Type | Default | Description |
|---|---|---|---|
| Address (`IP`) | `string` | `localhost` | Core's address; change it when core runs on another machine |
| Port (`PORT`) | `string` | `8765` | Core's port |
| Bot ID (`BOT_ID`) | `string` | `AstrBot` | Identity registered with core; useful when running several bots |
| Auth token (`WS_TOKEN`) | `string` | empty | Same value as core's auth token when it is enabled |
| Max retries (`MAX_RETRY_TIMES`) | `int` | `30` | Reconnect limit after a disconnect; `-1` retries forever |

### Forwarding

| Key | Type | Default | Description |
|---|---|---|---|
| Forward matching prefixes only (`GSCORE_ONLY_PREFIXES_STRICT`) | `bool` | `false` | When on, **only** messages matching a prefix are forwarded; the rest go back to AstrBot |
| Command prefixes (`GSCORE_ONLY_PREFIXES`) | `list` | empty | Prefixes that mark a message as a core command, e.g. `core`, `gs`, `sr`, `ww`; plain prefix match, case-insensitive |

### Official bot identity mapping

Collapsed by default and optional — without it, official bot messages simply stay on OpenID.

| Key | Type | Default | Description |
|---|---|---|---|
| Resolve real QQ / group (`OFFICIAL_RESOLVE_IDENTITY`) | `bool` | `true` | With an admin-confirmed OpenID→QQ / group mapping, report under the real QQ / group (reusing OneBot bindings); otherwise stay on OpenID. No automatic OpenID fallback |

## Other

### Documentation

- [gsuid_core documentation](https://docs.sayu-bot.com/)
- [Quick start: install core](https://docs.sayu-bot.com/Started/InstallCore.html)
- [Platform adapters supported by core](https://docs.sayu-bot.com/LinkBots/AdapterList.html)
- [core plugin marketplace](https://docs.sayu-bot.com/PluginsList.html)
- Official bot identity resolution additionally needs [QQ Official Bot Plus](https://github.com/Railgun19457/astrbot_plugin_qq_official_plus)

### Upgrading

Configuration is now grouped into Connection / Forwarding / Official bot identity mapping. **Upgrading from an older version means re-entering your connection settings** (IP, PORT, WS_TOKEN and so on): AstrBot rebuilds the configuration from the new structure, so old values are not carried over. Downgrading resets them as well.

### FAQ

- **"My bindings disappeared" on the official bot**: messages move under the real QQ / group number; data bound only under the OpenID is not migrated — rebind once under the real QQ (or turn `OFFICIAL_RESOLVE_IDENTITY` off to keep using OpenID).
- **Official-bot messages still show an OpenID**: the user/group has no confirmed mapping in QQ Official Bot Plus (or the group is not paired); confirm it there and it will use the real QQ.
- **I can't find my data on the official bot**: you have a confirmed mapping to real QQ but core has no data for that QQ; the reply will append "send 切换身份 to switch", which moves you back to the original official-bot (OpenID) account.
- **AstrBot still answers messages matching a prefix**: check the prefix is listed in `GSCORE_ONLY_PREFIXES`, and that `GSCORE_ONLY_PREFIXES_STRICT` is not flipping the behaviour.

### Credits

Based on [astrbot_plugin_gscore_adapter](https://github.com/KimigaiiWuyi/astrbot_plugin_gscore_adapter) by [KimigaiiWuyi](https://github.com/KimigaiiWuyi), under the original license (see `LICENSE`). For learning purposes only; do not use commercially.
