"""跨模块共享的平台常量.

`main.py`(上报侧)与 `client.py`(下发侧)需要同一套平台口径, 集中在此避免
各自硬编码后走偏.
"""

# QQ 官方机器人的平台名
QQ_OFFICIAL_PLATFORMS: frozenset[str] = frozenset(
    {"qq_official", "qq_official_webhook"}
)

# 平台名 → bot_id 的归一规则(改动会影响 core 侧数据归属): 只有 aiocqhttp
# 归一到 onebot, 其余平台直接用平台名.
PLATFORM_BOT_ID_ALIASES: dict[str, str] = {"aiocqhttp": "onebot"}
