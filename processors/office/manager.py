"""Office / PDF 文件处理运行时桥接层。

采用 AIGen 风格的交互式材料收集流程（/文件处理、/Word、/Excel、/PPT、/PDF → /设置 → /生成），
同时保留全部必要的 LLM 工具供主对话模型处理文档。无持久化工作区，临时文件用完即清。
"""

from __future__ import annotations

from collections.abc import AsyncGenerator
import json
from pathlib import Path
from typing import Any

from ...core.log import log
from .collector import FileCollector
from .constants import EXCEL_SUFFIXES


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
    """管理文件处理子系统（Word / Excel / PPT / PDF）的收集会话、运行时与 LLM 工具。"""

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
        self.collector = FileCollector(self)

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
        )
        self._runtime = runtime
        self._post_export_hook_service = runtime.post_export_hook_service
        log.info(
            f"[多模态处理器][文件处理] 已初始化（总开关: {'开' if runtime.settings.enable_file else '关'}，"
            f"收集超时: {self._app.settings.file.collection_timeout_seconds}秒）"
        )

    @property
    def runtime(self) -> Any:
        return self._runtime

    @property
    def enabled(self) -> bool:
        return bool(self._app.settings.file.enable)

    async def stop(self) -> None:
        await self.collector.stop()
        rt = self._runtime
        if rt is None:
            return
        mb = getattr(rt, "message_buffer", None)
        if mb is not None and callable(getattr(mb, "set_complete_callback", None)):
            mb.set_complete_callback(None)
        uss = getattr(rt, "upload_session_service", None)
        if uss is not None and callable(getattr(uss, "cleanup", None)):
            try:
                uss.cleanup()
            except OSError as exc:
                log.warning(f"[多模态处理器][文件处理] 清理临时图片失败: {exc}")
        office_gen = getattr(rt, "office_gen", None)
        if office_gen is not None and callable(getattr(office_gen, "cleanup", None)):
            office_gen.cleanup()
        pdf_conv = getattr(rt, "pdf_converter", None)
        if pdf_conv is not None and callable(getattr(pdf_conv, "cleanup", None)):
            pdf_conv.cleanup()
        executor = getattr(rt, "executor", None)
        if executor is not None and callable(getattr(executor, "shutdown", None)):
            executor.shutdown(wait=False)
        temp_dir = getattr(rt, "temp_dir", None)
        if temp_dir is not None and callable(getattr(temp_dir, "cleanup", None)):
            try:
                temp_dir.cleanup()
            except Exception as exc:
                log.warning(f"[多模态处理器][文件处理] 清理临时目录失败: {exc}")
        self._runtime = None
        self._post_export_hook_service = None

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
        """仅在发起者处于文件收集会话时接管消息（含 /设置、/生成、/取消、/清除失败项），其余直接放行。"""
        if not self.enabled:
            return
        handled = await self.collector.handle_active_event(event)
        if handled:
            try:
                event.stop_event()
            except Exception:
                pass

    async def before_llm_chat(self, event: Any, req: Any) -> None:
        rt = self._runtime
        if rt is None:
            return
        await rt.llm_request_policy.apply(event, req)

    # ------------------------------------------------------------------ 收集启动 & 状态查询
    async def start_collection(
        self, event: Any, *, initial_mode: str = "auto", initial_text: str = ""
    ) -> str | None:
        return await self.collector.start_session(
            event, initial_mode=initial_mode, initial_text=initial_text
        )

    def fileinfo(self, event: Any) -> str:
        return self._runtime.command_service.fileinfo(event)

    def pdf_status(self, event: Any) -> str:
        return self._runtime.command_service.pdf_status(event)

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
