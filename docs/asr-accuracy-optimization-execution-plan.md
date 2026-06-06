# AI 同声传译助手精准识别优化执行计划

## 1. 计划定位

本计划基于 `docs/ai-simultaneous-interpretation-design.md` 和 `docs/ai-simultaneous-interpretation-execution-plan.md` 制定，目标是在不偏离当前 `AI-TRANSLATION` 项目架构的前提下，专项提升麦克风输入场景下的语音识别准确率和切句稳定性。

本计划只优化“外语音频 -> 原文识别 -> 中文字幕”的前半段识别链路。第一阶段仍然以字幕输出为主，不加入中文语音播报，不实现系统声卡内录，不扩展移动端。

## 2. 当前问题判断

当前识别不稳定主要来自以下因素：

- 当前运行常用 `tiny` 模型，速度快但识别准确率不足。
- 当前采集使用 `speech_recognition.listen_in_background` 按静音切段，容易漏掉句首、截断句尾或把多句话粘在一起。
- 视频、会议、网课声音如果经由外放再进入麦克风，会带来回声、混响和环境噪声。
- 当前 `faster-whisper` 虽然开启了转写阶段的 `vad_filter=True`，但这只能过滤进入模型后的非语音，不等同于稳定的实时音频分段。
- 当前项目还没有 ASR 原文纠错层，翻译修正只能缓解部分错误，无法系统性修复识别原文中的术语误听。

## 3. 执行原则

- 保持当前桌面 GUI 主流程：选择麦克风、开始收音、暂停、停止、显示中文字幕。
- 优先小步迭代，先做低成本高收益的模型和参数优化，再做采集架构替换。
- 所有阶段必须可运行、可验证、可回退。
- 不为了识别优化提前加入 TTS。
- 不把云端 ASR 作为默认依赖，云端 ASR 只作为本地优化后的可选增强。
- 每次修改必须给出验证结果，至少包含单元测试或手工测试记录。

## 4. 验收指标

后续每个阶段至少使用同一组测试素材对比：

- 10 条英语短句，覆盖日常表达、数字、专有名词。
- 10 条技术术语句，覆盖 Docker、Kubernetes、React、TypeScript、API、LLM、RAG 等词。
- 1 段 2-3 分钟英文技术分享或网课音频，通过电脑麦克风输入。

基础指标：

- 句首句尾丢失明显减少。
- 技术术语识别准确率提升。
- 普通短句从说完到字幕出现延迟保持在 2-5 秒。
- 暂停、继续、停止行为不受影响。
- 网络异常或模型异常不导致 GUI 卡死。

阶段目标指标：

- 阶段一完成后，短句识别应明显优于 `tiny` 基线。
- 阶段二完成后，常见技术术语误听应可通过提示词和术语表降低。
- 阶段三完成后，切句过短、过长、漏开头的问题应明显下降。
- 阶段四完成后，最近 1-3 句原文可被上下文纠正。
- 阶段五完成后，页面能辅助判断是输入音频问题还是模型问题。

## 5. 阶段一：模型档位和 Whisper 参数优化

### 5.1 目标

在不大改架构的前提下，快速提升识别准确率。

### 5.2 改动范围

允许改动：

- `src/siminterp/config.py`
- `src/siminterp/cli.py`
- `src/siminterp/gui.py`
- `src/siminterp/transcription/engines.py`
- 相关测试文件

不允许改动：

- 不替换麦克风采集架构。
- 不引入 TTS。
- 不改字幕修正主流程。

### 5.3 任务清单

- GUI 增加 Whisper 模型选择，不再只靠启动参数传入。
- 增加模型档位说明：
  - 快速：`tiny`
  - 基础：`base.en`
  - 平衡：`small`
  - 准确：`medium`
- 默认推荐从 `tiny` 调整为 `small` 或 `base.en`，根据本机性能选择。
- 增加 Whisper 参数配置：
  - `whisper_beam_size`
  - `whisper_best_of`
  - `whisper_temperature`
  - `whisper_condition_on_previous_text`
