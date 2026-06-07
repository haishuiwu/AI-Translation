# AI 同声传译助手

Demo 视频：https://www.bilibili.com/video/BV1wtEt6YE59/?vd_source=16ec15f6f41267b5ca13e45833775d46

PR 分支合入说明：[docs/pr-submission-description-record.md](docs/pr-submission-description-record.md)

AI 同声传译助手是一款 Windows 桌面端实时传译工具，面向外语演讲、技术分享、国际会议、网课和视频学习场景。系统采集单向外语音频流，实时识别原文，翻译为中文，并通过字幕或语音呈现，同时支持对最近识别和翻译结果进行自动修正。

核心链路：

```text
输入音频
  -> 音频质量监控 / VAD 切段
  -> 实时 ASR / 本地 ASR
  -> partial / final 原文
  -> 增量翻译
  -> 字幕 / 语音呈现
  -> 自动修正
  -> 会话导出 / 复盘 / 问答
```

## 功能特性

- Windows 桌面 GUI，支持开始、暂停、继续和停止。
- 支持麦克风、虚拟声卡、系统混音类设备和可选系统音频输入。
- 支持 DashScope `qwen3-asr-flash-realtime` 实时 ASR。
- 支持本地 faster-whisper ASR，云端不可用时可降级。
- 实时听译区显示“听到的原文 + 中文翻译”。
- 原文 partial 识别后立即显示，中文翻译随后补齐。
- 支持 partial、final、revised 字幕状态。
- final/revised 更新同一个 segment，避免重复刷屏。
- 支持自动修正 ASR 原文和中文译文。
- 修正记录展示修改前后、差异高亮和修正原因。
- 支持术语表、固定译法、保留词和术语命中统计。
- 支持通用、技术分享、国际会议、网课、极速、高精度等场景预设。
- 支持仅字幕、仅语音、字幕加语音三种呈现方式。
- 支持中文 TTS 播报、语音队列、停止播报和清空播报。
- 支持防串音提示，避免扬声器播报被麦克风再次收入。
- 支持置顶悬浮字幕窗和双语字幕。
- 支持字幕锁定、书签、复制、清空和从字幕加入术语。
- 支持音频电平、音频质量、ASR、翻译、TTS 和队列状态监控。
- 支持实时延迟、修正次数、术语命中、片段数和语音播报统计。
- 支持会话导出：中文 TXT、原文 TXT、双语 TXT、SRT、JSON、Markdown、HTML。
- 支持会话复盘和基于本次会话内容的问答。
- 提供轻量评估报告入口，用于检查测试素材和回归准备情况。

## 适用场景

- 英语技术分享：保留 Docker Compose、Kubernetes、API、React 等可通过术语表自定义的技术词。
- 国际会议和演讲：将外语发言实时转成中文字幕。
- 网课和公开视频：辅助用户跟上课程节奏，并在会后导出双语记录。
- 远程会议：通过虚拟声卡或系统音频输入获取更稳定的音频流。
- 学习复盘：用导出、书签、摘要和问答把实时字幕转成可回看的学习资料。

## 创新点

- 从“翻译一句话”升级为“实时听译信息流”，原文先显示，译文后补齐。
- 显式区分 partial、final、revised，降低实时字幕误读风险。
- 使用 segment 版本管理，防止旧 partial 覆盖新 final。
- 自动修正最近片段，而不是只翻译当前句子。
- 修正记录可视化，用户能看到系统改了什么。
- 结合场景预设和术语表，让技术场景下的专有名词更稳定。
- 字幕和语音由统一呈现层控制，避免 partial 被语音播报。
- 音频质量、队列和延迟指标可视化，便于定位实时传译瓶颈。
- 会话结果可导出、可复盘、可问答，不只停留在屏幕字幕。

## 技术栈

- 语言：Python
- GUI：tkinter
- 音频采集：PyAudio、speech_recognition、soundcard
- 音频处理：VAD、滚动音频缓冲、音频质量指标
- 本地 ASR：faster-whisper
- 实时 ASR：DashScope realtime ASR
- 翻译：OpenAI 兼容接口，可接入 qwen-plus、qwen-turbo、gpt-4o、deepseek-chat 等模型
- 增量翻译：partial/final 调度策略、流式翻译预览
- TTS：OpenAI TTS、edge-tts、Coqui TTS
- 配置：python-dotenv
- 日志：rich
- 测试：unittest

## 项目结构

```text
src/siminterp/
  audio/                 音频采集、VAD、loopback、音频指标
  transcription/         ASR Provider 和实时识别接入
  translation/           翻译模型、增量翻译策略和 prompt
  tts/                   中文语音播报
  config.py              应用配置
  cli.py                 命令行参数
  events.py              实时事件模型
  pipeline.py            主传译链路
  segment_consolidator.py partial/final/revised 合并
  segments.py            会话片段和版本化存储
  revision_coordinator.py 修正协调
  presentation.py        字幕/语音呈现策略
  session_memory.py      会话搜索、书签、问答上下文
  exporters.py           TXT/SRT/JSON/Markdown/HTML 导出
  gui.py                 Windows 桌面端界面
tests/                   单元测试
docs/                    PR 分支合入说明
```

