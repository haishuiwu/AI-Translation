# AI 同声传译助手实时精准识别设计方案

## 1. 设计目标

本设计基于 `docs/asr-realtime-accuracy-one-stage-execution-plan.md`，用于指导后续代码实现。

目标是在当前 `AI-TRANSLATION` 项目基础上，把识别链路从“VAD 切段后整段识别”升级为“准流式识别 + 临时字幕 + 最终字幕 + 自动修正”的闭环体验。

本设计仍保持以下边界：

- 输入来源仍是输入设备，包含物理麦克风、虚拟音频设备或系统混音设备。
- 第一目标仍是中文字幕展示，不加入中文语音播报。
- 本地 faster-whisper 仍是默认可用方案。
- 云端流式 ASR 只作为可选 Provider 扩展，不作为默认依赖。
- legacy 采集模式和现有 VAD 文件级识别模式必须保留。

## 2. 当前架构判断

当前项目主链路如下：

```text
VADStreamCapture
  -> audio_queue(Path)
  -> transcriber.transcribe_file(Path)
  -> transcription_queue(TranscriptItem)
  -> translation_queue(TranscriptItem)
  -> SegmentStore.add()
  -> SubtitleBuffer.append/update()
```

现有能力可以复用：

- `src/siminterp/audio/stream_capture.py`：VAD 音频采集。
- `src/siminterp/audio/vad.py`：VAD 检测和切段。
- `src/siminterp/transcription/engines.py`：本地 faster-whisper 文件级识别。
- `src/siminterp/transcription/providers.py`：ASR Provider 分发。
- `src/siminterp/pipeline.py`：队列、识别、翻译、纠错主流程。
- `src/siminterp/segments.py`：片段状态存储。
- `src/siminterp/subtitles.py`：字幕缓冲和覆盖。
- `src/siminterp/gui.py`：主界面、设置页、状态指标。

需要升级的点：

- 文件级识别之外增加准流式 partial 识别。
- 片段状态从 `translated/revised/final` 扩展为支持 `partial/final/revised`。
- 外层 VAD 模式下避免 faster-whisper 内部 VAD 二次过滤。
- 增加 ASR 预设和准流式配置。
- GUI 显示 partial/final 延迟和当前 ASR 模式。

## 3. 总体设计

升级后保留现有最终字幕链路，并新增一条 partial 链路：

```text
音频输入
  -> VADStreamCapture
      -> RollingAudioBuffer
          -> Partial ASR Queue
          -> Partial Transcript
          -> Partial Translation
          -> SubtitleBuffer.update(active_segment_id, status=partial)
      -> Final Segment WAV
          -> Final ASR Queue
          -> Final Transcript
          -> Final Translation
          -> SubtitleBuffer.update(active_segment_id, status=final)
          -> ASR Correction
          -> Translation Correction
```

核心原则：

- partial 负责“快”，允许被覆盖。
- final 负责“准”，负责稳定字幕。
- revised 负责“纠错”，只处理 final 或 recently-final 片段。
- 队列积压时优先丢弃旧 partial，不能丢 final。

## 4. 模块设计

### 4.1 配置模块

文件：`src/siminterp/config.py`

新增配置项：

```text
asr_quality_preset: str
whisper_internal_vad: bool
streaming_asr_enabled: bool
partial_window_seconds: float
partial_update_interval_ms: int
final_merge_window: int
```

推荐默认值：

```text
asr_quality_preset = "balanced"
whisper_internal_vad = false
streaming_asr_enabled = true
partial_window_seconds = 6.0
partial_update_interval_ms = 1000
final_merge_window = 3
```

配置含义：

- `asr_quality_preset`：只负责一键填充模型和识别参数，不强制锁死用户输入。
- `whisper_internal_vad`：控制 faster-whisper 的 `vad_filter`。
- `streaming_asr_enabled`：控制是否启用准流式 partial 识别。
- `partial_window_seconds`：每次 partial 使用最近多少秒音频。
- `partial_update_interval_ms`：partial 最小刷新间隔。
- `final_merge_window`：final 覆盖 partial 或修正字幕时可参考的最近窗口。

