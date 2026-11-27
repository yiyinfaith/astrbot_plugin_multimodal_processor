"""文件处理指令：/list_files、/delete_file、/fileinfo、/pdf_status、/doc、/img。"""

from __future__ import annotations

from ..core.app import Invocation
from ..core.errors import UserError


def _require_office(inv: Invocation):
    office = inv.app.office
    if office is None or office.runtime is None:
        raise UserError("文件处理运行时未初始化，请在 AstrBot 环境中重载插件后重试。")
    return office


async def file_list(inv: Invocation) -> bool:
    office = _require_office(inv)
    await inv.reply(office.list_files(inv.event))
    return True


async def file_delete(inv: Invocation) -> bool:
    office = _require_office(inv)
    await inv.reply(office.delete_file(inv.event, inv.parsed.rest))
    return True


async def file_info(inv: Invocation) -> bool:
    office = _require_office(inv)
    await inv.reply(office.fileinfo(inv.event))
    return True


async def file_pdf_status(inv: Invocation) -> bool:
    office = _require_office(inv)
    await inv.reply(office.pdf_status(inv.event))
    return True


async def file_doc(inv: Invocation) -> bool:
    office = _require_office(inv)
    result = await office.doc_command(inv.event, inv.parsed.rest)
    if result:
        await inv.reply(result)
    return True


async def file_img(inv: Invocation) -> bool:
    office = _require_office(inv)
    result = await office.img_command(inv.event, inv.parsed.rest)
    if result:
        await inv.reply(result)
    return True


HANDLERS = {
    "file_list": file_list,
    "file_delete": file_delete,
    "file_info": file_info,
    "file_pdf_status": file_pdf_status,
    "file_doc": file_doc,
    "file_img": file_img,
}
