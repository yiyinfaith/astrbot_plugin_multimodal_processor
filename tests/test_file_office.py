"""文件处理模块（Word / Excel / PPT / PDF）：精简配置、中文指令、AIGen 风格材料收集与 /设置 菜单测试。"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

from PIL import Image
import pytest

from conftest import FakeEvent, comp, image, plain, run

from mmp.core.commands import parse_command
from mmp.core.config import Settings
from mmp.processors.office.app.settings import load_plugin_settings
from mmp.processors.office.collector import apply_file_menu_selection, build_file_settings_menu


def test_file_settings_defaults_and_clamping():
    s = Settings.load(None)
    assert s.file.enable is True
    assert s.file.max_file_size_mb == 20
    assert s.file.collection_timeout_seconds == 120
    assert s.file_word.enable is True
    assert s.file_word.enable_docx_image_review is True
    assert s.file_word.default_font_name == ""
    assert s.file_excel.enable is True
    assert s.file_excel.allow_local_excel_script is False
    assert s.file_ppt.enable is True
    assert s.file_pdf.enable_preview is True
    for removed in (
        "enable_in_group", "require_at_in_group", "allow_all_users", "whitelist_users",
        "reply_to_user", "auto_delete_files", "message_buffer_seconds",
        "image_llm_delay_seconds", "upload_session_ttl_seconds", "recent_text_ttl_seconds",
        "debug_error_hook_target_session", "allow_external_input_files",
    ):
        assert not hasattr(s.file, removed)

    s2 = Settings.load({
        "file": {
            "enable": True,
            "max_file_size_mb": 999999,
            "collection_timeout_seconds": 99999,
            "word": {"enable": False, "enable_docx_image_review": False, "default_font_name": "Microsoft YaHei"},
            "excel": {"enable": True, "allow_local_excel_script": True},
            "ppt": {"enable": False},
            "pdf": {"enable_preview": False},
        }
    })
    assert s2.file.max_file_size_mb == 999999
    assert s2.file.collection_timeout_seconds == 1800
    assert s2.file_word.enable is False
    assert s2.file_word.enable_docx_image_review is False
    assert s2.file_word.default_font_name == "Microsoft YaHei"
    assert s2.file_excel.allow_local_excel_script is True
    assert s2.file_ppt.enable is False
    assert s2.file_pdf.enable_preview is False


def test_office_plugin_settings_unified_and_legacy_mapping():
    empty = load_plugin_settings({})
    assert empty.enable_file is True
    assert empty.auto_delete is True
    assert empty.image_llm_delay == 0.0
    assert empty.enable_features_in_group is True
    assert empty.require_at_in_group is False
    assert empty.allow_all_users is True
    assert empty.whitelist_users == []
    assert empty.reply_to_user is False
    assert empty.auto_block_execution_tools is True
    assert empty.allow_external_input_files is False

    unified = load_plugin_settings({
        "file": {
            "enable": True,
            "max_file_size_mb": 999999,
            "word": {"enable": True, "enable_docx_image_review": False, "default_font_name": "Noto Sans CJK SC"},
            "excel": {"enable": False, "allow_local_excel_script": True},
            "ppt": {"enable": True},
            "pdf": {"enable_preview": False},
        }
    })
    assert unified.max_file_size == 999999 * 1024 * 1024
    assert unified.auto_delete is True
    assert unified.enable_word is True
    assert unified.enable_excel is False
    assert unified.enable_ppt is True
    assert unified.feature_settings["enable_pdf_conversion"] is True
    assert unified.feature_settings["enable_excel"] is False
    assert unified.enable_docx_image_review is False
    assert unified.default_word_font_name == "Noto Sans CJK SC"
    assert unified.default_word_heading_font_name == "Noto Sans CJK SC"
    assert unified.default_word_table_font_name == "Noto Sans CJK SC"
    assert unified.allow_local_excel_script is True
    assert unified.enable_preview is False

    disabled = load_plugin_settings({"file": {"enable": False}})
    assert disabled.enable_file is False
    assert disabled.feature_settings["enable_pdf_conversion"] is False
    assert disabled.feature_settings["enable_office_files"] is False


def test_chinese_file_commands_parsing_and_case_insensitivity(make_app):
    for raw, expected in (
        ("文件处理 帮我总结", "文件处理"),
        ("文件 看看这个", "文件处理"),
        ("处理文件", "文件处理"),
        ("Word 写报告", "Word"),
        ("word 写报告", "Word"),
        ("WORD 写报告", "Word"),
        ("生成word 写报告", "Word"),
        ("转word", "Word"),
        ("excel 汇总", "Excel"),
        ("转Excel", "Excel"),
        ("ppt 做汇报", "PPT"),
        ("生成PPT", "PPT"),
        ("pdf", "PDF"),
        ("转pdf", "PDF"),
        ("文件状态", "文件状态"),
        ("文件信息", "文件状态"),
        ("PDF状态", "PDF状态"),
        ("pdf状态", "PDF状态"),
    ):
        parsed = parse_command(raw)
        assert parsed is not None and parsed.spec.name == expected, raw

    # 旧英文命令已移除
    for old in ("list_files", "delete_file", "fileinfo", "pdf_status", "doc", "img"):
        assert parse_command(old) is None, old

    # 独立格式开关拦截
    app = make_app({"file": {"enable": True, "word": {"enable": False}, "excel": {"enable": False}, "ppt": {"enable": False}}})
    run(app.handle_command(FakeEvent([plain("/Word 写文章")], message_str="Word 写文章"), "Word"))
    run(app.handle_command(FakeEvent([plain("/Excel 做表")], message_str="Excel 做表"), "Excel"))
    run(app.handle_command(FakeEvent([plain("/PPT 做汇报")], message_str="PPT 做汇报"), "PPT"))
    texts = app.sender.texts()
    assert any("Word 文档生成已在配置中关闭" in t for t in texts)
    assert any("Excel 表格生成已在配置中关闭" in t for t in texts)
    assert any("PPT 演示文稿生成已在配置中关闭" in t for t in texts)

    # /转Word 走 PDF 转换，PDF 默认常开不受 word.enable 阻拦
    run(app.handle_command(FakeEvent([plain("/转Word")], message_str="转Word"), "Word"))
    assert any("请发送文件、图片或文字要求" in t for t in app.sender.texts())
    run(app.stop())


def test_settings_menu_build_and_selection():
    defaults = {
        "mode": "auto",
        "word_theme": "business_report",
        "word_density": "comfortable",
        "enable_docx_image_review": True,
        "enable_preview": True,
    }
    sections, mapping = build_file_settings_menu({}, defaults)
    assert len(sections) == 4
    assert mapping[1][0] == "mode"

    # 找两个不同字段的编号组合
    mode_word = next(k for k, v in mapping.items() if v[:2] == ("mode", "word"))
    density_compact = next(k for k, v in mapping.items() if v[:2] == ("word_density", "compact"))
    preview_off = next(k for k, v in mapping.items() if v[:2] == ("enable_preview", False))

    chosen = apply_file_menu_selection(f"{mode_word} {density_compact} {preview_off}", mapping, {})
    assert chosen == {"mode": "word", "word_density": "compact", "enable_preview": False}
    assert apply_file_menu_selection("0", mapping, chosen) is None

    with pytest.raises(ValueError):
        apply_file_menu_selection("0 1", mapping, {})
    with pytest.raises(ValueError):
        apply_file_menu_selection("1 2", mapping, {})  # 同字段冲突
    with pytest.raises(ValueError):
        apply_file_menu_selection("999", mapping, {})


def test_file_collection_lifecycle_settings_errors_cancel_and_group_lock(tmp_path, make_app):
    app = make_app({"file": {"enable": True, "collection_timeout_seconds": 60}})

    def ev(text: str = "", *, sender: str = "u1", group: str = "g1", extra_comps=None):
        parts = list(extra_comps or [])
        if text:
            parts.insert(0, plain(text))
        return FakeEvent(parts, message_str=text, sender_id=sender, group_id=group, platform="webchat")

    # 1. 未启动收集时，/生成 /设置 /取消 等均不拦截（不干扰 AIGen）
    e_idle = ev("/生成")
    assert run(app.office.collector.handle_active_event(e_idle)) is False
    assert app.sender.texts() == []

    # 2. u1 启动收集
    run(app.handle_command(ev("/文件处理 帮我整理数据"), "文件处理"))
    assert any("最后发送“/生成”开始处理" in t for t in app.sender.texts())

    # 同群另一个用户 u2 尝试启动会被挡住
    app.sender.calls.clear()
    run(app.handle_command(ev("/Word", sender="u2"), "Word"))
    assert any("本群已有用户正在录入文件材料" in t for t in app.sender.texts())
    # u2 普通聊天不被拦截
    assert run(app.office.collector.handle_active_event(ev("大家好", sender="u2"))) is False

    # 3. u1 发送支持的文件、图片以及一个不支持的后缀文件
    txt_file = tmp_path / "notes.txt"
    txt_file.write_text("hello world", encoding="utf-8")
    bad_file = tmp_path / "virus.exe"
    bad_file.write_bytes(b"MZ")
    img_file = tmp_path / "chart.png"
    Image.new("RGB", (20, 20), (10, 20, 30)).save(img_file)

    async def get_txt():
        return str(txt_file)

    async def get_bad():
        return str(bad_file)

    async def get_img():
        return str(img_file)

    c_txt = comp("File", name="notes.txt", get_file=get_txt)
    c_bad = comp("File", name="virus.exe", get_file=get_bad)
    c_img = comp("Image", name="chart.png", convert_to_file_path=get_img, file=str(img_file), path=str(img_file))

    assert run(app.office.collector.handle_active_event(ev("补充说明", extra_comps=[c_txt, c_bad, c_img]))) is True

    # 4. /设置 -> 选择编号 -> 保存
    app.sender.calls.clear()
    assert run(app.office.collector.handle_active_event(ev("/设置"))) is True
    assert any("【文件处理参数设置】" in t for t in app.sender.texts())
    sess = next(iter(app.office.collector._sessions.values()))
    temp_dir = sess.temp_dir
    assert len(sess.docs) == 1 and len(sess.images) == 1 and len(sess.errors) == 1

    mode_word = next(k for k, v in sess.settings_menu.items() if v[:2] == ("mode", "word"))
    assert run(app.office.collector.handle_active_event(ev(str(mode_word)))) is True
    assert sess.parameters["mode"] == "word"

    # 5. 有失败项时 /生成 会阻止提交并提示 /清除失败项
    app.sender.calls.clear()
    assert run(app.office.collector.handle_active_event(ev("/生成"))) is True
    assert any("/清除失败项" in t for t in app.sender.texts())
    assert app.office.collector.has_active_session(ev()) is True

    # 6. /清除失败项 保留成功材料
    app.sender.calls.clear()
    assert run(app.office.collector.handle_active_event(ev("/清除失败项"))) is True
    assert sess.errors == [] and len(sess.docs) == 1 and len(sess.images) == 1

    # 7. /取消 清理会话与临时目录
    app.sender.calls.clear()
    assert run(app.office.collector.handle_active_event(ev("/取消"))) is True
    assert app.office.collector.has_active_session(ev()) is False
    assert not temp_dir.exists()
    run(app.stop())


def test_file_collection_direct_pdf_fast_path_and_llm_dispatch(tmp_path, make_app):
    app = make_app({"file": {"enable": True}})

    # 测试纯本地 Office -> PDF 快通道
    docx_src = tmp_path / "demo.docx"
    docx_src.write_bytes(b"PK\x03\x04fake-docx")
    pdf_out = tmp_path / "demo.pdf"

    class FakeConverter:
        def is_available(self, kind):
            return True

        async def office_to_pdf(self, path: Path):
            pdf_out.write_bytes(b"%PDF-1.4\nfake")
            return pdf_out

    app.office._runtime = SimpleNamespace(pdf_converter=FakeConverter(), preview_gen=None)

    async def get_docx():
        return str(docx_src)

    e_start = FakeEvent([plain("/PDF")], message_str="PDF", sender_id="u1", group_id="g1")
    run(app.handle_command(e_start, "PDF"))
    e_file = FakeEvent([comp("File", name="demo.docx", get_file=get_docx)], message_str="", sender_id="u1", group_id="g1")
    run(app.office.collector.handle_active_event(e_file))
    app.sender.calls.clear()
    e_go = FakeEvent([plain("/生成")], message_str="/生成", sender_id="u1", group_id="g1")
    run(app.office.collector.handle_active_event(e_go))

    assert "file" in app.sender.kinds()
    assert any("共收到 1 个文件，0 张图片，0 段文字，处理中" in t for t in app.sender.texts())
    assert not pdf_out.exists()  # 临时输出发完即清

    # 测试大模型分发通道（带文字要求 + 图片 + 临时文档）
    requeued: list[dict] = []
    registered_imgs: list[str] = []
    active_imgs: list[str] = []

    class FakeWorkspace:
        def store_uploaded_file(self, src: Path, name: str):
            dst = tmp_path / f"ws_{name}"
            dst.write_bytes(src.read_bytes())
            return dst

    class FakeUploadSession:
        def _resolve_upload_type(self, name: str):
            return ("Office文档", True)

        def get_attachment_session_key(self, event):
            return ("webchat", "u1", "g1")

        async def requeue_upload_request(self, event, **kwargs):
            requeued.append(kwargs)

    class FakeImageAssets:
        def clear_session(self, key):
            registered_imgs.clear()

        def register_image(self, *, session_key, source_path, original_name, note):
            ref = f"images/{original_name}"
            registered_imgs.append(ref)
            return {"ref": ref}

        def set_active_images(self, key, refs):
            active_imgs.extend(refs)

    app.office._runtime = SimpleNamespace(
        workspace_service=FakeWorkspace(),
        upload_session_service=FakeUploadSession(),
        image_asset_service=FakeImageAssets(),
    )

    img_src = tmp_path / "cover.png"
    Image.new("RGB", (16, 16), (255, 0, 0)).save(img_src)

    async def get_img():
        return str(img_src)

    extras: dict = {}
    e2_start = FakeEvent([plain("/Word 帮我写一份季度总结")], message_str="Word 帮我写一份季度总结", sender_id="u1", group_id="g1")
    run(app.handle_command(e2_start, "Word"))
    e2_media = FakeEvent(
        [
            comp("File", name="demo.docx", get_file=get_docx),
            comp("Image", name="cover.png", convert_to_file_path=get_img, file=str(img_src), path=str(img_src)),
        ],
        message_str="", sender_id="u1", group_id="g1",
    )
    run(app.office.collector.handle_active_event(e2_media))
    e2_go = FakeEvent([plain("/生成")], message_str="/生成", sender_id="u1", group_id="g1")
    e2_go.set_extra = lambda k, v: extras.__setitem__(k, v)
    run(app.office.collector.handle_active_event(e2_go))

    assert len(requeued) == 1
    assert "帮我写一份季度总结" in requeued[0]["user_instruction"]
    assert "create_document" in requeued[0]["user_instruction"]
    assert len(requeued[0]["upload_infos"]) == 1
    assert active_imgs == ["images/cover.png"]
    assert extras["mmp_file_enable_preview"] is True
    assert extras["mmp_file_docx_image_review"] is True
    run(app.stop())
