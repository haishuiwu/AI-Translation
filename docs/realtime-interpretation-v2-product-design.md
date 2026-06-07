# AI 同声传译助手 V2 产品级升级设计方案

## 1. 设计定位

本方案基于当前 `AI-Translation` 主分支能力和外部调研重新设计后续升级方向。目标不再局限于比赛展示，而是把项目升级为真正可长期使用的实时传译助手。

当前项目已经具备 Windows GUI、输入设备采集、VAD、准流式 ASR、DashScope 实时 ASR、本地 faster-whisper、OpenAI 兼容翻译、partial/final/revised 字幕、自动修正、术语表、场景预设、可选中文语音播报、导出和会话复盘。

V2 的核心问题不是继续堆叠普通功能，而是解决真实实时传译中的五个关键体验：

- 更早理解：说话还没完全结束时，用户已经能看到可用的临时中文。
- 更稳落地：句子结束后，字幕稳定、自然、不会重复刷屏。
- 更可信任：系统修改旧字幕时，用户知道改了什么、为什么改、是否还能继续改。
- 更抗现实环境：外放、麦克风、虚拟声卡、网络波动、模型延迟都不能轻易拖垮主流程。
- 更像解释层：用户不只是看到翻译，还能搜索、标记、回看和提问本场内容。

## 2. 调研依据

V2 设计参考了流式 ASR 服务、字幕规范、实时同传评估和音频前端相关资料。这里不把调研当作功能清单照搬，而是抽取对本项目有直接约束力的原则。

### 2.1 流式 ASR 的共同模式

调研来源：

- AWS Transcribe Streaming 文档说明，流式转写会不断返回 partial results，并在自然语音段结束后返回 final result；开启 partial-result stabilization 后，结果中还会标注哪些 token 已稳定。参考：<https://docs.aws.amazon.com/transcribe/latest/dg/streaming-partial-results.html>
- Google Cloud Speech-to-Text streaming 结果包含 `isFinal`、`stability`、`resultEndOffset` 和语言信息，非 final 结果可能继续变化。参考：<https://cloud.google.com/speech-to-text/docs/reference/rest/v2/StreamingRecognitionResult>
- Azure Speech SDK 区分 `Recognizing` 事件和 `Recognized` 事件，前者是中间结果，后者是最终结果。参考：<https://learn.microsoft.com/en-us/azure/ai-services/speech-service/get-speech-recognition-results>

设计结论：

- 项目事件模型必须显式区分 partial 和 final。
- 事件必须携带稳定度、时间戳和版本号。
- 旧 partial 绝不能覆盖新 final。
- UI 不能把临时字幕表现得像最终字幕。
- ASR Provider 抽象应兼容不同厂商的 interim / final / stable token 语义。

### 2.2 实时同传评估不是只看速度

调研来源：

- SimulEval 是 Facebook AI Research 提出的同声传译评估工具，强调同时评估质量和延迟。参考：<https://github.com/facebookresearch/SimulEval>
- IWSLT simultaneous translation 任务使用 Average Lagging、Average Proportion、Differentiable Average Lagging 等指标评估实时翻译延迟，并同时报告翻译质量。参考：<https://iwslt.org/2023/simultaneous>
- Wait-k simultaneous translation 论文提出固定等待策略，说明同传系统必须在等待更多上下文和尽快输出之间做权衡。参考：<https://arxiv.org/abs/1904.06037>

设计结论：

- 本项目不能只记录“总耗时”，还要记录 partial latency、final latency、Average Lagging 类指标和字幕重复率。
- 场景预设不只是模型参数，还应体现不同延迟策略：fast 少等待，accurate 多等待。
- 增量翻译要允许“先给短临时理解，后给稳定中文”。

### 2.3 字幕质量有可验证标准

调研来源：

- FCC 对闭路字幕质量提出 accuracy、synchronicity、completeness、placement 四类要求，直播字幕也应尽可能准确、同步、完整且不遮挡重要内容。参考：<https://www.fcc.gov/general/closed-captioning-video-programming-television>
- W3C 对字幕、说明字幕和 transcript 的区别有明确说明，实时字幕和会后 transcript 应分层处理。参考：<https://www.w3.org/WAI/media/av/captions/>

设计结论：