## 安装

推荐使用项目内虚拟环境：

```powershell
cd D:\桌面\AI-Translation
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

如果已经存在 `.venv`：

```powershell
cd D:\桌面\AI-Translation
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

## 配置

在项目根目录创建 `.env`，不要把 API Key 提交到 Git。

### 翻译模型

```env
OPENAI_API_KEY=你的翻译模型 API Key
OPENAI_BASE_URL=https://dashscope.aliyuncs.com/compatible-mode/v1
OPENAI_TRANSLATION_MODEL=qwen-plus
PARTIAL_TRANSLATION_MODEL=qwen-turbo
```

推荐组合：

- Demo 实时展示：`qwen-plus` + `qwen-turbo`
- 极限低延迟：`qwen-turbo` + `qwen-turbo`
- 高质量离线复盘：`qwen-max` 或更高质量模型

### 实时 ASR

```env
ASR_PROVIDER=dashscope_realtime
DASHSCOPE_ASR_API_KEY=你的 DashScope API Key
DASHSCOPE_ASR_MODEL=qwen3-asr-flash-realtime
DASHSCOPE_ASR_BASE_URL=wss://dashscope.aliyuncs.com/api-ws/v1/realtime
```

也可以使用本地 faster-whisper：

```env
ASR_PROVIDER=local_faster_whisper
WHISPER_MODEL=base.en
```

### 场景预设

```env
SCENARIO_PRESET=fast
```

可选值：

- `general`：通用模式
- `technical`：技术分享模式
- `conference`：国际会议模式
- `course`：网课模式
- `fast`：极速模式
- `accurate`：高精度模式

### 术语表

```env
DICTIONARY_PATH=terms.txt
```

术语表格式：

```text
API=应用程序接口
Docker Compose=
Kubernetes
React
```

说明：

- `源术语=固定译法`：按固定译法处理。
- `源术语=` 或 `源术语`：保留原文，不强行翻译。

## 运行

启动 GUI：

```powershell
cd D:\桌面\AI-Translation
.\.venv\Scripts\python.exe -m src.siminterp --gui
```

推荐实时 Demo 配置：

```powershell
cd D:\桌面\AI-Translation

.\.venv\Scripts\python.exe -m src.siminterp `
  --gui `
  --demo-mode `
  --asr-provider dashscope_realtime `
  --scenario-preset fast `
  --asr-quality-preset realtime `
  --input-language en `
  --target-language zh `
  --presentation-mode subtitle_only `
  --subtitle-bilingual `
  --audio-capture-mode vad `
  --vad-engine webrtcvad `
  --streaming-asr `
  --partial-window-seconds 1.5 `
  --partial-update-interval-ms 250 `
  --incremental-translation-policy fast `
  --partial-translation `
  --partial-translation-min-interval-ms 250 `
  --model qwen-plus `
  --partial-translation-model qwen-turbo `
  --streaming-translation `
  --translation-stream-update-interval-ms 40
```

语音展示可以使用：

```powershell
.\.venv\Scripts\python.exe -m src.siminterp `
  --gui `
  --demo-mode `
  --presentation-mode subtitle_voice `
  --tts-provider edge-tts `
  --voice zh-CN-XiaoxiaoNeural
```

## GUI 使用流程

1. 进入“设置”页，选择输入设备、ASR Provider、场景预设、输入语言和目标语言。
2. 如需专业词汇，填写术语表路径并点击预览。
3. 回到“主界面”，点击“输入校准”检查音量和音频质量。
4. 点击“开始收音”。
5. 在实时听译区查看英文原文和中文翻译。
6. 在“修正记录”查看自动修正和术语命中。
7. 如需悬浮显示，点击“字幕窗”。
8. 结束后点击“停止”，进入“复盘”页导出记录、生成复盘或进行会话问答。

## 测试

运行完整单元测试：

```powershell
cd D:\桌面\AI-Translation
.\.venv\Scripts\python.exe -m unittest discover -s tests
```

生成轻量评估报告：

```powershell
.\.venv\Scripts\python.exe -m src.siminterp --evaluation-report
```

## 第三方依赖说明

项目依赖见 [requirements.txt](requirements.txt)。主要第三方能力包括：

- faster-whisper：本地 ASR。
- DashScope realtime ASR：实时语音识别 Provider。
- OpenAI SDK：OpenAI 兼容翻译和 TTS 接口。
- edge-tts / Coqui TTS：可选中文语音播报。
- PyAudio / soundcard：音频输入与系统音频相关能力。
- tkinter：Python 标准库 GUI 能力。

项目原创部分包括实时传译 Pipeline、segment 版本管理、partial/final/revised 字幕状态、自动修正协调、GUI 工作流、术语表接入、会话导出、复盘与问答等。

## 注意事项

- `.env` 中的 API Key 不应提交到 Git。
- 使用语音播报时建议佩戴耳机，避免扬声器播报被麦克风再次收入。
- 观看视频、会议或网课时，优先使用虚拟声卡、系统混音或系统音频输入，通常比外放声音再进麦克风更稳定。
- 实时延迟受 ASR Provider、网络、音频质量、VAD 切段和模型速度共同影响。
