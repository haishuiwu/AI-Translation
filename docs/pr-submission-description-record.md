# PR 提交描述与合规说明归档

更新时间：2026-06-07

本文档用于归档本项目各阶段分支的 PR 描述草案、开发时间线和作品有效性说明。由于部分历史分支已经被合入 `main`，GitHub compare 页面可能显示 `There isn't anything to compare`。因此，本文档的定位是：

- 作为历史阶段和 PR 描述的补充说明。
- 作为提交作品时的证据材料之一。
- 作为后续补齐 GitHub PR 页面描述时的可复制模板。

本文档不能替代 GitHub PR 页面本身的描述。如果对应 PR 已存在，应优先在 GitHub PR 页面中补全描述，并在描述中引用本文档。

## 1. 对当前思路的分析

### 1.1 可行的部分

把每个分支的变更内容、测试方式、题目对应关系和原创说明集中写进文档，是有价值的。它可以解决以下问题：

- 评审可以看到每个阶段不是空泛提交，而是围绕题目要求逐步建设。
- 即使历史分支已经合入 `main`，也能说明每个阶段对应的功能边界。
- 可作为 PR 描述缺失时的补充材料。
- 可作为后续编辑 GitHub PR 描述的来源，避免 PR 描述空白或与代码严重不符。

### 1.2 不能解决的部分

本文档不能把没有发生过的 PR 变成真实 PR 记录，也不能替代 GitHub 平台上的 PR 时间线。如果比赛规则严格要求“开发周期内持续 PR 记录”，评审仍可能以 GitHub PR 记录为准。

因此不建议：

- 为已经没有 diff 的旧分支强行开空 PR。
- 修改 commit 时间戳。
- 用文档声称某个阶段已经通过 PR 合并，但 GitHub 上并不存在对应 PR。
- 用不真实的 PR 描述掩盖一次性导入代码的事实。

### 1.3 推荐处理方式

当前最稳妥的做法是：

1. 保留真实 commit 记录和分支记录。
2. 使用本文档补充说明每个阶段的开发目标、实际变更和测试方式。
3. 如果 GitHub 上已有 PR，进入对应 PR 页面补全描述。
4. 从现在开始，所有新增修改都走真实 PR 流程，不再直接推送 `main`。
5. 新建一个真实文档 PR，例如 `docs: add PR submission description record`，把本文档作为合规说明提交。

## 2. 当前提交时间线

以下时间来自本地 Git commit 记录，时区为 `+0800`。

| Commit | 时间 | 阶段 |
| --- | --- | --- |
| `434b65e` | 2026-06-06 14:50:11 | 初始化 Windows 桌面同声传译工具 |
| `a375f5f` | 2026-06-06 15:34:56 | 字幕修正可视化 |
| `77d6ca9` | 2026-06-06 15:56:02 | 场景预设与术语表 |
| `91bfcae` | 2026-06-06 17:02:29 | 音频质量监控 |
| `133d23d` | 2026-06-06 19:39:55 | 会话导出与稳定性保护 |
| `8951d64` | 2026-06-06 20:51:22 | 比赛展示工作流 |
| `fa1a891` | 2026-06-06 21:12:38 | GUI 展示体验优化 |
| `1039677` | 2026-06-06 22:32:10 | 语音呈现工作流 |
| `6cef0e1` | 2026-06-07 00:16:59 | 会话转写 UI |
| `bf2105e` | 2026-06-07 12:35:18 | 实时传译 V2 Pipeline |
| `772094f` | 2026-06-07 18:19:18 | 实时传译 V2 Demo 工作流 |
| `3243ee1` | 2026-06-07 18:43:55 | partial 字幕快速模型 |
| `51420bf` | 2026-06-07 20:31:16 | 实时字幕响应速度优化 |

## 3. 通用 PR 描述模板

后续每个 PR 应使用以下结构，避免描述空白或与实际代码变更不符。