- 字幕质量不能只看翻译是否正确，还要看同步、完整、可读和是否遮挡。
- 主界面完整译文稿和悬浮字幕窗应继续分离。
- 实时字幕可以临时，但会后 transcript 应尽量稳定、完整、可导出。

### 2.4 音频前端是实时 ASR 的前置条件

调研来源：

- WebRTC Audio Processing Module 包含 echo cancellation、noise suppression、automatic gain control 等音频前端能力，是实时通信中处理麦克风音频的典型方案。参考：<https://webrtc.googlesource.com/src/+/refs/heads/main/modules/audio_processing/include/audio_processing.h>
- Microsoft WASAPI loopback 文档说明 Windows 可捕获系统播放音频，适合从系统输出侧获取更干净的会议、课程或视频声音。参考：<https://learn.microsoft.com/en-us/windows/win32/coreaudio/loopback-recording>

设计结论：

- 真实实时传译不能长期依赖“外放声音再进麦克风”。
- 输入源能力应从麦克风扩展到虚拟声卡、系统混音和可选 WASAPI loopback。
- 对麦克风输入要提供降噪、音量、削波、回声风险和输入校准。

## 3. 产品愿景

V2 的产品定位是：

```text
一个覆盖电脑音频输入的实时理解层。
它把外语音频连续转换为可读、可听、可修正、可回看的中文信息流。
```

它不应该只是“语音识别 + 翻译 API”的串联工具，而应当像一个实时传译员一样工作：

- 一边听，一边给出临时理解。
- 句意清楚后，生成稳定表达。
- 后续上下文证明前文有误时，主动回修。
- 遇到专有名词、缩写、口音、噪声时，使用术语、上下文和音频质量反馈降低错误。
- 用户能知道当前内容是临时的、稳定的，还是已修正的。

## 4. 当前能力基线

已经完成或基本可用：

- 输入设备采集：物理麦克风、虚拟声卡、系统混音类设备。
- VAD 音频切分和滚动音频缓冲。
- 本地 faster-whisper 文件级和准流式识别。
- DashScope `qwen3-asr-flash-realtime` 实时 ASR Provider。
- OpenAI 兼容翻译接口，当前推荐 `qwen-plus`。
- 场景预设：技术分享、国际会议、网课、极速、高精度。
- 术语表、保留词和 ASR 初始提示词。
- partial / final / revised 字幕状态。
- ASR 原文修正和译文修正。
- 主界面字幕、本次录音译文稿、悬浮字幕窗。
- 字幕、语音、字幕+语音三种呈现方式。
- TTS Provider、试听、队列、修正版播报策略。
- 会话 TXT / SRT / JSON 导出和会话复盘。
- 音频质量、队列、延迟、健康状态和比赛指标面板。

V2 需要补上的能力：

- 更明确的端到端实时性预算。
- 真正以事件流为中心的识别、翻译、修正和呈现状态机。
- 增量翻译策略，而不是只把每个 ASR 片段单独翻译。
- 更强的音频前端，包含音量校准、降噪、回声风险控制和输入源推荐。
- 真实语音传译模式中的播报调度、打断、延迟缓冲和防串音。
- 用户可控的术语、锁定、撤销和人工纠偏。
- 会话级搜索、书签、时间轴、问答和知识提取。
- 质量评估与回归测试体系，能证明升级真的更快、更准、更稳。

## 5. V2 总体架构

V2 建议把系统升级为事件流架构：

```text
InputSource
  -> AudioFrontend
  -> StreamASRProvider
  -> SegmentConsolidator
  -> IncrementalTranslator
  -> RevisionCoordinator
  -> PresentationCoordinator
  -> SessionMemory
  -> Export / Search / Recap / QA
```

### 5.1 InputSource

统一输入源抽象，避免把“麦克风输入”写死在业务逻辑里。

职责：

- 物理麦克风输入。
- 虚拟声卡输入。
- 系统混音输入。
- 后续可选系统环回 WASAPI loopback。
- 输入设备能力检测。
- 输入源类型标记：microphone / virtual / system / unknown。

### 5.2 AudioFrontend

真实传译的上限经常被音频质量决定，V2 应把音频前端提升为核心模块。

职责：

- 统一采样率、声道和 PCM 格式。
- 音量校准和输入电平建议。
- 噪声水平估计。
- 过载削波检测。
- 静音、片段过短、片段过长检测。
- 可选降噪、自动增益、回声风险提示。
- 对普通麦克风 + 扬声器组合给出串音风险。

