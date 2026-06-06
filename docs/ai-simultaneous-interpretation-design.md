# AI 同声传译助手设计方案

## 1. 项目背景

用户在观看英语或其他外语演讲、技术分享、国际会议、网课时，经常因为语言障碍无法实时理解内容。现有 `AI-TRANSLATION` 项目已经具备麦克风采集、语音识别、文本翻译和语音播报的基础能力，因此本方案以当前项目为基础升级为一款电脑端 AI 同声传译助手。

本助手面向单向音频流场景：外部声音通过电脑麦克风输入，系统实时识别外语内容，并翻译成中文，第一阶段以中文字幕形式呈现，帮助用户跟上内容节奏。同时系统需要具备修正能力，可以根据后续上下文自动纠正之前识别或翻译中的错误。中文语音播报暂不作为第一阶段目标，后续在字幕体验稳定后再作为可选扩展加入。

## 2. 建设目标

### 2.1 核心目标

- 实时采集麦克风输入的外语音频。
- 使用 AI 进行语音识别，生成原文转写。
- 将识别结果实时翻译为中文。
- 通过字幕窗口展示中文译文。
- 支持自动修正最近的识别和翻译结果。
- 保持较低延迟，使用户能跟上视频、会议、课程节奏。

### 2.2 非目标

第一阶段不实现系统声卡内录或浏览器音频抓取，输入来源以麦克风为主。第一阶段不做中文语音播报、不做多人说话人分离、不做会议记录长文档总结、不做完整移动端迁移。

## 3. 当前项目基础分析

当前项目可以直接复用以下能力：

- 命令行参数和基础配置：`src/siminterp/cli.py`、`src/siminterp/config.py`
- 麦克风设备枚举：`src/siminterp/audio/devices.py`
- 语音识别后端：`src/siminterp/transcription/engines.py`
- OpenAI 兼容翻译接口：`src/siminterp/translation/openai_translator.py`
- TTS 播放能力：`src/siminterp/tts/speech.py`
- 基础 GUI：`src/siminterp/gui.py`
- 现有流水线：`src/siminterp/pipeline.py`

当前项目需要重点升级的部分：

- 现有 GUI 更偏日志展示，需要升级为实时字幕体验。
- 当前流水线是“整段音频 -> 一次转写 -> 一次翻译”，修正能力不足。
- 当前翻译结果只追加，不支持按句子或片段回写更新。
- 配置项需要支持千问、OpenAI、DeepSeek 等兼容模型切换。

## 4. 总体架构

升级后系统采用分层流水线架构：

```text
麦克风输入
  -> 音频采集模块
  -> VAD / 分段模块
  -> ASR 识别模块
  -> 片段状态管理模块
  -> 翻译模块
  -> 修正模块
  -> 字幕显示模块
  -> 后续可选 TTS 播放模块
```

### 4.1 模块划分

#### 音频采集模块

基于当前 `speech_recognition` 和 `PyAudio` 能力继续从麦克风采集音频。第一阶段保留现有实现，后续根据延迟要求可改为更细粒度的 PyAudio 流式采集。

职责：

- 选择输入设备。
- 采集麦克风音频。
- 根据停顿或时间窗口切分音频片段。
- 将音频片段送入 ASR 队列。

#### ASR 识别模块

复用当前 `FasterWhisperTranscriber`。初期采用 `tiny` 或 `base` 模型保证速度，后续允许用户选择 `small`、`medium` 等更高精度模型。

职责：

- 将音频片段识别为原文。
- 输出识别文本、语言、时间戳和置信状态。
- 对最近片段进行重识别，为修正提供依据。

#### 翻译模块

复用当前 `OpenAITranslator`，通过 OpenAI 兼容接口调用翻译模型。当前已验证可接入通义千问 `qwen-plus`。

职责：

- 将外语文本翻译成中文。
- 支持上下文翻译。
- 支持术语表。
- 支持对最近片段重新翻译。

#### 片段状态管理模块

新增核心模块，用于实现字幕更新和修正能力。

每个音频片段对应一个 `Segment`：

```text
segment_id
start_time
end_time
source_text
translated_text
status: partial | translated | revised | final
revision_count
created_at
updated_at
```

