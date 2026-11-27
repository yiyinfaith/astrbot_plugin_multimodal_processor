"""AIGen 风格的文件材料收集会话与 /设置 菜单。

工作流：
1. 用户发送 /文件处理（或 /Word、/Excel、/PPT、/PDF 等中文入口）启动收集；
2. 连续发送文档文件、图片、引用消息与多段文字说明，期间不逐条刷屏；
3. 可随时发送 /设置 调整本次模式、Word 主题、排版密度、图片理解与首页预览图，
   发送 /设置重置 恢复默认，发送 /清除失败项 清理读取失败记录，发送 /取消 放弃；
4. 发送 /生成 提交处理：纯格式转换走本地直出，其余分析/生成/修改交由主对话 LLM 工具链完成；
5. 全程使用会话级临时目录，无持久化工作区概念，完成/取消/超时后自动清理。
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from pathlib import Path
import re
import shutil
import tempfile
from time import monotonic
from typing import Any
from urllib.parse import urlsplit
from uuid import uuid4

from ...core.log import log
from ...core.media import collect_refs
from .constants import (
    ALL_OFFICE_SUFFIXES,
    CONVERTIBLE_TO_PDF,
    PDF_SUFFIX,
    TEXT_SUFFIXES,
)

SUPPORTED_DOC_SUFFIXES = ALL_OFFICE_SUFFIXES | TEXT_SUFFIXES | {PDF_SUFFIX}
IMAGE_SUFFIXES = frozenset({".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif"})


def _is_image_filename(name: str) -> bool:
    if not name:
        return False
    suffix = Path(urlsplit(str(name)).path).suffix.lower()
    return suffix in IMAGE_SUFFIXES


def _is_image_file_component(comp: Any) -> bool:
    for attr in ("name", "file_name", "url", "file"):
        val = getattr(comp, attr, None)
        if isinstance(val, str) and _is_image_filename(val):
            return True
    mime = str(getattr(comp, "content_type", "") or getattr(comp, "mime_type", "") or "").lower()
    return mime.startswith("image/")

CONTROL_COMMANDS = frozenset({"生成", "取消", "设置", "设置重置", "清除失败项"})

MODE_LABELS: dict[str, str] = {
    "auto": "自动判断",
    "word": "生成 Word (.docx)",
    "excel": "生成/修改 Excel (.xlsx)",
    "ppt": "生成 PPT (.pptx)",
    "office_to_pdf": "Office 转 PDF",
    "pdf_to_word": "PDF 转 Word",
    "pdf_to_excel": "PDF 转 Excel",
    "analyze": "仅读取分析",
}

WORD_THEME_LABELS: dict[str, str] = {
    "business_report": "商务报告",
    "project_review": "项目复盘",
    "executive_brief": "高管简报",
}

DENSITY_LABELS: dict[str, str] = {
    "comfortable": "舒适",
    "compact": "紧凑",
}


def build_file_settings_menu(
    current: dict[str, Any],
    defaults: dict[str, Any],
    *,
    enable_word: bool = True,
    enable_excel: bool = True,
    enable_ppt: bool = True,
) -> tuple[list[str], dict[int, tuple[str, Any, str]]]:
    """构建类似 AIGen 的分节编号设置菜单，返回 (分节文本列表, 编号 -> (字段, 值, 说明))。"""
    mapping: dict[int, tuple[str, Any, str]] = {}
    idx = 1

    def effective(key: str) -> Any:
        return current.get(key, defaults.get(key))

    sections: list[str] = [
        "【文件处理参数设置】\n"
        "直接回复选项编号（多个用空格分隔，例如：2 7），回复 0 退出并保留原设置。\n"
        "发送 /设置重置 清除本次自定义参数；继续发材料或发送 /生成 立即提交。"
    ]

    # 1. 处理模式
    mode_options: list[tuple[str, str]] = [("auto", MODE_LABELS["auto"])]
    if enable_word:
        mode_options.append(("word", MODE_LABELS["word"]))
    if enable_excel:
        mode_options.append(("excel", MODE_LABELS["excel"]))
    if enable_ppt:
        mode_options.append(("ppt", MODE_LABELS["ppt"]))
    mode_options.extend([
        ("office_to_pdf", MODE_LABELS["office_to_pdf"]),
        ("pdf_to_word", MODE_LABELS["pdf_to_word"]),
        ("pdf_to_excel", MODE_LABELS["pdf_to_excel"]),
        ("analyze", MODE_LABELS["analyze"]),
    ])
    cur_mode = effective("mode")
    lines = ["【1. 处理模式】"]
    for val, label in mode_options:
        mark = "（当前）" if cur_mode == val else ""
        lines.append(f"  {idx}. {label}{mark}")
        mapping[idx] = ("mode", val, label)
        idx += 1
    sections.append("\n".join(lines))

    # 2. Word 样式与排版（Word 开启时展示）
    if enable_word:
        cur_theme = effective("word_theme")
        cur_density = effective("word_density")
        cur_img_review = bool(effective("enable_docx_image_review"))
        lines = ["【2. Word 排版与读取】"]
        for val, label in WORD_THEME_LABELS.items():
            mark = "（当前）" if cur_theme == val else ""
            lines.append(f"  {idx}. Word 主题：{label}{mark}")
            mapping[idx] = ("word_theme", val, f"Word 主题={label}")
            idx += 1
        for val, label in DENSITY_LABELS.items():
            mark = "（当前）" if cur_density == val else ""
            lines.append(f"  {idx}. 排版密度：{label}{mark}")
            mapping[idx] = ("word_density", val, f"排版密度={label}")
            idx += 1
        for val, label in ((True, "开启"), (False, "关闭")):
            mark = "（当前）" if cur_img_review is val else ""
            lines.append(f"  {idx}. Word 嵌入图片理解：{label}{mark}")
            mapping[idx] = ("enable_docx_image_review", val, f"Word图片理解={label}")
            idx += 1
        sections.append("\n".join(lines))

    # 3. PDF 预览图
    cur_preview = bool(effective("enable_preview"))
    lines = ["【3. PDF / 导出选项】"]
    for val, label in ((True, "开启"), (False, "关闭")):
        mark = "（当前）" if cur_preview is val else ""
        lines.append(f"  {idx}. 导出附带首页预览图：{label}{mark}")
        mapping[idx] = ("enable_preview", val, f"首页预览图={label}")
        idx += 1
    sections.append("\n".join(lines))

    return sections, mapping


def apply_file_menu_selection(
    raw: str,
    mapping: dict[int, tuple[str, Any, str]],
    current: dict[str, Any],
) -> dict[str, Any] | None:
    """解析用户回复的数字编号。返回 None 表示回复了 0（退出保留原设置）。"""
    tokens = [tok for tok in re.split(r"[\s,，、]+", (raw or "").strip()) if tok]
    if not tokens:
        raise ValueError("请输入选项编号（如 2 5），回复 0 退出设置。")
    if tokens == ["0"]:
        return None
    if "0" in tokens:
        raise ValueError("回复 0 退出设置时不能同时填写其他编号。")

    chosen = dict(current)
    seen_fields: set[str] = set()
    for tok in tokens:
        if not tok.isdigit():
            raise ValueError(f"无效的编号：{tok}。请只回复菜单里的数字编号，或回复 0 退出。")
        num = int(tok)
        if num not in mapping:
            raise ValueError(f"未知的编号：{num}。请检查菜单编号后重试，或回复 0 退出。")
        field_name, value, _ = mapping[num]
        if field_name in seen_fields:
            raise ValueError("同一项设置一次只能选择一个值，请重新回复编号。")
        seen_fields.add(field_name)
        chosen[field_name] = value
    return chosen


@dataclass
class CollectedDoc:
    original_name: str
    local_path: Path
    suffix: str
    size: int


@dataclass
class CollectedImage:
    original_name: str
    local_path: Path
    size: int


@dataclass
class FileCollectionSession:
    key: tuple[str, str, str]
    origin: str
    timeout: int
    deadline: float
    temp_dir: Path
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    finish_idle: asyncio.Event = field(default_factory=asyncio.Event)
    pending_finishes: int = 0
    docs: list[CollectedDoc] = field(default_factory=list)
    images: list[CollectedImage] = field(default_factory=list)
    texts: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    parameters: dict[str, Any] = field(default_factory=dict)
    settings_menu: dict[int, tuple[str, Any, str]] | None = None
    timer: asyncio.Task | None = None

    def __post_init__(self) -> None:
        self.finish_idle.set()

    def cleanup(self) -> None:
        if self.timer is not None and not self.timer.done():
            current = asyncio.current_task() if _has_running_loop() else None
            if self.timer is not current:
                self.timer.cancel()
        shutil.rmtree(self.temp_dir, ignore_errors=True)


def _has_running_loop() -> bool:
    try:
        asyncio.get_running_loop()
        return True
    except RuntimeError:
        return False


def _clean_control(text: str) -> str:
    return re.sub(r"^(?:[/#！!])\s*", "", (text or "").strip()).strip()


class FileCollector:
    """管理所有聊天的文件收集会话（同群同一时间仅一名发起者，按平台+会话+用户隔离）。"""

    def __init__(self, manager: Any) -> None:
        self._manager = manager
        self._sessions: dict[tuple[str, str, str], FileCollectionSession] = {}
        self._busy: set[tuple[str, str, str]] = set()
        self._tasks: set[asyncio.Task] = set()
        self._stopping = False

    @property
    def app(self) -> Any:
        return self._manager._app

    @staticmethod
    def session_key(event: Any) -> tuple[str, str, str]:
        origin = str(getattr(event, "unified_msg_origin", "") or "")
        group_id = str(getattr(event, "get_group_id", lambda: "")() or "")
        sender_id = str(getattr(event, "get_sender_id", lambda: "")() or "")
        return (origin, group_id, sender_id)

    def has_active_session(self, event: Any) -> bool:
        return self.session_key(event) in self._sessions

    async def stop(self) -> None:
        self._stopping = True
        sessions = list(self._sessions.values())
        self._sessions.clear()
        for sess in sessions:
            sess.cleanup()
        tasks = list(self._tasks)
        for t in tasks:
            t.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        self._tasks.clear()
        self._busy.clear()

    def _default_params(self) -> dict[str, Any]:
        s = self.app.settings
        return {
            "mode": "auto",
            "word_theme": "business_report",
            "word_density": "comfortable",
            "enable_docx_image_review": bool(s.file_word.enable_docx_image_review),
            "enable_preview": bool(s.file_pdf.enable_preview),
        }

    def _same_chat_owner(self, key: tuple[str, str, str]) -> FileCollectionSession | None:
        for owner, sess in self._sessions.items():
            if owner == key:
                continue
            same_chat = (
                owner[1] == key[1] and owner[0].split(":", 1)[0] == key[0].split(":", 1)[0]
                if key[1]
                else owner == key
            )
            if same_chat:
                return sess
        return None

    async def start_session(
        self,
        event: Any,
        *,
        initial_mode: str = "auto",
        initial_text: str = "",
    ) -> str | None:
        """启动（或重启）当前用户的文件收集会话，并立即收集启动消息中附带/引用的材料。"""
        if self._stopping:
            return None
        key = self.session_key(event)
        if key in self._busy:
            return "已有文件任务正在处理中，请等待结果，勿重复提交。"

        other = self._same_chat_owner(key)
        if other is not None:
            remaining = max(0, int(other.deadline - monotonic()))
            return f"本群已有用户正在录入文件材料，请等待其提交、取消或超时后再开始（剩余约{remaining}秒）。"

        # 替换旧会话
        old = self._sessions.pop(key, None)
        if old is not None:
            old.cleanup()

        timeout = max(15, int(self.app.settings.file.collection_timeout_seconds))
        temp_root = self.app.data_dir / "file_sessions"
        temp_root.mkdir(parents=True, exist_ok=True)
        temp_dir = Path(tempfile.mkdtemp(prefix=f"sess_{uuid4().hex[:8]}_", dir=str(temp_root)))

        params: dict[str, Any] = {}
        if initial_mode and initial_mode != "auto":
            params["mode"] = initial_mode

        sess = FileCollectionSession(
            key=key,
            origin=key[0],
            timeout=timeout,
            deadline=monotonic() + timeout,
            temp_dir=temp_dir,
            parameters=params,
        )
        self._sessions[key] = sess
        timer = asyncio.create_task(self._expire_session(key, sess))
        sess.timer = timer
        self._tasks.add(timer)
        timer.add_done_callback(self._tasks.discard)

        mode_hint = f"（当前模式：{MODE_LABELS.get(initial_mode, initial_mode)}）" if initial_mode != "auto" else ""
        prompt_msg = (
            f"请发送文件、图片或文字要求{mode_hint}，录入阶段发送“/设置”可设置参数，"
            f"最后发送“/生成”开始处理，{timeout}秒超时（/取消 可取消）"
        )
        await self.app.sender.text(event, prompt_msg)

        # 同时收集启动消息中顺带附带或引用的文件/图片/文字
        async with sess.lock:
            if self._sessions.get(key) is not sess:
                return None
            if initial_text.strip():
                sess.texts.append(initial_text.strip())
            await self._ingest_event_media(event, sess)
        return None

    async def handle_active_event(self, event: Any) -> bool:
        """高优先级监听器入口：仅当发起者有活跃文件收集会话时接管事件。返回 True 表示已消费。"""
        if self._stopping or getattr(event, "_buffered", False):
            return False
        key = self.session_key(event)
        sess = self._sessions.get(key)
        if sess is None:
            return False

        # 检查是否是新的启动指令（交给指令处理器重启会话）
        text, prefixed = self.app.command_text(event)
        if prefixed:
            from ...core.commands import parse_command

            parsed = parse_command(text)
            if parsed is not None and parsed.spec.category == "file":
                return False

        # 判断控制命令（需带前缀或唤醒）
        raw_text = self._raw_text(event)
        control = _clean_control(raw_text) if self._has_prefix(event, raw_text) else ""
        is_control = control in CONTROL_COMMANDS

        # 过期检查
        if monotonic() >= sess.deadline and not (is_control and control == "生成"):
            if not sess.pending_finishes:
                await self._expire_session(key, sess, notify=False)
            await self.app.sender.text(event, "文件材料收集已超时取消，请重新发送 /文件处理 开始。")
            return True

        finish = is_control and control == "生成"
        if finish:
            sess.pending_finishes += 1
            sess.finish_idle.clear()

        should_submit = False
        try:
            async with sess.lock:
                if self._sessions.get(key) is not sess:
                    if is_control:
                        await self.app.sender.text(event, "材料已提交或取消，请等待结果或重新发送 /文件处理。")
                    return True

                if is_control and control == "取消":
                    self._sessions.pop(key, None)
                    sess.cleanup()
                    await self.app.sender.text(event, "已取消本次文件材料收集。")
                    return True

                if is_control and control == "清除失败项":
                    count = len(sess.errors)
                    sess.errors.clear()
                    msg = (
                        f"已清除 {count} 项失败记录，已成功录入的文件、图片和参数均保留。"
                        "请重新发送失败的文件，最后发送 /生成；录入时限不变。"
                        if count
                        else "没有需要清除的失败项，已录入材料保持不变，可继续发送材料或 /生成。"
                    )
                    await self.app.sender.text(event, msg)
                    return True

                if is_control and control == "设置重置":
                    sess.parameters.clear()
                    sess.settings_menu = None
                    await self.app.sender.text(event, "已清除本次自定义参数，继续发送材料，最后 /生成。")
                    return True

                if is_control and control == "设置":
                    s = self.app.settings
                    sections, mapping = build_file_settings_menu(
                        sess.parameters,
                        self._default_params(),
                        enable_word=s.file_word.enable,
                        enable_excel=s.file_excel.enable,
                        enable_ppt=s.file_ppt.enable,
                    )
                    sess.settings_menu = mapping
                    await self._send_settings_menu(event, sections)
                    return True

                # 正在回复 /设置 菜单编号
                if sess.settings_menu is not None:
                    if finish:
                        sess.settings_menu = None
                    else:
                        try:
                            chosen = apply_file_menu_selection(raw_text, sess.settings_menu, sess.parameters)
                            if chosen is not None:
                                sess.parameters = chosen
                            sess.settings_menu = None
                            await self.app.sender.text(
                                event,
                                "已退出设置，保留原设置。继续发送材料，最后 /生成。"
                                if chosen is None
                                else "参数已保存。继续发送材料，最后 /生成；需要调整可再次 /设置。",
                            )
                        except ValueError as exc:
                            await self.app.sender.text(event, str(exc))
                        return True

                # 普通材料录入（或 /生成 顺带了媒体）
                if not finish and raw_text.strip():
                    if sum(len(t) for t in sess.texts) + len(raw_text) > 500_000:
                        sess.errors.append("文字要求超过 50 万字符，本条文字未录入。")
                    else:
                        sess.texts.append(raw_text.strip())
                await self._ingest_event_media(event, sess)

                if not finish:
                    return True

                # 提交校验
                if sess.errors:
                    await self.app.sender.text(
                        event,
                        "材料读取失败，未开始处理：\n"
                        + "\n".join(sess.errors)
                        + "\n发送 /清除失败项 可清除失败记录，已成功录入的材料和参数会保留；随后重新发送失败的文件，再 /生成。"
                        + "\n如需全部重来，请发送 /取消。",
                    )
                    return True

                if not sess.docs and not sess.images and not sess.texts:
                    await self.app.sender.text(
                        event,
                        "还没有收到任何文件、图片或文字要求。请发送材料后再 /生成，或发送 /取消 退出。",
                    )
                    return True

                # 锁定并弹出本会话进入执行阶段
                self._sessions.pop(key, None)
                if sess.timer is not None and not sess.timer.done():
                    sess.timer.cancel()
                self._busy.add(key)
                should_submit = True
        finally:
            if finish:
                sess.pending_finishes -= 1
                if not sess.pending_finishes:
                    sess.finish_idle.set()

        if should_submit:
            try:
                await self._submit_session(event, sess)
            finally:
                self._busy.discard(key)
        return True

    async def _expire_session(
        self,
        key: tuple[str, str, str],
        sess: FileCollectionSession,
        *,
        notify: bool = True,
    ) -> None:
        if notify:
            await asyncio.sleep(max(0.0, sess.deadline - monotonic()))
            await sess.finish_idle.wait()
        if self._stopping or self._sessions.get(key) is not sess:
            return
        self._sessions.pop(key, None)
        sess.cleanup()
        if not notify:
            return
        ctx = self._manager._context
        if ctx is None:
            return
        try:
            from astrbot.core.message.message_event_result import MessageChain

            await ctx.send_message(
                sess.origin,
                MessageChain().message(
                    f"文件材料收集已超时（{sess.timeout}秒），已取消并清理临时文件。请重新发送 /文件处理 开始。"
                ),
            )
        except Exception as exc:
            log.warning(f"[多模态处理器][文件处理] 发送收集超时提示失败: {exc}")

    # ------------------------------------------------------------------ 媒体采集
    @staticmethod
    def _raw_text(event: Any) -> str:
        parts: list[str] = []
        try:
            for comp in event.get_messages():
                if type(comp).__name__.lower() == "plain" or str(getattr(comp, "type", "")).lower() == "plain":
                    parts.append(str(getattr(comp, "text", "") or ""))
        except Exception:
            parts = []
        text = " ".join(p for p in parts if p).strip()
        if text:
            return text
        return str(getattr(event, "message_str", "") or "").strip()

    def _has_prefix(self, event: Any, raw_text: str) -> bool:
        stripped = (raw_text or "").lstrip()
        if stripped.startswith(("/", "#", "!", "！")):
            return True
        for prefix in self.app._wake_prefixes():
            if prefix and stripped.startswith(prefix):
                return True
        return bool(getattr(event, "is_at_or_wake_command", False))

    async def _ingest_event_media(self, event: Any, sess: FileCollectionSession) -> None:
        """从当前消息及引用消息中提取所有文件与图片并保存到会话临时目录。"""
        max_bytes = self.app.settings.file.max_file_size_mb * 1024 * 1024
        seen_ids: set[int] = set()

        # 1. 遍历消息链与引用链中的真实组件
        components = self._iter_media_components(event)
        for comp in components:
            if id(comp) in seen_ids:
                continue
            seen_ids.add(id(comp))
            cname = type(comp).__name__.lower()
            ctype = str(getattr(comp, "type", "")).lower()
            is_file = cname == "file" or ctype == "file"
            is_img = cname == "image" or ctype == "image"
            if not (is_file or is_img):
                continue
            try:
                if is_img or (is_file and _is_image_file_component(comp)):
                    await self._save_image_component(event, comp, sess, max_bytes)
                else:
                    await self._save_file_component(event, comp, sess, max_bytes)
            except Exception as exc:
                name = getattr(comp, "name", None) or ("图片" if is_img else "文件")
                log.warning(f"[多模态处理器][文件处理] 收集材料失败 ({name}): {exc}")
                if len(sess.errors) < 5:
                    sess.errors.append(f"{name}：{exc}")

    @staticmethod
    def _iter_media_components(event: Any) -> list[Any]:
        out: list[Any] = []
        try:
            chain = list(event.get_messages())
        except Exception:
            chain = list(getattr(getattr(event, "message_obj", None), "message", None) or [])
        for seg in chain:
            name = type(seg).__name__.lower()
            ctype = str(getattr(seg, "type", "")).lower()
            if name == "reply" or ctype == "reply":
                nested = getattr(seg, "chain", None) or []
                for sub in nested:
                    sname = type(sub).__name__.lower()
                    if sname != "reply":
                        out.append(sub)
            else:
                out.append(seg)
        return out

    async def _resolve_component_path(
        self, event: Any, comp: Any, sess: FileCollectionSession, is_image: bool
    ) -> tuple[Path | None, str]:
        name = str(getattr(comp, "name", "") or "").strip()
        if is_image:
            conv = getattr(comp, "convert_to_file_path", None)
            if callable(conv):
                p = await conv()
                if p and Path(p).is_file():
                    return Path(p), name or Path(p).name
        else:
            getter = getattr(comp, "get_file", None)
            if callable(getter):
                p = await getter()
                if p and Path(p).is_file():
                    return Path(p), name or Path(p).name

        # 回退到本插件统一的 MediaResolver（支持本地路径、HTTP 安全下载、OneBot get_file/get_group_file_url）
        refs = [r for r in collect_refs(event) if r.component is comp]
        if refs:
            dl_dir = sess.temp_dir / "dl"
            dl_dir.mkdir(parents=True, exist_ok=True)
            media = await self.app.resolver.fetch(
                event,
                refs[0],
                dl_dir,
                self.app.settings.file.max_file_size_mb * 1024 * 1024,
            )
            return media.path, name or media.name or media.path.name
        return None, name

    async def _save_file_component(
        self, event: Any, comp: Any, sess: FileCollectionSession, max_bytes: int
    ) -> None:
        src_path, original_name = await self._resolve_component_path(event, comp, sess, is_image=False)
        if src_path is None or not src_path.is_file():
            raise ValueError("无法读取文件内容，请重新发送该文件。")

        display_name = Path(original_name or src_path.name).name or src_path.name
        suffix = Path(display_name).suffix.lower() or src_path.suffix.lower()
        if _is_image_filename(display_name) or suffix in IMAGE_SUFFIXES:
            await self._copy_image_file(src_path, display_name, sess, max_bytes)
            return
        if suffix not in SUPPORTED_DOC_SUFFIXES:
            raise ValueError(
                f"不支持的文件格式（{suffix or '无后缀'}）；支持 Word/Excel/PPT/PDF 及常见文本/代码文件。"
            )
        size = src_path.stat().st_size
        if size > max_bytes:
            raise ValueError(
                f"文件过大（{size / 1024 / 1024:.1f} MB），超过限制 {self.app.settings.file.max_file_size_mb} MB。"
            )
        dest = self._unique_dest(sess.temp_dir / "docs", display_name)
        await asyncio.to_thread(shutil.copy2, src_path, dest)
        sess.docs.append(CollectedDoc(original_name=display_name, local_path=dest, suffix=suffix, size=size))

    async def _save_image_component(
        self, event: Any, comp: Any, sess: FileCollectionSession, max_bytes: int
    ) -> None:
        src_path, original_name = await self._resolve_component_path(event, comp, sess, is_image=True)
        if src_path is None or not src_path.is_file():
            raise ValueError("无法读取图片内容，请重新发送。")
        display_name = Path(original_name or src_path.name).name or f"image_{len(sess.images) + 1}.png"
        await self._copy_image_file(src_path, display_name, sess, max_bytes)

    async def _copy_image_file(
        self, src_path: Path, display_name: str, sess: FileCollectionSession, max_bytes: int
    ) -> None:
        size = src_path.stat().st_size
        if size > max_bytes:
            raise ValueError(
                f"图片过大（{size / 1024 / 1024:.1f} MB），超过限制 {self.app.settings.file.max_file_size_mb} MB。"
            )
        dest = self._unique_dest(sess.temp_dir / "images", display_name)
        await asyncio.to_thread(shutil.copy2, src_path, dest)
        sess.images.append(CollectedImage(original_name=display_name, local_path=dest, size=size))

    @staticmethod
    def _unique_dest(directory: Path, filename: str) -> Path:
        directory.mkdir(parents=True, exist_ok=True)
        safe = re.sub(r'[\\/:*?"<>|]+', "_", Path(filename).name).strip() or "file"
        candidate = directory / safe
        if not candidate.exists():
            return candidate
        stem, suffix = candidate.stem, candidate.suffix
        for i in range(2, 1000):
            alt = directory / f"{stem}_{i}{suffix}"
            if not alt.exists():
                return alt
        return directory / f"{stem}_{uuid4().hex[:6]}{suffix}"

    # ------------------------------------------------------------------ 菜单发送
    async def _send_settings_menu(self, event: Any, sections: list[str]) -> None:
        platform = str(getattr(event, "get_platform_name", lambda: "")() or "")
        if platform == "aiocqhttp":
            try:
                from astrbot.api.message_components import Node, Nodes, Plain

                bot_id = str(getattr(event, "get_self_id", lambda: "")() or "")
                nodes = [
                    Node(uin=bot_id, name="文件处理参数设置", content=[Plain(section)])
                    for section in sections
                ]
                await event.send(event.chain_result([Nodes(nodes=nodes)]))
                return
            except Exception as exc:
                log.warning(f"[多模态处理器][文件处理] 合并转发设置菜单失败，回退纯文本: {exc}")
        await self.app.sender.text(event, "\n\n".join(sections))

    # ------------------------------------------------------------------ 提交处理
    def _resolve_direct_conversion(
        self, sess: FileCollectionSession, mode: str
    ) -> str | None:
        """判断本次是否可以直接走本地 PDF 互转快通道（不消耗大模型 token）。"""
        if not sess.docs or sess.images:
            return None
        merged_text = " ".join(sess.texts).strip()
        # 有实质性非转换文字要求时交给 LLM
        if merged_text and not _is_simple_convert_text(merged_text):
            return None
        suffixes = {d.suffix for d in sess.docs}
        if mode == "office_to_pdf" and suffixes <= CONVERTIBLE_TO_PDF:
            return "office_to_pdf"
        if mode in {"pdf_to_word", "word"} and suffixes == {PDF_SUFFIX}:
            return "pdf_to_word"
        if mode in {"pdf_to_excel", "excel"} and suffixes == {PDF_SUFFIX}:
            return "pdf_to_excel"
        return None

    async def _submit_session(self, event: Any, sess: FileCollectionSession) -> None:
        defaults = self._default_params()
        params = {**defaults, **sess.parameters}
        mode = str(params.get("mode") or "auto")
        enable_preview = bool(params.get("enable_preview", True))

        summary = (
            f"共收到 {len(sess.docs)} 个文件，{len(sess.images)} 张图片，"
            f"{len(sess.texts)} 段文字，处理中…"
        )
        await self.app.sender.text(event, summary)

        direct = self._resolve_direct_conversion(sess, mode)
        if direct is not None:
            try:
                await self._run_direct_conversion(event, sess, direct, enable_preview=enable_preview)
            finally:
                sess.cleanup()
            return

        # 走主对话 LLM + 保留的文件处理 LLM 工具链
        try:
            await self._dispatch_to_llm(event, sess, params)
        finally:
            # 文件已复制到 runtime 临时工作区并由 runtime 接管，立即清理收集临时目录
            sess.cleanup()

    async def _run_direct_conversion(
        self,
        event: Any,
        sess: FileCollectionSession,
        kind: str,
        *,
        enable_preview: bool,
    ) -> None:
        rt = self._manager.runtime
        if rt is None:
            await self.app.sender.text(event, "错误：文件处理运行时未初始化。")
            return
        converter = rt.pdf_converter
        if not converter.is_available(kind):
            missing = converter.get_missing_dependencies()
            label = {"office_to_pdf": "Office→PDF", "pdf_to_word": "PDF→Word", "pdf_to_excel": "PDF→Excel"}[kind]
            await self.app.sender.text(
                event,
                f"错误：{label} 转换不可用，缺少依赖：{', '.join(missing) or '请发送 /PDF状态 查看'}",
            )
            return

        errors: list[str] = []
        for doc in sess.docs:
            out_path: Path | None = None
            preview_path: Path | None = None
            try:
                if kind == "office_to_pdf":
                    out_path = await converter.office_to_pdf(doc.local_path)
                elif kind == "pdf_to_word":
                    out_path = await converter.pdf_to_word(doc.local_path)
                else:
                    out_path = await converter.pdf_to_excel(doc.local_path)

                if out_path is None or not out_path.exists():
                    errors.append(f"{doc.original_name}：未生成输出文件")
                    continue

                await self.app.sender.file(event, out_path, out_path.name)
                if enable_preview and out_path.suffix.lower() == PDF_SUFFIX and rt.preview_gen is not None:
                    try:
                        preview_path = await asyncio.to_thread(
                            rt.preview_gen.generate_preview, out_path, None
                        )
                        if preview_path and preview_path.exists():
                            await self.app.sender.image(event, preview_path)
                    except Exception as exc:
                        log.warning(f"[多模态处理器][文件处理] 生成首页预览图失败: {exc}")
            except Exception as exc:
                errors.append(f"{doc.original_name}：{exc}")
            finally:
                if preview_path and preview_path.exists():
                    preview_path.unlink(missing_ok=True)
                if out_path and out_path.exists():
                    out_path.unlink(missing_ok=True)

        if errors:
            await self.app.sender.text(event, "部分文件转换失败：\n" + "\n".join(errors))

    async def _dispatch_to_llm(
        self,
        event: Any,
        sess: FileCollectionSession,
        params: dict[str, Any],
    ) -> None:
        rt = self._manager.runtime
        if rt is None:
            await self.app.sender.text(event, "错误：文件处理运行时未初始化。")
            return

        # 1. 将收集的文档存入本次临时工作区并构建 UploadInfo
        upload_infos: list[dict[str, Any]] = []
        for idx, doc in enumerate(sess.docs, 1):
            stored = rt.workspace_service.store_uploaded_file(doc.local_path, doc.original_name)
            type_desc, is_supported = rt.upload_session_service._resolve_upload_type(doc.original_name)
            upload_infos.append({
                "file_id": f"f{idx}",
                "original_name": doc.original_name,
                "file_suffix": doc.suffix,
                "type_desc": type_desc,
                "is_supported": is_supported,
                "stored_name": stored.name,
                "source_path": str(stored.resolve()),
            })

        # 2. 将收集的图片直接注册到本次会话的活动图片池（供 Word/PPT 工具直接引用）
        session_key = rt.upload_session_service.get_attachment_session_key(event)
        rt.image_asset_service.clear_session(session_key)
        registered_refs: list[str] = []
        for idx, img in enumerate(sess.images, 1):
            try:
                asset = rt.image_asset_service.register_image(
                    session_key=session_key,
                    source_path=img.local_path,
                    original_name=img.original_name,
                    note=f"用户上传图片 {idx}",
                )
                registered_refs.append(asset["ref"])
            except Exception as exc:
                log.warning(f"[多模态处理器][文件处理] 注册图片到资源池失败 ({img.original_name}): {exc}")
        if registered_refs:
            rt.image_asset_service.set_active_images(session_key, registered_refs)

        # 3. 拼装用户要求 + /设置 偏好
        mode = str(params.get("mode") or "auto")
        mode_guidance = {
            "word": "目标输出：请生成 Word 文档（.docx），优先使用 create_document → add_blocks → finalize_document → export_document。",
            "excel": "目标输出：请生成或修改 Excel 表格（.xlsx）。",
            "ppt": "目标输出：请生成 PPT 演示文稿（.pptx），优先使用 create_document(format='ppt') → add_slides → finalize_document → export_document。",
            "office_to_pdf": "目标输出：请完成处理后将 Office 文件转换为 PDF（convert_to_pdf）。",
            "pdf_to_word": "目标输出：请将 PDF 转换为 Word（convert_from_pdf, target_format='word'）。",
            "pdf_to_excel": "目标输出：请将 PDF 转换为 Excel（convert_from_pdf, target_format='excel'）。",
            "analyze": "目标要求：仅读取并分析文件内容，不要生成或导出新文件。",
        }.get(mode, "")

        style_parts: list[str] = []
        if mode in {"auto", "word"}:
            theme = str(params.get("word_theme") or "business_report")
            density = str(params.get("word_density") or "comfortable")
            style_parts.append(
                f"Word 排版偏好：theme_name={theme}（{WORD_THEME_LABELS.get(theme, theme)}），"
                f"density={density}（{DENSITY_LABELS.get(density, density)}）"
            )

        user_text = "\n".join(sess.texts).strip()
        instruction_lines = [p for p in (mode_guidance, "；".join(style_parts), user_text) if p]
        final_instruction = "\n".join(instruction_lines) or "请读取并处理上述文件。"

        # 4. 传递本次 /设置 覆盖项并重新投递给 AstrBot 主对话 LLM
        set_extra = getattr(event, "set_extra", None)
        if callable(set_extra):
            set_extra("mmp_file_enable_preview", bool(params.get("enable_preview", True)))
            set_extra("mmp_file_docx_image_review", bool(params.get("enable_docx_image_review", True)))

        if upload_infos:
            await rt.upload_session_service.requeue_upload_request(
                event,
                upload_infos=upload_infos,
                user_instruction=final_instruction,
                file_components=[],
            )
        else:
            # 无文档但有文字/图片（如直接 /Word 写一份文档）
            await rt.upload_session_service._requeue_event(
                event,
                prompt_text=final_instruction,
                upload_infos=[],
                file_components=[],
                reentry_count=0,
                force_command_wake=True,
            )


def _is_simple_convert_text(text: str) -> bool:
    normalized = re.sub(r"\s+", "", (text or "").lower())
    return normalized in {
        "转pdf", "转换pdf", "转成pdf", "转为pdf", "pdf",
        "转word", "转换word", "转成word", "转为word", "word", "转docx",
        "转excel", "转换excel", "转成excel", "转为excel", "excel", "转xlsx",
    }