### 5.3 StreamASRProvider

V2 应把 ASR 从“文件转写接口”提升为统一流式事件协议。

事件建议：

```text
ASREvent
  segment_id
  text
  status: partial | final | revised_source
  start_ms
  end_ms
  stability
  stable_tokens
  confidence
  provider
  language
  received_at
  asr_ms
```

要求：

- 本地 faster-whisper 可以继续通过 rolling buffer 适配为准流式。
- DashScope realtime 走真流式。
- 后续新云端 Provider 只需实现相同事件协议。
- Provider 失败不能阻塞停止按钮。
- 云端不可用时允许降级到本地。
- 对支持稳定 token 的 Provider，保留 stable / unstable token 信息。
- 对只支持 partial/final 的 Provider，用本地规则估计稳定度。

### 5.4 SegmentConsolidator

当前 `SegmentStore` 已经承担片段存储，V2 应增加一个更明确的合并层。

职责：

- 合并 ASR partial 和 final。
- 防止重复片段、回环片段和过短噪声片段进入翻译。
- 给每个片段维护版本号。
- 记录片段稳定度：unstable / stabilizing / stable / locked。
- 控制哪些片段可以被自动修正。
- 把过旧片段锁定，避免字幕长期跳动。

建议状态：

```text
listening
  -> source_partial
  -> source_final
  -> translation_partial
  -> translation_final
  -> revised_source
  -> revised_translation
  -> stable
  -> locked
```

### 5.5 IncrementalTranslator

真实同传不能等每句话完全结束才翻。V2 需要引入增量翻译策略。

职责：

- 对 partial ASR 生成短临时中文。
- 对 final ASR 生成稳定中文。
- 对跨片段句子做合并和断句。
- 对口语重复、停顿、改口进行清理。
- 根据场景决定直译、意译、压缩或术语保留。
- 避免 partial 翻译进入长期上下文污染后续结果。

翻译输出建议：

```text
TranslationEvent
  segment_id
  version
  translated_text
  status: partial | final | revised
  stability_score
  policy: fast | balanced | accurate
  reason
  translation_ms
```

### 5.6 RevisionCoordinator

修正能力是项目差异点，V2 应把它从“后台能力”升级成完整协议。

修正类型：

- source：ASR 原文修正。
- translation：译文修正。
- terminology：术语修正。
- punctuation：标点和断句修正。
- merge_split：片段合并或拆分修正。

原则：

- 只修正最近可变窗口。
- 修正必须结构化返回。
- 修正不能无限重写历史。
- 已 locked 片段默认不再修改。
- 用户手动锁定的片段不再自动修改。
- 修正失败不影响主字幕。

每次修正应记录：

```text
revision_id
segment_id
revision_type
previous_source_text
revised_source_text
previous_translated_text
revised_translated_text
reason
created_at
```

### 5.7 PresentationCoordinator

V2 应把字幕和语音统一为呈现层，而不是让 pipeline 直接决定 UI 行为。

呈现模式：

- subtitle_only：最低风险，适合网课、视频、会议。
- voice_only：适合听觉辅助，但必须更严格控制延迟和重复播报。
- subtitle_voice：最完整，但要处理串音、队列积压和修正播报策略。
- transcript_review：会后回看模式。

字幕策略：

- partial 字幕轻量显示，可以随时被覆盖。
- final 字幕正常显示。
- revised 字幕短暂标识，但不打断用户阅读。
- 用户滚动回看时，不强制跳到底部。
- 悬浮字幕窗只显示最近稳定内容。
- 字幕渲染应避免遮挡用户正在观看的视频关键区域。
- 字幕行长度和刷新频率应优先保证可读性，而不是无限追求信息密度。

语音策略：

- 默认不播报 partial。
- final 可播报。
- revised 默认只在未播报过时播报。
- 如果已播报旧译文，是否播修正版由用户设置控制。
- 语音队列积压时丢弃过旧任务。
- 允许停止当前播报和清空播报队列。

### 5.8 SessionMemory

实时传译的结果不应只停留在屏幕上，V2 应把一次会话变成可操作的信息资产。

职责：

