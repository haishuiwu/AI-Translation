# AI 同声传译助手 V1.1-V1.6 升级执行计划

本文档作为当前 Windows 桌面端初代版本之后的升级基准。后续功能升级应优先参考本文档执行，避免偏离题目要求、比赛展示目标和当前项目架构。

## 0. 当前基线

当前版本已经具备以下基础能力：

- 麦克风输入单向音频流。
- VAD 音频切分。
- DashScope 实时 ASR Provider：`qwen3-asr-flash-realtime`。
- OpenAI 兼容翻译接口：当前推荐 `qwen-plus`。
- partial / final 字幕更新。
- ASR 原文修正与翻译修正基础逻辑。
- 主界面、设置页、暂停/启动/停止、字幕窗口、日志与性能指标。

当前最佳实测配置方向：

- `ASR_PROVIDER=dashscope_realtime`
- `DASHSCOPE_ASR_MODEL=qwen3-asr-flash-realtime`
- `OPENAI_TRANSLATION_MODEL=qwen-plus`
- `audio_capture_mode=vad`
- `vad_pre_roll_ms=500`
- `vad_end_silence_ms=900`
- `min_segment_seconds=0.8`
- `max_segment_seconds=8`

## 1. 总体升级目标

围绕题目“AI 同声传译助手”的核心要求，后续升级目标分为六类：

- 更准：提升语音识别准确率、术语一致性和上下文理解。
- 更快：降低从说话到中文字幕出现的整体延迟。
- 更稳：减少 API、网络、队列积压和输入噪声导致的失败。
- 更会改：让系统能够自动纠正之前识别或翻译的错误，并让用户清楚看到修正过程。
- 更像产品：提供场景预设、字幕增强、会后导出和可展示的完整工作流。
- 更适合比赛：提供一键演示、多语言展示、修正高亮、语音呈现和可量化指标，让评审能快速感知差异化。

## 2. 全局执行约束

后续每个版本升级必须遵守以下约束：

- 不破坏当前 Windows 桌面端主流程。
- 保留 `python -m src.siminterp --gui` 启动方式。
- 不把 `.env`、API Key、运行日志提交到 Git。
- 每个版本尽量形成独立 PR 或独立 commit。
- 每个版本完成后必须运行现有单元测试。
- 涉及 GUI 的版本必须进行实机启动验证。
- 新增功能必须优先复用现有模块：
  - `src/siminterp/pipeline.py`
  - `src/siminterp/subtitles.py`
  - `src/siminterp/gui.py`
  - `src/siminterp/correction.py`
  - `src/siminterp/asr_correction.py`
  - `src/siminterp/transcription/providers.py`
  - `src/siminterp/translation/openai_translator.py`
- 实时链路中 partial 可以被丢弃，final 不应被随意丢弃。
- 修正窗口只处理最近片段，避免历史字幕频繁跳动。

## 3. V1.1 修正能力可视化与字幕体验增强

### 3.1 目标

把当前后台修正能力升级为用户可感知的核心亮点，让评审能直观看到：

- 临时字幕快速出现。
- 最终字幕覆盖临时字幕。
- 系统自动修正最近识别或翻译错误。
- 被修正的字幕有明确状态与记录。

### 3.2 改动范围

建议涉及文件：

- `src/siminterp/subtitles.py`
- `src/siminterp/subtitle_window.py`
- `src/siminterp/gui.py`
- `src/siminterp/pipeline.py`
- `src/siminterp/segments.py`
- `tests/test_subtitles.py`
- `tests/test_correction.py`
- `tests/test_asr_correction.py`

### 3.3 实施步骤

1. 扩展字幕状态展示。
   - 保留 `partial`、`final`、`revised` 状态。
   - partial 字幕使用较弱视觉样式。
   - final 字幕使用正常视觉样式。
   - revised 字幕增加“已修正”状态提示或短暂高亮。

2. 增加修正记录面板。
   - 展示最近修正过的片段。
   - 包含原原文、修正后原文、原译文、修正后译文、修正时间。
   - 不展示模型完整推理过程，只展示用户能理解的结果。

3. 优化字幕覆盖逻辑。
   - 同一个 `segment_id` 的 partial / final / revised 必须更新同一行。
   - 避免重复刷屏。
   - final 到达后清理对应 partial 状态。

4. 增加字幕操作。
   - 复制中文字幕。
   - 复制双语字幕。
   - 清空字幕。
   - 打开置顶字幕窗口。