- `FasterWhisperTranscriber.transcribe_file()` 使用配置化参数，不再硬编码关键识别参数。
- 保持输入语言默认固定为 `en`，避免自动语言判断带来波动。

### 5.4 验收标准

- GUI 可以切换 Whisper 模型。
- CLI 和 GUI 配置保持一致。
- 使用 `small` 或 `base.en` 时，短句识别明显优于 `tiny`。
- 现有字幕、暂停、停止功能不回退。
- 单元测试通过。

## 6. 阶段二：术语提示词和识别上下文

### 6.1 目标

降低技术分享、会议、网课中专有名词和缩写被误听的问题。

### 6.2 改动范围

允许改动：

- `src/siminterp/transcription/engines.py`
- `src/siminterp/dictionary.py`
- `src/siminterp/config.py`
- `src/siminterp/gui.py`
- `src/siminterp/cli.py`

不允许改动：

- 不把术语修正硬编码进翻译模型。
- 不无限制扩展 prompt，避免拖慢识别。

### 6.3 任务清单

- 增加 ASR 初始提示词 `whisper_initial_prompt`。
- 从当前术语表中提取英文术语，拼接成轻量 ASR prompt。
- GUI 增加“主题/术语提示”输入区域或复用现有 `topic`。
- 识别时传入 prompt，提示常见技术词和场景。
- 给术语 prompt 设置长度上限，避免过长。

### 6.4 验收标准

- Docker、Kubernetes、React、TypeScript、OpenAI、Qwen 等词识别稳定性提升。
- 没有术语表时仍能正常识别。
- 术语表格式错误时有明确提示，不导致 GUI 崩溃。

## 7. 阶段三：VAD 切段优化

### 7.1 目标

解决当前静音阈值切段不稳定的问题，让句首、句尾和长句处理更可靠。

### 7.2 改动范围

允许新增：

- `src/siminterp/audio/vad.py`
- `src/siminterp/audio/stream_capture.py`
- `tests/test_vad_segmentation.py`

允许改动：

- `src/siminterp/pipeline.py`
- `src/siminterp/config.py`
- `src/siminterp/cli.py`
- `src/siminterp/gui.py`

不允许改动：

- 不删除现有 `speech_recognition` 方案，先作为兼容回退。
- 不默认启用需要复杂安装或明显不稳定的方案。

### 7.3 任务清单

- 增加 VAD 配置：
  - `vad_enabled`
  - `vad_engine`
  - `vad_aggressiveness`
  - `vad_pre_roll_ms`
  - `vad_end_silence_ms`
  - `min_segment_seconds`
  - `max_segment_seconds`
- 优先评估 `webrtcvad`，若 Windows 安装风险高，则保留为可选依赖。
- 增加前置缓存，默认保留句首 300ms。
- 静音结束阈值默认 600-800ms。
- 单段最长控制在 8-12 秒。
- 过短片段默认丢弃，减少误触发。
- 管线支持两种采集模式：
  - legacy：当前 `speech_recognition` 模式。
  - vad：新 VAD 流式切段模式。

### 7.4 验收标准

- legacy 模式仍可运行。
- VAD 模式下句首丢失明显减少。
- 连续演讲不会被切成大量碎片。
- 8-12 秒长句能被强制切段，不无限等待。
- 暂停时 VAD 采集不再继续产生新字幕。
- 停止后麦克风释放。

## 8. 阶段四：ASR 原文纠错层

### 8.1 目标

在翻译前增加原文纠错能力，根据最近上下文修正明显的识别错误。

### 8.2 改动范围

允许新增：

- `src/siminterp/asr_correction.py`

允许改动：

- `src/siminterp/pipeline.py`
- `src/siminterp/segments.py`
- `src/siminterp/correction.py`
- `src/siminterp/translation/openai_translator.py`
- `src/siminterp/gui.py`
- `src/siminterp/config.py`

不允许改动：

