# PR 分支合入 main 说明

更新时间：2026-06-07

本文档用于说明：为什么部分功能分支在 GitHub compare 页面显示 `There isn't anything to compare`。

结论：

```text
这些分支不是空分支。
对应功能已经通过 commit 合入 main。
因此旧分支再和 main 比较时，会显示 0 changed files。
```

当前 GitHub 分支列表中共有 11 个分支：10 个功能阶段分支，以及 1 个 PR 说明文档分支 `docs/pr-submission-description-record`。

## 1. 原因说明

GitHub compare 只展示：

```text
compare 分支有、但 base 分支没有的内容
```

当前项目的功能阶段分支已经被合入 `main`，所以当页面选择：

```text
base: main
compare: feat/xxx
```

GitHub 会认为 `main` 已包含该分支全部提交，于是显示没有差异。

这说明分支内容已经进入最终作品主分支，不代表分支没有开发内容。`docs/pr-submission-description-record` 是当前用于补充说明的文档分支，尚未作为功能阶段分支统计。

## 2. 分支与功能对应关系

| 分支 | Commit | 功能说明 | 状态 |
| --- | --- | --- | --- |
| `docs/pr-submission-description-record` | 当前文档提交 | 说明历史 PR/分支为何已融入 main | 说明文档分支，待合入 main |
| `feat/v1.1-subtitle-revision-visualization` | `a375f5f` | 字幕 partial/final/revised 状态与修正可视化 | 已合入 main |
| `feat/v1.2-scenario-presets-terminology` | `77d6ca9` | 场景预设与术语表 | 已合入 main |
| `feat/v1.3-audio-quality-monitor` | `91bfcae` | 音频质量、电平和输入状态监控 | 已合入 main |
| `feat/v1.4-session-export-recap` | `133d23d` | 会话导出与稳定性保护 | 已合入 main |
| `feat/v1.5-competition-showcase` | `8951d64` | 比赛展示工作流与实时指标 | 已合入 main |
| `feat/v1.6-gui-showcase-polish` | `fa1a891` | GUI 展示与字幕可读性优化 | 已合入 main |
| `feat/v1.7-voice-presentation` | `1039677` | 字幕/语音/字幕加语音呈现模式 | 已合入 main |
| `feat/v1.8-session-transcript-ui` | `6cef0e1` | 可滚动会话转写 UI | 已合入 main |
| `feat/v1.9-realtime-interpretation-v2` | `bf2105e`、`772094f` | 实时传译 V2 Pipeline 与 Demo 工作流 | 已合入 main |
| `feat/v1.10-realtime-interpretation` | `3243ee1` | partial 字幕快速模型与实时传译优化 | 已合入 main |

补充说明：`main` 还包含后续响应速度优化 commit `51420bf`，用于进一步改善实时听译区的原文和译文显示速度。

## 3. 各分支 PR 描述归档

### 3.1 `docs/pr-submission-description-record`

标题：`docs: add PR branch merge explanation`

功能描述：新增 PR 分支说明文档，用于解释历史功能分支为什么在 GitHub compare 页面显示没有差异，并说明这些分支的功能已经通过 commit 融入 `main`。该文档也作为 README 中的 PR 说明入口。

实现思路：使用 Markdown 表格记录分支、commit、功能阶段和合入状态，并补充统一说明文本，便于提交材料或 GitHub PR 描述引用。

测试方式：打开 README 中的 PR 说明链接，确认可以跳转到本文档；检查 `docs/` 目录只保留该说明文档；使用 `git log --oneline --decorate --graph --all` 对照分支和 commit 关系。

### 3.2 `feat/v1.1-subtitle-revision-visualization`

标题：`feat: visualize subtitle revision workflow`

功能描述：增加字幕修正可视化能力，让用户能区分临时字幕、稳定字幕和已修正字幕。修正发生时，字幕更新同一个片段，避免重复新增字幕行。

实现思路：在字幕缓冲区和 GUI 展示层中引入 partial、final、revised 状态，保留 segment 关联关系，并在修正记录区域展示修改前后的内容。

