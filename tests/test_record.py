"""语音互转（/转语音、/转文件）与 AI 声聊主动转语音测试。"""

from __future__ import annotations

import base64
from pathlib import Path
from types import SimpleNamespace

from conftest import FakeEvent, comp, plain, run

from mmp.core.config import Settings
from mmp.platforms import qq

FAKE_MP3 = b"ID3\x03\x00\x00\x00\x00\x00\x0f" + b"\x00" * 64
FAKE_WAV = b"RIFF\x24\x00\x00\x00WAVEfmt " + b"\x00" * 40


class FakeBot:
    def __init__(self, responses: dict | None = None) -> None:
        self.calls: list[tuple[str, dict]] = []
        self.responses = responses or {}
        self.api = self

    async def call_action(self, action: str, **params):
        self.calls.append((action, params))
        handler = self.responses.get(action)
        if isinstance(handler, Exception):
            raise handler
        if callable(handler):
            return handler(params)
        return handler


def qq_event(messages, *, message_str="", group_id="888888", sender_id="10001", bot=None, result=None):
    ev = FakeEvent(messages, message_str=message_str, group_id=group_id, sender_id=sender_id, platform="aiocqhttp")
    ev.bot = bot or FakeBot()
    ev.get_result = lambda: result
    return ev


def make_result(chain, *, llm: bool = True):
    return SimpleNamespace(chain=chain, is_llm_result=lambda: llm)


def test_record_settings_clamp_and_defaults():
    s = Settings.load({
        "audio": {
            "record": {
                "enable": True,
                "format": "invalid_fmt",
                "send_private": True,
                "manager_group_id": "not-a-number",
                "character": "元气少女",
                "record_prob": 2.5,
                "only_llm_result": False,
                "max_text_len": 999,
            }
        }
    })
    assert s.record.enable is True
    assert s.record.format == "mp3"
    assert s.record.send_private is True
    assert s.record.manager_group_id == ""
    assert s.record.character == "元气少女"
    assert s.record.record_prob == 1.0
    assert s.record.only_llm_result is False
    assert s.record.max_text_len == 300

    s2 = Settings.load({"audio": {"record": {"manager_group_id": "123456"}}})
    assert s2.record.manager_group_id == "123456"


def test_to_voice_from_audio_file_and_cleanup(tmp_path, make_app):
    app = make_app()
    mp3 = tmp_path / "song.mp3"
    mp3.write_bytes(FAKE_MP3)
    reply = comp("Reply", id="1", chain=[comp("File", name="song.mp3", url="", file_=str(mp3))])
    event = FakeEvent([reply, plain("/转语音")], message_str="转语音")
    run(app.handle_command(event, "转语音"))
    assert app.sender.kinds() == ["record"]
    assert not app.sender.calls[0][1].exists(), "发送完成后应删除临时文件"
    assert list(app.tasks.root.glob("task-*")) == []


def test_to_voice_rejects_non_audio_file(tmp_path, make_app):
    app = make_app()
    txt = tmp_path / "readme.txt"
    txt.write_text("hello world", encoding="utf-8")
    reply = comp("Reply", id="1", chain=[comp("File", name="readme.txt", url="", file_=str(txt))])
    event = FakeEvent([reply, plain("/转语音")], message_str="转语音")
    run(app.handle_command(event, "转语音"))
    assert "不是音频或视频" in app.sender.texts()[0]


def test_to_voice_text_prefers_astrbot_tts(tmp_path, make_app):
    out_audio = tmp_path / "tts.wav"
    out_audio.write_bytes(FAKE_WAV)
    spoken = []

    class FakeTTS:
        async def get_audio(self, text: str) -> str:
            spoken.append(text)
            return str(out_audio)

    app = make_app()

    async def get_tts(event):
        return FakeTTS()

    app._tts_provider = get_tts

    # 直接写文字
    ev1 = FakeEvent([plain("/转语音 你好世界")], message_str="转语音 你好世界")
    run(app.handle_command(ev1, "转语音"))
    assert spoken == ["你好世界"]
    assert app.sender.kinds() == ["record"]

    # 引用文字消息
    app.sender.calls.clear()
    reply = comp("Reply", id="1", chain=[plain("被引用的句子")])
    ev2 = FakeEvent([reply, plain("/转语音")], message_str="转语音")
    run(app.handle_command(ev2, "转语音"))
    assert spoken[-1] == "被引用的句子"
    assert app.sender.kinds() == ["record"]