5. 增加测试。
   - 测试 partial 被 final 覆盖。
   - 测试 revised 更新同一条字幕。
   - 测试修正记录不会污染普通日志。

### 3.4 验收标准

- 用户说话后能先看到临时字幕，再看到稳定字幕。
- 修正发生时，字幕内容能更新，并且用户能看见修正记录。
- 同一句话不会因为 partial/final/revised 产生多行重复字幕。
- 单元测试通过。
- GUI 可启动并完成一次麦克风输入实测。

## 4. V1.2 场景预设与术语表

### 4.1 目标

让项目从“通用翻译器”升级为适配演讲、技术分享、会议和网课的同声传译助手。

### 4.2 改动范围

建议涉及文件：

- `src/siminterp/config.py`
- `src/siminterp/cli.py`
- `src/siminterp/gui.py`
- `src/siminterp/dictionary.py`
- `src/siminterp/translation/openai_translator.py`
- `docs/`
- `tests/`

### 4.3 场景预设

新增以下预设：

- 技术分享模式
  - 保留技术术语和英文缩写。
  - 翻译风格准确、简洁。
  - 适合 API、框架、论文、代码课程。

- 国际会议模式
  - 中文表达自然。
  - 更关注上下文连贯性。
  - 适合演讲和会议发言。

- 网课模式
  - 字幕稳定优先。
  - 允许稍高延迟。
  - 强调知识点清晰。

- 极速模式
  - 优先低延迟。
  - 降低修正频率。
  - 适合追赶实时节奏。

- 高精度模式
  - 优先准确率。
  - 使用更长上下文和更积极的修正。
  - 适合正式演示或慢速课程。

### 4.4 术语表能力

新增或增强：

- 术语表文件导入。
- 英文术语到中文译法映射。
- 保留词列表。
- 会话中一键加入术语。
- 翻译 prompt 注入术语表。
- ASR 修正 prompt 注入关键术语。

### 4.5 实施步骤

1. 在配置层增加 `scenario_preset`。
2. 建立 preset 到参数的映射。
3. GUI 设置页增加场景预设选择。
4. 翻译器根据场景生成不同 system prompt。
5. 增强术语表加载与展示。
6. 增加术语表测试与 preset 测试。

### 4.6 验收标准

- GUI 能一键切换不同场景。
- 切换场景后 VAD、修正窗口、翻译风格等参数同步变化。
- 技术词汇能稳定保留或按术语表翻译。
- 单元测试通过。
- 实机测试中技术内容翻译质量明显优于通用模式。

## 5. V1.3 音频质量面板与输入源增强

### 5.1 目标

解决麦克风收电脑外放声音时识别不稳定的问题，让用户能判断当前音频输入是否适合实时 ASR。

### 5.2 改动范围

建议涉及文件：

- `src/siminterp/audio/metrics.py`
- `src/siminterp/audio/stream_capture.py`
- `src/siminterp/audio/devices.py`
- `src/siminterp/gui.py`
- `tests/test_audio_metrics.py`
- `tests/test_vad_segmentation.py`

### 5.3 功能内容

新增：

- 输入音量仪表。
- 静音提示。
- 音量过载提示。
- 环境噪声水平提示。
- VAD 触发状态。
- 当前采样率、声道、设备名称展示。
- 麦克风测试按钮。
- 推荐输入音量范围。

可选增强：

- 系统音频输入模式。
- 虚拟声卡输入模式。
- 输入设备快速切换。
- 自动噪声门限建议。

### 5.4 实施步骤

1. 扩展音频指标采集。
2. 在 VAD 捕获过程中持续计算音量和噪声状态。
3. GUI 增加音频质量面板。
4. 增加输入异常提示。
5. 增加设备测试功能。
6. 若项目环境支持，再增加系统音频或虚拟声卡说明与入口。

### 5.5 验收标准

- 用户能看到麦克风是否有声音输入。
- 用户能看到音量是否过低或过载。
- VAD 触发状态清晰。
- 不影响实时 ASR 推流。
- 单元测试通过。
- GUI 实机测试时音频面板能实时刷新。

## 6. V1.4 会后导出与摘要复盘

### 6.1 目标

把项目从实时字幕工具升级为学习、会议和网课复盘助手。

### 6.2 改动范围

建议涉及文件：

- `src/siminterp/segments.py`
- `src/siminterp/logging_utils.py`
- `src/siminterp/gui.py`
- `src/siminterp/translation/openai_translator.py`
- 新增 `src/siminterp/exporters.py`
- 新增相关测试文件

