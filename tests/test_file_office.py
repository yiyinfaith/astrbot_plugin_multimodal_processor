"""文件处理模块（Word / Excel / PPT / PDF）的配置映射、指令与开关测试。"""

from __future__ import annotations

from types import SimpleNamespace

from conftest import FakeEvent, plain, run

from mmp.core.commands import parse_command
from mmp.core.config import Settings
from mmp.processors.office.app.settings import load_plugin_settings


def test_file_settings_defaults_and_clamping():
    s = Settings.load(None)
    assert s.file.enable is True
    assert s.file.max_file_size_mb == 20
    assert s.file_word.enable is True
    assert s.file_excel.enable is True
    assert s.file_ppt.enable is True
    assert s.file_pdf.enable_preview is True
    assert s.file_pdf.preview_dpi == 150
    for removed in ("enable_in_group", "require_at_in_group", "allow_all_users", "whitelist_users", "reply_to_user"):
        assert not hasattr(s.file, removed)

    s2 = Settings.load({
        "file": {
            "enable": True,
            "max_file_size_mb": 999999,
            "message_buffer_seconds": 100,
            "word": {"enable": False, "default_font_name": "Microsoft YaHei", "max_inline_docx_image_count": 999},
            "excel": {"enable": True, "allow_local_excel_script": True, "max_excel_preview_rows": -5},
            "ppt": {"enable": False},
            "pdf": {"enable_preview": False, "preview_dpi": 9999},
        }
    })
    assert s2.file.max_file_size_mb == 999999
    assert s2.file.message_buffer_seconds == 60.0
    assert s2.file_word.enable is False
    assert s2.file_word.default_font_name == "Microsoft YaHei"
    assert s2.file_word.max_inline_docx_image_count == 50
    assert s2.file_excel.allow_local_excel_script is True
    assert s2.file_excel.max_excel_preview_rows == 0
    assert s2.file_ppt.enable is False
    assert s2.file_pdf.enable_preview is False
    assert s2.file_pdf.preview_dpi == 600


def test_office_plugin_settings_unified_and_legacy_mapping():
    # 空配置默认走统一策略：一律允许所有人和群、无需 @、发送不 @ 用户
    empty = load_plugin_settings({})
    assert empty.enable_file is True
    assert empty.enable_features_in_group is True
    assert empty.require_at_in_group is False
    assert empty.allow_all_users is True
    assert empty.whitelist_users == []
    assert empty.reply_to_user is False

    unified = load_plugin_settings({
        "file": {
            "enable": True,
            "max_file_size_mb": 999999,
            "auto_delete_files": False,
            "word": {
                "enable": True,
                "enable_docx_image_review": False,
                "max_inline_docx_image_mb": 4,
                "max_inline_docx_image_count": 5,
                "default_font_name": "Noto Sans CJK SC",
            },
            "excel": {
                "enable": False,
                "allow_local_excel_script": True,
                "max_excel_preview_rows": 500,
                "max_excel_preview_chars": 50000,
                "max_excel_preview_sheets": 3,
            },
            "ppt": {"enable": True},
            "pdf": {"enable_preview": True, "preview_dpi": 200},
        }
    })
    assert unified.enable_file is True
    assert unified.enable_features_in_group is True
    assert unified.require_at_in_group is False
    assert unified.allow_all_users is True
    assert unified.whitelist_users == []
    assert unified.reply_to_user is False
    assert unified.max_file_size == 999999 * 1024 * 1024
    assert unified.auto_delete is False
    assert unified.enable_word is True
    assert unified.enable_excel is False
    assert unified.enable_ppt is True
    assert unified.feature_settings["enable_pdf_conversion"] is True
    assert unified.feature_settings["enable_office_files"] is True
    assert unified.feature_settings["enable_excel"] is False
    assert unified.enable_docx_image_review is False
    assert unified.max_inline_docx_image_bytes == 4 * 1024 * 1024
    assert unified.max_inline_docx_image_count == 5
    assert unified.default_word_font_name == "Noto Sans CJK SC"
    assert unified.allow_local_excel_script is True
    assert unified.max_excel_preview_rows == 500
    assert unified.max_excel_preview_chars == 50000
    assert unified.max_excel_preview_sheets == 3
    assert unified.enable_preview is True
    assert unified.preview_dpi == 200

    # 关闭总开关时 PDF 与各格式均关闭
    disabled = load_plugin_settings({"file": {"enable": False}})
    assert disabled.enable_file is False
    assert disabled.feature_settings["enable_pdf_conversion"] is False
    assert disabled.feature_settings["enable_office_files"] is False

    # 兼容旧版 astrbot_plugin_office_assistant 配置
    legacy = load_plugin_settings({
        "trigger_settings": {"enable_features_in_group": True, "require_at_in_group": False},
        "permission_settings": {"allow_all_users": False, "whitelist_users": ["42"]},
        "file_settings": {"max_file_size_mb": 30, "auto_delete_files": True},
        "preview_settings": {"enable": False, "dpi": 120},
    })
    assert legacy.enable_features_in_group is True
    assert legacy.require_at_in_group is False
    assert legacy.whitelist_users == ["42"]
    assert legacy.max_file_size == 30 * 1024 * 1024
    assert legacy.enable_preview is False
    assert legacy.preview_dpi == 120
    assert legacy.feature_settings["enable_pdf_conversion"] is True


