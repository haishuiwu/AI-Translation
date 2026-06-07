# AI 同声传译助手 V2 阶段执行计划

## 1. 计划定位

本执行计划基于 `docs/realtime-interpretation-v2-product-design.md` 制定，只负责把 V2 产品级设计拆成可实施、可测试、可回退的阶段任务。

本计划不修改 V2 设计目标，不新增比赛演示需求，不把功能堆叠作为优先目标。V2 的主线是让项目更符合真实实时传译：

- 低延迟：更早出现可用中文。
- 稳定：final 不被旧 partial 覆盖，字幕不重复刷屏。
- 可信：修正可解释、可锁定、可撤销。
- 抗现实环境：音频输入、网络、Provider、队列异常都有明确策略。
- 可评估：每次升级都能用指标证明没有回退。

## 2. 全局执行原则

### 2.1 PR 粒度

每个 PR 只做一件事。一个 V2 阶段可以拆成多个 PR，每个 PR 必须满足：

- 主分支可运行。
- 不破坏现有 GUI 启动方式。
- 不破坏 `python -m src.siminterp --gui`。
- 不破坏当前字幕主流程。
- 不删除 legacy / VAD / DashScope / faster-whisper 任一现有路径。
- 新能力默认尽量关闭或兼容旧行为，直到阶段验收完成。
- PR 描述必须包含功能描述、实现思路、测试方式。

### 2.2 兼容性

V2 不是推倒重来。所有阶段必须复用并逐步演进当前模块：

- `src/siminterp/pipeline.py`
- `src/siminterp/segments.py`
- `src/siminterp/subtitles.py`
- `src/siminterp/gui.py`
- `src/siminterp/transcription/providers.py`
- `src/siminterp/translation/openai_translator.py`
- `src/siminterp/audio/`
- `src/siminterp/tts/`

允许新增模块，但新增模块必须先以适配层方式接入，不直接大规模重写 GUI 和 pipeline。

### 2.3 验证要求

每个代码 PR 至少执行：

```powershell
.\.venv\Scripts\python.exe -B -m unittest discover -s tests
```

涉及 GUI、音频、TTS、Provider 的 PR 还需要补充手工验证记录：

- GUI 是否能启动。
- 开始、暂停、继续、停止是否可用。
- 字幕是否仍能更新。
- 停止后是否释放采集线程。
- 网络或模型异常是否有中文提示。

### 2.4 阶段完成定义

一个阶段完成不是指“代码合并”，而是同时满足：

- 阶段内所有子 PR 合并到 main。
- 文档同步更新。
- 单元测试通过。
- 关键路径手工验证通过。
- 已知风险记录到阶段结尾。
- 主分支保持可运行。

## 3. V2 阶段总览

```text
V2.0 事件协议和版本化片段
V2.1 音频前端和输入源升级
V2.2 增量翻译引擎
V2.3 修正协调器和可信修正
V2.4 语音传译调度和呈现层
V2.5 会话理解层
V2.6 质量评估和回归体系
```

推荐顺序不可随意调整。原因：

- V2.0 先解决事件、版本、稳定度，否则后续 partial、修正、语音都容易互相覆盖。
- V2.1 再解决输入质量，否则识别和翻译优化会被脏音频限制。
- V2.2 在稳定事件模型上做增量翻译。
- V2.3 在版本化片段上做可信修正。
- V2.4 在稳定译文和修正策略明确后做语音调度。
- V2.5 在会话数据结构稳定后做搜索、问答和导出。
- V2.6 最后沉淀为持续评估体系，也可以在前面阶段逐步打基础。

## 4. V2.0 事件协议和版本化片段

### 4.1 阶段目标

把当前分散在 pipeline、SegmentStore、SubtitleBuffer、GUI logger 中的 partial/final/revised 状态统一成明确事件协议，并给字幕片段增加版本控制，解决真实流式系统中最容易出现的问题：

- 旧 partial 覆盖新 final。
- final 到达后又被过期翻译覆盖。
- 修正记录不知道对应哪一版字幕。
- UI 无法判断某条字幕是否还会变化。

### 4.2 新增概念

新增事件类型：

```text
ASREvent
TranslationEvent
RevisionEvent
PresentationEvent
ProviderHealthEvent
```

Segment 新增字段：

```text
version
source_version
translation_version
stability
locked
start_ms
end_ms
provider
confidence
```

稳定度状态：

```text
unstable
stabilizing
stable
locked
```

### 4.3 V2.0-A 事件数据模型

目标：

新增事件模型，不改变现有运行路径。

建议涉及文件：

- 新增 `src/siminterp/events.py`
- 新增 `tests/test_events.py`
- 可少量改动 `src/siminterp/audio/metrics.py`

