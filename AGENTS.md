# AGENTS.md — AstrBot 插件模板

> 本文件是任何 AI 编码代理（agent）进入 **AstrBot 插件项目** 时的**必读入口**：身份、必须遵守的硬规则、细则索引。规范正文按主题外置在 `agent-docs/`，**动手前按索引读对应页**（不在自动注入范围内，`read` 打开）。
> 适用项目：`astrbot_plugin_*` 命名的 AstrBot 插件（Python）。
> **本项目**：`astrbot_plugin_gscore_adapter`（显示名「早柚核心适配器（GsCore）」）—— AstrBot ↔ gsuid_core（早柚核心）的协议适配器。
>
> **模板版本**：v0.4.6（2026-12-12） —— 本行标记本文件对应的 `astrbot-plugin` 模板版本。回填项目内容时**不要改动本行**；只有从上游合并到新版本时才把它更新为合并到的版本。
> **来源**：本文件是 [agent-templates](https://github.com/XTsat/agent-templates) 的 `templates/astrbot-plugin/AGENTS.md` 副本，最新版见该仓库 `main` 分支。
> 用户说「更新 AGENTS」时：拉取来源模板最新版 → 跑上游 `tools/sync-check.sh <本项目路径>` 拿缺失清单（版本号一致 ≠ 正文齐全，核对同目录 `check-anchors.txt`）→ 与本地逐节比对（**含 `agent-docs/` 各细则页**）→ 合并（保留本项目已回填的插件名、命令前缀、目录结构与项目特有约定）→ 展示 diff 与改动清单，等用户确认后落盘，并把头部「模板版本」改为合并到的版本。**`agent-docs/` 必须整个带走**——缺页 = 那一类规则静默失效。**禁止整文件覆盖**。

---

## 1. 项目概览

本插件把 AstrBot 收到的消息按 gsuid_core 的协议上报给 core（WebSocket 上行 `MessageReceive`），并把 core 下发的消息/控制包转成 AstrBot 消息链发往各平台。两侧都不可改动别人的实现：core 的协议与 AstrBot 的适配器 API 都是外部契约，本仓库只做转换与兜底。

文件清单与目录树见 [`agent-docs/structure.md`](agent-docs/structure.md)。

## 2. 目录结构与架构

本仓库分层（依赖方向单向，禁止反向 import）：

| 文件 | 职责 |
|---|---|
| `main.py` | 平台侧：事件监听、消息段 → `GsMessage` 转换、上报字段计算、配置读取、指令 |
| `client.py` | 协议侧：WS 连接与重连、上报队列、下发分发（含平台能力口径判定） |
| `send_utils.py` | 出站转换：`GsMessage` → AstrBot 组件、各平台直发（aiocqhttp / qq_official）、撤回与禁言 |
| `models.py` | msgspec 线格式（`MessageReceive` / `MessageSend` / `Message`），无业务逻辑 |
| `constants.py` | 跨模块共享的平台名与 bot_id 归一规则 |
| `meta_event.py` | 平台元事件（进群/退群/戳一戳）→ meta 包 |

硬约束：`main.py → client.py → send_utils.py`，`constants.py` / `models.py` 谁都可以 import，但两者不得反向依赖任何模块。

## 3. 技术栈与依赖

Python **3.12+**（AstrBot ≥ v4.14.7 的运行要求）。依赖只进 `requirements.txt`、复杂依赖惰性 import；禁止无关依赖，禁止把日志库写进 `requirements.txt`。细则见 [`agent-docs/code.md`](agent-docs/code.md)。

## 4. 核心代码规范

硬规则（不可让步，细则见 [`agent-docs/code.md`](agent-docs/code.md)）：

- **日志唯一来源** `from astrbot.api import logger`：禁止 `import logging` / `logging.getLogger(...)`（含「SDK 缺失时退回标准库」这类降级分支），禁止 `loguru` 等第三方日志库；日志必须带 `[{PLUGIN_NAME}]` 前缀。**存量代码同样受检**：不因「历史遗留 / fork 带进来的旧写法」豁免，跑 `tools/sync-check.sh <项目路径>` 的「代码」栏，`❗日志存量` 即不合格。
- **类型**：函数签名全量注解；禁止 `Any`；禁止 `# type: ignore`。
- **并发**：禁止阻塞事件循环；渲染/计算重活走 `asyncio.to_thread` 或子进程。
- **视图**：页面对后端只走 bridge，禁止裸 `fetch` / `new EventSource`（沙箱 iframe 里必然 401）。
- **错误**：外部 IO 必须 try/except 并记录日志；禁止静默吞异常、禁止空 `except: pass`。
- **生图自带中文字体**：插件自己画图时**不得假定系统里有中文字体**（精简镜像常缺，缺了 Pillow 会把汉字画成方块且不报错）；字体文件随插件放（如 `assets/fonts/`）并按绝对路径加载，加载失败记日志并回落。选哪款字体是**推荐、不强制**：体积敏感时优先精简子集字体（[TTF-Min](https://github.com/XTsat/TTF-Min)），已有可用字体不必换。
- **模型调用**：取 Provider 走「异步优先、同步回退」；`text_chat` 失败（超时 / 取不到模型 / 不支持图像）**禁止静默当作成功或放行**，必须显式报错或按配置降级；独立问答要隔离会话（`contexts=[]`）。细则见 [`agent-docs/llm.md`](agent-docs/llm.md)。

命名、类型细节、注释、错误处理与降级、并发写法、回复消息、权限、指令注册示例、配置读取模式：见 [`agent-docs/code.md`](agent-docs/code.md)；PR 描述另见 [`agent-docs/notes.md`](agent-docs/notes.md)。

## 5. 配置与数据文件

- `metadata.yaml` 的字段、`category` 市场分类、改动后的同步动作：见 [`agent-docs/metadata.md`](agent-docs/metadata.md)。
- `_conf_schema.json` 的字段格式、分组与折叠、默认值：见 [`agent-docs/config.md`](agent-docs/config.md)。
- **schema 是扁平字典**：顶层 key 即配置项 key，禁止 `fields`/`schemaVersion` 之类自造外壳——套错外壳 = 一个配置项都不生成，也不报错。
- **用户数据只能落插件数据目录** `astrbot/data/plugin_data/<插件名>/`（`StarTools.get_data_dir()`）；**禁止写进插件自身目录**——更新/重装会覆盖插件目录，数据直接丢。
- 新增或修改配置项必须**三处同步**：`_conf_schema.json` + 代码读取 + README 配置表。
- **`hint` 只写用户必须知道的事**：填这一项前非知道不可的就写全（占位符表、格式示例、取值后果都在这里，别让人去翻 README），不是非知道不可的原理、依据、变更历史一概删掉——长度跟着必要性走，不以字数论。
- 让用户选模型用 `_special: "select_provider"`，**留空 = 当前会话的对话模型**；解析见 [`agent-docs/llm.md`](agent-docs/llm.md)。
- 依赖新版才有的字段或能力（如 `views` 的 ChatUI target）时，必须在 `metadata.yaml` 的 `astrbot_version` 写下限——旧版对未知字段**静默忽略**，填了不生效且不报错。
- **页面显示名**：独立插件页的侧边栏 / 悬停卡片 / 详情页标题只认 `metadata.yaml` 的 `views[].title`，**不声明就回落成页面目录名**；目录名不像给人看的名词时声明一条最小 `views`（`name` 必须等于目录名）。`views` 自 AstrBot 4.30.0 起才被读取，更早版本静默回落、页面与功能照常，属纯显示降级，不必因此抬高 `astrbot_version`。细则见 [`agent-docs/metadata.md`](agent-docs/metadata.md)。

## 6. 指令注册与命令清单

现有命令（`main.py`）：

| 命令 | 权限 | 说明 |
|---|---|---|
| `/连接 core` | ADMIN | 手动重连 core；别名 `连接core`、`链接 core`、`链接core` |

指令组 / 子命令 / 事件监听的注册示例、README 命令表格式：见 [`agent-docs/code.md`](agent-docs/code.md)。硬约束：**管理类命令必须加** `@filter.permission_type(filter.PermissionType.ADMIN)`。**LLM 工具不继承命令权限**：把功能注册成 `@filter.llm_tool` 时，写操作必须在函数体内自己 `event.is_admin()` 判权，细则见 [`agent-docs/llm-tools.md`](agent-docs/llm-tools.md)。

## 7. 文档维护规范（强制）

**未同步 `README.md` 与 `CHANGELOG.md` = 任务未完成。** 细则按主题外置，动手前读对应页：

| 你要做的事 | 先读 |
|---|---|
| 写 / 改 `CHANGELOG.md`（流程、写作硬标准、版本号时机） | [`agent-docs/changelog.md`](agent-docs/changelog.md) |
| CHANGELOG 分组格式、加粗、破坏性标记、老版本折叠 | [`agent-docs/changelog-format.md`](agent-docs/changelog-format.md) |
| 写 / 改 `README.md`（写作视角、表头与四大板块、双语） | [`agent-docs/readme.md`](agent-docs/readme.md) |
| 写 / 改 `metadata.yaml`（`category` 分类等） | [`agent-docs/metadata.md`](agent-docs/metadata.md) |
| 写 / 改 `_conf_schema.json`（字段、分组折叠） | [`agent-docs/config.md`](agent-docs/config.md) |
| 写 / 改 `views/`（bridge、沙箱、配色、i18n） | [`agent-docs/views.md`](agent-docs/views.md) |
| 写代码（命名、日志、并发、指令、配置读取）、生图与中文字体 | [`agent-docs/code.md`](agent-docs/code.md) |
| 调用大模型 / Provider（取模型、text_chat、流式、多模态、失败语义） | [`agent-docs/llm.md`](agent-docs/llm.md) |
| 让模型调用插件功能（`@filter.llm_tool`、工具描述、权限、命名冲突） | [`agent-docs/llm-tools.md`](agent-docs/llm-tools.md) |
| 定目录结构、分层、新文件放哪 | [`agent-docs/structure.md`](agent-docs/structure.md) |
| 写 PR 描述 | [`agent-docs/notes.md`](agent-docs/notes.md) |
| 提交信息（type / scope / subject / 正文 / 粒度）、版本号与验证 | [`agent-docs/commit.md`](agent-docs/commit.md) |
| 收尾自查（每次改动 / 提交前 / 按需） | [`agent-docs/checklist.md`](agent-docs/checklist.md) |

> **CHANGELOG 硬标准（写在这里，不必翻页）**：每条必须能回答「使用者手上的版本到这个版本，他**感知到**什么不同」。出现类名/函数名/模块名、文件路径、源码后缀、缓存与并发策略、日志埋点、重构或依赖升级 = **不合规——格式再对也不合规**。纯内部改动不记入。**上一版用户没见过的行为改动只能记「新增」**——它下面的修复 / 变更只是这个新功能的组成部分，标成修复 / 变更 / 性能 = 不合规。逐条判据、正反例与 30 秒自检见 [`agent-docs/changelog.md`](agent-docs/changelog.md) 的「写作硬标准」。

**多会话并行**：改 `CHANGELOG.md` / `README.md` 这类共享文件前必须先读取当前内容，只做定位式追加，**严禁整文件覆盖**（会盖掉他人条目）。完整协议见 [`agent-docs/changelog.md`](agent-docs/changelog.md) 的「多会话并行开发」节——**该文件缺失时本句只是残缺提醒，协议本身失效**（上表任一文件缺失同理，`agent-docs/` 须整个带走）。

## 8. 提交与发布流程

> **提交信息格式以本仓库既有风格为准**：`<emoji> <中文短句>`（如 `🐛 修复官机头像拼接用错 id`），**不使用** Conventional Commits 的 `type(scope):` 前缀。覆盖项与 emoji 语义见 [`agent-docs/commit.md`](agent-docs/commit.md)「提交信息标准」——该节已按本仓库改写，其余规则（粒度、正文、版本号时机、展示与授权）与模板一致。

- **功能完整做完就主动展示提交方案**：任务目标全部达成、验证命令跑通、README / CHANGELOG 已同步、改动可单独描述与回滚时，**不等用户先开口**：待提交文件清单 + `git diff --stat` + **2–3 个候选提交标题**（注明侧重并标出推荐项）。
- **功能未完整就不提提交**：中间态、验证未过、有未完成子项或待用户拍板取舍时，只汇报进度与下一步，不提示提交、也不问「要不要提交」；禁止用「需要提交的话告诉我，我给候选提交标题」被动等待。判定口径见 [`agent-docs/commit.md`](agent-docs/commit.md)「何时展示提交方案」。
- **用户选定标题（或自拟并确认）后才 commit**；**禁止自动推送**：commit 后停手汇报，不得顺势 push；推送须复述用户本轮原话、展示待推提交（hash + 标题）与目标分支/tag，取得本轮确认后才推；授权一次性，不延续（确认 commit ≠ 授权 push）。
- **版本号只在准备发布时递增**：日常提交不碰 `metadata.yaml` 的 `version`；一次发版汇总多个提交后才确认版本号，并把 README 徽章、i18n 等辅助位置同步到同一新号。
- **测试默认不写**：不主动新建测试文件、不为每次改动补测试、不把测试当提交门槛——只有用户明确要求「写测试 / 加单测」时才写。**禁止为「防止某实现被改回去」写测试**锁死内部细节（函数名、日志字符串、私有结构），那会让正常重构变红；验证靠 `python -c "import main"` 与格式检查跑通，不靠断言实现。
- 提交信息的内容标准（各 type 用法、scope、subject 长度、正文与 footer、提交粒度、正反例）、SemVer 档位与提交前验证命令见 [`agent-docs/commit.md`](agent-docs/commit.md)。

## 9. 最终检查清单

三档清单（每次改动完成时 / 提交前 / 按需）见 [`agent-docs/checklist.md`](agent-docs/checklist.md)。每次收尾至少自查三条：日志来源只有 `astrbot.api`、README 与 CHANGELOG 已同步、`python -c "import main"` 无语法错误。

## 10. 项目特有约定（回填，优先于模板通用建议）

- **配置分组**：`_conf_schema.json` 分 `connection`（连接）/ `forwarding`（转发）/ `official`（官机身份映射）三组，`official` 组带 `collapsed: true` 默认折叠。折叠是**用户明确要求**，与 [`agent-docs/config.md`](agent-docs/config.md)「只折叠纯调参组」的建议不同，改配置结构前先确认这一点。
- **配置结构变更会重置用户配置**：AstrBot 载入插件配置时会按 schema 重建字典，**schema 里没有的键一律丢弃**。所以改动 schema 的层级（例如扁平改分组）等于清空用户已填的连接参数，必须先在 README「升级说明」里写清，并考虑保留旧键一版做迁移。
- **验证方式**：仓库没有内建测试。可用验证 = `python -m py_compile` + `ruff check`（项目历史用 ruff）；方法级用例在本地容器里跑私有 harness（`gsprobe`），覆盖身份解析、回退状态机、下发口径、配置读取等约 85 项。**不新增测试文件**。
- **上游同步**：`origin` 指向自己的 fork，`upstream` 指向原作者仓库。拉上游改动时用 `git fetch upstream && git log --oneline <base>..upstream/master` 先看差异，再决定 rebase 还是 cherry-pick；**不要**整分支 merge 覆盖自己的提交历史。
- **部署**：插件目录是宿主挂载进容器的，宿主侧通常无写权限；部署走 `skills/astrbot-plugin-hot-reloading-exec`（容器内进程写入 + 官方 reload API），不要用 `docker cp` 整目录或 `docker restart`。
- **core 侧数据归属**：`bot_id` + `user_id` 是 gsuid_core 的用户数据主键。任何改写 `bot_id` 的改动都会让用户数据「换一套」，属于破坏性变更，必须配迁移说明或回退机制。