def test_file_commands_parsing_and_feature_disable(make_app):
    assert parse_command("list_files").spec.name == "list_files"
    assert parse_command("文件列表").spec.name == "list_files"
    assert parse_command("file_ls").spec.name == "list_files"
    assert parse_command("delete_file report.docx").spec.name == "delete_file"
    assert parse_command("删除文件 report.docx").rest == "report.docx"
    assert parse_command("fileinfo").spec.name == "fileinfo"
    assert parse_command("pdf状态").spec.name == "pdf_status"
    assert parse_command("doc use 1 总结重点").rest == "use 1 总结重点"
    assert parse_command("img add 封面图").rest == "add 封面图"

    app = make_app({"file": {"enable": False}})
    ev = FakeEvent([plain("/fileinfo")], message_str="fileinfo")
    run(app.handle_command(ev, "fileinfo"))
    assert any("文件处理功能已在配置中关闭" in t for t in app.sender.texts())


def test_file_commands_dispatch_to_office_manager(make_app):
    app = make_app({"file": {"enable": True}})
    calls: list[tuple] = []

    class FakeCommandService:
        def list_files(self, event):
            calls.append(("list_files",))
            return "列表结果"

        def delete_file(self, event, text):
            calls.append(("delete_file", text))
            return f"已删:{text}"

        def fileinfo(self, event):
            calls.append(("fileinfo",))
            return "运行状态"

        def pdf_status(self, event):
            calls.append(("pdf_status",))
            return "PDF正常"

        def doc_list(self, event):
            calls.append(("doc_list",))
            return "会话文件"

        def doc_clear(self, event, fid):
            calls.append(("doc_clear", fid))
            return f"已清理:{fid}"

        async def doc_use(self, event, tail):
            calls.append(("doc_use", tail))
            return ""

        def img_list(self, event):
            calls.append(("img_list",))
            return "图片列表"

        def img_note(self, event, ref, note):
            calls.append(("img_note", ref, note))
            return f"备注:{ref}={note}"

    app.office._runtime = SimpleNamespace(command_service=FakeCommandService())

    run(app.handle_command(FakeEvent([plain("/文件列表")], message_str="文件列表"), "list_files"))
    run(app.handle_command(FakeEvent([plain("/删除文件 a.docx")], message_str="删除文件 a.docx"), "delete_file"))
    run(app.handle_command(FakeEvent([plain("/fileinfo")], message_str="fileinfo"), "fileinfo"))
    run(app.handle_command(FakeEvent([plain("/pdf状态")], message_str="pdf状态"), "pdf_status"))
    run(app.handle_command(FakeEvent([plain("/doc list")], message_str="doc list"), "doc"))
    run(app.handle_command(FakeEvent([plain("/doc clear 2")], message_str="doc clear 2"), "doc"))
    run(app.handle_command(FakeEvent([plain("/doc use 1 总结")], message_str="doc use 1 总结"), "doc"))
    run(app.handle_command(FakeEvent([plain("/doc")], message_str="doc"), "doc"))
    run(app.handle_command(FakeEvent([plain("/img list")], message_str="img list"), "img"))
    run(app.handle_command(FakeEvent([plain("/img note 1 封面")], message_str="img note 1 封面"), "img"))

    assert calls == [
        ("list_files",),
        ("delete_file", "/delete_file a.docx"),
        ("fileinfo",),
        ("pdf_status",),
        ("doc_list",),
        ("doc_clear", "2"),
        ("doc_use", "1 总结"),
        ("img_list",),
        ("img_note", "1", "封面"),
    ]
    texts = app.sender.texts()
    assert "列表结果" in texts
    assert "已删:/delete_file a.docx" in texts
    assert "运行状态" in texts
    assert "PDF正常" in texts
    assert "会话文件" in texts
    assert "已清理:2" in texts
    assert any("/doc 命令" in t for t in texts)
    assert "图片列表" in texts
    assert "备注:1=封面" in texts


def test_office_manager_ignores_plugin_commands(make_app):
    app = make_app({"file": {"enable": True}})
    assert app.office._should_ignore_command(FakeEvent([plain("/字数统计")], message_str="/字数统计")) is True
    assert app.office._should_ignore_command(FakeEvent([plain("/doc list")], message_str="/doc list")) is True
    assert app.office._should_ignore_command(FakeEvent([plain("帮我总结这份文档")], message_str="帮我总结这份文档")) is False