实施步骤：

1. 定义 `ASRStreamEvent`。
2. 定义 `TranslationStreamEvent`。
3. 定义 `RevisionStreamEvent`。
4. 定义 `PresentationStreamEvent`。
5. 定义事件状态枚举常量，先用字符串常量或 dataclass，避免引入重依赖。
6. 给事件增加 `created_at` 和 `received_at`。
7. 写事件构造、默认值和序列化测试。

验收标准：

- 新事件模型可独立导入。
- 不影响任何现有测试。
- 事件对象能表示 partial、final、revised。
- 事件对象能表达 stability、start_ms、end_ms、version。

推荐 PR：

```text
feat: add realtime event models
```

### 4.4 V2.0-B SegmentStore 版本化

目标：

让 `SegmentStore` 支持版本号和稳定度，为后续乱序事件保护做准备。

建议涉及文件：

- `src/siminterp/segments.py`
- `tests/test_segments.py`

实施步骤：

1. 给 `Segment` 增加 `version`，默认从 1 开始。
2. 给 `Segment` 增加 `stability`，默认 `unstable`。
3. 给 `Segment` 增加 `locked`，默认 `False`。
4. `upsert_partial()` 更新时递增版本。
5. `finalize()` 更新时递增版本并设置 `stabilizing` 或 `stable`。
6. `apply_revisions()` 更新时递增版本。
7. `snapshot()` 包含版本、稳定度和锁定状态。
8. 增加 `lock(segment_id)` 和 `unlock(segment_id)`。
9. 已 locked 片段拒绝自动修正。

测试重点：

- partial 多次更新版本递增。
- final 覆盖 partial 后版本递增。
- revision 后版本递增。
- locked 片段不被 `apply_revisions()` 改写。
- snapshot 包含新增字段。

验收标准：

- 现有修正逻辑不回退。
- 版本字段不会破坏导出。
- locked 默认不影响旧流程。

推荐 PR：

```text
feat: version segment store entries
```

### 4.5 V2.0-C 旧事件防覆盖

目标：

防止旧 partial 或旧翻译结果覆盖新 final。

建议涉及文件：

- `src/siminterp/pipeline.py`
- `src/siminterp/subtitles.py`
- `tests/test_pipeline_queue.py`
- `tests/test_subtitles.py`

实施步骤：

1. 为 `TranscriptItem` 增加 `version` 或事件序号。
2. partial 生成时记录当前 active segment version。
3. final 生成时使 active partial 进入更高版本。
4. translation worker 更新字幕前校验版本。
5. SubtitleBuffer update 增加可选 `version` 字段。
6. 如果事件版本低于当前字幕版本，丢弃该事件。
7. 增加日志或指标记录 `stale_event_dropped`。

测试重点：

- 旧 partial translation 不能覆盖 final translation。
- 旧 revised 不能覆盖 locked segment。
- 乱序队列事件不会造成重复字幕。

验收标准：

- 字幕稳定性提升。
- 队列慢时不出现“字幕倒退”。
- 所有现有 pipeline 测试通过。

推荐 PR：

```text
feat: prevent stale subtitle updates
```

### 4.6 V2.0-D GUI 稳定状态和锁定入口

目标：

让用户能看见字幕稳定状态，并能锁定关键字幕。

建议涉及文件：

- `src/siminterp/gui.py`
- `src/siminterp/subtitles.py`
- `tests/test_presentation_mode.py`
- `tests/test_subtitles.py`

实施步骤：

1. SubtitleEntry 增加 `stability` 和 `locked`。
2. 渲染时给 unstable / stable / revised / locked 不同 tag。
3. 在主界面当前字幕或译文稿增加锁定操作。
4. 被锁定字幕显示轻量标记，例如 `[已锁定]`。
5. 修正记录中标注“已锁定，跳过自动修正”。
6. 保持悬浮字幕窗轻量，不强制显示所有状态细节。

测试重点：

- locked 状态渲染。
- locked 不影响复制、清空、导出。
- voice_only 模式不打开字幕窗。

验收标准：

- 用户可以阻止某条字幕继续自动变化。
- 状态提示不造成字幕拥挤。
- GUI 启动验证通过。

推荐 PR：

```text
feat: show subtitle stability and locking
```

### 4.7 V2.0 阶段验收

必须满足：

- 事件模型存在。
- SegmentStore 支持版本化。
- 旧事件不能覆盖新字幕。
- 用户可锁定片段。
- 修正尊重 locked 状态。
- 单元测试通过。
- GUI 可启动。

## 5. V2.1 音频前端和输入源升级

### 5.1 阶段目标

