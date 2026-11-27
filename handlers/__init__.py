"""指令处理函数：每个模块导出 HANDLERS（handler 键 -> 协程函数），键与 core/commands.py 中的 handler 字段对应。"""

from __future__ import annotations

from . import av, file, helpinfo, image, meme, message, mirage, qq, record, text

HANDLERS = {**image.HANDLERS, **meme.HANDLERS, **qq.HANDLERS, **mirage.HANDLERS, **av.HANDLERS, **record.HANDLERS, **text.HANDLERS, **file.HANDLERS, **message.HANDLERS, **helpinfo.HANDLERS}
