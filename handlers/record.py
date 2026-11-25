"""语音互转（/转语音、/转文件）与 AI 声聊主动转语音。

功能整合自 astrbot_plugin_record_converter 并按本插件架构重写：
- /转语音：引用或附带的音频文件 / 视频 -> 语音消息；无媒体时将文本转为语音（优先 AstrBot TTS，其次 QQ AI 声聊）。
- /转文件：将引用的语音消息保存为可下载的音频文件（默认 mp3，按发送者昵称 + 时间命名），支持群聊或私聊发送。
- 主动转语音：在 on_decorating_result 中按配置概率把短文本回复自动转为语音发送。
"""

from __future__ import annotations

import asyncio
from datetime import datetime
from pathlib import Path
import random
import re
from typing import Any

from ..core import args as A
from ..core.app import Invocation
from ..core.config import RECORD_FORMATS
from ..core.errors import MediaError, MediaMissing, MediaTooLarge, ProcessingError, UnsupportedPlatform, UsageError, UserError
from ..core.formats import AV, SILK, VIDEO, sniff_file
from ..core.log import log
from ..core.media import AUDIO, VIDEO as REF_VIDEO, collect_refs, component_type
from ..platforms import qq
from ..processors.audio import ops as audio_ops
from ..processors.video import ops as video_ops
from .text import quoted_text

RECORD_FORMATS_TUPLE = tuple(sorted(RECORD_FORMATS))
MAX_TTS_CHARS = 500
_SAFE_NAME_RE = re.compile(r'[\\/:*?"<>|\x00-\x1f\s]+')


def _safe_stem(name: str) -> str:
    cleaned = _SAFE_NAME_RE.sub("_", name).strip("._")
    return cleaned[:32] or "voice"


async def _voice_filename(inv: Invocation, ext: str) -> str:
    event = inv.event
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    label = ""
    if qq.is_onebot(event):
        uid = qq.reply_sender_id(event)
        if not uid:
            rid = qq.reply_id(event)
            if rid:
                entry = await qq.get_message(event, rid)
                if isinstance(entry, dict):
                    sender = entry.get("sender") if isinstance(entry.get("sender"), dict) else {}
                    uid = str(sender.get("user_id") or entry.get("user_id") or "") or None
        uid = uid or str(event.get_sender_id() or "")
        if uid:
            label = await qq.display_name(event, uid, group_id=event.get_group_id() or None, mode="card")
    else:
        try:
            label = str(event.get_sender_name() or "")
        except Exception:
            label = ""
    return f"{_safe_stem(label or 'voice')}_{timestamp}{ext}"


async def _synthesize_voice(app: Any, event: Any, text: str, *, strict: bool) -> str | None:
    """文本 -> 语音（返回音频 URL 或本地路径）。优先 AstrBot TTS，未配置时使用 QQ AI 声聊。"""
    tts = await app.get_tts_provider(event)
    if tts is not None:
        try:
            audio = await tts.get_audio(text)
        except Exception as exc:
            log.warning(f"[多模态处理器] AstrBot TTS 生成失败：{exc}")
            if strict:
                raise ProcessingError(f"TTS 语音生成失败：{exc}") from exc
            return None
        if audio:
            return str(audio).strip()

    if not qq.is_onebot(event):
        if strict:
            raise UnsupportedPlatform("当前未配置 AstrBot TTS；QQ AI 声聊仅支持 OneBot v11 平台。")
        return None

    rec = app.settings.record
    group_id = rec.manager_group_id or str(event.get_group_id() or "")
    if not group_id:
        if strict:
            raise UserError("私聊使用 QQ AI 声聊需要先在配置中填写「AI 声聊中转群号」")
        return None

    try:
        char_id = await qq.ai_character_id(event, group_id, rec.character)
    except UnsupportedPlatform:
        if strict:
            raise
        return None
    except Exception as exc:
        log.warning(f"[多模态处理器] 获取 QQ AI 语音角色失败：{exc}")
        if strict:
            raise ProcessingError(f"获取 QQ AI 语音角色失败，请确认协议端支持 AI 声聊：{exc}") from exc
        return None
    if not char_id:
        if strict:
            raise UserError(f"未找到 AI 语音角色「{rec.character}」，请在配置中更换角色或检查协议端支持")
        return None

    try:
        audio_url = await qq.ai_record(event, group_id, char_id, text)
    except UnsupportedPlatform:
        if strict:
            raise
        return None
    except Exception as exc:
        log.warning(f"[多模态处理器] QQ AI 声聊生成失败：{exc}")
        if strict:
            raise ProcessingError(f"QQ AI 声聊生成失败：{exc}") from exc
        return None
    if not audio_url:
        if strict:
            raise ProcessingError("QQ AI 声聊未返回语音地址，请确认协议端支持 get_ai_record")
        return None
    return audio_url


