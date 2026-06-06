# AI 同声传译助手实时精准识别单阶段执行计划

## 1. 计划定位

本计划基于当前 `AI-TRANSLATION` 项目现状制定，用一个完整阶段同时解决“识别不准”和“实时性不足”两个问题。

本计划不再拆分为本地优化、准流式识别、云端流式 ASR 三个独立阶段，而是作为一个单阶段升级闭环执行。阶段完成后，系统应从“VAD 切段后整段识别”升级为“边听边出临时字幕，句子结束后生成最终字幕，并支持自动修正”的体验。

## 2. 当前问题判断

当前项目已经具备：

- 麦克风输入。
- VAD 切段。
- 本地 faster-whisper ASR。
- 可选云端文件级 ASR Provider。
- ASR 原文纠错。
- 翻译修正。
- 字幕与日志显示。
- 基础音频与管线指标。

但仍存在以下关键瓶颈：

- 本地 ASR 当前是文件级转写，必须等 VAD 输出完整 WAV 后才开始识别。
- 外层 VAD 与 faster-whisper 内部 `vad_filter=True` 可能形成双重 VAD，导致句首、句尾、短词被二次过滤。
- `base.en` 对会议、技术分享、专有名词、口音场景准确率仍偏弱。
- 当前云端 ASR Provider 也是文件级调用，不是真正流式。
- 字幕目前以最终片段为主，缺少“临时字幕 -> 最终字幕”的实时更新机制。
- 用户如果使用“外放声音 -> 物理麦克风采集”，输入质量会明显限制识别上限。

## 3. 单阶段目标

在一个阶段内完成以下能力：

- 去除双重 VAD 对准确率的负面影响。
- 提供实时优先、均衡、准确优先三种 ASR 参数预设。
- 增加滚动音频窗口，实现本地准流式识别。
- 支持临时字幕和最终字幕两种状态。
- 支持根据最终切段自动覆盖、修正前面的临时字幕。
- 抽象流式 ASR Provider 接口，为云端真流式 ASR 留出统一接入点。
- 保留本地 faster-whisper 作为默认兜底。
- 云端流式 ASR 只能作为可选增强，不作为默认依赖。

## 4. 执行约束

- 仍然以字幕输出为主，不加入中文语音播报。
- 仍然以麦克风或虚拟音频输入设备作为输入来源。
- 不删除 legacy 采集模式和现有 VAD 模式。
- 不把云端 ASR 设置为唯一方案。
- 不静默复用翻译 API Key 作为云端 ASR Key。
- 新增依赖如需联网安装，必须先说明用途和风险。
- 任意云端能力失败时，不得导致本地 ASR、停止按钮、GUI 主流程不可用。
- 任何临时字幕都必须能被最终字幕覆盖，不允许重复堆积。

## 5. 单阶段任务清单

### 5.1 ASR 参数和双重 VAD 修复

- 新增配置项：
  - `asr_quality_preset`
  - `whisper_internal_vad`
  - `streaming_asr_enabled`
  - `partial_window_seconds`
  - `partial_update_interval_ms`
  - `final_merge_window`
- 在外层 VAD 模式下，默认关闭 faster-whisper 内部 `vad_filter`。
- GUI 设置页增加 ASR 预设：
  - 实时优先：较短窗口、较低 beam、较低延迟。
  - 均衡：当前推荐默认。
  - 准确优先：更大模型、更高 beam、更长窗口。
- 预设只负责填充参数，用户仍可手动修改。
- 保留 `temperature=0` 作为默认稳定配置。

### 5.2 滚动音频窗口和准流式识别

- 新增滚动音频缓冲模块，持续保存最近若干秒 PCM 音频。
- 在 VAD 采集过程中，每隔固定时间生成最近窗口的临时音频片段。
- 对临时片段执行 ASR，返回 `partial` 原文。
- VAD 判断一句或一段结束时，生成 `final` 原文。
- 临时识别任务必须可丢弃，避免旧 partial 队列堆积。
- 最终识别优先级高于临时识别。
- 暂停时清空滚动缓冲和 pending partial。
- 停止时释放所有临时音频文件。

### 5.3 字幕状态和文本合并

- 为片段增加状态：
  - `partial`
  - `final`
  - `revised`
