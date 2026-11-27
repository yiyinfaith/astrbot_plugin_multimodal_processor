"""Office / PDF 文件处理运行时桥接层。

将 astrbot_plugin_office_assistant 的运行时生命周期、消息缓冲、LLM 工具、
上传会话（/doc）与图片资源池（/img）接入多模态处理器。
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncGenerator
import json
from pathlib import Path
from typing import Any

from ...core.commands import parse_command
from ...core.log import log
from .constants import EXCEL_SUFFIXES

DOC_HELP_TEXT = (
    "/doc 命令 - 管理上传文件\n"
    "  /doc list — 查看当前会话可用的上传文件\n"
    "  /doc use <文件名或序号> <指令> — 使用指定文件处理请求\n"
    "  /doc clear [序号] — 清理上传文件（不指定则清理全部）\n"
    "  /doc help — 显示此帮助"
)

IMG_HELP_TEXT = (
    "/img 命令 - 管理图片资源池\n"
    "  /img add [备注] — 注册图片到资源池（先发图片再执行，或附带图片发送）\n"
    "  /img list — 查看当前会话已注册的图片\n"
    "  /img active — 查看本轮文档/PPT 可直接使用的活动图片\n"
    "  /img use <序号|引用|all> — 选择本轮文档/PPT 可直接使用的图片\n"
    "  /img note <序号> <备注> — 修改图片备注\n"
    "  /img clear [序号] — 清理指定图片（不指定则清理全部）\n"
    "  /img help — 显示此帮助"
)


def _is_retry_exhausted_excel_result(payload: object) -> bool:
    if not isinstance(payload, dict):
        return False
    try:
        retry_count = int(payload.get("retry_count"))
        max_retries = int(payload.get("max_retries"))
    except (TypeError, ValueError):
        return False
    return (
        payload.get("success") is False
        and payload.get("retry_exhausted") is True
        and retry_count >= max_retries
    )


def _is_successful_excel_file_result(payload: object) -> bool:
    return (
        isinstance(payload, dict)
        and payload.get("success") is True
        and payload.get("mode") == "file"
    )


def _script_uses_input_files(script: str) -> bool:
    return any(
        marker in script
        for marker in (
            "input_files",
            "load_input_workbook",
            "preserve_input_sheet_layout",
        )
    )


def _extract_single_uploaded_excel_name(upload_infos: list[dict]) -> str:
    excel_infos = [
        info
        for info in upload_infos
        if info.get("is_supported")
        and str(info.get("file_suffix", "")).lower() in EXCEL_SUFFIXES
        and str(info.get("stored_name", "")).strip()
    ]
    if len(excel_infos) != 1:
        return ""
    return str(excel_infos[0]["stored_name"]).strip()


class OfficeManager:
    """管理文件处理子系统（Word / Excel / PPT / PDF）的运行时与接口。"""

    def __init__(
        self,
        app: Any,
        *,
        context: Any = None,
        plugin_name: str = "multimodal_processor",
    ) -> None:
        self._app = app
        self._context = context
        self._plugin_name = plugin_name
        self._runtime: Any = None
        self._post_export_hook_service: Any = None

        if context is not None:
            self._init_runtime()

    def _init_runtime(self) -> None:
        from .services import build_plugin_runtime

        runtime = build_plugin_runtime(
            context=self._context,
            config=self._app.config or {},
            plugin_name=self._plugin_name,
            handle_exported_document_tool=self._handle_exported_document_tool,
            extract_upload_source=self._extract_upload_source,
            store_uploaded_file=self._store_uploaded_file,
            should_ignore_command=self._should_ignore_command,
        )
        self._runtime = runtime
        self._post_export_hook_service = runtime.post_export_hook_service
        runtime.message_buffer.set_complete_callback(self._on_buffer_complete)
        mode = "临时目录(自动删除)" if runtime.settings.auto_delete else "持久化存储"
        log.info(
            f"[多模态处理器][文件处理] 已初始化（总开关: {'开' if runtime.settings.enable_file else '关'}，"
            f"模式: {mode}，工作目录: {runtime.plugin_data_path}）"
        )

    @property
    def runtime(self) -> Any:
        return self._runtime

    @property
    def enabled(self) -> bool:
        return bool(self._app.settings.file.enable)

    def _should_ignore_command(self, event: Any) -> bool:
        """避免文件缓冲器拦截本插件的指令（例如附带 .txt 的 /字数统计 或 /doc、/img）。"""
        text, prefixed = self._app.command_text(event)
        if not prefixed:
            return False
        if parse_command(text) is not None:
            return True
        return True

    async def stop(self) -> None:
        rt = self._runtime
        if rt is None:
            return
        if getattr(rt, "message_buffer", None):
            rt.message_buffer.set_complete_callback(None)
        if getattr(rt, "upload_session_service", None):
            try:
                rt.upload_session_service.cleanup()
            except OSError as exc:
                log.warning(f"[多模态处理器][文件处理] 清理待注册图片失败: {exc}")
        if rt.office_gen:
            rt.office_gen.cleanup()
        if rt.pdf_converter:
            rt.pdf_converter.cleanup()
        if rt.executor:
            rt.executor.shutdown(wait=False)
        if rt.temp_dir:
            try:
                rt.temp_dir.cleanup()
            except Exception as exc:
                log.warning(f"[多模态处理器][文件处理] 清理临时目录失败: {exc}")
        self._runtime = None
        self._post_export_hook_service = None

    async def _on_buffer_complete(self, buf: Any) -> None:
        rt = self._runtime
        if rt is None:
            return
        await rt.upload_session_service.on_buffer_complete(buf)

    async def _extract_upload_source(self, component: Any) -> tuple[Path | None, str]:
        file_path = await component.get_file()
        if not file_path:
            return None, getattr(component, "name", None) or "unknown_file"
        return Path(file_path), getattr(component, "name", None) or Path(file_path).name

    def _store_uploaded_file(self, src_path: Path, preferred_name: str) -> Path:
        return self._runtime.workspace_service.store_uploaded_file(
            src_path, preferred_name
        )

    async def _handle_exported_document_tool(
        self, context: Any, output_path: str
    ) -> str | None:
        service = self._post_export_hook_service
        if service is None:
            return None
        return await service.handle_exported_document_tool(context, output_path)

    # ------------------------------------------------------------------ 钩子
    async def on_file_message(self, event: Any) -> None:
        rt = self._runtime
        if rt is None or not self.enabled:
            return
        await rt.incoming_message_service.handle_file_message(event)

    async def before_llm_chat(self, event: Any, req: Any) -> None:
        rt = self._runtime
        if rt is None:
            return
        if (
            self.enabled
            and getattr(event, "_has_pending_images", False)
            and not getattr(event, "_buffered", False)
        ):
            wait = rt.settings.image_llm_delay
            pending_for_event = list(
                getattr(event, "_pending_image_resources", None) or []
            )
            if not pending_for_event:
                pending_for_event = rt.upload_session_service.get_pending_image_resources(
                    event
                )
            if pending_for_event and wait > 0:
                await asyncio.sleep(wait)
                consumed = rt.upload_session_service.were_pending_image_resources_consumed(
                    event, pending_for_event
                )
                if consumed:
                    event.stop_event()
                    return
                setattr(event, "_has_pending_images", False)
        await rt.llm_request_policy.apply(event, req)

    async def on_plugin_error(
        self,
        event: Any,
        plugin_name: str,
        handler_name: str,
        error: Exception,
        traceback_text: str,
    ) -> None:
        rt = self._runtime
        if rt is None or not self.enabled:
            return
        await rt.error_hook_service.handle_plugin_error(
            event, plugin_name, handler_name, error, traceback_text
        )

    # ------------------------------------------------------------------ LLM 工具
    def _disabled_msg(self) -> str:
        return "错误：文件处理功能已在配置中关闭"

    async def iter_read_file(self, event: Any, filename: str = "") -> AsyncGenerator[Any, None]:
        rt = self._runtime
        if rt is None or not self.enabled:
            yield self._disabled_msg()
            return
        async for result in rt.file_tool_service.iter_read_file_tool_results(event, filename):
            yield result

    async def iter_read_workbook(self, event: Any, filename: str = "") -> AsyncGenerator[Any, None]:
        rt = self._runtime
        if rt is None or not self.enabled:
            yield self._disabled_msg()
            return
        async for result in rt.file_tool_service.iter_read_workbook_tool_results(event, filename):
            yield result

    async def create_office_file(
        self,
        event: Any,
        filename: str = "",
        content: str = "",
        file_type: str = "",
    ) -> Any:
        rt = self._runtime
        if rt is None or not self.enabled:
            return self._disabled_msg()
        return await rt.file_tool_service.create_office_file(
            event, filename=filename, content=content, file_type=file_type
        )

    async def execute_excel_script(
        self,
        event: Any,
        script: str = "",
        input_files: list[str] | None = None,
        output_name: str = "",
    ) -> Any:
        rt = self._runtime
        if rt is None or not self.enabled:
            return self._disabled_msg()
        effective_input_files = input_files
        if not effective_input_files and _script_uses_input_files(script or ""):
            uploaded_name = _extract_single_uploaded_excel_name(
                rt.upload_session_service.get_cached_upload_infos(event)
            )
            if uploaded_name:
                effective_input_files = [uploaded_name]
        result = await rt.file_tool_service.execute_excel_script(
            event,
            script=script,
            input_files=effective_input_files,
            output_name=output_name or None,
        )
        try:
            payload = json.loads(result)
        except (TypeError, ValueError):
            return result
        if _is_retry_exhausted_excel_result(payload) or _is_successful_excel_file_result(payload):
            from astrbot.core.message.message_event_result import MessageEventResult

            if _is_retry_exhausted_excel_result(payload):
                msg = str(
                    payload.get("user_message")
                    or payload.get("error")
                    or "Excel 脚本重试次数已用尽，本次没有生成合格文件。"
                )
            else:
                out_name = str(payload.get("output_name") or "").strip()
                msg = f"Excel 文件已生成并发送：{out_name}" if out_name else "Excel 文件已生成并发送。"
            return MessageEventResult().message(msg).stop_event()
        return result

    async def convert_to_pdf(
        self, event: Any, filename: str = "", file_path: str = ""
    ) -> str | None:
        rt = self._runtime
        if rt is None or not self.enabled:
            return self._disabled_msg()
        return await rt.file_tool_service.convert_to_pdf(
            event, filename=filename, file_path=file_path
        )

    async def convert_from_pdf(
        self,
        event: Any,
        filename: str = "",
        target_format: str = "word",
        file_id: str = "",
    ) -> str | None:
        rt = self._runtime
        if rt is None or not self.enabled:
            return self._disabled_msg()
        return await rt.file_tool_service.convert_from_pdf(
            event, filename=filename, target_format=target_format, file_id=file_id
        )

    # ------------------------------------------------------------------ 指令
    def list_files(self, event: Any) -> str:
        return self._runtime.command_service.list_files(event)

    def delete_file(self, event: Any, rest: str) -> str:
        text = f"/delete_file {rest}".strip()
        return self._runtime.command_service.delete_file(event, text)

    def fileinfo(self, event: Any) -> str:
        return self._runtime.command_service.fileinfo(event)

    def pdf_status(self, event: Any) -> str:
        return self._runtime.command_service.pdf_status(event)

    async def doc_command(self, event: Any, rest: str) -> str | None:
        raw = rest.strip()
        if not raw:
            return DOC_HELP_TEXT
        sub, _, tail = raw.partition(" ")
        sub_low = sub.lower()
        tail = tail.strip()
        cs = self._runtime.command_service
        if sub_low in {"help", "帮助"}:
            return DOC_HELP_TEXT
        if sub_low in {"list", "ls", "列表"}:
            return cs.doc_list(event)
        if sub_low in {"clear", "rm", "清理", "清除"}:
            return cs.doc_clear(event, tail)
        if sub_low in {"use", "使用"}:
            if not tail:
                return "❌ 用法: /doc use <文件名或序号> <指令>"
            return await cs.doc_use(event, tail)
        return f"未知的 /doc 子命令：{sub}\n\n{DOC_HELP_TEXT}"

    async def img_command(self, event: Any, rest: str) -> str:
        raw = rest.strip()
        if not raw:
            return IMG_HELP_TEXT
        sub, _, tail = raw.partition(" ")
        sub_low = sub.lower()
        tail = tail.strip()
        cs = self._runtime.command_service
        if sub_low in {"help", "帮助"}:
            return IMG_HELP_TEXT
        if sub_low in {"list", "ls", "列表"}:
            return cs.img_list(event)
        if sub_low in {"active", "当前"}:
            return cs.img_active(event)
        if sub_low in {"use", "使用"}:
            return cs.img_use(event, tail)
        if sub_low in {"clear", "rm", "清理", "清除"}:
            return cs.img_clear(event, tail)
        if sub_low in {"note", "备注"}:
            ref, _, note = tail.partition(" ")
            return cs.img_note(event, ref.strip(), note.strip())
        if sub_low in {"add", "添加"}:
            return await self._img_add(event, tail)
        return f"未知的 /img 子命令：{sub}\n\n{IMG_HELP_TEXT}"

    async def _img_add(self, event: Any, selection: str) -> str:
        import astrbot.api.message_components as Comp

        rt = self._runtime
        buffered_images = await rt.message_buffer.pop_images(event)
        for image in buffered_images:
            rt.upload_session_service.cache_pending_image_resource(event, image)

        inline_images: list[Any] = []
        msg_obj = getattr(event, "message_obj", None)
        for component in getattr(msg_obj, "message", None) or []:
            if isinstance(component, (Comp.Image, Comp.File)):
                inline_images.append(component)

        pending_resources = rt.upload_session_service.get_pending_image_resources(event)
        all_resources = inline_images + pending_resources

        source_items: list[tuple[Path, str, object]] = []
        for resource in all_resources:
            try:
                snapshot = rt.upload_session_service.get_pending_image_snapshot(
                    event, resource
                )
                if snapshot is not None:
                    original_name = (
                        resource.name
                        if isinstance(resource, Path)
                        else getattr(resource, "name", "")
                    )
                    source_items.append((snapshot, original_name or "", resource))
                elif isinstance(resource, Path):
                    source_items.append((resource, resource.name, resource))
                elif isinstance(resource, Comp.Image):
                    file_path = await resource.convert_to_file_path()
                    if file_path:
                        source_items.append((Path(file_path), "", resource))
                elif isinstance(resource, Comp.File):
                    file_path = await resource.get_file()
                    if file_path:
                        source_items.append(
                            (Path(file_path), resource.name or "", resource)
                        )
            except Exception as exc:
                log.warning(
                    f"[多模态处理器][img] 解析图片资源失败 ({type(resource).__name__}): {exc}"
                )

        return rt.command_service.img_add(
            event,
            source_items=source_items,
            selection=selection,
        )