把音频输入从“能采集”升级为“能判断、能校准、能推荐”。真实实时传译中，音频质量决定 ASR 上限，因此该阶段优先处理：

- 外放进麦克风导致混响和回声。
- 音量过低或削波。
- 背景噪声过高。
- 输入设备选择错误。
- TTS 输出被麦克风重新采集。

### 5.2 V2.1-A 输入源抽象

目标：

把设备枚举和输入源类型判断从 GUI/pyaudio 细节中抽出来。

建议涉及文件：

- 新增 `src/siminterp/input_sources.py`
- `src/siminterp/audio/devices.py`
- `tests/test_audio_metrics.py`
- 新增 `tests/test_input_sources.py`

实施步骤：

1. 定义 `InputSource` dataclass。
2. 字段包含设备 index、name、source_type、recommended、risk_level。
3. source_type 支持 microphone / virtual / system / loopback / unknown。
4. 将现有 `classify_input_source()` 迁移或包装到新模块。
5. 增加输入源推荐规则。
6. GUI 仍使用原设备列表，但底层可读取 InputSource。

验收标准：

- 当前设备枚举不回退。
- 可识别常见虚拟声卡和系统混音名称。
- 无设备时 GUI 给出清晰提示。

推荐 PR：

```text
feat: add input source abstraction
```

### 5.3 V2.1-B 音频前端指标升级

目标：

把音频质量从单帧指标升级为会话级判断。

建议涉及文件：

- 新增 `src/siminterp/audio/frontend.py`
- `src/siminterp/audio/metrics.py`
- `src/siminterp/audio/stream_capture.py`
- `src/siminterp/gui.py`
- `tests/test_audio_metrics.py`

实施步骤：

1. 定义 `AudioFrontendState`。
2. 聚合最近 3 到 10 秒音频指标。
3. 输出质量等级：good / low / high / clipping / noisy / silent / unstable。
4. 增加输入质量建议。
5. 在 VADStreamCapture 中持续更新前端状态。
6. GUI 显示当前输入质量、音量、噪声、建议。

测试重点：

- 连续低音量会进入 low。
- 连续削波会进入 clipping。
- 静音会进入 silent。
- 噪声场景会进入 noisy。

验收标准：

- 用户能判断当前音频是否适合 ASR。
- 不影响 VAD 切段。
- 不显著增加 CPU 占用。

推荐 PR：

```text
feat: add session audio frontend metrics
```

### 5.4 V2.1-C 输入校准流程

目标：

启动前先判断输入是否可用，减少用户开始后才发现没声音或音质差。

建议涉及文件：

- `src/siminterp/gui.py`
- `src/siminterp/audio/stream_capture.py`
- `tests/test_audio_metrics.py`

实施步骤：

1. 增加“输入校准”按钮或启动前校准步骤。
2. 采集 3 到 5 秒输入音频。
3. 显示音量是否合适、是否静音、是否削波。
4. 如果质量很差，允许用户继续，但明确提示风险。
5. 对虚拟声卡和系统混音给出不同建议。

验收标准：

- 无输入时提示明确。
- 音量过低时提示提高音量。
- 削波时提示降低音量。
- 校准失败不导致 GUI 崩溃。

推荐 PR：

```text
feat: add input calibration workflow
```

### 5.5 V2.1-D WASAPI loopback 可选输入

目标：

提供 Windows 系统播放音频直采能力，减少外放进麦克风导致的识别损失。

注意：

该子阶段允许先做技术验证 PR，再做产品接入 PR。若实现成本高，可以先落地为实验入口，不影响主流程。

建议涉及文件：

- 新增 `src/siminterp/audio/loopback.py`
- `src/siminterp/input_sources.py`
- `src/siminterp/gui.py`
- 新增 `tests/test_input_sources.py`

实施步骤：

1. 调研可用库和 Windows 环境限制。
2. 定义 loopback 输入接口，不直接耦合具体库。
3. 支持检测系统是否可用 loopback。
4. 可用时在输入设备列表中显示“系统播放音频”。
5. 不可用时隐藏或禁用，并说明原因。
6. loopback 采集输出统一为 16kHz mono PCM，复用 VAD 和 Provider 链路。

验收标准：

- 无 loopback 能力时不影响麦克风和虚拟声卡。
- loopback 可用时可以进入现有 ASR 链路。
- 停止后释放采集资源。

推荐 PR：

```text
feat: add optional wasapi loopback input
```

### 5.6 V2.1 阶段验收

必须满足：

- 输入源抽象存在。
- 音频质量能持续评估。
- 启动前可做输入校准。
- TTS 串音风险仍可提示。
- 现有 VAD 和 legacy 采集可用。
- 单元测试和 GUI 启动验证通过。