职责：

- 保存最近若干句识别和翻译结果。
- 支持按 `segment_id` 更新原字幕。
- 控制哪些字幕可以修正，哪些字幕已经最终固定。
- 为翻译模型提供上下文。

#### 修正模块

新增模块。它不是简单地“把所有文字重新翻译”，而是只修正最近未稳定的片段。

修正触发方式：

- 后续片段到来后，重新检查最近 1-3 个片段。
- ASR 给出更完整文本后，替换之前临时识别。
- 翻译模型根据上下文发现术语、指代或句意错误时，更新旧译文。
- 用户配置“低延迟模式”或“高准确模式”时，调整修正窗口大小。

修正策略：

- 最近 1-3 句处于可修正状态。
- 超过一定时间或句数后标记为 `final`。
- 字幕 UI 中被修正的句子直接更新原行。

#### 字幕显示模块

当前 GUI 的日志框升级为字幕显示区。

职责：

- 展示当前中文译文。
- 保留最近几行上下文。
- 支持旧字幕行更新。
- 对正在识别、已翻译、已修正、最终稳定状态做轻量视觉区分。
- 支持置顶小窗模式，方便用户边看视频边看字幕。

#### TTS 播放模块（后续扩展）

第一阶段不启用 TTS 播放模块，只保留接口和后续扩展位置。待字幕体验、修正能力和延迟表现稳定后，再复用当前 TTS 能力。届时建议默认使用 `edge-tts` 中文音色，翻译模型使用千问或其他 OpenAI 兼容模型。

职责：

- 播放中文译文。
- 只播放稳定片段。
- 支持开关、语速、音色选择。
- 避免播放过长积压队列。

## 5. 关键功能设计

### 5.1 实时翻译

系统持续监听麦克风输入。当检测到一段语音结束或达到最大分段时间后，立即送入 ASR。ASR 结果进入翻译队列，翻译结果在字幕窗口中显示。

推荐初始参数：

- 输入语言：`en`
- 目标语言：`zh`
- Whisper 模型：`tiny` 或 `base`
- 片段最大时长：4-6 秒
- 静音阈值：0.6-0.8 秒
- 上下文窗口：最近 5-10 个片段

### 5.2 字幕呈现

字幕显示以中文译文为主，可选显示原文。

字幕区域分为：

- 当前句：正在识别或刚翻译完成。
- 最近译文：保留最近 3-6 行。
- 状态提示：监听中、翻译中、修正中、网络异常。

字幕更新规则：

- 新片段生成时新增一行。
- 片段被修正时更新原行，而不是追加重复行。
- 最终稳定后不再修改该行。

### 5.3 自动修正能力

修正能力是本项目区别于普通实时翻译工具的关键。

示例：

原识别：

```text
He talked about docker compose and cubernetes.
```

初版翻译：

```text
他谈到了 Docker Compose 和库伯内特斯。
```

后续上下文到来后修正：

```text
他谈到了 Docker Compose 和 Kubernetes。
```

实现方式：

1. ASR 输出初版文本。
2. 翻译模块基于当前片段和历史上下文生成初版译文。
3. 新片段到来后，修正模块取最近 1-3 个未 final 片段。
4. 将这些片段和上下文交给模型，请模型判断是否需要修正。
5. 如果返回修正结果，按 `segment_id` 更新字幕。

修正提示词需要要求模型输出结构化 JSON，例如：

```json
[
  {
    "segment_id": "seg_001",
    "source_text": "corrected source text",
    "translated_text": "修正后的中文翻译",
    "changed": true
  }
]
```

### 5.4 中文语音输出（后续扩展）

第一阶段不实现中文语音输出。原因是实时语音播报会增加延迟，而且已经播放的语音无法像字幕一样撤回，不利于先实现稳定的修正能力。

后续扩展时建议策略：

- 字幕实时显示初版译文。
- TTS 播放延迟 1-2 秒后的稳定译文。
- 如果片段仍处于 `partial` 或 `translated` 状态，不立即播放。
- 当片段进入 `final` 或接近稳定时才播放。

### 5.5 模型接入