- 不把原文纠错做成无限历史重写。
- 不让自由文本直接更新 UI，必须结构化返回。
- 不让纠错失败阻塞主字幕流程。

### 8.3 任务清单

- 增加 `ASRCorrectionEngine`。
- 新增配置：
  - `asr_correction_enabled`
  - `asr_correction_window`
  - `asr_correction_max_revisions`
- 对最近 1-3 个未 final 片段进行原文修正。
- 修正结果使用 JSON 返回，字段至少包含：
  - `segment_id`
  - `source_text`
  - `changed`
- 原文修正后触发对应片段重新翻译。
- 字幕更新仍按 `segment_id` 回写，不追加重复字幕。

### 8.4 验收标准

- 常见同音误听可以被后续上下文修正。
- 修正不会导致字幕重复。
- 修正接口异常时主流程继续。
- 最近窗口之外的 final 片段不再被修改。

## 9. 阶段五：音频质量监控

### 9.1 目标

让用户能判断识别不准是输入音频问题、环境问题、切段问题还是模型问题。

### 9.2 改动范围

允许新增：

- `src/siminterp/audio/metrics.py`

允许改动：

- `src/siminterp/gui.py`
- `src/siminterp/pipeline.py`
- `src/siminterp/config.py`

### 9.3 任务清单

- 采集音量 RMS 或 dBFS 指标。
- 显示当前是否检测到人声。
- 显示当前音频片段时长。
- 显示 ASR 耗时、翻译耗时、总延迟。
- 显示队列长度。
- 给出状态提示：
  - 音量过低
  - 噪声偏高
  - 片段过短
  - 模型处理较慢

### 9.4 验收标准

- GUI 能显示基础音频状态。
- 说话时音量状态有明显变化。
- 暂停时状态停止产生新的识别任务。
- 用户可以据此调整麦克风、外放音量或模型档位。

## 10. 阶段六：可选云端 ASR Provider

### 10.1 目标

在本地识别优化完成后，提供高准确率云端 ASR 选项，作为本地 Whisper 的可选替代。

### 10.2 改动范围

允许新增：

- `src/siminterp/transcription/providers.py`
- 云端 ASR provider 模块

允许改动：

- `src/siminterp/transcription/engines.py`
- `src/siminterp/config.py`
- `src/siminterp/cli.py`
- `src/siminterp/gui.py`

不允许改动：

- 不把云端 ASR 设为唯一可用方案。
- 不复用翻译 API key 时静默失败，必须清晰提示配置缺失。

### 10.3 任务清单

- 抽象 ASR provider：
  - `local_faster_whisper`
  - `cloud_asr`
- 云端 ASR key、base URL、模型名与翻译配置分离。
- GUI 增加 ASR Provider 选择。
- 保留本地 Whisper 作为默认兜底。
- 云端调用失败时显示错误，不影响停止按钮。

### 10.4 验收标准

- 本地 ASR 和云端 ASR 可切换。
- 云端配置缺失时提示明确。
- 本地模式不受云端依赖影响。

## 11. 变更控制

后续精准识别相关修改必须遵守以下规则：

- 先判断需求属于本计划哪个阶段。
- 当前阶段完成前，不提前实现后续阶段的大功能。
- 涉及采集架构、ASR provider、纠错策略的变更必须更新本计划。
- 每次修改后必须验证：
  - GUI 可启动。
  - 开始、暂停、继续、停止可用。
  - 字幕可正常更新。
  - 测试集通过。
- 如果新增依赖需要联网安装，必须先说明用途和风险，再执行安装。

## 12. 推荐下一步

下一步优先执行阶段一：

1. 在配置、CLI、GUI 中加入 Whisper 模型档位。
2. 默认推荐使用 `small` 或 `base.en`，不再用 `tiny` 作为准确率测试基线。
3. 将 `FasterWhisperTranscriber` 的关键识别参数配置化。
4. 用同一组测试句对比 `tiny`、`base.en`、`small` 的准确率和延迟。

阶段一完成后，再进入阶段二的术语提示词优化。