- 当前会话完整片段记录。
- 时间轴。
- 术语命中记录。
- 修正历史。
- 书签和用户标记。
- 会话内搜索。
- 会话问答。
- 摘要、知识点、待办事项。
- TXT / SRT / JSON / Markdown / HTML 导出。

问答必须基于当前会话内容，不允许脱离会话自由编造。

## 6. 核心升级方向

### 6.1 端到端低延迟策略

目标：

- 用户在 0.5 到 1.2 秒内看到临时中文。
- 句子结束后 2 到 4 秒内看到稳定中文。
- 修正尽量发生在最近 1 到 3 句内。

升级内容：

- 区分 partial latency、final latency、translation latency、revision latency。
- 增加 Average Lagging 近似指标，用于衡量系统落后原音频多少。
- 增加字幕重复率和字幕回写率。
- partial 队列只保留最新任务。
- final 任务优先级高于 partial。
- 翻译队列积压时优先丢弃旧 partial。
- 增加自适应模式：
  - 网络慢时减少 partial 翻译频率。
  - ASR 慢时扩大切段窗口。
  - 翻译慢时先显示原文 partial，再补中文。

### 6.2 真实增量翻译

当前实时字幕的主要问题通常不是没有翻译，而是翻译粒度不自然。V2 需要让系统知道哪些内容还不稳定。

升级内容：

- partial 翻译只生成短中文提示。
- final 翻译使用最近上下文生成自然句子。
- 对英语长句支持等待从句完成后重排中文语序。
- 对口语填充词、重复词、改口词进行清理。
- 对跨片段句子支持合并翻译。
- 对未完成语义显示“临时理解”，避免用户误以为已经定稿。

### 6.3 修正可信度和用户控制

真实产品里，自动修正既是亮点，也是风险。V2 应让用户可理解、可控制。

升级内容：

- 每条字幕显示稳定状态。
- 用户可手动锁定某条字幕。
- 用户可撤销最近一次修正。
- 修正记录保留原因。
- 对大幅改写进行更明显提示。
- 修正窗口可按场景调整。
- 用户可选择“低打扰修正”或“高准确修正”。

### 6.4 专业术语工作流

实时传译要真正好用，必须适配专业场景。

升级内容：

- 术语表从文件升级为会话术语库。
- 支持固定译法、保留原文、禁用译法。
- 支持从当前字幕一键加入术语。
- 支持导入项目词表。
- 支持按场景预设绑定术语库。
- ASR prompt、翻译 prompt、修正 prompt 共用同一术语源。
- 术语命中不只统计，还影响后续修正优先级。

### 6.5 音频输入工程化

真实使用中，外放进麦克风是最大不确定性。V2 应让用户知道问题出在哪里。

升级内容：

- 启动前输入质量校准。
- 当前音量区间提示。
- 静音、噪声、削波、回声风险提示。
- 推荐使用虚拟声卡或系统混音。
- 可选 WASAPI loopback 输入。
- 对 TTS 模式增加防串音策略。
- 长时间运行时监控输入中断和设备切换。

### 6.6 语音传译从“能播”升级为“可听”

语音模式不是简单 TTS。它需要调度策略。

升级内容：

- 引入语音延迟缓冲，例如只播 1 到 2 秒后的稳定译文。
- 语音只播意义完整的短句。
- 语音队列过长时自动压缩或跳过过旧内容。
- 修正后是否补播由策略控制。
- 可选语速跟随：队列积压时略微加速。
- 输出设备选择和试听保留。
- 普通麦克风 + 扬声器组合提示串音风险。

### 6.7 会话理解能力

实时传译的最终目标是降低信息获取门槛，所以会话结束后的理解能力也应成为核心。

升级内容：

- 本次会话全文搜索。
- 重要片段书签。
- 关键词和术语自动提取。
- 章节自动划分。
- 会后问答。
- 中英对照复盘。
- 导出 Markdown 和 HTML。
- 支持只基于本次会话回答问题。

### 6.8 质量评估和回归体系

V2 需要能证明升级有效，避免只凭主观感觉。

升级内容：

- 建立固定验证素材集：
  - 10 条普通短句。
  - 10 条技术术语句。
  - 3 段真实网课或会议音频。
  - 一段噪声场景。
  - 一段虚拟声卡输入场景。