- 临时字幕显示为同一个活动片段，不重复新增多行。
- final 字幕到达后覆盖对应 partial 字幕。
- 使用简单文本 diff 或最长公共前缀/后缀策略，减少重复词。
- ASR 原文纠错只处理 final 或 recently-final 片段。
- 翻译修正继续按 `segment_id` 回写，不追加重复字幕。

### 5.4 流式 ASR Provider 抽象

- 扩展 ASR Provider 协议，支持：
  - 文件级 `transcribe_file`
  - 可选流式 `start_stream`
  - `partial` 事件
  - `final` 事件
- 本地 faster-whisper 先通过滚动窗口适配为准流式 Provider。
- 云端真流式 ASR 只作为可选 Provider 接入。
- 云端 Provider 未配置时显示明确提示。
- 云端 Provider 异常时允许回退到本地 Provider。

### 5.5 GUI 和用户反馈

- 主界面字幕区区分临时字幕和最终字幕。
- 状态栏显示：
  - 当前 ASR 模式：文件级 / 准流式 / 云端流式。
  - 当前预设：实时优先 / 均衡 / 准确优先。
  - partial 更新延迟。
  - final 识别延迟。
- 设置页增加：
  - ASR 预设。
  - 是否启用准流式识别。
  - 临时窗口时长。
  - 临时更新间隔。
  - 是否启用 faster-whisper 内部 VAD。
- 页面文案必须保持简洁，不做说明型大段文字。

### 5.6 音频输入质量建议

- 保留现有音量、人声、片段、延迟、队列指标。
- 增加可选提示：
  - 音量过低。
  - 音量削波。
  - 片段过短。
  - 队列积压。
- 对于视频、会议、网课场景，推荐用户使用虚拟音频设备或系统混音作为输入设备，但项目实现仍只读取“输入设备”。

## 6. 验收标准

本单阶段完成后必须满足：

- GUI 可启动。
- 设置页可滚动。
- 开始、暂停、继续、停止可用。
- legacy 模式仍可用。
- VAD 模式仍可用。
- 本地文件级 ASR 仍可用。
- 准流式 ASR 可输出临时字幕。
- final 字幕可覆盖临时字幕，不重复刷屏。
- ASR 纠错可继续修正最近 final 字幕。
- 翻译修正不重复追加字幕。
- 外层 VAD 模式下可关闭 faster-whisper 内部 VAD。
- 云端 ASR 配置缺失时提示明确。
- 云端 ASR 失败时 GUI 不崩溃，停止按钮可用。
- 单元测试通过。

## 7. 验证素材

同一轮验证至少覆盖：

- 10 条英文短句。
- 10 条技术术语句。
- 1 段 2-3 分钟英文技术分享或网课音频。
- 一段包含停顿、口误、重复词的英文语音。
- 一段外放经麦克风采集的音频。
- 一段虚拟音频设备输入的音频。

对比指标：

- 首字丢失情况。
- 尾词截断情况。
- 专有名词准确率。
- partial 首次出现时间。
- final 字幕出现时间。
- 字幕重复率。
- GUI 是否卡顿。

## 8. 推荐默认参数

均衡默认值：

- `asr_quality_preset=balanced`
- `whisper_model=small`
- `whisper_beam_size=3`
- `whisper_best_of=3`
- `whisper_temperature=0`
- `whisper_condition_on_previous_text=true`
- `whisper_internal_vad=false`
- `audio_capture_mode=vad`
- `vad_pre_roll_ms=500`
- `vad_end_silence_ms=900`
- `min_segment_seconds=0.8`
- `max_segment_seconds=8.0`
- `streaming_asr_enabled=true`
- `partial_window_seconds=6.0`
- `partial_update_interval_ms=1000`
- `final_merge_window=3`

准确优先可调整为：

- `whisper_model=medium`
- `whisper_beam_size=5`
- `whisper_best_of=5`
- `partial_window_seconds=8.0`
- `partial_update_interval_ms=1200`

实时优先可调整为：

- `whisper_model=base.en`
- `whisper_beam_size=1`
- `whisper_best_of=1`
- `partial_window_seconds=4.0`
- `partial_update_interval_ms=700`

## 9. 完成判定

本单阶段不是完成其中一个模块就结束，必须形成完整闭环：

1. 参数预设生效。
2. 双重 VAD 可关闭。
3. 准流式 partial 可显示。
4. final 可覆盖 partial。
5. 修正链路仍可工作。
6. GUI 状态可观察。
7. 测试和手工验证通过。

只有以上全部满足，才视为本单阶段完成。