### 6.3 功能内容

新增导出：

- 中文译文 TXT。
- 英文原文 TXT。
- 双语对照 TXT。
- SRT 字幕。
- 会话 JSON。

新增 AI 复盘：

- 会议/课程摘要。
- 关键知识点。
- 专有名词列表。
- 待办事项。
- 重要时间点。

### 6.4 实施步骤

1. 为 `SegmentStore` 增加稳定的会话快照能力。
2. 实现 TXT / SRT / JSON 导出。
3. GUI 增加导出按钮和导出路径选择。
4. 增加摘要生成入口。
5. 摘要生成使用当前翻译模型。
6. 增加导出格式测试。

### 6.5 验收标准

- 实时会话结束后可导出双语记录。
- SRT 时间轴格式基本可用。
- 摘要能基于当前会话生成。
- 导出过程不影响实时字幕。
- 单元测试通过。
- GUI 实机测试能完成一次导出。

## 7. V1.5 稳定性工程与演示保障

### 7.1 目标

提升项目在真实演示和长时间使用中的可靠性，减少 API、网络、队列和异常输入带来的中断。

### 7.2 改动范围

建议涉及文件：

- `src/siminterp/pipeline.py`
- `src/siminterp/transcription/providers.py`
- `src/siminterp/translation/openai_translator.py`
- `src/siminterp/gui.py`
- `src/siminterp/logging_utils.py`
- `tests/test_pipeline_queue.py`
- `tests/test_transcription_providers.py`

### 7.3 功能内容

新增或增强：

- DashScope 实时 ASR 断线重连。
- ASR Provider 健康检查。
- 翻译 API 健康检查。
- 云端 ASR 不可用时自动降级到本地 faster-whisper。
- 队列积压保护。
- 错误提示转为用户可理解的中文。
- 实时延迟监控。
- 长时间运行内存与临时文件清理。
- 演示模式：自动加载最佳配置并显示状态。

### 7.4 实施步骤

1. Provider 层增加连接状态和错误类型。
2. DashScope WebSocket 增加重连策略。
3. Pipeline 层增加健康状态回调。
4. GUI 顶部状态栏显示 ASR、翻译、麦克风、延迟。
5. 增加自动降级逻辑。
6. 增加队列积压时的保护策略。
7. 增加异常场景测试。

### 7.5 验收标准

- 网络短暂中断后可以恢复或给出明确提示。
- ASR API 不可用时不会导致 GUI 崩溃。
- 翻译失败不会中断音频采集。
- 队列积压时优先丢弃旧 partial，不丢 final。
- 临时文件被正确清理。
- 单元测试通过。
- GUI 可连续运行至少 20 分钟无明显异常。

## 8. V1.6 比赛展示增强与多语言亮点

### 8.1 目标

V1.6 的目标不是继续堆砌普通功能，而是让项目在比赛评审中形成清晰记忆点。评审应能在 3-5 分钟内看到：

- 系统能稳定完成“单向音频流 -> 临时字幕 -> 最终字幕 -> 自动修正 -> 会后复盘”的完整链路。
- 系统不是普通翻译器，而是会根据上下文自动纠正之前识别或翻译错误的同声传译助手。
- 系统面向真实学习、会议和技术分享场景，具备多语言展示、术语命中、稳定语音播报和可量化指标。
- 系统可在比赛现场一键进入演示流程，降低网络、麦克风和模型初始化带来的不确定性。

### 8.2 改动范围

建议涉及文件：

- `src/siminterp/config.py`
- `src/siminterp/cli.py`
- `src/siminterp/gui.py`
- `src/siminterp/pipeline.py`
- `src/siminterp/subtitles.py`
- `src/siminterp/segments.py`
- `src/siminterp/dictionary.py`
- `src/siminterp/translation/openai_translator.py`
- `src/siminterp/tts/speech.py`
- 可新增 `src/siminterp/demo.py`
- 可新增 `src/siminterp/languages.py`
- 可新增 `src/siminterp/metrics.py` 或扩展 `src/siminterp/audio/metrics.py`
- `tests/`
- `docs/`

### 8.3 功能拆分

V1.6 拆为四个小阶段执行，每个阶段都应能独立验收。

#### V1.6-A 一键演示闭环

目标：解决比赛现场“难以复现最佳效果”的问题。

功能内容：