当前项目支持 OpenAI 兼容模型，后续继续沿用 `.env` 配置：

```env
OPENAI_API_KEY=your_key
OPENAI_BASE_URL=https://dashscope.aliyuncs.com/compatible-mode/v1
OPENAI_TRANSLATION_MODEL=qwen-plus
```

翻译模型可选：

- `qwen-plus`
- `qwen-turbo`
- `qwen-max`
- `gpt-4o-mini`
- `gpt-4o`
- `deepseek-chat`

后续 TTS 扩展可选：

- 默认：`edge-tts`
- 可选：OpenAI TTS
- 可选：Coqui 本地 TTS

## 6. 数据流设计

### 6.1 基础翻译数据流

```text
AudioChunk
  -> ASRResult
  -> Segment
  -> TranslationResult
  -> SubtitleUpdate
```

### 6.2 修正数据流

```text
New Segment Arrived
  -> Load recent mutable segments
  -> Build correction prompt
  -> Model returns revised segments
  -> SegmentStore updates records
  -> Subtitle UI patches existing rows
```

### 6.3 后续 TTS 数据流

第一阶段不启用该数据流。后续支持语音播报时再启用：

```text
Segment becomes stable
  -> TTS queue
  -> Generate Chinese audio
  -> Playback
```

## 7. 配置设计

新增或调整配置项：

```text
input_device_index
input_language
target_language
translation_model
base_url
api_key
enable_subtitle
whisper_model
whisper_device
phrase_time_limit
pause_threshold
correction_enabled
correction_window
finalize_after_seconds
subtitle_always_on_top
subtitle_font_size
subtitle_opacity
latency_mode
```

其中 `latency_mode` 可选：

- `fast`：低延迟，少修正。
- `balanced`：默认模式。
- `accurate`：更大上下文，更多修正，延迟略高。

## 8. GUI 设计

### 8.1 主界面

主界面包括：

- 输入设备选择。
- 输入语言选择。
- 目标语言固定或默认中文。
- 翻译模型选择。
- Whisper 模型选择。
- 开始/停止按钮。
- 字幕显示区。
- 状态栏。

### 8.2 字幕小窗

新增独立字幕窗口：

- 支持置顶。
- 支持透明度。
- 支持字体大小。
- 支持仅显示中文或中英双语。
- 支持拖动位置。

### 8.3 设置页

设置页包括：

- API Key。
- Base URL。
- 翻译模型。
- 修正窗口大小。
- 延迟模式。
- 字幕显示样式。

后续语音播报扩展时，再加入 TTS 引擎、音色和语速设置。

## 9. 代码改造方案

### 9.1 保留模块

- `src/siminterp/config.py`
- `src/siminterp/cli.py`
- `src/siminterp/audio/devices.py`
- `src/siminterp/transcription/engines.py`
- `src/siminterp/translation/openai_translator.py`
- `src/siminterp/tts/speech.py`

### 9.2 新增模块

建议新增：

```text
src/siminterp/segments.py
src/siminterp/correction.py
src/siminterp/subtitles.py
src/siminterp/subtitle_window.py
src/siminterp/realtime_pipeline.py
```

模块职责：

- `segments.py`：定义 Segment 数据结构和 SegmentStore。
- `correction.py`：负责最近片段修正逻辑。
- `subtitles.py`：负责字幕事件和 UI 更新模型。
- `subtitle_window.py`：负责置顶字幕窗口。
- `realtime_pipeline.py`：新版实时同传流水线。

### 9.3 改造模块

- `gui.py`：从日志型 GUI 升级为控制台 + 字幕窗口。
- `pipeline.py`：保留现有管线作为兼容模式，新功能优先使用 `realtime_pipeline.py`。
- `openai_translator.py`：增加结构化修正调用接口。
- `config.py`：增加修正、字幕、延迟模式配置。

## 10. 分阶段实施计划

### 第一阶段：基础可用版

目标：跑通麦克风输入到实时中文字幕。

工作内容：

- 保留现有麦克风采集。
- 使用 `faster-whisper` 识别。
- 使用千问或 OpenAI 兼容模型翻译成中文。
- GUI 显示中文译文。
- 暂不启用中文语音播报。
- 支持开始/停止。
- 支持 `.env` 配置。