## 6. V2.2 增量翻译引擎

### 6.1 阶段目标

让项目从“ASR 出一段就翻一段”升级为“根据片段稳定度进行增量传译”。该阶段要解决：

- partial 翻译太慢或太贵。
- 长句必须等结束才有中文。
- 英语长句中文语序不自然。
- partial 进入上下文污染 final 翻译。
- 队列积压时字幕追旧内容。

### 6.2 V2.2-A IncrementalTranslator 接口

目标：

新增增量翻译策略接口，先不改变现有翻译结果。

建议涉及文件：

- 新增 `src/siminterp/translation/incremental.py`
- `src/siminterp/translation/openai_translator.py`
- 新增 `tests/test_incremental_translation.py`

实施步骤：

1. 定义 `IncrementalTranslationPolicy`。
2. 定义 `TranslationRequest`。
3. 定义 `TranslationDecision`。
4. 支持三种策略：fast / balanced / accurate。
5. 决策是否翻译 partial。
6. 决策 partial 翻译最大长度和频率。
7. 保持现有 translator 接口不变。

验收标准：

- 策略模块可独立测试。
- 旧翻译路径不变。
- fast 策略更少翻译 partial。
- accurate 策略允许更多上下文。

推荐 PR：

```text
feat: add incremental translation policy
```

### 6.3 V2.2-B partial 翻译调度

目标：

partial 中文更快出现，但不拖垮 final。

建议涉及文件：

- `src/siminterp/pipeline.py`
- `src/siminterp/translation/incremental.py`
- `tests/test_pipeline_queue.py`

实施步骤：

1. 为 partial translation 增加独立决策。
2. partial 队列仍 latest-only。
3. final 任务优先。
4. 如果 translation_queue 积压，丢弃旧 partial。
5. partial 翻译结果标记 `translation_partial`。
6. partial 翻译不进入 `previous_chunks`。

测试重点：

- partial 积压时只保留最新。
- final 不被 partial 阻塞。
- partial 不进入上下文。
- 停止时清理 pending partial。

验收标准：

- 首个中文 partial 更快出现。
- final 稳定字幕不回退。
- 队列积压有明确指标。

推荐 PR：

```text
feat: schedule partial translations safely
```

### 6.4 V2.2-C final 稳定翻译和跨片段上下文

目标：

提高 final 字幕自然度，减少逐段硬翻。

建议涉及文件：

- `src/siminterp/translation/incremental.py`
- `src/siminterp/pipeline.py`
- `src/siminterp/segments.py`
- `tests/test_translation_prompts.py`
- `tests/test_pipeline_queue.py`

实施步骤：

1. final 翻译时构建最近稳定上下文。
2. partial 上下文不参与 final。
3. 对短片段支持合并候选。
4. 对明显未完成句支持等待一个小窗口。
5. 场景预设控制等待窗口。
6. 翻译 prompt 明确当前是 final 稳定译文。

验收标准：

- final 使用稳定上下文。
- 不因等待窗口造成明显卡顿。
- 技术术语和场景风格仍生效。

推荐 PR：

```text
feat: improve final translation context
```

### 6.5 V2.2-D 自适应实时策略

目标：

根据 ASR、翻译和队列状态自动调整实时策略。

建议涉及文件：

- `src/siminterp/pipeline.py`
- `src/siminterp/audio/metrics.py`
- `src/siminterp/metrics.py`
- `tests/test_pipeline_queue.py`
- `tests/test_competition_metrics.py`

实施步骤：

1. 监控 translation_queue 长度。
2. 监控最近 translation_ms。
3. 监控 partial 丢弃次数。
4. 网络慢时降低 partial 翻译频率。
5. ASR 慢时降低 partial ASR 频率。
6. 状态栏显示当前策略：normal / degraded / recovering。

验收标准：

- 慢翻译不会导致字幕追旧内容。
- 降级后 final 仍优先。
- 恢复后 partial 自动恢复。

推荐 PR：

```text
feat: add adaptive realtime translation mode
```

### 6.6 V2.2 阶段验收

必须满足：

- 增量翻译策略存在。
- partial 翻译不会污染 final。
- final 使用稳定上下文。
- 队列积压可自适应降级。
- fast / balanced / accurate 三种策略有可测差异。

## 7. V2.3 修正协调器和可信修正

### 7.1 阶段目标

把当前 ASR 修正和译文修正统一为可信修正系统。真实传译中自动修正不能只“偷偷改”，还必须可理解、可控制、可回退。

### 7.2 V2.3-A RevisionCoordinator

目标：

新增统一修正调度器，先包装现有 `ASRCorrectionEngine` 和 `CorrectionEngine`。

