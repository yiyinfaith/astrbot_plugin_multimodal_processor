from dataclasses import dataclass, field

from ..constants import (
    DEFAULT_MAX_EXCEL_PREVIEW_CHARS,
    DEFAULT_MAX_EXCEL_PREVIEW_ROWS,
    DEFAULT_MAX_EXCEL_PREVIEW_SHEETS,
    DEFAULT_MAX_FILE_SIZE_MB,
    DEFAULT_MAX_INLINE_DOCX_IMAGE_COUNT,
    DEFAULT_MAX_INLINE_DOCX_IMAGE_MB,
)


@dataclass(slots=True)
class PluginSettings:
    auto_delete: bool
    max_file_size: int
    enable_docx_image_review: bool
    max_inline_docx_image_bytes: int
    max_inline_docx_image_count: int
    max_excel_preview_rows: int
    max_excel_preview_chars: int
    max_excel_preview_sheets: int
    buffer_wait: float
    image_llm_delay: float
    reply_to_user: bool
    require_at_in_group: bool
    enable_features_in_group: bool
    allow_all_users: bool
    auto_block_execution_tools: bool
    allow_local_excel_script: bool
    enable_preview: bool
    preview_dpi: int
    allow_external_input_files: bool
    feature_settings: dict
    recent_text_ttl_seconds: int
    upload_session_ttl_seconds: int
    recent_text_max_entries: int
    recent_text_cleanup_interval_seconds: int
    upload_session_cleanup_interval_seconds: int
    js_renderer_entry: str
    default_word_font_name: str
    default_word_heading_font_name: str
    default_word_table_font_name: str
    default_word_code_font_name: str
    enable_file: bool = True
    enable_word: bool = True
    enable_excel: bool = True
    enable_ppt: bool = True
    whitelist_users: list[str] = field(default_factory=list)
    debug_error_hook_target_session: str = ""


def _dict(obj, key: str) -> dict:
    if not isinstance(obj, dict):
        try:
            value = obj.get(key)
        except Exception:
            return {}
    else:
        value = obj.get(key)
    return value if isinstance(value, dict) else {}


def _as_bool(value, default: bool) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        low = value.strip().lower()
        if low in {"true", "1", "yes", "on"}:
            return True
        if low in {"false", "0", "no", "off"}:
            return False
    if isinstance(value, (int, float)):
        return bool(value)
    return default


def _as_int(value, default: int, low: int = 0) -> int:
    try:
        return max(low, int(float(value)))
    except (TypeError, ValueError):
        return default


def _as_float(value, default: float, low: float = 0.0) -> float:
    try:
        v = float(value)
        return default if v != v else max(low, v)
    except (TypeError, ValueError):
        return default


def _as_str_list(value) -> list[str]:
    if isinstance(value, str):
        items = value.replace("，", ",").split(",")
    elif isinstance(value, (list, tuple, set)):
        items = list(value)
    else:
        return []
    out: list[str] = []
    for item in items:
        text = str(item).strip()
        if text and text not in out:
            out.append(text)
    return out


