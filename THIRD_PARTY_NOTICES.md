# 第三方许可与版权说明

本插件整体以 GNU Affero General Public License v3.0 发布（见 LICENSE）。以下项目的设计或代码思路被参考、改写后并入本插件。

## astrbot_plugin_pic_toolbox

- 仓库：https://github.com/lirundong093-glitch/astrbot_plugin_pic_toolbox
- 作者：Lucy（lirundong093-glitch）
- 许可：GNU AGPL-3.0
- 使用范围：反色、旋转、翻转、半边对称、GIF 逐帧处理与调速（含帧率上限与丢帧策略）、@用户取头像的功能设计。实现已重写（改用 Pillow 写 GIF，修正奇数尺寸对称错位、按平均帧率计算调速倍率等问题）。
- 未包含：摸头、发射、杀、撅人、鞭笞等表情包生成器及其全部图片素材、人脸检测模型与 OpenCV 依赖。

## astrbot_plugins_ConvetPicture

- 仓库：https://github.com/orchidsziyou/astrbot_plugins_ConvetPicture
- 作者：orchidsziyou
- 许可：GNU AGPL-3.0
- 使用范围：通过 OneBot 接口把 QQ 图片 / GIF / 官方表情重新发送为文件、修改图片外显文字（summary）、群聊黑名单的功能设计。实现已重写（加入平台检测、私聊优先发送、真实格式识别、下载安全检查）。

## astrbot_plugin_mirage_tank

- 仓库：https://github.com/Yuzi-Liang/astrbot_plugin_mirage_tank
- 许可：MIT，原文如下：