建议涉及文件：

- 新增 `src/siminterp/revision_coordinator.py`
- `src/siminterp/asr_correction.py`
- `src/siminterp/correction.py`
- `src/siminterp/pipeline.py`
- 新增 `tests/test_revision_coordinator.py`

实施步骤：

1. 定义修正类型：source / translation / terminology / punctuation / merge_split。
2. 定义 `RevisionCandidate`。
3. 定义 `RevisionDecision`。
4. 统一调用 ASR 原文修正和译文修正。
5. 尊重 Segment locked 状态。
6. 修正窗口由场景策略控制。

验收标准：

- 现有 ASR 修正和译文修正仍可用。
- locked 片段跳过修正。
- 修正异常不影响主流程。

推荐 PR：

```text
feat: add trusted revision coordinator
```

### 7.3 V2.3-B 修正原因和结构化记录

目标：

让每次修正有原因，便于 UI 展示和会后追溯。

建议涉及文件：

- `src/siminterp/segments.py`
- `src/siminterp/translation/openai_translator.py`
- `src/siminterp/revision_coordinator.py`
- `tests/test_correction.py`
- `tests/test_asr_correction.py`

实施步骤：

1. RevisionRecord 增加 `reason`。
2. 修正 prompt 要求模型返回 reason。
3. 解析失败时 reason 为空，但不失败。
4. 会话 JSON 导出包含 reason。
5. GUI 修正记录可读取 reason。

验收标准：

- 修正记录包含类型和原因。
- 旧模型不返回 reason 时兼容。
- JSON 导出不破坏。

推荐 PR：

```text
feat: record revision reasons
```

### 7.4 V2.3-C 撤销和锁定

目标：

允许用户撤销最近一次修正，并锁定片段。

建议涉及文件：

- `src/siminterp/segments.py`
- `src/siminterp/gui.py`
- `src/siminterp/subtitles.py`
- `tests/test_segments.py`
- `tests/test_presentation_mode.py`

实施步骤：

1. SegmentStore 增加 `undo_latest_revision(segment_id)`。
2. 撤销后恢复 previous source/translation。
3. 撤销也递增版本。
4. GUI 修正记录增加撤销入口。
5. 锁定入口与 V2.0-D 复用。

验收标准：

- 最近修正可撤销。
- 撤销后字幕更新同一行。
- locked 片段不会被再次自动修改。

推荐 PR：

```text
feat: allow undoing latest revision
```

### 7.5 V2.3-D 大幅修正低打扰展示

目标：

修正必须可见，但不能打断用户阅读。

建议涉及文件：

- `src/siminterp/revision_diff.py`
- `src/siminterp/gui.py`
- `src/siminterp/subtitles.py`
- `tests/test_revision_diff.py`

实施步骤：

1. 复用或增强 inline diff。
2. 判断轻微修正和大幅修正。
3. 轻微修正只短暂标记。
4. 大幅修正在修正记录中更明显展示。
5. 主字幕不显示过多说明文字。

验收标准：

- 用户能知道字幕被改过。
- 主字幕仍然适合实时阅读。
- 修正记录能看到前后差异。

推荐 PR：

```text
feat: improve low-distraction revision display
```

### 7.6 V2.3 阶段验收

必须满足：

- 修正由统一 coordinator 调度。
- 修正有类型和原因。
- 用户可以锁定和撤销。
- 修正展示不干扰实时阅读。
- 修正失败不阻塞字幕。

## 8. V2.4 语音传译调度和呈现层

### 8.1 阶段目标

把语音播报从“把 final 文本交给 TTS”升级为真正适合传译的呈现系统。核心是：

- 不播 partial。
- 不无限落后。
- 不重复播。
- 修正播报有策略。
- 用户能停止和清空。
- 防止 TTS 声音被麦克风再次采集。

### 8.2 V2.4-A PresentationCoordinator

目标：

抽象字幕和语音呈现策略，减少 pipeline 直接控制 UI/TTS。

建议涉及文件：

- 新增 `src/siminterp/presentation.py`
- `src/siminterp/pipeline.py`
- `src/siminterp/subtitles.py`
- `tests/test_presentation_mode.py`

实施步骤：

1. 定义 `PresentationMode`。
2. 定义 `PresentationDecision`。
3. 决策是否显示字幕。
4. 决策是否进入 TTS。
5. 决策 revised 是否播报。
6. 保持现有 presentation_mode 配置兼容。

验收标准：

- subtitle_only 不创建 TTS worker。
- voice_only 不自动打开悬浮字幕窗。
- subtitle_voice 两者都可用。

推荐 PR：

```text
feat: add presentation coordinator
```