- 记录指标：
  - 首个 partial 延迟。
  - final 延迟。
  - Average Lagging 近似值。
  - Average Proportion 近似值。
  - 翻译耗时。
  - 修正次数。
  - 字幕重复率。
  - 字幕回写次数。
  - 术语命中率。
  - 停止耗时。
  - 30 分钟运行稳定性。
- 增加回归报告，比较不同 ASR Provider、场景预设和模型参数。

## 7. 建议模块改造

### 7.1 新增或强化模块

建议新增：

```text
src/siminterp/input_sources.py
src/siminterp/audio/frontend.py
src/siminterp/events.py
src/siminterp/segment_consolidator.py
src/siminterp/translation/incremental.py
src/siminterp/revision_coordinator.py
src/siminterp/presentation.py
src/siminterp/session_memory.py
src/siminterp/evaluation.py
```

各模块职责：

- `events.py`：定义 ASR、翻译、修正、呈现事件协议。
- `segment_consolidator.py`：负责 partial/final 合并、版本管理和稳定状态。
- `translation/incremental.py`：负责临时翻译、稳定翻译和跨片段上下文。
- `revision_coordinator.py`：统一调度 ASR 修正、译文修正、术语修正。
- `presentation.py`：统一管理字幕、语音、回看和展示策略。
- `session_memory.py`：管理会话记录、搜索、书签、问答、导出。
- `evaluation.py`：管理验证素材、延迟指标和质量回归。

### 7.2 保留现有模块

继续保留并演进：

- `pipeline.py`：逐步转为事件调度器。
- `segments.py`：升级为版本化 SegmentStore。
- `subtitles.py`：保留为字幕视图模型。
- `translation/openai_translator.py`：保留 OpenAI 兼容模型接入。
- `transcription/providers.py`：继续作为 Provider 工厂。
- `audio/stream_capture.py`：继续作为 VAD 输入实现之一。
- `gui.py`：继续承载 Windows 桌面端主界面。

## 8. V2 阶段路线

### V2.0 事件协议和版本化片段

目标：

把当前分散的 partial/final/revised 逻辑统一到事件模型和版本化 SegmentStore。

交付：

- 定义 `events.py`。
- Segment 增加 `version`、`stability`、`locked`。
- 所有字幕更新都携带版本号。
- 过期 partial 不能覆盖新 final。
- 修正记录绑定具体版本。

验收：

- partial/final/revised 不重复。
- 旧事件不会覆盖新字幕。
- 支持稳定度字段。
- 支持 ASR 时间偏移。
- 用户可以锁定片段。
- 单元测试覆盖事件乱序。

### V2.1 音频前端和输入源升级

目标：

把输入质量从提示项升级为核心能力。

交付：

- 输入源抽象。
- 启动前音频校准。
- 噪声、削波、音量、回声风险提示。
- 可选系统环回输入设计或实现。
- TTS 模式串音防护。

验收：

- 用户能判断当前输入是否适合识别。
- 设备切换和停止稳定。
- 30 分钟输入监控不拖慢 GUI。

### V2.2 增量翻译引擎

目标：

让字幕真正接近实时传译，而不是等待完整句后才翻。

交付：

- `IncrementalTranslator`。
- partial 翻译策略。
- final 稳定翻译策略。
- 跨片段合并策略。
- 队列积压时的自适应降级。

验收：

- 首个中文 partial 更快出现。
- final 能覆盖 partial。
- 长句中文语序更自然。
- partial 不污染长期上下文。
- fast / balanced / accurate 三种策略有可测延迟差异。

### V2.3 修正协调器和可信修正

目标：

把自动修正变成可信、可控、低打扰的产品能力。

交付：

- `RevisionCoordinator`。
- 修正类型结构化。
- 修正原因字段。
- 手动锁定和撤销最近修正。
- 大幅修正更明显提示。

验收：

- 用户知道哪些字幕被改过。
- 可以阻止某条字幕继续自动改。
- 修正异常不影响主流程。

### V2.4 语音传译调度

目标：

把语音播报从 TTS 队列升级为真正可听的传译模式。

交付：

- 稳定译文延迟缓冲。
- 播报去重。
- 积压压缩或跳过策略。
- 修正版播报策略。
- 语速自适应。
- 防串音和输出设备检测。

验收：

- partial 永不播报。
- 语音不会长期落后实时内容。
- 播报失败不影响字幕。
- 用户可停止当前播报。

### V2.5 会话理解层

目标：