测试方式：运行 `.\.venv\Scripts\python.exe -m unittest discover -s tests`；在 GUI 中开始收音，观察 partial/final/revised 是否更新同一条字幕，并确认修正记录正常显示。

### 3.3 `feat/v1.2-scenario-presets-terminology`

标题：`feat: add scenario presets and terminology support`

功能描述：增加场景预设和术语表能力，使系统适配技术分享、国际会议、网课、极速和高精度等不同传译场景。用户可以通过术语表固定译法或保留专业词。

实现思路：新增场景预设配置，将不同场景映射到 VAD、ASR、翻译队列和修正窗口参数；术语表通过配置文件加载，并注入翻译与修正提示中。

测试方式：运行 `.\.venv\Scripts\python.exe -m unittest discover -s tests`；在 GUI 设置页切换场景预设，加载术语表并预览，验证 Docker Compose、Kubernetes、API 等术语能被保留或按固定译法处理。

### 3.4 `feat/v1.3-audio-quality-monitor`

标题：`feat: add audio quality monitor`

功能描述：增加音频质量监控，用于展示输入设备、电平、语音状态、噪声和削波风险，帮助用户判断当前音频是否适合实时识别。

实现思路：在音频采集链路中计算 RMS、dBFS、音量百分比、VAD 状态和质量提示，并通过 GUI 的输入音频面板实时展示。

测试方式：运行 `.\.venv\Scripts\python.exe -m unittest discover -s tests`；在 GUI 中点击“输入校准”，对着麦克风说话并观察音频电平、语音状态和质量建议是否刷新。

### 3.5 `feat/v1.4-session-export-recap`

标题：`feat: add session export and stability safeguards`

功能描述：增加会话导出能力，让实时传译结果可以在会后保存为中文、原文、双语记录、SRT 和 JSON 等格式，并保证导出过程不影响实时字幕主流程。

实现思路：基于会话片段快照生成稳定导出数据，由 exporter 模块渲染不同格式文件，并在 GUI 复盘页提供导出入口。

测试方式：运行 `.\.venv\Scripts\python.exe -m unittest discover -s tests`；完成一次短会话后进入“复盘”页点击“导出记录”，检查导出目录中是否生成对应文件。

### 3.6 `feat/v1.5-competition-showcase`

标题：`feat: add competition showcase workflow`

功能描述：增加比赛展示工作流，用于在 demo 中清晰展示音频输入、ASR、AI 翻译、字幕呈现、自动修正和实时指标。

实现思路：新增演示模式和比赛指标面板，汇总延迟、片段数、修正次数、术语命中、导出数和语音播报状态，让评审能快速看到完整链路。

测试方式：运行 `.\.venv\Scripts\python.exe -m unittest discover -s tests`；启动 GUI 后使用演示配置进行一次英文输入，观察实时指标、修正次数和字幕片段统计是否更新。

### 3.7 `feat/v1.6-gui-showcase-polish`

标题：`feat: polish showcase GUI and subtitle sizing`

功能描述：优化 GUI 展示效果和字幕可读性，使实时听译区、运行日志、修正记录和指标面板更适合实际使用和录制 demo。

实现思路：调整主界面布局、字幕字号、滚动区域和面板层级，突出实时字幕和修正记录，并减少运行日志对字幕正文的干扰。

测试方式：运行 `.\.venv\Scripts\python.exe -m unittest discover -s tests`；启动 GUI，检查不同窗口尺寸下字幕区、日志区、修正记录区和右侧指标面板是否显示正常。

### 3.8 `feat/v1.7-voice-presentation`

标题：`feat: add voice presentation workflow`

功能描述：增加语音呈现能力，使系统支持仅字幕、仅语音、字幕加语音三种模式。语音播报只处理稳定中文译文，不播报 partial 临时结果。

实现思路：新增 presentation coordinator 统一控制字幕和 TTS 行为，并在 pipeline 中维护 TTS 队列、去重、停止播报、清空队列和防串音提示。

测试方式：运行 `.\.venv\Scripts\python.exe -m unittest discover -s tests`；在 GUI 中切换“字幕+语音”模式，使用 TTS 试听并确认稳定译文可以播报，partial 不会进入播报队列。

### 3.9 `feat/v1.8-session-transcript-ui`