### 4.2 CLI 模块

文件：`src/siminterp/cli.py`

新增参数：

```text
--asr-quality-preset
--whisper-internal-vad
--no-whisper-internal-vad
--streaming-asr
--no-streaming-asr
--partial-window-seconds
--partial-update-interval-ms
--final-merge-window
```

约束：

- CLI 默认值必须和 GUI 默认值一致。
- `--audio-capture-mode legacy` 时允许关闭 streaming。
- `--audio-capture-mode vad` 且 `streaming_asr_enabled=true` 时启用准流式链路。

### 4.3 ASR 预设模块

建议新增文件：`src/siminterp/asr_presets.py`

职责：

- 定义实时优先、均衡、准确优先三个预设。
- 提供 `apply_asr_preset(config, preset)`。
- GUI 选择预设时填充设置项。
- CLI 构建配置时应用预设默认值。

预设建议：

```text
realtime:
  whisper_model=base.en
  whisper_beam_size=1
  whisper_best_of=1
  partial_window_seconds=4.0
  partial_update_interval_ms=700

balanced:
  whisper_model=small
  whisper_beam_size=3
  whisper_best_of=3
  partial_window_seconds=6.0
  partial_update_interval_ms=1000

accurate:
  whisper_model=medium
  whisper_beam_size=5
  whisper_best_of=5
  partial_window_seconds=8.0
  partial_update_interval_ms=1200
```

注意：

- 预设不直接启动模型下载。
- 用户手动修改模型或参数后，启动时以用户当前控件值为准。

### 4.4 本地 ASR 引擎

文件：`src/siminterp/transcription/engines.py`

修改点：

- `FasterWhisperTranscriber.__init__()` 增加 `internal_vad: bool`。
- `transcribe_file()` 使用 `vad_filter=self.internal_vad`。
- 外层 VAD 模式下默认 `internal_vad=false`。
- legacy 模式可按用户设置开启内部 VAD。

原因：

当前项目已经在外层完成 VAD 切段，如果 faster-whisper 再做内部 VAD，短片段可能被二次裁剪，导致句首、句尾、短词丢失。

### 4.5 滚动音频缓冲

建议新增文件：`src/siminterp/audio/rolling_buffer.py`

核心类：

```text
RollingAudioBuffer
```

职责：

- 保存最近 N 秒 PCM 帧。
- 支持 `append(frame)`。
- 支持 `snapshot(duration_seconds)`。
- 支持 `clear()`。
- 输出 WAV 临时文件供本地 faster-whisper 文件级接口复用。

建议接口：

```python
class RollingAudioBuffer:
    def __init__(self, sample_rate: int, sample_width: int, channels: int, max_seconds: float): ...
    def append(self, frame: bytes) -> None: ...
    def clear(self) -> None: ...
    def duration_seconds(self) -> float: ...
    def write_snapshot_wav(self, duration_seconds: float) -> Path | None: ...
```

设计约束：

- 内部按字节长度裁剪，不无限增长。
- `snapshot` 为空或过短时返回 `None`。
- 生成的临时文件必须由调用方最终删除。

### 4.6 VAD 采集扩展

文件：`src/siminterp/audio/stream_capture.py`

扩展 `VADStreamCapture`：

- 新增 `on_frame` 回调，每个 30ms frame 调用一次。
- 现有 `on_segment` 保持不变。
- 暂停时继续调用 `reset()`，并让上层清空 rolling buffer。

建议构造参数：

```python
on_frame: Optional[Callable[[bytes], None]] = None
```

调用顺序：

```text
read frame
  -> if paused: reset and continue
  -> on_frame(frame)
  -> detector.is_speech(frame)
  -> segmenter.process_frame(...)
  -> on_segment(final wav)
```

注意：

- `on_frame` 只用于准流式 partial，不影响原 final 切段。
- `on_frame` 异常必须被捕获并记录，不得打断采集线程。

### 4.7 Pipeline 准流式链路

文件：`src/siminterp/pipeline.py`

新增数据结构：

```text
PartialAudioItem
FinalAudioItem
TranscriptItem.status
TranscriptItem.segment_id
TranscriptItem.is_partial
```