让实时传译结果变成可搜索、可提问、可复盘的信息资产。

交付：

- 会话搜索。
- 书签。
- 章节和关键词。
- 会话问答。
- Markdown / HTML 导出。

验收：

- 用户能搜索本次录音内容。
- 问答只基于本次会话。
- 导出包含字幕、时间轴、修正和术语。

### V2.6 质量评估和回归

目标：

让项目升级有量化依据。

交付：

- 固定音频验证集入口。
- 指标采集和比较报告。
- Average Lagging 和 Average Proportion 近似计算。
- Provider 对比。
- 场景预设对比。
- 长时间稳定性测试脚本。

验收：

- 每次 PR 后可以看到延迟和质量是否回退。
- 主流程至少 30 分钟稳定。
- 停止和暂停行为可验证。

## 9. 产品界面重新组织

V2 GUI 建议从“功能堆叠页”调整为四个工作区：

### 9.1 实时传译

默认主工作区。

包含：

- 当前中文字幕。
- 当前原文。
- 状态：临时、稳定、已修正。
- 输入质量。
- ASR / 翻译 / TTS 健康状态。
- 暂停、继续、停止。

### 9.2 控制中心

面向设置和运行策略。

包含：

- 输入源。
- ASR Provider。
- 场景预设。
- 语言。
- 术语库。
- 呈现方式。
- 修正策略。
- 语音策略。

### 9.3 会话回看

面向本次录音内容。

包含：

- 完整译文稿。
- 双语对照。
- 搜索。
- 书签。
- 修正历史。
- 术语命中。

### 9.4 复盘与导出

面向会后理解。

包含：

- 摘要。
- 关键知识点。
- 待办事项。
- 会话问答。
- TXT / SRT / JSON / Markdown / HTML 导出。

## 10. V2 质量目标

基础指标：

- 首个 partial 中文出现：目标 0.5 到 1.2 秒。
- final 中文出现：目标 2 到 4 秒。
- Average Lagging 近似值：fast 模式优先压低，accurate 模式允许适度增加。
- 30 分钟连续运行不崩溃。
- 停止后 1 秒内释放采集线程。
- partial 不重复堆积。
- final 不被旧 partial 覆盖。
- 修正只影响最近可变窗口。
- 语音播报不播放 partial。

专业场景指标：

- 技术术语命中率可观察。
- 术语表更新后后续句子生效。
- 噪声或削波时能给出明确提示。
- 云端 Provider 失败时能停止或降级，不让 GUI 卡死。

## 11. 不建议优先做的方向

以下能力可以保留为长期扩展，但不应优先于 V2 主线：

- 移动端重写。
- 复杂多人说话人分离。
- 完整会议纪要系统。
- 过多 TTS Provider。
- 花哨皮肤和主题。
- 与实时传译无关的泛用聊天功能。

原因：

- 它们会稀释实时传译主线。
- 它们不直接解决低延迟、准确、修正、稳定和可信问题。
- 它们容易让项目看起来像功能集合，而不是专注产品。

## 12. 推荐下一步

建议从 V2.0 开始，不直接改 GUI 大面板。先把事件协议、稳定度、时间戳和评估指标立住，再改展示层。

第一批 PR：

1. `docs: add v2 realtime interpretation product design`
   - 增加本文档。
   - 明确 V2 方向。

2. `feat: add segment event model`
   - 新增 `events.py`。
   - 定义 ASR、翻译、修正、呈现事件。
   - 字段包含 partial/final、stability、start_ms、end_ms、version。
   - 增加事件乱序测试。

3. `feat: version subtitle segments`
   - Segment 增加 version / stability / locked。
   - 旧 partial 不能覆盖新 final。
   - 字幕更新按版本校验。

4. `feat: add incremental translation policy`
   - partial 翻译策略独立。
   - final 翻译策略独立。
   - 队列积压时自动降级。

5. `feat: add trusted revision coordinator`
   - 统一 ASR 修正、译文修正、术语修正。
   - 增加修正原因、撤销、锁定。

6. `feat: add realtime evaluation metrics`
   - 采集 partial/final/revision 延迟。
   - 增加 Average Lagging 和字幕重复率近似指标。
   - 输出回归报告。

这条路线会把项目从“功能已经很多的实时字幕工具”升级为“真正围绕实时传译体验设计的产品”。
