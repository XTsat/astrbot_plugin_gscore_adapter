"""AstrBot ↔ gsuid_core 适配器插件入口.

职责(平台侧):
- 插件生命周期: 加载即建立与 core 的 WS 连接, 卸载/重载时优雅断开;
- 监听 AstrBot 全部消息事件, 转换为 MessageReceive 上报 core;
- 监听平台元事件(进群/退群/戳一戳), 单独成包上报(见 meta_event.py);
- GSCORE_ONLY_PREFIXES 命中时拦截 AstrBot 后续 LLM 流程; 打开
  GSCORE_ONLY_PREFIXES_STRICT 后改为白名单: 只有命中前缀的消息才上报 core.
  前缀按纯前缀匹配(忽略大小写).

协议侧(连接/下发/回执/控制包)见 client.py 与 send_utils.py.
"""

import asyncio
import json
import time
from base64 import b64encode
from collections.abc import AsyncGenerator
from dataclasses import dataclass
from pathlib import Path
from typing import Any, cast, override

import aiofiles

from astrbot.api import AstrBotConfig, logger
from astrbot.api.event import AstrMessageEvent, MessageEventResult, filter
from astrbot.api.star import (
    Context,
    ServiceUnavailableError,
    Star,
    StarTools,
    register,
)
from astrbot.core.message.components import (
    At,
    File,
    Forward,
    Image,
    Json,
    Node,
    Nodes,
    Plain,
    Reply,
)
from astrbot.core.platform.message_type import MessageType
from astrbot.core.star.filter.event_message_type import EventMessageType

from .client import GsClient
from .constants import PLATFORM_BOT_ID_ALIASES, QQ_OFFICIAL_PLATFORMS
from .meta_event import build_meta_receive
from .models import Message as GsMessage
from .models import MessageReceive

PLUGIN_NAME = "astrbot_plugin_gscore_adapter"
_NODE_MARK = "[合并转发]"
_NODE_MAX_DEPTH = 3
# astrbot_plugin_qq_official_plus 暴露的插件间服务, 用于 OpenID→QQ 映射查询
_QQ_OFFICIAL_PLUS_ID = "railgun19457/astrbot_plugin_qq_official_plus"
_QQ_OFFICIAL_API_SERVICE = "qq-official-api"
# 解析结果缓存时长(面板改映射后最多延迟这么久生效)
_RESOLVE_CACHE_TTL = 10.0
_RESOLVE_CACHE_MAX = 512
# 同一个 OpenID/群"未确认映射"告警的去重窗口, 避免每条消息刷屏
_UNRESOLVED_WARN_INTERVAL = 600.0
_UNRESOLVED_WARN_MAX = 256
# 身份归属审计表容量(记录每个 openid 最近一次被解析成的 QQ)
_AUDIT_MAX = 512
# 身份回退: 判定文案与豁免前缀都在配置里(默认值即内置集合), 这里只留内部调参
_FALLBACK_PENDING_MAX = 256
# 一条消息从上报到 core 首次回复的等待窗口
_FALLBACK_WINDOW = 60.0
# 缓存未命中哨兵(与"命中但值为 None"区分)
_MISS = object()


@dataclass
class _PendingFallback:
    """一条"已按 onebot 身份上报、等待 core 首次回复"的消息.

    ``alt`` 是同一入站消息的 OpenID 版本, 需要回退时直接重放它.
    """

    alt: "MessageReceive"
    deadline: float
    state: str = "awaiting"


def _cfg_get(config: AstrBotConfig, key: str, default: object = None) -> object:
    """按 ``分组.键`` 或裸键读取配置项; 分组缺失时返回默认值."""
    if "." not in key:
        return config.get(key, default)
    node: object = config
    for part in key.split("."):
        if not isinstance(node, dict):
            return default
        node = node.get(part)
        if node is None:
            return default
    return node


def _cfg_str(config: AstrBotConfig, key: str, default: str) -> str:
    """从配置读取字符串项; AstrBotConfig 为弱类型 dict, 统一收窄为 str."""
    val = _cfg_get(config, key)
    return str(val) if val is not None else default


def _cfg_int(config: AstrBotConfig, key: str, default: int) -> int:
    """从配置读取整数项; 非法值回退默认值."""
    val = _cfg_get(config, key)
    if val is None:
        return default
    try:
        return int(val)
    except (TypeError, ValueError):
        return default


def _cfg_bool(config: AstrBotConfig, key: str, default: bool) -> bool:
    """从配置读取布尔项; WebUI 可能存成字符串, 统一收窄."""
    val = _cfg_get(config, key)
    if isinstance(val, bool):
        return val
    if isinstance(val, str):
        return val.strip().lower() in ("true", "1", "yes", "on")
    if isinstance(val, int | float):
        return bool(val)
    return default


def _cfg_str_list(config: AstrBotConfig, key: str) -> list[str]:
    """从配置读取字符串列表项, 过滤空串与非字符串元素."""
    val = _cfg_get(config, key)
    if not isinstance(val, list):
        return []
    return [item for item in val if isinstance(item, str) and item]


# 旧版扁平键 → 分组路径(升级时一次性搬运, 避免用户配置被默认值覆盖)
_LEGACY_KEY_PATHS: dict[str, str] = {
    "IP": "connection.IP",
    "PORT": "connection.PORT",
    "BOT_ID": "connection.BOT_ID",
    "WS_TOKEN": "connection.WS_TOKEN",
    "MAX_RETRY_TIMES": "connection.MAX_RETRY_TIMES",
    "GSCORE_ONLY_PREFIXES_STRICT": "forwarding.GSCORE_ONLY_PREFIXES_STRICT",
    "GSCORE_ONLY_PREFIXES": "forwarding.GSCORE_ONLY_PREFIXES",
    "OFFICIAL_RESOLVE_IDENTITY": "official.OFFICIAL_RESOLVE_IDENTITY",
    "OFFICIAL_IDENTITY_FALLBACK": "official.OFFICIAL_IDENTITY_FALLBACK",
    "OFFICIAL_FALLBACK_PATTERNS": "official.OFFICIAL_FALLBACK_PATTERNS",
    "OFFICIAL_FALLBACK_DENY_PREFIXES": "official.OFFICIAL_FALLBACK_DENY_PREFIXES",
    "OFFICIAL_FALLBACK_TTL": "official.OFFICIAL_FALLBACK_TTL",
}