def test_to_voice_text_qq_ai_voice_and_manager_group(make_app):
    qq._AI_CHAR_CACHE.clear()
    bot = FakeBot({
        "get_ai_characters": [
            {"type": "女声", "characters": [{"character_id": "char-yq", "character_name": "元气少女"}]},
        ],
        "get_ai_record": "https://example.com/ai-voice.amr",
    })
    app = make_app({"audio": {"record": {"character": "元气少女", "manager_group_id": "999888"}}})
    # 私聊时使用 manager_group_id 中转
    ev = qq_event([plain("/转语音 早上好")], message_str="转语音 早上好", group_id="", bot=bot)
    run(app.handle_command(ev, "转语音"))
    assert app.sender.calls == [("record", "https://example.com/ai-voice.amr", None, 0)]
    actions = [a for a, _ in bot.calls]
    assert actions == ["get_ai_characters", "get_ai_record"]
    assert bot.calls[0][1]["group_id"] == 999888
    assert bot.calls[1][1]["character"] == "char-yq"
    assert bot.calls[1][1]["text"] == "早上好"

    # 第二次命中角色缓存，不再请求 get_ai_characters
    bot.calls.clear()
    ev2 = qq_event([plain("/转语音 晚安")], message_str="转语音 晚安", group_id="", bot=bot)
    run(app.handle_command(ev2, "转语音"))
    assert [a for a, _ in bot.calls] == ["get_ai_record"]


def test_to_voice_qq_ai_private_without_manager_group_prompts(make_app):
    app = make_app()
    ev = qq_event([plain("/转语音 你好")], message_str="转语音 你好", group_id="")
    run(app.handle_command(ev, "转语音"))
    assert "AI 声聊中转群号" in app.sender.texts()[0]


def test_to_voice_non_qq_without_tts_prompts(make_app):
    app = make_app()
    ev = FakeEvent([plain("/转语音 你好")], message_str="转语音 你好", platform="telegram")
    run(app.handle_command(ev, "转语音"))
    assert "OneBot v11" in app.sender.texts()[0]


def test_to_file_qq_group_and_private(make_app):
    qq._NAME_CACHE.clear()
    encoded = base64.b64encode(FAKE_MP3).decode()
    bot = FakeBot({
        "get_record": {"base64": encoded},
        "get_group_member_info": {"card": "测试群友", "nickname": "原昵称"},
        "send_group_msg": {"message_id": 1},
        "send_private_msg": {"message_id": 2},
    })
    rec = comp("Record", file="abc.amr", url="")
    reply = comp("Reply", id="10", sender_id="22222", chain=[rec])

    # 默认发到群里
    app = make_app({"audio": {"record": {"format": "mp3", "send_private": False}}})
    ev = qq_event([reply, plain("/转文件")], message_str="转文件", group_id="888888", bot=bot)
    run(app.handle_command(ev, "转文件"))
    send_calls = [c for c in bot.calls if c[0] == "send_group_msg"]
    assert len(send_calls) == 1
    seg = send_calls[0][1]["message"][0]
    assert seg["type"] == "file"
    assert seg["data"]["name"].startswith("测试群友_") and seg["data"]["name"].endswith(".mp3")

    # 开启 send_private：私聊发送并在群里提示
    bot.calls.clear()
    app2 = make_app({"audio": {"record": {"format": "mp3", "send_private": True}}})
    ev2 = qq_event([reply, plain("/转文件")], message_str="转文件", group_id="888888", bot=bot)
    run(app2.handle_command(ev2, "转文件"))
    assert any(a == "send_private_msg" for a, _ in bot.calls)
    assert "私聊发给你" in app2.sender.texts()[0]