### 8.3 V2.4-B 字幕可读性策略

目标：

让字幕更适合真实观看，而不是只把文本堆到界面。

建议涉及文件：

- `src/siminterp/subtitles.py`
- `src/siminterp/subtitle_window.py`
- `src/siminterp/gui.py`
- `tests/test_subtitles.py`

实施步骤：

1. 控制单行长度。
2. 控制悬浮窗最近行数。
3. revised 标记短而清晰。
4. partial 样式弱化。
5. 支持稳定译文优先显示。
6. 主界面译文稿保留完整内容。

验收标准：

- 悬浮窗不显示过多内容。
- 主界面能回看完整译文。
- partial/final/revised 样式清晰。

推荐 PR：

```text
feat: improve subtitle readability policy
```

### 8.4 V2.4-C TTS 延迟缓冲和队列压缩

目标：

语音传译要跟得上，不长期播旧内容。

建议涉及文件：

- `src/siminterp/pipeline.py`
- `src/siminterp/tts/speech.py`
- `src/siminterp/presentation.py`
- `tests/test_pipeline_queue.py`

实施步骤：

1. 增加 TTS delay buffer 配置。
2. 只播稳定译文。
3. 同一 segment 去重。
4. 队列超过上限时压缩或丢弃过旧任务。
5. 可选语速跟随策略。
6. TTS 失败只更新健康状态，不影响字幕。

验收标准：

- partial 永不播报。
- 队列积压时不会长期播旧内容。
- 用户可清空队列。
- 失败不影响字幕。

推荐 PR：

```text
feat: add tts delay buffer and queue compaction
```

### 8.5 V2.4-D 防串音和输出安全

目标：

避免字幕+语音模式造成自己播出的中文被麦克风再次识别。

建议涉及文件：

- `src/siminterp/audio/devices.py`
- `src/siminterp/input_sources.py`
- `src/siminterp/gui.py`
- `tests/test_audio_metrics.py`

实施步骤：

1. 检测输入源类型。
2. 检测输出设备类型。
3. 普通麦克风 + 默认扬声器时强提示。
4. 虚拟声卡或系统输入时降低风险等级。
5. 用户可确认继续。
6. 仅字幕模式不提示串音。

验收标准：

- 高风险组合会提示。
- 低风险组合不打扰。
- 仅字幕模式不出现语音风险提示。

推荐 PR：

```text
feat: strengthen voice crosstalk safeguards
```

### 8.6 V2.4 阶段验收

必须满足：

- 呈现策略集中。
- 字幕可读性不回退。
- TTS 不播 partial。
- 语音队列不会无限落后。
- 串音风险提示准确。

## 9. V2.5 会话理解层

### 9.1 阶段目标

把一次实时传译会话变成可回看、可搜索、可提问的信息资产。该阶段不替代实时传译主线，只在稳定 session 数据基础上扩展。

### 9.2 V2.5-A SessionMemory

目标：

建立会话索引层，避免 GUI 直接从 SubtitleBuffer 拼数据。

建议涉及文件：

- 新增 `src/siminterp/session_memory.py`
- `src/siminterp/segments.py`
- `tests/test_segments.py`
- 新增 `tests/test_session_memory.py`

实施步骤：

1. 从 SessionSnapshot 构建内存索引。
2. 支持按 segment_id 查找。
3. 支持按时间查找。
4. 支持关键词搜索。
5. 支持状态过滤：final / revised / locked。

验收标准：

- 搜索只基于当前会话。
- 不影响实时字幕。
- 结束会话后可构建索引。

推荐 PR：

```text
feat: add session memory index
```

### 9.3 V2.5-B 书签和重要片段

目标：

允许用户标记重要字幕，服务学习和会议场景。

建议涉及文件：

- `src/siminterp/session_memory.py`
- `src/siminterp/segments.py`
- `src/siminterp/gui.py`
- `tests/test_session_memory.py`

实施步骤：

1. Segment 增加可选 bookmark 字段或独立 Bookmark 结构。
2. GUI 当前字幕和译文稿可添加书签。
3. 书签包含备注。
4. 导出包含书签。

验收标准：

- 可标记和取消标记。
- 书签不影响字幕更新。
- 导出包含书签信息。

推荐 PR：

```text
feat: add session bookmarks
```

### 9.4 V2.5-C 会话问答

目标：

用户可以基于当前会话提问，但回答不能脱离会话内容编造。

建议涉及文件：

- `src/siminterp/session_memory.py`
- `src/siminterp/translation/openai_translator.py`
- `src/siminterp/gui.py`
- 新增 `tests/test_session_qa.py`

实施步骤：