建议保持队列简单：

```text
partial_audio_queue: Queue[Optional[Path]]
audio_queue: Queue[Optional[Path]]
transcription_queue: Queue[Optional[TranscriptItem]]
translation_queue: Queue[Optional[TranscriptItem]]
```

partial 策略：

- 只有一个活动 partial segment id，例如 `active_partial_id`。
- 每次 partial 到达后更新同一个活动字幕。
- partial 队列积压时丢弃旧项，只保留最新项。
- partial 识别失败只记录日志，不影响 final。

final 策略：

- VAD 输出完整 segment 后，优先进入 final 识别。
- final 到达后使用当前活动 partial id 或创建新 id。
- final 翻译完成后覆盖对应 partial。
- final 完成后清空 active partial id。
- 后续 ASR 纠错和翻译纠错只处理 final/revised 片段。

### 4.8 SegmentStore 状态扩展

文件：`src/siminterp/segments.py`

建议新增方法：

```text
add_partial(source_text, translated_text) -> Segment
upsert_partial(segment_id, source_text, translated_text) -> Segment
finalize(segment_id, source_text, translated_text) -> Segment
```

状态规则：

```text
partial -> final
partial -> revised
translated -> final
final -> 不再被普通翻译修正修改
final -> 可被 ASR correction 在最近窗口内改为 revised
revised -> final
```

注意：

- 如果 `segment_id` 不存在，`finalize()` 应创建新 segment，防止丢字幕。
- `mutable_recent()` 应默认排除 `partial`，除非调用方明确要求。
- ASR correction 不应处理 active partial。

### 4.9 SubtitleBuffer 状态扩展

文件：`src/siminterp/subtitles.py`

修改点：

- `append()` 和 `update()` 保持兼容。
- `render()` 增加状态前缀：
  - `partial`：可显示为无前缀或轻量标记。
  - `revised`：保留 `[修正]`。
  - `final`：正常显示。
- 不新增重复 partial 行，始终按 `segment_id` 更新。

建议规则：

```text
partial 文本为空：不显示
partial 翻译到达：更新活动行
final 翻译到达：覆盖活动行
revised 到达：覆盖原行并加修正标记
```

### 4.10 翻译和修正链路

文件：

- `src/siminterp/translation/openai_translator.py`
- `src/siminterp/asr_correction.py`
- `src/siminterp/correction.py`
- `src/siminterp/pipeline.py`

设计规则：

- partial 可以翻译，但必须可丢弃。
- partial 翻译只更新活动字幕，不进入长期上下文。
- final 翻译进入 `SegmentStore` 和 `previous_chunks`。
- ASR 原文纠错只处理 final/revised。
- 翻译修正不处理 partial。
- 如果 partial 翻译排队过慢，应丢弃旧 partial，避免字幕追旧内容。

### 4.11 ASR Provider 抽象

文件：`src/siminterp/transcription/providers.py`

当前 Provider 已支持文件级 `transcribe_file()`。

设计新增可选协议：

```python
class StreamingTranscriber(Protocol):
    def start_stream(self, callbacks: StreamingCallbacks) -> None: ...
    def push_audio(self, pcm_frame: bytes) -> None: ...
    def stop_stream(self) -> None: ...
```

事件结构：

```text
ASREvent
  segment_id
  text
  status: partial | final
  received_at
  asr_ms
```

本阶段落地顺序：

1. 先用本地 rolling buffer 实现准流式，不强制实现云端真流式。
2. Provider 协议先预留接口。
3. 云端真流式后续接入时只需实现 `StreamingTranscriber`。

### 4.12 GUI 设计

文件：`src/siminterp/gui.py`

设置页新增字段：

- ASR 预设。
- 启用准流式识别。
- 临时窗口时长。
- 临时刷新间隔。
- faster-whisper 内部 VAD。

主界面状态新增：

- ASR 模式：文件级 / 准流式 / 云端流式。
- 当前预设。
- partial 延迟。
- final 延迟。

字幕显示：

- partial 字幕显示为同一活动行。
- final 到达后替换 partial。
- revised 到达后替换 final，并保留 `[修正]` 标记。