def _migrate_grouped_config(config: AstrBotConfig) -> None:
    """把旧版扁平配置搬进分组, 搬完删除旧键并落盘.

    配置改成分组后, 框架只会按新 schema 写入分组默认值, 旧扁平键里的用户设置
    就成了孤儿; 这里用旧值覆盖分组里的默认值, 保证升级后连接参数不丢.
    """
    moved = False
    for flat, path in _LEGACY_KEY_PATHS.items():
        if flat not in config:
            continue
        value = config.pop(flat)
        group, key = path.split(".", 1)
        bucket = config.get(group)
        if not isinstance(bucket, dict):
            bucket = {}
            config[group] = bucket
        bucket[key] = value
        moved = True
    if not moved:
        return
    try:
        config.save_config()
        logger.info("[GsCore] 已把旧版扁平配置迁移到分组(connection/forwarding/official)")
    except Exception as exc:  # noqa: BLE001 - 落盘失败不影响本次运行
        logger.warning(f"[GsCore] 配置分组迁移写盘失败, 本次仍按迁移结果运行: {exc}")


def _onebot_temp_group_id(event: AstrMessageEvent) -> str:
    """读取 SnowLuma 群临时私聊携带的来源群号."""
    if event.get_platform_name() != "aiocqhttp":
        return ""
    raw = getattr(event.message_obj, "raw_message", None)
    if raw is None:
        return ""

    getter = getattr(raw, "get", None)
    if not callable(getter):
        return ""
    if getter("sub_type") != "group":
        return ""

    value = getter("group_id")
    if value is None:
        sender = getter("sender")
        if isinstance(sender, dict):
            value = sender.get("group_id")
        elif sender is not None:
            value = getattr(sender, "group_id", None)
    return str(value) if value is not None else ""


