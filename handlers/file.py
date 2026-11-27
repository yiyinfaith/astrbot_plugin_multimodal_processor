"""文件处理指令：/文件处理、/Word、/Excel、/PPT、/PDF、/文件状态、/PDF状态。"""

from __future__ import annotations

from ..core.app import Invocation
from ..core.errors import FeatureDisabled, UserError


def _require_office(inv: Invocation):
    office = inv.app.office
    if office is None:
        raise UserError("文件处理模块未初始化，请重载插件后重试。")
    return office


async def _start(inv: Invocation, mode: str) -> bool:
    office = _require_office(inv)
    msg = await office.start_collection(inv.event, initial_mode=mode, initial_text=inv.parsed.rest)
    if msg:
        await inv.reply(msg)
    return True


async def file_start(inv: Invocation) -> bool:
    return await _start(inv, "auto")


async def file_word(inv: Invocation) -> bool:
    used = inv.parsed.used_name.lower()
    if used == "转word":
        return await _start(inv, "pdf_to_word")
    if not inv.settings.file_word.enable:
        raise FeatureDisabled("Word 文档生成已在配置中关闭")
    return await _start(inv, "word")


async def file_excel(inv: Invocation) -> bool:
    used = inv.parsed.used_name.lower()
    if used == "转excel":
        return await _start(inv, "pdf_to_excel")
    if not inv.settings.file_excel.enable:
        raise FeatureDisabled("Excel 表格生成已在配置中关闭")
    return await _start(inv, "excel")


async def file_ppt(inv: Invocation) -> bool:
    if not inv.settings.file_ppt.enable:
        raise FeatureDisabled("PPT 演示文稿生成已在配置中关闭")
    return await _start(inv, "ppt")


async def file_pdf(inv: Invocation) -> bool:
    return await _start(inv, "office_to_pdf")


async def file_status(inv: Invocation) -> bool:
    office = _require_office(inv)
    if office.runtime is None:
        raise UserError("文件处理运行时未初始化，请在 AstrBot 环境中重载插件后重试。")
    await inv.reply(office.fileinfo(inv.event))
    return True


async def file_pdf_status(inv: Invocation) -> bool:
    office = _require_office(inv)
    if office.runtime is None:
        raise UserError("文件处理运行时未初始化，请在 AstrBot 环境中重载插件后重试。")
    await inv.reply(office.pdf_status(inv.event))
    return True


HANDLERS = {
    "file_start": file_start,
    "file_word": file_word,
    "file_excel": file_excel,
    "file_ppt": file_ppt,
    "file_pdf": file_pdf,
    "file_status": file_status,
    "file_pdf_status": file_pdf_status,
}