- 增强演示模式入口。
- 演示模式必须使用真实麦克风或真实输入设备，不使用模拟字幕流替代实时传译。
- 允许提供演示讲稿提示，但字幕必须来自真实麦克风采集、ASR、翻译和修正链路。
- 示例讲稿优先选择英语技术分享场景，包含 Docker Compose、Kubernetes、API、React 等可展示术语。
- 演示模式自动加载推荐配置：
  - `ASR_PROVIDER=dashscope_realtime`，不可用时自动降级。
  - `OPENAI_TRANSLATION_MODEL=qwen-plus`。
  - `scenario_preset=technical`。
  - `audio_capture_mode=vad`。
  - `vad_pre_roll_ms=500`。
  - `vad_end_silence_ms=900`。
  - `min_segment_seconds=0.8`。
  - `max_segment_seconds=8`。
- GUI 增加“演示模式”状态和入口。
- 演示模式启动前必须检测到可用输入设备。
- 演示模式结束后可继续使用会话导出和复盘能力。

实施步骤：

1. 定义比赛演示推荐配置，确保它只调用真实麦克风实时链路。
2. GUI 增加“一键演示收音”入口，自动填充推荐配置并启动 `start_listening()`。
3. 演示入口启动前检查输入设备；未检测到麦克风或输入设备时给出明确提示并拒绝启动。
4. 演示入口自动设置技术分享主题提示和识别提示，增强 Docker Compose、Kubernetes、API、React 等术语展示效果。
5. 演示结束后自动保留可导出的 session snapshot。
6. 增加 demo 配置和入口逻辑测试。

验收标准：

- 演示模式必须从真实麦克风或真实输入设备采集音频。
- 无输入设备时不会启动伪演示，而是给出明确错误提示。
- 用户对着麦克风朗读演示句子后，能看到 partial / final / revised 字幕链路。
- 演示流程应尽量触发至少一次自动修正展示。
- 演示结束后可导出 TXT / SRT / JSON，并可生成复盘。
- 不影响真实麦克风实时主流程。

#### V1.6-B 修正与术语可视化强化

目标：突出题目要求中的“系统需具备修正能力”，让评审直观看到系统会改错。

功能内容：

- 修正记录增加局部差异高亮。
- 字幕行在 revised 时短暂高亮。
- 区分“原文修正”和“译文修正”。
- 显示自动修正次数。
- 显示术语命中次数和命中的术语。
- 支持从当前字幕或修正记录一键加入术语表。
- 主界面展示最近修正摘要，例如“本场已自动修正 3 次，命中术语 8 次”。

实施步骤：

1. 为 `RevisionRecord` 或渲染层增加 diff 友好的字段。
2. 在字幕 buffer 或 GUI 层实现修正高亮状态。
3. 增加术语命中检测，不改变原文，只作为提示和统计。
4. 增加“一键加入术语”入口。
5. 增加修正统计和术语命中测试。

验收标准：

- 修正发生时，用户能清楚看到改了哪里。
- 原文修正和译文修正不会混在一起。
- 术语命中只作为提示，不污染 ASR 原文和会话导出。
- 单元测试通过。
- GUI 实测时修正高亮不造成字幕重复刷屏。

#### V1.6-C 多语言输入展示

目标：回应题目中“英语或其他外语”的要求，证明系统架构可扩展到多语种单向音频流。

功能内容：

- GUI 增加常用输入语言选项：
  - 自动识别。
  - 英语。
  - 日语。
  - 韩语。
  - 法语。
  - 西班牙语。
  - 德语。
- 输出语言默认中文。
- 字幕和状态栏显示当前输入语言。
- 翻译 prompt 根据输入语言和目标语言生成更明确的指令。
- ASR provider 层尽量透传语言参数。
- 多语言作为展示能力，不承诺每个语种都达到英语技术场景同等优化水平。

实施步骤：

1. 新增语言配置映射，统一语言 code、显示名称和 prompt 名称。
2. CLI / GUI 接入语言选项。
3. 翻译 prompt 增加 source language 上下文。
4. DashScope / faster-whisper / cloud provider 保持语言参数透传。
5. 增加语言配置和 prompt 测试。

验收标准：

- GUI 可切换多种输入语言。
- 自动识别模式不会破坏已有英语流程。
- 翻译 prompt 能体现输入语言和目标语言。
- 单元测试通过。
- 至少完成英语和一个非英语语种的短句演示验证。

#### V1.6-D 稳定语音播报与比赛指标面板

目标：补足“以字幕或语音形式呈现”的语音展示能力，同时让工程效果可量化。