```markdown
## 功能描述

本 PR 实现/完善了 ...

## 对应题目要求

- 实时将单向外语音频流翻译成中文。
- 以字幕或语音形式呈现。
- 支持自动纠正之前识别或翻译的错误。

## 主要变更

- ...
- ...
- ...

## 原创功能说明

本 PR 中的业务逻辑、GUI 编排、实时传译流程和项目文档由本人完成。第三方库仅作为基础依赖使用。

## 第三方依赖说明

本 PR 未新增第三方依赖。如新增依赖，已在 `requirements.txt` 和 README 中列明。

## 测试方式

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests
```

## 风险与回滚

- 风险：...
- 回滚：可 revert 本 PR 对应 commit。
```

## 4. 分支 PR 描述归档

### 4.1 `feat/v1.1-subtitle-revision-visualization`

对应 commit：`a375f5f`

建议 PR 标题：

```text
feat: visualize subtitle revision workflow
```

建议 PR 描述：

```markdown
## 功能描述

本 PR 增强实时字幕的修正可视化能力，使系统能够清楚展示 partial、final 和 revised 字幕状态。

## 对应题目要求

- 支持实时字幕呈现。
- 支持自动纠正之前识别或翻译的错误。
- 修正发生时，用户可以看到字幕被更新，而不是重复新增。

## 主要变更

- 增加字幕修正状态展示。
- 增加修正记录展示能力。
- 优化同一 segment 的 partial/final/revised 覆盖逻辑。
- 补充修正相关测试，验证修正不会产生重复字幕。

## 原创功能说明

字幕状态管理、修正记录展示和 segment 更新逻辑为本项目原创实现。

## 第三方依赖说明

本 PR 未新增第三方依赖。

## 测试方式

运行单元测试：

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests
```
```

### 4.2 `feat/v1.2-scenario-presets-terminology`

对应 commit：`77d6ca9`

建议 PR 标题：

```text
feat: add scenario presets and terminology support
```

建议 PR 描述：

```markdown
## 功能描述

本 PR 增加场景预设和术语表能力，使实时传译能够适配技术分享、国际会议、网课等不同使用场景。

## 对应题目要求

- 面向英语演讲、技术分享、国际会议和网课场景。
- 通过 AI 能力降低语言门槛。
- 对专业术语提供更稳定的翻译表现。

## 主要变更

- 增加场景预设配置。
- 支持技术分享、会议、网课等不同策略。
- 增加术语表加载和术语命中能力。
- 将术语信息接入翻译和修正提示。

## 原创功能说明

场景预设映射、术语表接入和项目内翻译策略编排为本项目原创实现。

## 第三方依赖说明

本 PR 未新增第三方依赖。

## 测试方式

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests
```
```

### 4.3 `feat/v1.3-audio-quality-monitor`

对应 commit：`91bfcae`

建议 PR 标题：

```text
feat: add audio quality monitor
```

建议 PR 描述：

```markdown
## 功能描述

本 PR 增加音频质量监控能力，用于展示麦克风或输入设备的音量、电平、静音、噪声和削波风险。

## 对应题目要求

- 系统需要接收单向音频流。
- 实时传译效果依赖稳定输入，本 PR 帮助用户判断当前音频是否适合识别。

## 主要变更

- 增加音频质量指标采集。
- 在 GUI 中展示输入电平、语音状态和输入建议。
- 为真实录制、网课和会议场景提供输入诊断能力。

## 原创功能说明

音频指标展示、GUI 状态编排和输入建议逻辑为本项目原创实现。

## 第三方依赖说明

本 PR 未新增第三方依赖。

## 测试方式

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests
```
```

### 4.4 `feat/v1.4-session-export-recap`

对应 commit：`133d23d`

建议 PR 标题：

```text
feat: add session export and stability safeguards
```

建议 PR 描述：

```markdown
## 功能描述

本 PR 增加会话导出和稳定性保护能力，让实时传译结果可以在会后保存、复盘和继续使用。

## 对应题目要求

- 帮助用户提升信息获取效率。
- 用户不只在实时阶段看懂内容，也可以在会后回看和整理。

## 主要变更

- 支持会话记录导出。
- 支持中文、原文、双语记录和字幕文件。
- 增加会话快照和稳定导出逻辑。
- 优化导出过程对实时链路的影响。

## 原创功能说明

会话快照、导出编排和项目内复盘数据结构为本项目原创实现。

## 第三方依赖说明

本 PR 未新增第三方依赖。

## 测试方式

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests
```
```

### 4.5 `feat/v1.6-competition-showcase`

对应 commit：`8951d64`

建议 PR 标题：

```text
feat: add competition showcase workflow
```

建议 PR 描述：

```markdown
## 功能描述