1. 从当前 SessionSnapshot 构建问答上下文。
2. Prompt 明确只能基于会话回答。
3. 无依据时回答“当前会话中没有明确提到”。
4. 回答中可引用相关 segment_id 或时间。
5. GUI 增加会话问答区域。

验收标准：

- 空会话不能问答。
- 问答不调用实时字幕路径。
- 回答基于会话记录。

推荐 PR：

```text
feat: add grounded session qa
```

### 9.5 V2.5-D Markdown 和 HTML 导出

目标：

让会话导出更适合阅读和分享。

建议涉及文件：

- `src/siminterp/exporters.py`
- `src/siminterp/session_memory.py`
- `tests/test_exporters.py`

实施步骤：

1. 增加 Markdown 导出。
2. 增加 HTML 导出。
3. HTML 包含时间轴、原文、译文、修正、术语和书签。
4. 保持 TXT / SRT / JSON 不变。

验收标准：

- 导出文件完整。
- 旧导出格式不回退。
- HTML 不需要外部资源即可打开。

推荐 PR：

```text
feat: export markdown and html session reports
```

### 9.6 V2.5 阶段验收

必须满足：

- 当前会话可搜索。
- 可添加书签。
- 可基于当前会话问答。
- Markdown / HTML 导出可用。
- 不影响实时传译主流程。

## 10. V2.6 质量评估和回归体系

### 10.1 阶段目标

建立可持续评估体系，避免后续升级只凭主观体验判断。

### 10.2 V2.6-A 指标模型

目标：

统一记录实时传译核心指标。

建议涉及文件：

- 新增 `src/siminterp/evaluation.py`
- `src/siminterp/metrics.py`
- `src/siminterp/audio/metrics.py`
- 新增 `tests/test_evaluation.py`

实施步骤：

1. 定义 `RealtimeMetricSample`。
2. 记录 partial latency。
3. 记录 final latency。
4. 记录 translation latency。
5. 记录 revision latency。
6. 记录字幕重复率。
7. 记录 stale event dropped count。
8. 增加 Average Lagging 近似计算。
9. 增加 Average Proportion 近似计算。

验收标准：

- 指标可独立计算。
- 空数据不会崩溃。
- 指标能被 GUI 或报告读取。

推荐 PR：

```text
feat: add realtime evaluation metrics
```

### 10.3 V2.6-B 验证素材和运行入口

目标：

建立固定测试素材入口，支持对比不同配置。

建议涉及文件：

- 新增 `tests/fixtures/` 或 `eval/`
- 新增 `src/siminterp/evaluation.py`
- 新增 `tests/test_evaluation.py`

实施步骤：

1. 定义验证素材清单格式。
2. 支持短文本素材。
3. 支持音频文件路径素材。
4. 支持期望术语。
5. 支持场景标签。
6. 不把大型音频提交到仓库，可用路径或说明占位。

验收标准：

- 评估入口能加载素材清单。
- 没有真实音频文件时给出跳过说明。
- 不影响 unittest 速度。

推荐 PR：

```text
feat: add evaluation fixture manifest
```

### 10.4 V2.6-C 回归报告

目标：

每轮评估能输出对比报告。

建议涉及文件：

- `src/siminterp/evaluation.py`
- `src/siminterp/exporters.py`
- 新增 `tests/test_evaluation.py`

实施步骤：

1. 输出 JSON 评估结果。
2. 输出 Markdown 评估摘要。
3. 报告包含配置、Provider、模型、场景、指标。
4. 支持多次评估结果对比。
5. 标记明显回退。

验收标准：

- 可以生成评估报告。
- 报告不包含 API Key。
- 指标缺失时不崩溃。

推荐 PR：

```text
feat: generate realtime evaluation reports
```

### 10.5 V2.6-D 长时间稳定性检查

目标：

验证真实运行稳定性。

建议涉及文件：

- `src/siminterp/pipeline.py`
- `src/siminterp/evaluation.py`
- `tests/test_pipeline_queue.py`

实施步骤：

1. 增加模拟长时间队列输入测试。
2. 验证 partial 丢弃策略。
3. 验证 final 不丢弃。
4. 验证停止信号能让线程退出。
5. 验证临时音频文件清理。

验收标准：

- 模拟长时间输入不会积压失控。
- stop 后线程能退出。
- final 任务优先级保持。

推荐 PR：

```text
test: add long-running pipeline stability checks
```

### 10.6 V2.6 阶段验收

必须满足：

- 有统一指标模型。
- 有评估素材清单。
- 有评估报告。
- 有长时间稳定性测试。
- 后续 PR 可以用这些指标判断是否回退。

## 11. 跨阶段配置项规划

以下配置建议分阶段加入，避免一次性污染设置页。