UI 约束：

- 不在主界面堆设置项。
- 不在页面写大段解释文字。
- 设置页滚轮必须可用。
- 启动后设置控件应禁用，停止后恢复。

## 5. 线程和队列设计

推荐线程模型：

```text
VAD capture thread
  -> emits frames and final segments

partial scheduler thread
  -> every partial_update_interval_ms
  -> rolling_buffer.snapshot()
  -> partial_audio_queue latest-only

partial ASR worker
  -> transcribe latest partial wav
  -> transcription_queue(partial)

final ASR worker
  -> transcribe final wav
  -> transcription_queue(final)

translation worker
  -> translate partial/final
  -> update SubtitleBuffer
  -> final enters correction
```

队列策略：

- `partial_audio_queue` 最多保留 1 个待处理项。
- `audio_queue` 保留 final，不主动丢弃，除非停止或暂停。
- `translation_queue` 对 partial 和 final 区分优先级。
- 如果翻译队列满，优先丢 partial。

## 6. 状态机设计

字幕片段状态：

```text
none
  -> partial
  -> final
  -> revised
  -> final
```

异常状态处理：

- partial ASR 失败：忽略该次 partial。
- partial translation 失败：忽略该次 partial。
- final ASR 失败：记录错误，不生成字幕。
- final translation 失败：记录错误，保留原文日志。
- correction 失败：跳过修正，主流程继续。

## 7. 测试设计

新增或扩展测试：

```text
tests/test_rolling_buffer.py
tests/test_asr_presets.py
tests/test_streaming_pipeline.py
tests/test_subtitle_partial_final.py
tests/test_transcription_providers.py
```

重点测试：

- rolling buffer 按时长裁剪。
- snapshot 生成 WAV 后可读。
- partial 多次更新同一 segment，不追加重复行。
- final 覆盖 partial。
- revised 覆盖 final。
- 外层 VAD 模式下 faster-whisper 默认 `internal_vad=false`。
- ASR 预设能正确填充参数。
- 停止和暂停会清空 partial 队列。

## 8. 实现顺序

虽然本计划是一个阶段，但代码实现仍按以下顺序推进：

1. 配置、CLI、GUI 字段补齐。
2. ASR 预设模块。
3. faster-whisper 内部 VAD 开关。
4. rolling buffer。
5. VADStreamCapture 增加 `on_frame`。
6. Pipeline partial 队列和 scheduler。
7. SegmentStore 和 SubtitleBuffer 支持 partial/final。
8. translation worker 支持 partial/final 更新策略。
9. 指标和状态栏扩展。
10. 测试和 GUI 启动验证。

完成这些实现项后，才认为单阶段设计闭环落地。

## 9. 风险和处理

### 9.1 partial 识别拖慢系统

处理：

- partial 队列 latest-only。
- partial 更新间隔默认 1000ms。
- partial ASR 慢时自动跳过旧任务。

### 9.2 partial 翻译成本过高

处理：

- 可以先实现 partial 原文显示，后续再启用 partial 翻译。
- 或只在 final 前显示最近一次 partial 翻译。
- 翻译队列优先 final。

### 9.3 CPU 机器性能不足

处理：

- 默认均衡参数可根据机器降级到 realtime。
- GUI 允许关闭准流式，只保留 final 字幕。
- 指标显示队列积压和延迟。

### 9.4 云端流式接口差异

处理：

- 本阶段先抽象接口，不强制接入具体云端流式服务。
- 云端 Provider 必须独立配置 key、base url、model。
- 云端异常不影响本地 fallback。

## 10. 完成验收

设计落地后，必须满足：

- 设置页能配置 ASR 预设和准流式参数。
- 外层 VAD 模式默认不再开启 faster-whisper 内部 VAD。
- 开启准流式后，字幕区能看到 partial 更新。
- final 字幕覆盖 partial，不重复追加。
- revised 字幕仍能覆盖最近 final。
- 暂停会停止 partial 更新。
- 停止后麦克风释放、临时文件清理、队列关闭。
- 现有 27 个单元测试继续通过，并补充新增测试。