功能内容：

- 增加稳定译文语音播报开关。
- 默认关闭语音播报。
- 只播报 final 或 revised 后的稳定译文。
- 不播报 partial。
- 播报队列有上限，积压时优先丢弃过旧语音任务。
- GUI 显示语音播报状态。
- 增加比赛指标面板：
  - 首次临时字幕延迟。
  - final 字幕延迟。
  - 翻译耗时。
  - 平均总延迟。
  - 自动修正次数。
  - 术语命中次数。
  - 导出片段数。
  - ASR / 翻译 / 麦克风健康状态。

实施步骤：

1. 在配置层增加稳定 TTS 开关和队列上限。
2. Pipeline 只将 final / revised 片段送入稳定 TTS 队列。
3. GUI 增加语音播报开关和状态提示。
4. 增加会话级指标聚合。
5. GUI 增加比赛指标面板。
6. 增加 TTS 队列和指标统计测试。

验收标准：

- partial 字幕不会被语音播报。
- final / revised 译文可稳定播报。
- 语音播报失败不会影响字幕主流程。
- 指标面板能显示延迟、修正次数和健康状态。
- 单元测试通过。
- GUI 实机测试可完成一次字幕加可选语音展示。

### 8.4 推荐执行顺序

V1.6 建议严格按以下小阶段推进：

1. V1.6-A 一键演示闭环。
2. V1.6-B 修正与术语可视化强化。
3. V1.6-C 多语言输入展示。
4. V1.6-D 稳定语音播报与比赛指标面板。

原因：

- 先做演示闭环，可以尽快获得一个比赛可展示版本。
- 再强化修正可视化，直接击中题目核心要求。
- 多语言展示用于增强题目覆盖面，但不应先于主演示稳定性。
- 语音播报和指标面板更偏锦上添花，应在字幕和修正体验稳定后接入。

### 8.5 总体验收标准

- 比赛现场能在 3-5 分钟内完整展示一条同传链路。
- 演示模式和真实麦克风模式都可用。
- 至少展示一次“错误字幕 -> 自动修正 -> 修正记录”的过程。
- 至少展示一次术语命中或术语固定译法。
- 至少支持英语和一个非英语语种的输入展示。
- 可选语音播报只播放稳定译文。
- 指标面板能证明系统实时性和可靠性。
- 单元测试通过。
- GUI 启动验证通过。

## 9. 推荐执行顺序

建议严格按以下顺序执行：

1. V1.1 修正能力可视化与字幕体验增强。
2. V1.2 场景预设与术语表。
3. V1.3 音频质量面板与输入源增强。
4. V1.4 会后导出与摘要复盘。
5. V1.5 稳定性工程与演示保障。
6. V1.6 比赛展示增强与多语言亮点。

原因：

- V1.1 最贴合题目中的“自动纠正之前识别或翻译的错误”。
- V1.2 能明显提升专业场景翻译质量。
- V1.3 解决实测中最常见的麦克风输入质量问题。
- V1.4 让产品从实时工具升级为完整学习/会议助手。
- V1.5 保证最终展示和长期运行稳定。
- V1.6 让项目从“功能完整”升级为“比赛现场有亮点、可复现、可解释、可量化”。

## 10. 每个版本的提交规范

每个版本建议独立提交，提交信息参考：

- `feat: visualize subtitle revision workflow`
- `feat: add scenario presets and terminology support`
- `feat: add audio quality monitor`
- `feat: add session export and recap`
- `feat: improve realtime stability and fallback`
- `feat: add demo showcase workflow`
- `feat: visualize revisions and terminology hits`
- `feat: add multilingual interpretation showcase`
- `feat: add stable speech playback and competition metrics`

每次提交前至少完成：

- `python -m unittest discover -s tests`
- GUI 启动验证。
- 不提交 `.env` 和日志文件。
- 在 PR 描述中说明功能描述、实现思路、测试方式。

## 11. 后续开发原则

后续如果出现新的想法，应先判断它属于哪一类：

- 字幕与修正体验：归入 V1.1。
- 场景、术语、翻译质量：归入 V1.2。
- 麦克风、系统音频、输入质量：归入 V1.3。
- 导出、摘要、复盘：归入 V1.4。
- 重连、降级、性能、错误处理：归入 V1.5。
- 演示、比赛亮点、修正高亮、多语言展示、稳定语音、指标面板：归入 V1.6。

若新功能不属于以上范围，应先补充本文档，再开始编码。