### V2.0 配置

```text
enable_segment_versioning
subtitle_show_stability
revision_respect_locked_segments
```

### V2.1 配置

```text
input_source_mode
audio_calibration_seconds
audio_quality_warning_enabled
enable_loopback_input
```

### V2.2 配置

```text
incremental_translation_policy
partial_translation_enabled
partial_translation_min_interval_ms
adaptive_realtime_enabled
```

### V2.3 配置

```text
revision_reason_enabled
revision_undo_enabled
revision_large_change_threshold
```

### V2.4 配置

```text
tts_delay_buffer_ms
tts_compaction_enabled
tts_adaptive_speed_enabled
voice_crosstalk_confirmation_required
```

### V2.5 配置

```text
session_search_enabled
session_qa_enabled
export_markdown_enabled
export_html_enabled
```

### V2.6 配置

```text
evaluation_manifest_path
evaluation_output_dir
evaluation_compare_baseline
```

## 12. 测试矩阵

每个阶段至少覆盖以下测试维度。

### 单元测试

- 事件模型构造和序列化。
- SegmentStore 版本和锁定。
- SubtitleBuffer 更新和旧事件丢弃。
- IncrementalTranslationPolicy 决策。
- RevisionCoordinator 结构化输出和异常处理。
- PresentationCoordinator 决策。
- SessionMemory 搜索和书签。
- Evaluation 指标计算。

### 集成测试

- partial -> final -> revised 同一 segment 更新。
- final 先到，旧 partial 后到时被丢弃。
- translation_queue 积压时 partial 被丢弃。
- locked 片段跳过自动修正。
- TTS 只处理 stable/final/revised。
- 导出包含新增字段但旧格式不破坏。

### GUI 手工验证

- GUI 启动。
- 输入设备选择。
- 开始、暂停、继续、停止。
- 字幕更新。
- 悬浮字幕窗。
- 设置页滚动。
- TTS 试听。
- 导出。

### 真实场景验证

- 英语技术分享。
- 英语网课。
- 国际会议发言。
- 外放进麦克风。
- 虚拟声卡输入。
- 网络波动。
- 翻译接口失败。
- ASR Provider 配置缺失。

## 13. 风险控制

### 13.1 事件模型改造风险

风险：

- Pipeline 改动范围扩大。
- 旧 callback 和 GUI logger 不兼容。

应对：

- 先新增事件模型，不接入。
- 再逐步适配 SegmentStore。
- 最后改 pipeline 更新路径。

### 13.2 增量翻译成本风险

风险：

- partial 翻译调用过多，增加延迟和费用。

应对：

- partial 翻译默认受策略控制。
- fast 模式减少 partial 翻译。
- 队列积压时自动降级。

### 13.3 自动修正打扰风险

风险：

- 字幕频繁跳动，用户不信任。

应对：

- 修正窗口限制最近片段。
- 增加 locked。
- 大幅修正进入记录区，不在主字幕堆说明。

### 13.4 音频输入复杂度风险

风险：

- WASAPI loopback 实现依赖 Windows 环境，可能增加不稳定。

应对：

- loopback 作为可选输入。
- 无能力时不影响现有输入。
- 先做接口和检测，再做正式接入。

### 13.5 GUI 复杂度风险

风险：

- 设置项过多，主界面拥挤。

应对：

- 主界面只放实时传译核心状态。
- 控制中心放高级设置。
- 会话回看和复盘独立工作区。

## 14. V2 最小可交付闭环

如果需要控制范围，V2 最小闭环建议只做到：

1. V2.0 事件协议和版本化片段。
2. V2.2 增量翻译策略。
3. V2.3 可信修正。
4. V2.6 基础评估指标。

这四项完成后，项目会明显区别于普通实时翻译器：

- 它知道哪些结果是临时的。
- 它不会让旧字幕覆盖新字幕。
- 它能控制修正和锁定。
- 它能证明实时性和稳定性。

V2.1、V2.4、V2.5 可以在最小闭环稳定后继续推进。

## 15. 推荐立即开始的 PR

第一优先级：

```text
feat: add realtime event models
```

原因：

- 改动小。
- 风险低。
- 为后续所有 V2 能力打地基。
- 可以独立测试。

第二优先级：

```text
feat: version segment store entries
```

原因：

- 直接解决旧 partial 覆盖 final 的核心风险。
- 为 locked、undo、可信修正做准备。

第三优先级：

```text
feat: prevent stale subtitle updates
```

原因：

- 用户能立刻感受到字幕更稳。
- 后续增量翻译和 TTS 都依赖这个能力。

完成这三个 PR 后，再进入 V2.2 增量翻译。