def test_to_file_non_qq_and_missing_record(tmp_path, make_app):
    app = make_app()
    ev_missing = FakeEvent([plain("/转文件")], message_str="转文件")
    run(app.handle_command(ev_missing, "转文件"))
    assert "引用一条语音" in app.sender.texts()[0]

    app.sender.calls.clear()
    mp3 = tmp_path / "voice.mp3"
    mp3.write_bytes(FAKE_MP3)
    reply = comp("Reply", id="1", chain=[comp("Record", file=str(mp3), url="", path=str(mp3))])
    ev = FakeEvent([reply, plain("/转文件")], message_str="转文件", platform="telegram")
    run(app.handle_command(ev, "转文件"))
    assert app.sender.kinds() == ["file"]


def test_feature_toggles_audio_and_record(make_app):
    app_rec_off = make_app({"audio": {"enable": True, "record": {"enable": False}}})
    run(app_rec_off.handle_command(FakeEvent([plain("/转语音 你好")], message_str="转语音 你好"), "转语音"))
    assert "语音互转与 AI 声聊已在配置中关闭" in app_rec_off.sender.texts()[0]

    app_audio_off = make_app({"audio": {"enable": False, "record": {"enable": True}}})
    run(app_audio_off.handle_command(FakeEvent([plain("/转文件")], message_str="转文件"), "转文件"))
    assert "音频功能已在配置中关闭" in app_audio_off.sender.texts()[0]


def test_decorate_result_prob_filters_and_fallback(tmp_path, make_app):
    qq._AI_CHAR_CACHE.clear()
    bot = FakeBot({
        "get_ai_characters": [{"type": "女声", "characters": [{"character_id": "char-wm", "character_name": "温柔妹妹"}]}],
        "get_ai_record": "https://example.com/auto.amr",
    })
    app = make_app({"audio": {"record": {"record_prob": 1.0, "only_llm_result": True, "max_text_len": 10}}})

    # 非 LLM 结果跳过
    res_cmd = make_result([plain("你好")], llm=False)
    run(app.decorate_result(qq_event([], bot=bot, result=res_cmd)))
    assert res_cmd.chain[0].type == "Plain"

    # 超长文本跳过
    res_long = make_result([plain("一二三四五六七八九十一")], llm=True)
    run(app.decorate_result(qq_event([], bot=bot, result=res_long)))
    assert res_long.chain[0].type == "Plain"

    # 多段消息跳过
    res_multi = make_result([plain("你好"), comp("Image", file="a.png")], llm=True)
    run(app.decorate_result(qq_event([], bot=bot, result=res_multi)))
    assert len(res_multi.chain) == 2

    # 符合条件的 LLM 短文本转为语音
    res_ok = make_result([plain("早安呀")], llm=True)
    run(app.decorate_result(qq_event([], bot=bot, result=res_ok)))
    assert len(res_ok.chain) == 1
    assert res_ok.chain[0].type == "Record"
    assert res_ok.chain[0].file == "https://example.com/auto.amr"

    # 概率为 0 时不触发
    app_zero = make_app({"audio": {"record": {"record_prob": 0.0}}})
    res_zero = make_result([plain("早安")], llm=True)
    run(app_zero.decorate_result(qq_event([], bot=bot, result=res_zero)))
    assert res_zero.chain[0].type == "Plain"

    # 合成失败时保留原文字回复
    bot_fail = FakeBot({"get_ai_characters": RuntimeError("unsupported")})
    qq._AI_CHAR_CACHE.clear()
    res_fail = make_result([plain("兜底测试")], llm=True)
    run(app.decorate_result(qq_event([], bot=bot_fail, result=res_fail)))
    assert res_fail.chain[0].type == "Plain" and res_fail.chain[0].text == "兜底测试"