async def to_voice(inv: Invocation) -> bool:
    """/转语音：音频文件 / 视频 / 文本 -> 语音消息。"""
    refs = inv.refs(AUDIO)
    if refs:
        heavy = any(ref.hint == REF_VIDEO for ref in refs)
        max_bytes = max(inv.settings.audio.max_bytes, inv.settings.video.max_bytes if inv.settings.video.enable else 0)
        async with inv.app.tasks.task(inv.user_key, heavy=heavy, label="tovoice", on_wait=inv.notify_queue if heavy else None) as slot:
            media = None
            matched_ref = None
            errors: list[str] = []
            for ref in refs:
                try:
                    candidate = await inv.fetch(ref, slot, max_bytes)
                except MediaTooLarge:
                    raise
                except MediaError as exc:
                    errors.append(str(exc))
                    continue
                if candidate.sniffed.maybe_audio or candidate.sniffed.maybe_video:
                    media = candidate
                    matched_ref = ref
                    break
                errors.append("引用的文件不是音频或视频")
                candidate.path.unlink(missing_ok=True)
            if media is None or matched_ref is None:
                raise MediaError(errors[0] if errors else "没有找到可转成语音的音频或视频")

            out_path = media.path
            needs_extract = matched_ref.hint == REF_VIDEO or media.sniffed.kind == VIDEO
            probe = None
            if not needs_extract and media.sniffed.kind == AV and inv.app.ffmpeg.available:
                probe = await inv.app.ffmpeg.probe(media.path)
                needs_extract = bool(probe.video)

            if needs_extract:
                inv.app.ffmpeg.require()
                if probe is None:
                    probe = await inv.app.ffmpeg.probe(media.path)
                if not probe.audio:
                    raise MediaError("这个视频文件里没有音频")
                if probe.duration and probe.duration > inv.settings.audio.max_duration:
                    raise MediaTooLarge(
                        f"时长 {A.format_seconds(probe.duration)} 超过限制（{A.format_seconds(inv.settings.audio.max_duration)}）"
                    )
                if media.size > inv.settings.video.max_bytes:
                    raise MediaTooLarge(f"视频文件超过大小限制（{inv.settings.video.max_mb} MB）")
                v = inv.settings.video
                job = video_ops.VideoJob(
                    runner=inv.app.ffmpeg, source=media.path, probe=probe, out_dir=slot.workdir,
                    stem=media.stem if media.name else "voice", timeout=inv.timeout,
                    crf=v.default_crf, preset=v.preset, max_output_side=v.max_output_side,
                )
                extracted = await inv.run_timed(video_ops.extract_audio(job, "mp3"))
                out_path = extracted.path
            elif media.size > inv.settings.audio.max_bytes:
                raise MediaTooLarge(f"音频文件超过大小限制（{inv.settings.audio.max_mb} MB）")

            await inv.app.sender.record(inv.event, out_path)
        return True

    text = inv.parsed.rest.strip() or quoted_text(inv.event).strip()
    if not text:
        raise UsageError("请写上要转成语音的文字，或引用一段文字 / 音频文件 / 视频")
    limit = min(inv.settings.general.text_max_chars, MAX_TTS_CHARS)
    if len(text) > limit:
        raise UsageError(f"单次转语音最多 {limit} 字（当前 {len(text)} 字）")
    async with inv.app.tasks.task(inv.user_key, heavy=False, label="tts"):
        source = await inv.run_timed(_synthesize_voice(inv.app, inv.event, text, strict=True))
        if not source:
            raise ProcessingError("语音生成失败")
        await inv.app.sender.record(inv.event, source)
    return True