本 PR 增加比赛展示工作流，使项目能够在短时间 demo 中完整展示“音频输入 -> ASR -> 翻译 -> 字幕 -> 修正 -> 指标”的链路。

## 对应题目要求

- 实时、流畅地把外语音频翻译成中文。
- 以字幕形式呈现。
- 突出自动纠错能力。

## 主要变更

- 增加演示模式相关配置。
- 增加比赛指标展示。
- 优化主界面对实时链路状态的表达。
- 强化修正次数、术语命中和字幕片段统计。

## 原创功能说明

比赛展示工作流、指标汇总和 GUI 编排为本项目原创实现。

## 第三方依赖说明

本 PR 未新增第三方依赖。

## 测试方式

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests
```
```

### 4.6 `feat/gui-showcase-polish`

对应 commit：`fa1a891`

建议 PR 标题：

```text
feat: polish showcase GUI and subtitle sizing
```

建议 PR 描述：

```markdown
## 功能描述

本 PR 优化 GUI 展示效果和字幕显示体验，使实时听译区、日志、修正记录和指标面板更适合录制 demo 与现场展示。

## 对应题目要求

- 以字幕形式清晰呈现中文翻译。
- 帮助用户跟上外语音频节奏。

## 主要变更

- 优化主界面布局和字幕字号。
- 调整实时字幕区、运行日志区和修正记录区的视觉层级。
- 改善演示时的可读性和稳定性。

## 原创功能说明

GUI 布局、字幕展示和演示体验调优为本项目原创实现。

## 第三方依赖说明

本 PR 未新增第三方依赖。

## 测试方式

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests
```
```

### 4.7 `feat/v1.7-voice-presentation`

对应 commit：`1039677`

建议 PR 标题：

```text
feat: add v1.7 voice presentation workflow
```

建议 PR 描述：

```markdown
## 功能描述

本 PR 增加语音呈现工作流，使系统支持仅字幕、仅语音、字幕加语音三种呈现方式。

## 对应题目要求

- 题目要求翻译结果可以以字幕或语音形式呈现。
- 本 PR 补齐语音播报链路，并避免 partial 临时译文被播报。

## 主要变更

- 增加呈现模式配置。
- 增加稳定中文译文 TTS 播报能力。
- 增加语音队列、停止播报和清空队列能力。
- 增加防串音提示，降低语音输出再次被麦克风收音的风险。

## 原创功能说明

字幕/语音呈现策略、TTS 队列调度和防串音提示为本项目原创实现。TTS 底层能力使用第三方或云端 Provider。

## 第三方依赖说明

如使用 `edge-tts`、OpenAI TTS 或 Coqui TTS，应在 README 和 `requirements.txt` 中列明。

## 测试方式

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests
```
```

### 4.8 `feat/v1.8-session-transcript-ui`

对应 commit：`6cef0e1`

建议 PR 标题：

```text
feat: add scrollable session transcript UI
```

建议 PR 描述：

```markdown
## 功能描述

本 PR 增加可滚动的会话转写 UI，让用户可以在实时传译过程中回看本次会话的历史字幕和翻译片段。

## 对应题目要求

- 帮助用户提升信息获取效率。
- 对网课、会议和演讲场景提供可回看的双语信息流。

## 主要变更

- 增加会话转写展示区域。
- 支持历史片段滚动回看。
- 避免用户回看历史时被实时字幕强制打断。

## 原创功能说明

会话转写 UI、回看交互和项目内状态同步为本项目原创实现。

## 第三方依赖说明

本 PR 未新增第三方依赖。

## 测试方式

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests
```
```

### 4.9 `feat/realtime-interpretation-v2`

对应 commit：`bf2105e`、`772094f`、`3243ee1`、`51420bf`

建议 PR 标题：

```text
feat: add realtime interpretation v2 pipeline
```

建议 PR 描述：

```markdown
## 功能描述

