"""跨模块共享的平台常量.

`main.py`(上报侧)与 `client.py`(下发侧)需要同一套平台口径, 集中在此避免
各自硬编码后走偏.
"""

# QQ 官方机器人的平台名(user_id/group_id 为 OpenID, 需要解析成真实 QQ 号)
QQ_OFFICIAL_PLATFORMS: frozenset[str] = frozenset(
    {"qq_official", "qq_official_webhook"}
)

# 平台名 → gsuid_core 侧 bot_id 的历史口径: 只有 aiocqhttp 归一到 onebot,
# 其余平台直接以平台名作 bot_id (改这里等于破坏 core 侧的用户数据归属).
PLATFORM_BOT_ID_ALIASES: dict[str, str] = {"aiocqhttp": "onebot"}