@register(
    PLUGIN_NAME,
    "KimigaiiWuyi",
    "用于链接SayuCore（早柚核心）的适配器！适用于多种游戏功能, 原神、星铁、绝区零、鸣朝、雀魂等游戏的最佳工具箱！",
    "0.5.9",
)
class GsCoreAdapter(Star):
    def __init__(self, context: Context, config: AstrBotConfig) -> None:
        super().__init__(context)
        self.config: AstrBotConfig = config
        # 配置已按 connection/forwarding/official 分组, 先把旧扁平键搬进来
        _migrate_grouped_config(config)
        self.GSCORE_ONLY_PREFIXES: list[str] = _cfg_str_list(
            config, "forwarding.GSCORE_ONLY_PREFIXES"
        )
        self.GSCORE_ONLY_PREFIXES_STRICT: bool = _cfg_bool(
            config, "forwarding.GSCORE_ONLY_PREFIXES_STRICT", False
        )
        # 官机身份解析总开关: 关掉即一律按 OpenID 上报, 不查映射不切命名空间
        self.OFFICIAL_RESOLVE_IDENTITY: bool = _cfg_bool(
            config, "official.OFFICIAL_RESOLVE_IDENTITY", True
        )

        self.temp_dir: Path = StarTools.get_data_dir(PLUGIN_NAME) / "temp"
        self.temp_dir.mkdir(parents=True, exist_ok=True)

        # OpenID→QQ 解析结果短 TTL 缓存与告警去重表(见 _cache_get/_warn_once)
        self._resolve_cache: dict[tuple[str, ...], tuple[float, object]] = {}
        self._warned: dict[str, float] = {}
        # 身份归属审计表: openid -> 最近一次解析出的 QQ(仅在变更时打 info)
        self._audit_seen: dict[str, str] = {}
        # 官机增强服务可用性(仅在状态变化时打日志, 避免每条消息刷屏)
        self._official_api_seen: bool | None = None

        # 身份回退: core 回"未绑定"时改用 OpenID 重试一次
        self.OFFICIAL_IDENTITY_FALLBACK: bool = _cfg_bool(
            config, "official.OFFICIAL_IDENTITY_FALLBACK", True
        )
        self._fallback_patterns: tuple[str, ...] = tuple(
            p.lower()
            for p in _cfg_str_list(config, "official.OFFICIAL_FALLBACK_PATTERNS")
            if p
        )
        self._fallback_deny: tuple[str, ...] = tuple(
            p
            for p in _cfg_str_list(config, "official.OFFICIAL_FALLBACK_DENY_PREFIXES")
            if p
        )
        self._fallback_ttl: float = float(
            _cfg_int(config, "official.OFFICIAL_FALLBACK_TTL", 600)
        )
        self._fallback_pending: dict[tuple[str, str], _PendingFallback] = {}
        self._fallback_cache: dict[tuple[str, str], float] = {}
        self._fallback_tasks: set[asyncio.Task[None]] = set()

        self.client: GsClient = GsClient(
            context,
            bot_id=_cfg_str(config, "connection.BOT_ID", "AstrBot"),
            host=_cfg_str(config, "connection.IP", "localhost"),
            port=_cfg_str(config, "connection.PORT", "8765"),
            ws_token=_cfg_str(config, "connection.WS_TOKEN", ""),
            max_retry=_cfg_int(config, "connection.MAX_RETRY_TIMES", 30),
            temp_dir=self.temp_dir,
        )
        # 下发前的拦截钩子: 命中"未绑定"回复时改走 OpenID 重试
        self.client.outbound_hook = self._on_outbound

    @override
    async def initialize(self) -> None:
        self._clean_temp_dir()
        # 已接入就先打一条状态; 未接入留给首条官机消息的探测结果
        if self._probe_official_api():
            self._log_official_api_state(True)
        await self.client.start()

    @override
    async def terminate(self) -> None:
        for task in list(self._fallback_tasks):
            task.cancel()
        self._fallback_tasks.clear()
        self._fallback_pending.clear()
        self._fallback_cache.clear()
        await self.client.stop()

    def _clean_temp_dir(self) -> None:
        """清理上次运行遗留的临时文件(file/video 段发送时落盘)."""
        try:
            for f in self.temp_dir.iterdir():
                if f.is_file():
                    f.unlink()
        except OSError as e:
            logger.warning(f"[GsCore] 清理临时目录失败: {e}")

    # ------------------------------------------------------------------
    # OpenID→QQ 解析结果的短 TTL 缓存 / 告警去重
    # ------------------------------------------------------------------
    def _cache_get(self, key: tuple[str, ...]) -> object:
        """读解析缓存; 未命中或已过期返回 ``_MISS`` 哨兵."""
        hit = self._resolve_cache.get(key)
        if hit is None:
            return _MISS
        stamp, value = hit
        if time.monotonic() - stamp >= _RESOLVE_CACHE_TTL:
            self._resolve_cache.pop(key, None)
            return _MISS
        return value

    def _cache_put(self, key: tuple[str, ...], value: object) -> None:
        """写入解析缓存; 超过容量上限直接整体清空(简单且不会无限增长)."""
        if len(self._resolve_cache) >= _RESOLVE_CACHE_MAX:
            self._resolve_cache.clear()
        self._resolve_cache[key] = (time.monotonic(), value)

    def _warn_once(self, key: str, message: str) -> None:
        """同一个 key 在 ``_UNRESOLVED_WARN_INTERVAL`` 内只告警一次.

        官机每条消息都会尝试解析身份, 未确认映射的用户若不节流会把日志刷满.
        """
        now = time.monotonic()
        last = self._warned.get(key)
        if last is not None and now - last < _UNRESOLVED_WARN_INTERVAL:
            return
        if len(self._warned) >= _UNRESOLVED_WARN_MAX:
            self._warned.clear()
        self._warned[key] = now
        logger.warning(message)

    def _plain_text(self, event: AstrMessageEvent) -> str:
        """取消息的纯文本正文.

        直接读 `event.message_str` 会被平台适配器注入的 @ 文本污染: aiocqhttp 把
        "非第一个 @"拼成 ` @昵称(qq) ` 塞进 message_str, 导致 `@bot @别人 gs帮助`
        无法命中前缀. 这里只拼接 Plain 段来绕开; 拿不到 Plain 段时回退 message_str.
        """
        text = "".join(
            str(comp.text) for comp in event.get_messages() if isinstance(comp, Plain)
        )
        return (text or event.message_str).strip()

    @staticmethod
    def _match_prefix(text: str, prefix: str) -> bool:
        """前缀匹配: 忽略大小写, 只要开头一致就算命中."""
        text = text.lower()
        p = prefix.strip().lower()
        return bool(p) and text.startswith(p)

    def _strict_only(self) -> bool:
        """是否启用"仅转发命中前缀的消息"模式(默认关闭).

        关闭(默认): 所有消息都转发给 core, 命中前缀只是额外 stop_event 拦 AstrBot LLM;
        打开: 只有命中前缀的消息转发给 core, 未命中的不再转发(交回 AstrBot 处理)。
        前缀列表为空时不宜开白名单(会一条都不转发), 这里直接视为关闭。
        """
        if not self.GSCORE_ONLY_PREFIXES:
            return False
        return self.GSCORE_ONLY_PREFIXES_STRICT

    @staticmethod
    def _strip_leading_mentions(text: str) -> str:
        """剥掉正文开头连续出现的 @xxx 文本.

        部分平台把 @机器人 直接写进纯文本, 正文会以 `@bot 正文` 形式出现; 官方机器人
        适配器则会剥掉它并保留独立的 At 段.
        """
        while text.startswith("@"):
            parts = text.split(None, 1)
            if len(parts) == 1:
                return ""
            text = parts[1].lstrip()
        return text

    def _candidate_texts(self, event: AstrMessageEvent) -> list[str]:
        """列出可用于前缀匹配的候选正文(去重, 已剥掉开头的 @xxx).

        两个来源都要看:
        1. Plain 段拼接 —— 绕开 aiocqhttp 注入的 ` @昵称(qq) ` 污染;
        2. `event.message_str` —— AstrBot 已剥掉唤醒前缀(如 `/`), 而 Plain 段仍是
           `"/gs帮助"` 原文, 只看 Plain 会漏掉这一类写法。
        """
        plain = self._strip_leading_mentions(self._plain_text(event))
        message_str = self._strip_leading_mentions(
            str(getattr(event, "message_str", "") or "").strip()
        )
        texts: list[str] = []
        for text in (plain, message_str):
            if text and text not in texts:
                texts.append(text)
        return texts

    def _is_gscore_only_message(self, event: AstrMessageEvent) -> bool:
        prefixes = self.GSCORE_ONLY_PREFIXES
        if not prefixes:
            return False

        texts = self._candidate_texts(event)
        if not texts:
            return False

        return any(
            self._match_prefix(text, prefix) for text in texts for prefix in prefixes
        )

    async def _convert_file(self, file_msg: File) -> GsMessage | None:
        logger.debug(f"[GsCore] 转换文件消息: {file_msg}")
        name = str(file_msg.name or "file")

        url = getattr(file_msg, "url", None)
        if isinstance(url, str) and url.startswith("http"):
            return GsMessage(type="file", data=f"{name}|{url}")

        for attr in ("file_", "url"):
            val = getattr(file_msg, attr, None)
            if isinstance(val, str) and val.startswith("base64://"):
                return GsMessage(type="file", data=f"{name}|{val}")

        file_path = getattr(file_msg, "file_", None)
        if not file_path:
            logger.warning(f"[GsCore] 文件消息缺少路径: {file_msg}")
            return None

        path = Path(str(file_path))
        if not path.exists():
            logger.warning(f"[GsCore] 文件不存在: {file_path}")
            return None

        file_val = await file_to_base64(path)
        return GsMessage(type="file", data=f"{name}|{file_val}")

    async def _convert_image(self, image_msg: Image) -> GsMessage | None:
        logger.debug(f"[GsCore] 转换图片消息: {image_msg}")
        img_path = getattr(image_msg, "url", None) or getattr(image_msg, "path", None)
        if not img_path:
            logger.warning(f"[GsCore] 图片消息缺少路径: {image_msg}")
            return None

        if isinstance(img_path, str) and img_path.startswith("http"):
            return GsMessage(type="image", data=img_path)

        file_path = Path(str(img_path))
        if not file_path.exists():
            file_path = Path(__file__).parent / str(img_path)
        if not file_path.exists():
            logger.warning(f"[GsCore] 图片文件不存在: {img_path}")
            return None

        async with aiofiles.open(file_path, "rb") as f:
            img_data = await f.read()

        base64_data = b64encode(img_data).decode("utf-8")
        return GsMessage(type="image", data=f"base64://{base64_data}")

    def _load_card(self, data: object) -> dict[str, Any] | None:
        """把 AstrBot Json 段的 data 归一成卡片 dict; 非法内容返回 None."""
        if isinstance(data, dict):
            return data
        if not isinstance(data, str) or not data:
            return None
        try:
            card = json.loads(data)
        except ValueError:
            return None
        return card if isinstance(card, dict) else None

    def _card_text(self, card: dict[str, Any]) -> str:
        """提取卡片正文, 供 core 命令匹配与历史记录使用."""
        prompt = card.get("prompt")
        prompt = prompt.strip() if isinstance(prompt, str) else ""
        title = self._card_field(card, "title")
        desc = self._card_field(card, "desc")
        url = self._card_field(card, "jumpUrl", "qqdocurl")

        lines: list[str] = []
        for item in (prompt or title, desc):
            if item and not item.isdigit() and item not in lines:
                lines.append(item)
        if url and not any(url in line for line in lines):
            lines.append(url)
        return "\n".join(lines) or "[卡片]"

    def _card_field(
        self,
        payload: object,
        *keys: str,
        depth: int = 4,
    ) -> str:
        """按字段名在嵌套 dict/list 中查找第一个非空字符串."""
        if depth <= 0:
            return ""
        if isinstance(payload, dict):
            for key in keys:
                value = payload.get(key)
                if isinstance(value, str) and value.strip():
                    return value.strip()
            children: object = payload.values()
        elif isinstance(payload, list):
            children = payload
        else:
            return ""
        for child in children:
            found = self._card_field(child, *keys, depth=depth - 1)
            if found:
                return found
        return ""

    def _convert_card(self, card_msg: Json) -> list[GsMessage]:
        """把 AstrBot Json 卡片段转换为 core 的 card 段与文本兜底."""
        logger.debug(f"[GsCore] 转换卡片消息: {card_msg}")
        card = self._load_card(card_msg.data)
        if card is None:
            return [GsMessage(type="text", data="[卡片]")]
        return [
            GsMessage(type="card", data={"type": "json", "content": card}),
            GsMessage(type="text", data=self._card_text(card)),
        ]

    def _reply_text(self, reply: Reply) -> str:
        """引用正文：优先平台解析好的纯文本，否则拼 chain 里的 Plain."""
        if reply.message_str:
            return str(reply.message_str)
        if reply.text:
            return str(reply.text)
        parts: list[str] = []
        for item in reply.chain or []:
            if isinstance(item, Plain):
                parts.append(item.text)
        return "".join(parts)

    def _node_preview(self, items: list[GsMessage]) -> str:
        lines: list[str] = [_NODE_MARK]
        for item in items:
            if item.type == "text" and item.data is not None:
                text = str(item.data).strip()
                if text:
                    lines.append(text)
            elif item.type == "image":
                lines.append("[图片]")
            elif item.type == "record":
                lines.append("[语音]")
            elif item.type == "video":
                lines.append("[视频]")
            elif item.type == "file":
                lines.append("[文件]")
            elif item.type == "card":
                lines.append("[卡片]")
        return "\n".join(lines)

    async def _parse_ob_forward(
        self,
        raw: object,
        event: AstrMessageEvent,
        depth: int,
        seen: set[str],
    ) -> list[GsMessage]:
        messages: object
        if isinstance(raw, dict) and "messages" in raw:
            messages = raw["messages"]
        else:
            messages = raw
        if not isinstance(messages, list):
            return [GsMessage(type="text", data=_NODE_MARK)]

        items: list[GsMessage] = []
        for entry in messages:
            if not isinstance(entry, dict):
                continue
            payload = entry
            if (
                "type" in entry
                and entry["type"] == "node"
                and "data" in entry
                and isinstance(entry["data"], dict)
            ):
                payload = entry["data"]

            nickname = ""
            if "sender" in payload and isinstance(payload["sender"], dict):
                sender = payload["sender"]
                if "nickname" in sender and sender["nickname"]:
                    nickname = str(sender["nickname"])
            elif "name" in payload and payload["name"]:
                nickname = str(payload["name"])
            if nickname:
                items.append(GsMessage(type="text", data=f"{nickname}:"))

            content: object = None
            if "content" in payload:
                content = payload["content"]
            elif "message" in payload:
                content = payload["message"]
            if isinstance(content, str) and content:
                items.append(GsMessage(type="text", data=content))
            elif isinstance(content, list):
                items.extend(
                    await self._ob_dict_segs_to_gs(content, event, depth, seen)
                )
        return items if items else [GsMessage(type="text", data=_NODE_MARK)]

    def _forward_id_from_dict(self, data: dict[str, object]) -> str:
        if "id" in data and data["id"] is not None:
            return str(data["id"])
        if "message_id" in data and data["message_id"] is not None:
            return str(data["message_id"])
        return ""

    async def _ob_dict_segs_to_gs(
        self,
        segs: list[object],
        event: AstrMessageEvent,
        depth: int,
        seen: set[str],
    ) -> list[GsMessage]:
        items: list[GsMessage] = []
        for seg in segs:
            if not isinstance(seg, dict):
                continue
            typ = str(seg["type"]) if "type" in seg and seg["type"] is not None else ""
            data = seg["data"] if "data" in seg and isinstance(seg["data"], dict) else {}
            if typ == "text" and "text" in data:
                items.append(GsMessage(type="text", data=str(data["text"])))
            elif typ == "image":
                url = data["url"] if "url" in data else (data["file"] if "file" in data else "")
                if url:
                    items.append(GsMessage(type="image", data=str(url)))
            elif typ == "at" and "qq" in data:
                items.append(GsMessage(type="at", data=str(data["qq"])))
            elif typ == "json":
                raw = data["data"] if "data" in data else data
                items.extend(self._convert_card(Json(data=raw)))
            elif typ in {"forward", "forward_msg"}:
                fid = self._forward_id_from_dict(data)
                if fid:
                    items.append(GsMessage(type="text", data=_NODE_MARK))
                    items.extend(
                        await self._fetch_forward_items(event, fid, depth + 1, seen)
                    )
                else:
                    items.append(GsMessage(type="text", data=_NODE_MARK))
        return items

    async def _fetch_forward_items(
        self,
        event: AstrMessageEvent,
        forward_id: str,
        depth: int = 0,
        seen: set[str] | None = None,
    ) -> list[GsMessage]:
        visited = seen if seen is not None else set()
        if not forward_id or forward_id in visited or depth >= _NODE_MAX_DEPTH:
            return [GsMessage(type="text", data=_NODE_MARK)]
        visited.add(forward_id)
        platform_id = event.get_platform_id()
        platform = self.context.get_platform_inst(platform_id) if platform_id else None
        if platform is None or event.get_platform_name() != "aiocqhttp":
            return [GsMessage(type="text", data=_NODE_MARK)]
        bot = platform.get_client()
        try:
            raw = await bot.call_action("get_forward_msg", id=forward_id)
        except Exception as exc:
            logger.warning(f"[GsCore] 拉取合并转发失败: {exc}")
            return [GsMessage(type="text", data=_NODE_MARK)]
        return await self._parse_ob_forward(raw, event, depth, visited)

    async def _chain_to_node_items(
        self,
        chain: list[object],
        event: AstrMessageEvent,
        depth: int = 0,
        seen: set[str] | None = None,
    ) -> list[GsMessage]:
        visited = seen if seen is not None else set()
        items: list[GsMessage] = []
        for item in chain:
            if isinstance(item, Forward):
                items.append(GsMessage(type="text", data=_NODE_MARK))
                items.extend(
                    await self._fetch_forward_items(event, str(item.id), depth + 1, visited)
                )
                continue
            if isinstance(item, (Node, Nodes)):
                items.extend(
                    await self._flatten_nodes(item, event, depth + 1, visited)
                )
                continue
            items.extend(await self._build_single_content(item, event, from_reply=True))
        return items

    async def _flatten_nodes(
        self,
        msg: Node | Nodes,
        event: AstrMessageEvent,
        depth: int,
        seen: set[str],
    ) -> list[GsMessage]:
        if depth >= _NODE_MAX_DEPTH:
            return [GsMessage(type="text", data=_NODE_MARK)]
        items: list[GsMessage] = [GsMessage(type="text", data=_NODE_MARK)]
        nodes = msg.nodes if isinstance(msg, Nodes) else [msg]
        for node in nodes:
            if node.name:
                items.append(GsMessage(type="text", data=f"{node.name}:"))
            items.extend(
                await self._chain_to_node_items(node.content or [], event, depth, seen)
            )
        return items

    async def _forward_to_node(
        self, msg: Forward, event: AstrMessageEvent
    ) -> GsMessage:
        return GsMessage(
            type="node",
            data=await self._fetch_forward_items(event, str(msg.id)),
        )

    async def _nodes_to_node(
        self, msg: Node | Nodes, event: AstrMessageEvent
    ) -> GsMessage:
        items = await self._flatten_nodes(msg, event, 0, set())
        return GsMessage(
            type="node",
            data=items if items else [GsMessage(type="text", data=_NODE_MARK)],
        )

    async def _convert_at(
        self, msg: At, event: AstrMessageEvent
    ) -> list[GsMessage]:
        """转换 @ 段.

        @机器人自身统一回填成上报时的 ``bot_self_id``(保留 at 触发语义, 且不占用
        @查询 的目标位); @其他人尽量解析成真实 QQ, 解析不到原样保留.

        Args:
            msg: AstrBot 的 At 段.
            event: 当前消息事件.

        Returns:
            core 侧的 at 段列表; 空 @ 返回空列表.
        """
        value = str(msg.qq)
        if not value:
            return []

        if event.get_platform_name() in QQ_OFFICIAL_PLATFORMS:
            # 与 _report_message 同口径
            bot_self_id = event.get_platform_id() or event.get_self_id()
            if value in QQ_OFFICIAL_PLATFORMS or value == event.get_self_id():
                # "@机器人自身" 与身份解析无关, 始终回填
                return [GsMessage(type="at", data=bot_self_id)]
            if self.OFFICIAL_RESOLVE_IDENTITY and value != "all":
                cache_key = ("at", bot_self_id, value)
                cached = self._cache_get(cache_key)
                if cached is not _MISS:
                    return [GsMessage(type="at", data=cast(str, cached))]
                api = await self._get_qq_official_api()
                if api is not None:
                    try:
                        resolved = await api.resolve_qq(bot_self_id, value)
                    except Exception as exc:  # noqa: BLE001 - 解析失败保留原值
                        logger.debug(f"[GsCore] 解析 @ 用户 OpenID 到 QQ 失败: {exc}")
                    else:
                        if resolved:
                            value = str(resolved)
                            self._cache_put(cache_key, value)
        return [GsMessage(type="at", data=value)]

    async def _build_single_content(
        self,
        msg: object,
        event: AstrMessageEvent,
        *,
        from_reply: bool = False,
    ) -> list[GsMessage]:
        """把单个 AstrBot 消息段转换为 core 消息段."""
        if isinstance(msg, Image):
            image_data = await self._convert_image(msg)
            return [image_data] if image_data else []
        if isinstance(msg, File):
            file_data = await self._convert_file(msg)
            return [file_data] if file_data else []
        if isinstance(msg, Plain):
            return [GsMessage(type="text", data=msg.text)]
        if isinstance(msg, At):
            return await self._convert_at(msg, event)
        if isinstance(msg, Forward):
            return [await self._forward_to_node(msg, event)]
        if isinstance(msg, (Node, Nodes)):
            return [await self._nodes_to_node(msg, event)]
        if isinstance(msg, Json):
            return self._convert_card(msg)

        # 引用消息内经常会带 Json/Face 等 core 不消费的消息段；这些不应阻止
        # 当前消息里的命令文本继续上报。
        if not from_reply:
            logger.warning(f"[GsCore] 不支持的消息类型: {type(msg)}")
        return []

    async def _build_content(self, event: AstrMessageEvent) -> list[GsMessage]:
        """把 AstrBot 消息链转换为上报 core 的 GsMessage 列表.

        当前消息的文本/at/图片优先, 引用与合并转发作为上下文附在末尾,
        避免命令匹配先看到 reply/node。
        """
        current_message: list[GsMessage] = []
        quoted_context: list[GsMessage] = []

        for msg in event.get_messages():
            if isinstance(msg, Reply):
                quoted_context.append(GsMessage(type="reply_id", data=str(msg.id)))
                reply_text = self._reply_text(msg)
                quoted_nodes: list[GsMessage] = []
                for reply_msg in msg.chain or []:
                    if isinstance(reply_msg, Image):
                        quoted_context.extend(
                            await self._build_single_content(
                                reply_msg, event, from_reply=True
                            )
                        )
                    elif isinstance(reply_msg, File):
                        quoted_context.extend(
                            await self._build_single_content(
                                reply_msg, event, from_reply=True
                            )
                        )
                    elif isinstance(reply_msg, Json):
                        card = self._load_card(reply_msg.data)
                        card_text = self._card_text(card) if card else ""
                        if card_text and card_text not in reply_text:
                            if not reply_text or reply_text == "[卡片]":
                                reply_text = card_text
                            else:
                                reply_text = f"{reply_text}\n{card_text}"
                    elif isinstance(reply_msg, Forward):
                        node = await self._forward_to_node(reply_msg, event)
                        quoted_nodes.append(node)
                    elif isinstance(reply_msg, (Node, Nodes)):
                        node = await self._nodes_to_node(reply_msg, event)
                        quoted_nodes.append(node)
                if quoted_nodes:
                    first = quoted_nodes[0]
                    node_items: list[GsMessage] = []
                    if isinstance(first.data, list):
                        for raw in first.data:
                            if isinstance(raw, GsMessage):
                                node_items.append(raw)
                    preview = self._node_preview(node_items) if node_items else _NODE_MARK
                    if not reply_text or _NODE_MARK not in reply_text:
                        reply_text = preview if not reply_text else f"{_NODE_MARK}\n{reply_text}"
                quoted_context.append(GsMessage(type="reply", data=reply_text))
                quoted_context.extend(quoted_nodes)
                continue

            current_message.extend(await self._build_single_content(msg, event))

        return current_message + quoted_context

    @filter.event_message_type(EventMessageType.ALL)
    async def on_all_message(self, event: AstrMessageEvent) -> None:
        # 幂等: 连接循环若已退出(超过最大重试次数)则重新拉起
        await self.client.start()

        pn = event.get_platform_name()
        # bot_id在gscore内部数据库具有唯一标识符，修改将会造成breaking change
        bot_id = PLATFORM_BOT_ID_ALIASES.get(pn, pn)
        # bot_self_id 使用平台实例 id, 下发时据此路由回对应平台
        platform_id = event.get_platform_id() or event.get_self_id()
        pm = 1 if event.is_admin() else 6

        # 元事件(进群/退群/戳一戳)优先: 命中则单独成包上报, 不进普通消息流程
        meta_msg = build_meta_receive(event, bot_id, platform_id, pm)
        if meta_msg is not None:
            logger.info(f"【发送】[gsuid-core][Meta]: {meta_msg.content[0].type}")
            await self.client.report(meta_msg)
            return

        # 前缀判定必须在任何提前返回/异常之前定下来, 否则"该拦不拦"会漏
        gscore_only = self._is_gscore_only_message(event)
        if not gscore_only and self._strict_only():
            # 白名单模式: 未命中前缀的消息不转发给 core, 交回 AstrBot 正常处理
            return

        try:
            await self._report_message(event, bot_id, platform_id, pm)
        finally:
            if gscore_only:
                # 按 AstrBot 文档显式阻断事件传播, 不参与后续 LLM 等流程;
                # 上报失败也要拦, 否则 AstrBot 会替 core 抢答
                event.stop_event()
                logger.info(
                    "[GsCore] 当前消息命中GSCORE_ONLY_PREFIXES，已调用 stop_event() 拦截后续 AstrBot LLM 流程"
                )

    def _probe_official_api(self) -> bool:
        """同步探测 qq-official-api 服务是否已注册(不等待、不抛异常)."""
        registry = getattr(self.context, "service", None)
        probe = getattr(registry, "probe", None) if registry is not None else None
        if not callable(probe):
            return False
        return bool(probe(_QQ_OFFICIAL_PLUS_ID, _QQ_OFFICIAL_API_SERVICE))

    def _log_official_api_state(self, ready: bool) -> None:
        """官机解析状态变化时打一条 info 日志(状态未变则静默).

        Args:
            ready: 服务是否可用.
        """
        if ready == self._official_api_seen:
            return
        self._official_api_seen = ready
        if not ready:
            logger.info(
                "[GsCore] 未接入 qq-official-api(官机增强插件未装/未启用), "
                "QQ 官方机器人消息按 OpenID 上报"
            )
        elif not self.OFFICIAL_RESOLVE_IDENTITY:
            logger.info(
                "[GsCore] 已接入 qq-official-api, 但 OFFICIAL_RESOLVE_IDENTITY=false, "
                "QQ 官方机器人消息仍按 OpenID 上报"
            )
        else:
            logger.info(
                "[GsCore] 已接入 qq-official-api, QQ 官方机器人身份将解析为真实 QQ, "
                "并复用 onebot 绑定(可用 OFFICIAL_RESOLVE_IDENTITY 关闭)"
            )

    async def _get_qq_official_api(self):
        """获取 QQ 官机增强插件暴露的 qq-official-api 服务句柄.

        未安装/未启用该插件, 或 ``OFFICIAL_RESOLVE_IDENTITY`` 关闭时返回 None,
        调用方回退到原始 OpenID. 先用同步的 ``probe`` 探一下, 缺失时不必靠
        require 抛异常(每条消息都会走到这里).

        Returns:
            服务句柄; 服务不可用或已关闭解析时为 None.
        """
        if not self.OFFICIAL_RESOLVE_IDENTITY:
            return None
        ready = self._probe_official_api()
        self._log_official_api_state(ready)
        if not ready:
            return None
        registry = self.context.service
        try:
            return await registry.require(
                _QQ_OFFICIAL_PLUS_ID,
                _QQ_OFFICIAL_API_SERVICE,
                timeout=0,
            )
        except ServiceUnavailableError:
            logger.debug(
                "[GsCore] qq-official-api 服务当前不可用, 官方机器人消息仍按 OpenID 上报"
            )
            return None

    async def _resolve_official_identity(
        self, event: AstrMessageEvent, platform_id: str
    ) -> tuple[str | None, str | None]:
        """把 QQ 官方机器人的 OpenID 解析为真实 QQ 号.

        映射来自 QQ 官机增强插件的 qq-official-api 服务(由管理员在其面板确认),
        解析不到时返回 None. 结果按 ``(platform_id, sender_openid, group_openid)``
        缓存 ``_RESOLVE_CACHE_TTL`` 秒.

        Args:
            event: 当前消息事件.
            platform_id: 平台实例 id, 同时作为服务查询的 target.

        Returns:
            ``(用户 QQ 号, 群 QQ 号)``, 任一项无管理员确认的映射时为 None.
        """
        if not self.OFFICIAL_RESOLVE_IDENTITY:
            return None, None

        sender_openid = str(event.get_sender_id() or "").strip()
        group_openid = str(event.get_group_id() or "").strip()

        cache_key = ("identity", platform_id, sender_openid, group_openid)
        cached = self._cache_get(cache_key)
        if cached is not _MISS:
            return cast(tuple[str | None, str | None], cached)

        api = await self._get_qq_official_api()
        if api is None:
            # 不缓存: 装好/启用插件后应立即生效
            return None, None

        sender_qq: str | None = None
        if sender_openid:
            try:
                sender_qq = await api.resolve_qq(platform_id, sender_openid)
            except Exception as exc:  # noqa: BLE001 - 解析失败不应中断消息上报
                logger.warning(f"[GsCore] 解析用户 OpenID 到 QQ 失败: {exc}")

        group_qq: str | None = None
        if group_openid:
            try:
                group_qq = await api.resolve_group_qq(platform_id, group_openid)
            except Exception as exc:  # noqa: BLE001 - 解析失败不应中断消息上报
                logger.warning(f"[GsCore] 解析群 OpenID 到群号失败: {exc}")

        result = (
            str(sender_qq) if sender_qq else None,
            str(group_qq) if group_qq else None,
        )
        logger.debug(
            "[GsCore] 官方身份解析: user {} -> {} | group {} -> {}".format(
                sender_openid or "-",
                result[0] or "未确认",
                group_openid or "-",
                result[1] or "未配对",
            )
        )
        self._cache_put(cache_key, result)
        return result

    def _audit_identity_switch(
        self,
        platform_id: str,
        sender_openid: str,
        sender_qq: str,
        group_openid: str | None,
        group_qq: str | None,
    ) -> None:
        """身份归属变更留痕: 首次解析或映射变更时打 info, 其余降 debug.

        Args:
            platform_id: 平台实例 id.
            sender_openid: 原始 OpenID.
            sender_qq: 解析出的真实 QQ.
            group_openid: 原始群 OpenID(私聊为 None).
            group_qq: 解析出的真实群号(私聊/未配对为 None).
        """
        detail = (
            f"user {sender_openid} -> {sender_qq}"
            + (f" | group {group_openid} -> {group_qq}" if group_qq else "")
            + f" | platform={platform_id}"
        )
        key = f"{platform_id}:{sender_openid}"
        if self._audit_seen.get(key) == sender_qq:
            logger.debug(f"[GsCore] 官机身份按 bot_id=onebot 上报(复用绑定): {detail}")
            return
        if len(self._audit_seen) >= _AUDIT_MAX:
            self._audit_seen.clear()
        self._audit_seen[key] = sender_qq
        logger.info(
            f"[GsCore] 官机身份已解析, 按 bot_id=onebot 上报以复用 onebot 绑定: {detail}"
        )

    # ------------------------------------------------------------------
    # 身份回退: core 回"未绑定"时改用 OpenID 重试一次
    # ------------------------------------------------------------------
    def _fallback_cache_hit(self, platform_id: str, openid: str) -> bool:
        """该 openid 是否已在 TTL 内被判定为"onebot 侧没有数据"."""
        key = (platform_id, openid)
        deadline = self._fallback_cache.get(key)
        if deadline is None:
            return False
        if time.monotonic() >= deadline:
            self._fallback_cache.pop(key, None)
            return False
        return True

    def _remember_fallback(self, platform_id: str, openid: str) -> None:
        if len(self._fallback_cache) >= _AUDIT_MAX:
            self._fallback_cache.clear()
        self._fallback_cache[(platform_id, openid)] = time.monotonic() + self._fallback_ttl

    def _register_pending(self, platform_id: str, msg_id: str, alt: MessageReceive) -> None:
        """登记"等待 core 首次回复"的消息, 超出窗口自动失效."""
        now = time.monotonic()
        if len(self._fallback_pending) >= _FALLBACK_PENDING_MAX:
            for key, item in list(self._fallback_pending.items()):
                if item.deadline <= now:
                    self._fallback_pending.pop(key, None)
            if len(self._fallback_pending) >= _FALLBACK_PENDING_MAX:
                self._fallback_pending.clear()
        self._fallback_pending[(platform_id, msg_id)] = _PendingFallback(
            alt=alt, deadline=now + _FALLBACK_WINDOW
        )

    def _fallback_denied(self, event: AstrMessageEvent) -> bool:
        """命中禁用前缀的指令不参与回退(避免重复执行写操作)."""
        text = self._plain_text(event)
        return any(text.startswith(p) for p in self._fallback_deny)

    @staticmethod
    def _outbound_text(msg: object) -> str:
        parts: list[str] = []
        for seg in getattr(msg, "content", None) or []:
            if getattr(seg, "type", None) == "text":
                data = getattr(seg, "data", None)
                if data:
                    parts.append(str(data))
        return "".join(parts)

    async def _on_outbound(self, msg: object) -> str:
        """发送前判定这条回复是否要拦下并触发身份回退.

        Returns:
            ``"drop"`` 表示拦下这一帧(已触发重试), ``"send"`` 表示正常发送.
        """
        if not self.OFFICIAL_IDENTITY_FALLBACK:
            return "send"
        platform_id = str(getattr(msg, "bot_self_id", "") or "")
        msg_id = str(getattr(msg, "msg_id", "") or "")
        key = (platform_id, msg_id)
        pending = self._fallback_pending.get(key)
        if pending is None:
            return "send"
        # 首帧非"未绑定"或已过窗口: 本条消息不再考虑回退
        if pending.state != "awaiting" or time.monotonic() > pending.deadline:
            self._fallback_pending.pop(key, None)
            return "send"
        text = self._outbound_text(msg).lower()
        if not text or not any(p in text for p in self._fallback_patterns):
            self._fallback_pending.pop(key, None)
            return "send"

        pending.state = "replaying"
        openid = str(pending.alt.user_id or "")
        self._remember_fallback(platform_id, openid)
        logger.info(
            "[GsCore] 官机身份回退: core 回复未绑定, 改用 OpenID 重试一次 "
            f"(openid={openid} | platform={platform_id})"
        )
        task = asyncio.create_task(self._replay_alt(pending))
        self._fallback_tasks.add(task)
        task.add_done_callback(self._fallback_tasks.discard)
        return "drop"

    async def _replay_alt(self, pending: _PendingFallback) -> None:
        """把同一入站消息换成 OpenID 身份重放一次."""
        try:
            await self.client.report(pending.alt)
        except Exception as exc:  # noqa: BLE001 - 重试失败只记日志, 不影响主流程
            logger.warning(f"[GsCore] 官机身份回退重试失败: {exc}")

    def _platform_appid(self, platform_id: str) -> str:
        """从平台实例上取官机 AppID(取不到返回空串)."""
        platform = self.context.get_platform_inst(platform_id) if platform_id else None
        if platform is None:
            return ""
        appid = getattr(platform, "appid", "")
        if appid:
            return str(appid)
        config = getattr(platform, "config", None)
        if isinstance(config, dict):
            return str(config.get("appid") or "")
        return ""

    def _official_avatar(
        self, event: AstrMessageEvent, platform_id: str, sender_qq: str | None
    ) -> str:
        """取 QQ 官方机器人消息的头像 URL(真实QQ -> sender_avatar -> AppID 头像 -> 空串).

        Args:
            event: 当前消息事件.
            platform_id: 平台实例 id.
            sender_qq: 已解析的真实 QQ 号(可能为 None).

        Returns:
            头像 URL; 无法确定时为空串.
        """
        if sender_qq:
            return f"https://q1.qlogo.cn/g?b=qq&nk={sender_qq}&s=640"
        extra = event.get_extra("sender_avatar")
        if isinstance(extra, str) and extra.startswith(("http://", "https://")):
            return extra
        appid = self._platform_appid(platform_id)
        sender_openid = str(event.get_sender_id() or "")
        if appid and sender_openid:
            return f"https://q.qlogo.cn/qqapp/{appid}/{sender_openid}/100"
        return ""

    async def _report_message(
        self,
        event: AstrMessageEvent,
        bot_id: str,
        platform_id: str,
        pm: int,
    ) -> None:
        """把普通消息打包上报 core."""
        pn = event.get_platform_name()
        content = await self._build_content(event)
        if not content:
            return

        user_id = str(event.get_sender_id())
        group_id = event.get_group_id() or _onebot_temp_group_id(event) or None
        is_group = event.get_message_type() == MessageType.GROUP_MESSAGE

        # 官方机器人默认以自身平台名作为 bot_id; 但 gsuid_core 的用户数据按
        # (bot_id, user_id) 隔离, 若能把 OpenID 解析成真实 QQ/群号, 就改按
        # bot_id=onebot 上报, 以复用用户已有的 onebot 绑定 (一次绑定两端通用).
        report_bot_id = bot_id
        avatar = ""
        sender_openid = ""
        group_openid: str | None = None
        converted = False
        if pn in QQ_OFFICIAL_PLATFORMS:
            sender_openid = str(event.get_sender_id())
            group_openid = group_id
            # 之前已被判定"onebot 侧没有数据"的用户, TTL 内直接按 OpenID 上报,
            # 省掉"先切过去、被回未绑定、再回退"的一整轮
            cached_openid = (
                self.OFFICIAL_IDENTITY_FALLBACK
                and self._fallback_cache_hit(platform_id, sender_openid)
            )
            if cached_openid:
                sender_qq, group_qq = None, None
                logger.debug(
                    f"[GsCore] 官机身份回退缓存命中, 仍按 OpenID 上报(openid={sender_openid})"
                )
            else:
                # 官方机器人 user_id/group_id 是 OpenID, 需要转成真实 QQ 号再上报 core
                sender_qq, group_qq = await self._resolve_official_identity(
                    event, platform_id
                )
            # 群聊必须 user+group 都解析成功才动字段, 否则会混进同一命名空间
            if sender_qq and (not is_group or group_qq):
                converted = True
                user_id = sender_qq
                group_id = group_qq or group_id
                report_bot_id = "onebot"
                self._audit_identity_switch(
                    platform_id, sender_openid, sender_qq, group_openid, group_qq
                )
            elif cached_openid:
                pass  # 缓存命中, 属于预期行为, 不再告警
            elif not sender_qq:
                self._warn_once(
                    f"user:{platform_id}:{sender_openid}",
                    "[GsCore] 未找到该用户的 OpenID→QQ 映射(需管理员在 QQ官机增强 面板确认), "
                    "仍按 OpenID 上报 "
                    f"(openid={sender_openid})",
                )
            else:
                self._warn_once(
                    f"group:{platform_id}:{group_openid}",
                    f"[GsCore] 群 {group_openid} 暂无 OpenID→群号映射(需管理员在 QQ官机增强 "
                    "面板完成群配对), 该群消息仍按 OpenID 上报",
                )
            avatar = self._official_avatar(event, platform_id, sender_qq)
        elif pn == "aiocqhttp":
            avatar = f"https://q1.qlogo.cn/g?b=qq&nk={user_id}&s=640"

        sender = {"nickname": event.get_sender_name(), "avatar": avatar}
        # 非 onebot 平台下发时以 msg_id 回读会话 id(core 会原样带回)
        msg_id = event.get_session_id()
        msg = MessageReceive(
            bot_id=report_bot_id,
            bot_self_id=platform_id,
            user_type=("group" if is_group else "direct"),
            group_id=group_id,
            user_id=user_id,
            sender=sender,
            content=content,
            msg_id=msg_id,
            user_pm=pm,
        )
        logger.info(f"【发送】[gsuid-core]: {msg.bot_id} <- {pn}/{platform_id}")

        # 发生过身份切换时, 预构造 OpenID 版帧: core 回"未绑定"就用它重试一次
        if (
            converted
            and self.OFFICIAL_IDENTITY_FALLBACK
            and not self._fallback_denied(event)
        ):
            self._register_pending(
                platform_id,
                msg_id,
                MessageReceive(
                    bot_id=bot_id,
                    bot_self_id=platform_id,
                    user_type=("group" if is_group else "direct"),
                    group_id=group_openid,
                    user_id=sender_openid,
                    sender={
                        "nickname": sender["nickname"],
                        "avatar": self._official_avatar(event, platform_id, None),
                    },
                    content=content,
                    msg_id=msg_id,
                    user_pm=pm,
                ),
            )

        await self.client.report(msg)

    @filter.permission_type(filter.PermissionType.ADMIN)
    @filter.command("连接 core", alias={"连接core", "链接 core", "链接core"})
    async def connect_core(
        self, event: AstrMessageEvent
    ) -> AsyncGenerator[MessageEventResult, None]:
        """手动重连 gsuid_core."""
        await self.client.start()
        for _ in range(6):
            if self.client.is_connected:
                break
            await asyncio.sleep(0.5)
        if self.client.is_connected:
            yield event.plain_result("链接成功！")
        else:
            yield event.plain_result("正在尝试连接core, 请稍后通过日志确认连接状态...")


async def file_to_base64(file_path: Path) -> str:
    async with aiofiles.open(str(file_path), "rb") as file:
        file_content = await file.read()
    return b64encode(file_content).decode("utf-8")