标题：`feat: add scrollable session transcript UI`

功能描述：增加可滚动会话转写 UI，让用户在实时传译过程中可以回看本次会话的历史原文和译文片段。

实现思路：在 GUI 中增加会话记录展示与滚动控制，结合会话片段存储展示历史内容，并避免用户回看时被实时字幕强制跳回底部。

测试方式：运行 `.\.venv\Scripts\python.exe -m unittest discover -s tests`；完成多段输入后滚动查看历史字幕，验证实时更新和手动回看互不干扰。

### 3.10 `feat/v1.9-realtime-interpretation-v2`

标题：`feat: add realtime interpretation v2 pipeline`

功能描述：升级实时传译 V2 主链路，把系统从普通字幕翻译工具升级为围绕事件、片段、增量翻译、自动修正和会话记忆设计的同声传译助手。

实现思路：新增事件模型、segment consolidator、incremental translator、revision coordinator、presentation coordinator 和 session memory，统一管理 ASR partial/final、翻译、修正、呈现和会话复盘。

测试方式：运行 `.\.venv\Scripts\python.exe -m unittest discover -s tests`；重点验证事件乱序、segment 合并、增量翻译、修正协调、会话记忆、导出和 GUI 实时链路。

### 3.11 `feat/v1.10-realtime-interpretation`

标题：`feat: improve realtime interpretation responsiveness`

功能描述：优化实时传译响应速度，让原文 partial 更早显示，临时中文翻译更快补齐，降低 demo 中“英文和中文出来慢”的体感问题。

实现思路：降低 fast/realtime 策略下的 partial ASR 窗口和刷新间隔，使用快速模型处理 partial 翻译，并让 UI 在翻译完成前先显示识别到的原文。

测试方式：运行 `.\.venv\Scripts\python.exe -m unittest discover -s tests`；使用 fast 场景和 realtime ASR 预设启动 GUI，观察实时听译区是否先显示原文，再补齐中文翻译，并检查 final/revised 不重复新增。

## 4. 提交时间线

| Commit | 时间 | 说明 |
| --- | --- | --- |
| `434b65e` | 2026-06-06 14:50:11 +0800 | 初始化 Windows 桌面同声传译工具 |
| `a375f5f` | 2026-06-06 15:34:56 +0800 | 字幕修正可视化 |
| `77d6ca9` | 2026-06-06 15:56:02 +0800 | 场景预设与术语表 |
| `91bfcae` | 2026-06-06 17:02:29 +0800 | 音频质量监控 |
| `133d23d` | 2026-06-06 19:39:55 +0800 | 会话导出与稳定性保护 |
| `8951d64` | 2026-06-06 20:51:22 +0800 | 比赛展示工作流 |
| `fa1a891` | 2026-06-06 21:12:38 +0800 | GUI 展示体验优化 |
| `1039677` | 2026-06-06 22:32:10 +0800 | 语音呈现工作流 |
| `6cef0e1` | 2026-06-07 00:16:59 +0800 | 会话转写 UI |
| `bf2105e` | 2026-06-07 12:35:18 +0800 | 实时传译 V2 Pipeline |
| `772094f` | 2026-06-07 18:19:18 +0800 | 实时传译 V2 Demo 工作流 |
| `3243ee1` | 2026-06-07 18:43:55 +0800 | partial 字幕快速模型 |
| `51420bf` | 2026-06-07 20:31:16 +0800 | 实时字幕响应速度优化 |

## 5. 可粘贴到 PR 描述的说明

```markdown
说明：该分支是项目阶段性功能分支。当前 `main` 已经包含该分支对应的 commit，因此 GitHub compare 页面可能显示 `There isn't anything to compare` 或 `0 changed files`。这表示该阶段变更已经融入 `main`，不表示该分支为空。当前共有 11 个分支，其中 10 个为功能阶段分支，`docs/pr-submission-description-record` 为本说明文档分支。具体分支、commit 和功能对应关系见 `docs/pr-submission-description-record.md`。
```

## 6. 查验方式

可通过以下命令查看 commit 是否已经进入 `main` 历史：

```powershell
git log --oneline --decorate --graph --all
```