交付结果：

- 用户可以打开 GUI，选择麦克风，说英语后看到中文字幕。

### 第二阶段：字幕体验升级

目标：让工具适合边看视频边使用。

工作内容：

- 新增置顶字幕小窗。
- 支持字体、透明度、窗口位置。
- 支持中英双语显示。
- 支持按片段更新字幕，而不是纯日志追加。

交付结果：

- 用户可以把字幕窗口悬浮在视频或会议软件上方。

### 第三阶段：自动修正能力

目标：自动纠正之前识别或翻译错误。

工作内容：

- 新增 SegmentStore。
- 新增修正提示词。
- 最近 1-3 句可回写更新。
- 超时后片段进入 final 状态。
- UI 显示修正后的译文。

交付结果：

- 字幕可以根据后续上下文自动修正旧句子。

### 第四阶段：语音播报优化

目标：在字幕体验稳定后，支持可选中文语音输出，同时控制延迟。

工作内容：

- TTS 只播放稳定片段。
- 支持 Edge TTS 中文音色。
- 支持语速调节。
- 支持字幕优先、语音可选。

交付结果：

- 用户可以选择只看字幕，或同时听中文播报。

### 第五阶段：稳定性和性能优化

目标：提高长期运行稳定性。

工作内容：

- 增加异常重试。
- 优化队列积压处理。
- 增加模型加载状态。
- 增加网络错误提示。
- 增加日志和测试。

交付结果：

- 系统适合长时间观看会议、网课或演讲。

## 11. 风险与应对

### 11.1 延迟风险

风险：ASR 和翻译串行执行会导致延迟变大；后续如果加入 TTS，延迟还会继续增加。

应对：

- 使用队列并行处理。
- 默认使用较小 Whisper 模型。
- 字幕优先于语音。
- 第一阶段只做字幕，不引入 TTS 播放延迟。
- 后续加入 TTS 时只处理稳定片段。

### 11.2 识别错误风险

风险：麦克风采集外放声音时，环境噪声会影响识别。

应对：

- 支持选择外接麦克风或虚拟音频设备。
- 支持调节静音阈值。
- 支持上下文修正。

### 11.3 翻译错误风险

风险：术语、缩写、上下文不完整导致翻译不准确。

应对：

- 支持术语表。
- 翻译时带上最近上下文。
- 后续片段到来后自动修正。

### 11.4 TTS 播报冲突

风险：中文播报声音被麦克风再次采集，造成回声或重复翻译。

应对：

- 默认关闭 TTS。
- 开启 TTS 时增加输入静音窗口。
- 推荐佩戴耳机或只使用字幕。

## 12. 验收标准

基础验收：

- GUI 能正常启动。
- 能选择麦克风输入。
- 能识别英语语音。
- 能翻译为中文。
- 能在界面实时显示中文字幕。

修正能力验收：

- 最近 1-3 句字幕可以被后续上下文修正。
- 修正时不会追加重复字幕。
- 已 final 的字幕不再频繁变化。

性能验收：

- 普通短句从说完到出现中文字幕延迟控制在 2-5 秒。
- 连续运行 30 分钟不崩溃。
- 网络异常时界面给出明确提示。

体验验收：

- 字幕窗口可置顶。
- 字幕可读性良好。
- 用户不依赖语音播报即可完成观看和理解。

## 13. 总结

本方案基于当前 `AI-TRANSLATION` 项目升级，不推倒重来。当前项目已经具备麦克风采集、Whisper 识别、OpenAI 兼容翻译和 TTS 播放能力，适合作为 AI 同声传译助手的技术底座。第一阶段只启用字幕相关能力，TTS 仅作为后续扩展保留。

后续开发重点应放在三个方向：

- 将日志型输出升级为实时字幕体验。
- 引入 SegmentStore 和修正模块，实现旧字幕自动纠错。
- 优化延迟和稳定性，让工具真正适合视频、会议、网课等连续观看场景。
后续语音播报扩展时再加入：

```text
enable_tts
tts_provider
tts_voice
tts_speed
```