def load_plugin_settings(config) -> PluginSettings:
    config = config or {}
    # 优先读取多模态处理器统一 schema（file / file.word / file.excel / file.ppt / file.pdf），
    # 仅在显式存在旧版 astrbot_plugin_office_assistant 顶层分组时走兼容路径。
    file_root = _dict(config, "file")

    word_cfg = _dict(file_root, "word")
    excel_cfg = _dict(file_root, "excel")
    ppt_cfg = _dict(file_root, "ppt")
    pdf_cfg = _dict(file_root, "pdf")

    file_settings = _dict(config, "file_settings")
    upload_session_settings = _dict(config, "upload_session_settings")
    read_settings = _dict(config, "read_settings")
    trigger_settings = _dict(config, "trigger_settings")
    preview_settings = _dict(config, "preview_settings")
    path_settings = _dict(config, "path_settings")
    render_settings = _dict(config, "render_settings")
    word_style_settings = _dict(config, "word_style_settings")
    permission_settings = _dict(config, "permission_settings")
    legacy_feature_settings = _dict(config, "feature_settings")
    debug_settings = _dict(config, "debug_settings")

    has_legacy = any(
        (
            file_settings,
            upload_session_settings,
            read_settings,
            trigger_settings,
            preview_settings,
            word_style_settings,
            permission_settings,
            legacy_feature_settings,
        )
    )
    use_unified = bool(file_root) or not has_legacy

    if use_unified:
        enable_file = _as_bool(file_root.get("enable"), True)
        enable_word = _as_bool(word_cfg.get("enable"), True)
        enable_excel = _as_bool(excel_cfg.get("enable"), True)
        enable_ppt = _as_bool(ppt_cfg.get("enable"), True)

        auto_delete = _as_bool(file_root.get("auto_delete_files"), True)
        max_file_size = (
            _as_int(file_root.get("max_file_size_mb"), DEFAULT_MAX_FILE_SIZE_MB, 1)
            * 1024
            * 1024
        )
        enable_docx_image_review = _as_bool(
            word_cfg.get("enable_docx_image_review"), True
        )
        max_inline_docx_image_bytes = (
            _as_int(
                word_cfg.get("max_inline_docx_image_mb"),
                DEFAULT_MAX_INLINE_DOCX_IMAGE_MB,
                1,
            )
            * 1024
            * 1024
        )
        max_inline_docx_image_count = _as_int(
            word_cfg.get("max_inline_docx_image_count"),
            DEFAULT_MAX_INLINE_DOCX_IMAGE_COUNT,
            0,
        )
        max_excel_preview_rows = _as_int(
            excel_cfg.get("max_excel_preview_rows"),
            DEFAULT_MAX_EXCEL_PREVIEW_ROWS,
            0,
        )
        max_excel_preview_chars = _as_int(
            excel_cfg.get("max_excel_preview_chars"),
            DEFAULT_MAX_EXCEL_PREVIEW_CHARS,
            0,
        )
        max_excel_preview_sheets = _as_int(
            excel_cfg.get("max_excel_preview_sheets"),
            DEFAULT_MAX_EXCEL_PREVIEW_SHEETS,
            0,
        )
        buffer_wait = _as_float(file_root.get("message_buffer_seconds"), 4.0, 0.0)
        image_llm_delay = _as_float(file_root.get("image_llm_delay_seconds"), 3.0, 0.0)
        # 一律允许所有人和群、模型始终获得文件操作工具、发送文件时不 @ 用户
        reply_to_user = False
        require_at_in_group = False
        enable_features_in_group = True
        allow_all_users = True
        whitelist_users = []
        auto_block_execution_tools = _as_bool(
            file_root.get("auto_block_execution_tools"), True
        )
        allow_local_excel_script = _as_bool(
            excel_cfg.get("allow_local_excel_script"), False
        )
        enable_preview = _as_bool(pdf_cfg.get("enable_preview"), True)
        preview_dpi = _as_int(pdf_cfg.get("preview_dpi"), 150, 50)
        allow_external_input_files = _as_bool(
            file_root.get("allow_external_input_files"), False
        )
        recent_text_ttl_seconds = max(
            20, _as_int(file_root.get("recent_text_ttl_seconds"), 20, 1)
        )
        upload_session_ttl_seconds = max(
            60, _as_int(file_root.get("upload_session_ttl_seconds"), 600, 1)
        )
        default_word_font_name = str(word_cfg.get("default_font_name") or "").strip()
        default_word_heading_font_name = str(
            word_cfg.get("default_heading_font_name") or ""
        ).strip()
        default_word_table_font_name = str(
            word_cfg.get("default_table_font_name") or ""
        ).strip()
        default_word_code_font_name = str(
            word_cfg.get("default_code_font_name") or ""
        ).strip()
        debug_error_hook_target_session = str(
            file_root.get("debug_error_hook_target_session") or ""
        ).strip()
        # PDF 不单独设置开关，默认随文件处理总开关常开
        feature_settings = {
            "enable_file": enable_file,
            "enable_office_files": enable_file
            and (enable_word or enable_excel or enable_ppt),
            "enable_word": enable_file and enable_word,
            "enable_excel": enable_file and enable_excel,
            "enable_ppt": enable_file and enable_ppt,
            "enable_pdf_conversion": enable_file,
        }
    else:
        enable_file = True
        legacy_office_on = _as_bool(
            legacy_feature_settings.get("enable_office_files"), True
        )
        enable_word = legacy_office_on
        enable_excel = legacy_office_on
        enable_ppt = legacy_office_on

        auto_delete = file_settings.get("auto_delete_files", True)
        max_file_size = (
            file_settings.get("max_file_size_mb", DEFAULT_MAX_FILE_SIZE_MB)
            * 1024
            * 1024
        )
        enable_docx_image_review = read_settings.get(
            "enable_docx_image_review",
            file_settings.get("enable_docx_image_review", True),
        )
        max_inline_docx_image_bytes = (
            read_settings.get(
                "max_inline_docx_image_mb",
                file_settings.get(
                    "max_inline_docx_image_mb",
                    DEFAULT_MAX_INLINE_DOCX_IMAGE_MB,
                ),
            )
            * 1024
            * 1024
        )
        max_inline_docx_image_count = read_settings.get(
            "max_inline_docx_image_count",
            file_settings.get(
                "max_inline_docx_image_count",
                DEFAULT_MAX_INLINE_DOCX_IMAGE_COUNT,
            ),
        )
        max_excel_preview_rows = max(
            0,
            int(
                read_settings.get(
                    "max_excel_preview_rows",
                    file_settings.get(
                        "max_excel_preview_rows",
                        DEFAULT_MAX_EXCEL_PREVIEW_ROWS,
                    ),
                )
            ),
        )
        max_excel_preview_chars = max(
            0,
            int(
                read_settings.get(
                    "max_excel_preview_chars",
                    file_settings.get(
                        "max_excel_preview_chars",
                        DEFAULT_MAX_EXCEL_PREVIEW_CHARS,
                    ),
                )
            ),
        )
        max_excel_preview_sheets = max(
            0,
            int(
                read_settings.get(
                    "max_excel_preview_sheets",
                    file_settings.get(
                        "max_excel_preview_sheets",
                        DEFAULT_MAX_EXCEL_PREVIEW_SHEETS,
                    ),
                )
            ),
        )
        buffer_wait = upload_session_settings.get(
            "message_buffer_seconds",
            file_settings.get("message_buffer_seconds", 4),
        )
        image_llm_delay = float(
            upload_session_settings.get(
                "image_llm_delay_seconds",
                file_settings.get("image_llm_delay_seconds", 3.0),
            )
        )
        reply_to_user = trigger_settings.get("reply_to_user", True)
        require_at_in_group = trigger_settings.get("require_at_in_group", True)
        enable_features_in_group = trigger_settings.get(
            "enable_features_in_group", False
        )
        allow_all_users = permission_settings.get("allow_all_users", False)
        whitelist_users = _as_str_list(permission_settings.get("whitelist_users"))
        auto_block_execution_tools = trigger_settings.get(
            "auto_block_execution_tools", True
        )
        allow_local_excel_script = trigger_settings.get(
            "allow_local_excel_script", False
        )
        enable_preview = preview_settings.get("enable", True)
        preview_dpi = preview_settings.get("dpi", 150)
        allow_external_input_files = read_settings.get(
            "allow_external_input_files",
            path_settings.get("allow_external_input_files", False),
        )
        feature_settings = {
            **legacy_feature_settings,
            "enable_file": True,
            "enable_office_files": legacy_office_on,
            "enable_word": enable_word,
            "enable_excel": enable_excel,
            "enable_ppt": enable_ppt,
            "enable_pdf_conversion": _as_bool(
                legacy_feature_settings.get("enable_pdf_conversion"), True
            ),
        }
        recent_text_ttl_seconds = max(
            20,
            int(
                upload_session_settings.get(
                    "recent_text_ttl_seconds",
                    file_settings.get(
                        "recent_text_ttl_seconds", int(buffer_wait) + 10
                    ),
                )
            ),
        )
        upload_session_ttl_seconds = max(
            60,
            int(
                upload_session_settings.get(
                    "upload_session_ttl_seconds",
                    file_settings.get("upload_session_ttl_seconds", 600),
                )
            ),
        )
        default_word_font_name = str(
            word_style_settings.get("default_font_name", "")
        ).strip()
        default_word_heading_font_name = str(
            word_style_settings.get("default_heading_font_name", "")
        ).strip()
        default_word_table_font_name = str(
            word_style_settings.get("default_table_font_name", "")
        ).strip()
        default_word_code_font_name = str(
            word_style_settings.get("default_code_font_name", "")
        ).strip()
        debug_error_hook_target_session = str(
            debug_settings.get("debug_error_hook_target_session") or ""
        ).strip()

    recent_text_max_entries = 512
    recent_text_cleanup_interval_seconds = max(5, min(60, recent_text_ttl_seconds))
    upload_session_cleanup_interval_seconds = max(
        10,
        min(300, upload_session_ttl_seconds),
    )
    js_renderer_entry = str(
        render_settings.get(
            "js_renderer_entry",
            render_settings.get("node_renderer_entry", ""),
        )
    ).strip()

    return PluginSettings(
        auto_delete=auto_delete,
        max_file_size=max_file_size,
        enable_docx_image_review=enable_docx_image_review,
        max_inline_docx_image_bytes=max_inline_docx_image_bytes,
        max_inline_docx_image_count=max_inline_docx_image_count,
        max_excel_preview_rows=max_excel_preview_rows,
        max_excel_preview_chars=max_excel_preview_chars,
        max_excel_preview_sheets=max_excel_preview_sheets,
        buffer_wait=buffer_wait,
        image_llm_delay=image_llm_delay,
        reply_to_user=reply_to_user,
        require_at_in_group=require_at_in_group,
        enable_features_in_group=enable_features_in_group,
        allow_all_users=allow_all_users,
        auto_block_execution_tools=auto_block_execution_tools,
        allow_local_excel_script=allow_local_excel_script,
        enable_preview=enable_preview,
        preview_dpi=preview_dpi,
        allow_external_input_files=allow_external_input_files,
        feature_settings=feature_settings,
        recent_text_ttl_seconds=recent_text_ttl_seconds,
        upload_session_ttl_seconds=upload_session_ttl_seconds,
        recent_text_max_entries=recent_text_max_entries,
        recent_text_cleanup_interval_seconds=recent_text_cleanup_interval_seconds,
        upload_session_cleanup_interval_seconds=upload_session_cleanup_interval_seconds,
        js_renderer_entry=js_renderer_entry,
        default_word_font_name=default_word_font_name,
        default_word_heading_font_name=default_word_heading_font_name,
        default_word_table_font_name=default_word_table_font_name,
        default_word_code_font_name=default_word_code_font_name,
        enable_file=enable_file,
        enable_word=enable_word,
        enable_excel=enable_excel,
        enable_ppt=enable_ppt,
        whitelist_users=whitelist_users,
        debug_error_hook_target_session=debug_error_hook_target_session,
    )


__all__ = ["PluginSettings", "load_plugin_settings"]