本 PR 完成实时传译 V2 主链路升级，围绕真实同声传译体验重构事件、片段、增量翻译、修正、呈现和会话记忆能力。

## 对应题目要求

- 将单向外语音频流实时、流畅地翻译成中文。
- 以字幕或语音形式呈现。
- 支持自动纠正之前识别或翻译的错误。

## 主要变更

- 新增事件模型，用于区分 ASR、翻译、修正和呈现事件。
- 新增 segment consolidator，统一 partial/final/revised 的版本管理。
- 新增增量翻译策略，支持 partial 中文和 final 稳定中文。
- 新增 revision coordinator，统一调度 ASR 修正和译文修正。
- 新增 presentation coordinator，统一管理字幕、语音和字幕加语音模式。
- 新增 session memory，支持搜索、书签、问答和复盘。
- 新增评估入口和 fixture readiness 报告。
- 优化实时字幕响应速度，让原文 partial 先显示，中文翻译随后补齐。

## 原创功能说明

V2 Pipeline、事件协议、segment 合并、增量翻译策略、修正协调、呈现策略、会话记忆和 GUI 编排为本项目原创实现。外部模型和第三方库仅作为 ASR、翻译、TTS 或基础运行依赖使用。

## 第三方依赖说明

本阶段使用的第三方能力包括：

- DashScope realtime ASR，用于流式语音识别。
- OpenAI 兼容接口，用于调用翻译模型。
- faster-whisper，用于本地 ASR 或降级识别。
- edge-tts/OpenAI TTS/Coqui TTS，用于可选语音播报。
- tkinter 等 Python GUI/基础库能力。

相关依赖应在 `requirements.txt` 和 README 中列明。

## 测试方式

运行完整单元测试：

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests
```

最近验证结果：

```text
Ran 242 tests
OK
```

## 人工验证

- GUI 启动。
- 开始、暂停、继续、停止。
- 实时听译区显示英文原文和中文翻译。
- final/revised 更新同一个 segment，不重复新增。
- 运行日志不显示逐句原文和译文正文。
- 修正记录展示原文/译文修正。
- 字幕窗、锁定、书签、术语加入、导出和复盘功能可用。

## 风险与回滚

- 风险：实时体验依赖 ASR Provider、网络和音频输入质量。
- 风险：语音播报模式可能受到输出设备和串音影响。
- 回滚：可按 commit 粒度 revert 本阶段变更。
```

## 5. 作品有效性对照说明

### 5.1 符合议题方向

项目围绕“AI 同声传译助手”实现，核心链路为：

```text
单向音频输入 -> ASR 识别 -> AI 翻译 -> 字幕/语音呈现 -> 自动修正 -> 会后复盘
```

该链路与题目要求一致。

### 5.2 自主完成与第三方依赖

项目原创部分包括：

- 实时传译 Pipeline。
- GUI 产品界面。
- partial/final/revised 字幕状态管理。
- segment 版本管理和乱序保护。
- 自动修正记录与差异展示。
- 场景预设和术语表工作流。
- 会话导出、复盘和问答。
- 实时指标和演示工作流。

第三方库和外部服务仅作为基础能力或模型 Provider 使用，应在 README 和 `requirements.txt` 中列明。

### 5.3 关于历史 PR 描述缺失

如果历史 PR 描述为空或不完整，应优先在 GitHub PR 页面补齐。本文档提供每个阶段的描述草案，用于确保描述与实际代码变更一致。

如果某些分支已经被合入 `main`，导致无法再创建有 diff 的 PR，应避免创建空 PR。此时应将该分支作为历史阶段记录，并通过本文档说明对应 commit、功能边界和测试方式。

### 5.4 后续开发要求

后续所有修改应遵循：

1. 从 `main` 新建功能分支。
2. 每个分支只处理一个明确主题。
3. 打开 PR，并填写完整描述。
4. 运行测试并记录结果。
5. merge 后保留 PR 页面作为交付证据。

建议后续 PR：

- `docs: add originality and dependency statement`
- `docs: add demo recording guide`
- `test: add realtime latency regression coverage`
- `feat: tune realtime demo preset`
- `docs: add submission evidence index`