```
MIT License

Copyright (c) 2025 poisama

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

- 使用范围：黑白 / 彩色幻影坦克的像素公式（`processors/mirage/algorithm.py`）与「依次发送表图、里图」的交互方式。改动：会话改为按发送者隔离、里图居中裁剪对齐、输出尺寸上限、黑白模式参数可配置，并修正原配置校验中 `w` 越界时误改 `b` 的问题。

## astrbot_plugin_gifcaijian

- 仓库：https://github.com/shskjw/astrbot_plugin_gifcaijian
- 作者：shskjw
- 许可：GNU AGPL-3.0
- 使用范围：视频转动图的参数写法（时间段、抽帧、缩放）、GIF 加速 / 减速、精灵图合成、多图合成（含合并转发与 @ 头像）、GIF 分解、网格裁剪与边距、图片转线稿、表情包做旧的功能设计。实现已重写：视频转动图改用 FFmpeg 调色板滤镜（不再依赖 imageio），动图读写保留透明度与循环，线稿改用素描（颜色减淡）算法，做旧使用固定随机种子，网格切图对动图逐帧切割，并加入尺寸、帧数与下载安全限制。
- 未包含：示例图片（`11/` 目录）。

## astrbot_plugin_multimsg

- 仓库：https://github.com/Zhalslar/astrbot_plugin_multimsg （2026-11 已无法访问，依据部署环境中留存的 v1.0.5 副本核对）
- 作者：Zhalslar
- 许可：不明确。副本 README 的徽章写 GPLv3，但随附的 LICENSE 是「Anti 996 License Version 1.0 (Draft)」，署名为另一个项目（HydroGest，2022-2023），上游仓库已无法核实作者的本意。Anti 996 许可在 AGPL-3.0 之外附加了劳动法合规等限制，与 AGPL-3.0 第 10 条「不得附加进一步限制」冲突。
- 处理方式：本插件**没有复制**其任何代码，只参考公开的功能清单（文本、QQ 表情、骰子、猜拳、@、音乐卡片、Markdown、单条转发、合并转发节点），并按 OneBot v11 标准消息段和协议端公开接口独立实现（`handlers/message.py`、`processors/message/`、`platforms/qq.py`）。未保留其 `text`、`face`、`dice`、`at`、`music`、`md`、`node`、`forward` 等指令、默认 Markdown 文本和 logo。
- 未包含：「@全体成员」在机器人不是管理员时逐个 @ 全部群员、无参数时 @ 最近发言的所有人，这两种做法容易造成骚扰，没有实现。

## astrbot_plugin_SessionFaker

- 仓库：https://github.com/advent259141/astrbot_plugin_SessionFaker
- 作者：Jason.Joestar（advent259141）
- 许可：GNU AGPL-3.0（仓库和 LICENSE 文件；README 末尾写的 MIT 与之不一致，以 LICENSE 为准），与本插件相同。
- 使用范围：「QQ号 内容 | QQ号 内容」的模拟合并转发写法，以及图片归属所在段的规则。实现已重写：并入统一的 `/消息 模拟`，必须带唤醒前缀才触发；昵称改用协议端接口查询并缓存，不再请求第三方接口；支持 @某人、「我」、自定义昵称、与引用的真实消息组合；加入条数、字数、权限、禁止被模拟名单和「非真实聊天记录」标注。
- 未包含：`伪造帮助` 指令（帮助并入 `/多模态处理帮助 消息`）。

## astrbot_plugin_record_converter

- 仓库：https://github.com/Zhalslar/astrbot_plugin_record_converter
- 作者：Zhalslar
- 许可：GNU GPL-3.0（与本插件 AGPL-3.0 兼容）
- 使用范围：`/转语音`（音频文件 / 视频 / 文本转语音，优先 AstrBot TTS、回退 QQ AI 声聊）、`/转文件`（QQ 语音保存为可下载文件，按发送者昵称与时间命名，支持私聊发送）以及在 `on_decorating_result` 中按概率将短文本转为语音发送的功能设计。实现已重写（`handlers/record.py`、`platforms/qq.py`）：统一接入本插件的并发任务调度、流式安全下载、真实文件头识别、FFmpeg 音轨提取与转码、OneBot `get_record` 与 `base64` 文件发送兜底、角色 ID 缓存与临时文件自动清理，并修正原实现中视频提取异步阻塞、临时文件未清理等问题。

## astrbot_plugin_office_assistant

- 仓库：https://github.com/Clhikari/astrbot_plugin_office_assistant
- 作者：Clhikari
- 许可：GNU AGPL-3.0（与本插件相同）
- 使用范围：整合其 v1.9.2 的文件读取分析、图片资源池、结构化 Word / PPT 生成工具链与 Node 渲染器（`word_renderer_js`）、结构化 Excel 工作簿与受控脚本工具、Office ↔ PDF 互转与首页预览图生成（`processors/office/`、`handlers/file.py`）。改动：将原被动文件缓冲与持久化工作区替换为显式交互式材料收集会话（`/文件处理`、`/Word`、`/Excel`、`/PPT`、`/PDF` → `/设置` → `/生成`，临时文件用完即清），重组精简为「文件处理」独立模块及 Word / Excel / PPT / PDF 四个子分组（Word/Excel/PPT 独立开关，PDF 默认常开），并保留全部 LLM 工具供主对话模型调用。

## 光棱坦克原理

- 参考：https://github.com/TankFactory/Mirage_Image 、https://github.com/TankFactory/Mirage_Decode （MIT）及其中引用的百度贴吧帖子「开个贴细说新式高科技坦克」
- 使用范围：「灰度值分离 + 像素交错」的隐藏图原理。`processors/prism/algorithm.py` 为独立实现（NumPy 向量化），未复制上述仓库的代码；显形算法（自动阈值、归一化滤波补齐）为本插件自行设计。

## meme-generator（可选运行时依赖）

- 仓库：https://github.com/MemeCrafters/meme-generator
- 许可证：MIT
- 使用范围：本插件通过运行时适配器调用已安装的 Python 0.1.x 或 Rust 0.2.x API，提供关键词匹配、参数收集、表情包生成、详情预览和列表展示。
- 本仓库不复制 meme-generator 的 `memes`、字体或资源文件，也不修改其 `tags.py`；用户放在 AstrBot 虚拟环境里的自定义表情会由运行时直接读取。安装版本和额外资源的版权、许可证及升级风险由使用者按上游文档处理。