async def to_file(inv: Invocation) -> bool:
    """/转文件：语音消息 -> 可下载音频文件。"""
    if len(inv.args) > 1:
        raise UsageError("参数太多，最多填写一个导出格式")
    target_fmt = A.parse_format(inv.args[0], RECORD_FORMATS_TUPLE) if inv.args else inv.settings.record.format
    refs = [ref for ref in collect_refs(inv.event) if ref.component is not None and component_type(ref.component) == "record"]
    if not refs:
        raise MediaMissing("请引用一条语音消息后再发送 /转文件")

    ref = refs[0]
    g = inv.settings.general
    a = inv.settings.audio
    async with inv.app.tasks.task(inv.user_key, heavy=False, label="recfile") as slot:
        path: Path | None = None
        if qq.is_onebot(inv.event):
            file_id = str(getattr(ref.component, "file", "") or "")
            if file_id and not file_id.startswith(("http://", "https://", "base64://")):
                candidate = await qq.get_record_file(
                    inv.event, file_id, target_fmt, slot.workdir, a.max_bytes,
                    allow_private=g.allow_private_urls, timeout=g.download_timeout,
                )
                if candidate is not None and sniff_file(candidate).kind != SILK:
                    path = candidate
                elif candidate is not None:
                    candidate.unlink(missing_ok=True)
        if path is None:
            media = await inv.fetch(ref, slot, a.max_bytes)
            path = media.path

        sniffed = sniff_file(path)
        actual_fmt = sniffed.ext.lstrip(".")
        final_path = path
        final_ext = sniffed.ext if sniffed.ext != ".bin" else f".{target_fmt}"

        if actual_fmt != target_fmt and inv.app.ffmpeg.available and target_fmt in audio_ops.AUDIO_FORMATS:
            probe = await inv.app.ffmpeg.probe(path)
            if probe.audio:
                if probe.duration and probe.duration > a.max_duration:
                    raise MediaTooLarge(f"时长 {A.format_seconds(probe.duration)} 超过限制（{A.format_seconds(a.max_duration)}）")
                job = audio_ops.AudioJob(
                    runner=inv.app.ffmpeg, source=path, probe=probe, out_dir=slot.workdir,
                    stem="voice", timeout=inv.timeout, bitrate=a.default_bitrate,
                )
                converted = await inv.run_timed(audio_ops.convert(job, target_fmt))
                final_path = converted.path
                final_ext = f".{target_fmt}"

        filename = await _voice_filename(inv, final_ext)
        if qq.is_onebot(inv.event):
            in_group = bool(inv.event.get_group_id())
            if in_group and inv.settings.record.send_private:
                try:
                    await qq.send_file(inv.event, final_path, filename, "private")
                except Exception as exc:
                    log.info(f"[多模态处理器] 私聊发送语音文件失败：{exc}")
                    raise UserError("私聊发送失败：请先添加机器人为好友，或直接私聊机器人使用 /转文件") from exc
                await inv.reply("已把语音文件私聊发给你。")
            else:
                await qq.send_file(inv.event, final_path, filename, "group" if in_group else "private")
        else:
            await inv.app.sender.file(inv.event, final_path, filename)
    return True


async def decorate_result(app: Any, event: Any) -> None:
    """在消息发送前按配置概率将纯短文本自动转为语音。出错时保留原文字，不打断正常回复。"""
    s = app.settings
    if not (s.audio.enable and s.record.enable and s.record.record_prob > 0 and s.record.max_text_len > 0):
        return
    try:
        result = event.get_result()
    except Exception:
        return
    if not result:
        return
    chain = getattr(result, "chain", None)
    if not chain or len(chain) != 1:
        return
    if s.record.only_llm_result:
        checker = getattr(result, "is_llm_result", None)
        if callable(checker) and not checker():
            return
    seg = chain[0]
    if component_type(seg) != "plain":
        return
    text = str(getattr(seg, "text", "") or "").strip()
    if not text or len(text) > s.record.max_text_len:
        return
    if random.random() >= s.record.record_prob:
        return
    try:
        timeout = min(s.general.task_timeout, 30)
        source = await asyncio.wait_for(_synthesize_voice(app, event, text, strict=False), timeout=timeout)
        if not source:
            return
        record_comp = app.sender.make_record(source)
        chain.clear()
        chain.append(record_comp)
    except asyncio.CancelledError:
        raise
    except Exception as exc:
        log.warning(f"[多模态处理器] 主动转语音失败，保留原文字回复：{exc}")


HANDLERS = {
    "record_to_voice": to_voice,
    "record_to_file": to_file,
}
