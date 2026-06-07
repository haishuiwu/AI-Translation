# AI 同声传译助手 V2 实现收口记录

更新时间：2026-06-07

## 已补齐的计划缺口

- `segment_consolidator.py` 已作为 `SegmentStore` 前置适配层接入 `pipeline.py`，负责 partial/final 合并、版本读取、旧事件判断和锁定保护。
- V2 第 11 节配置项已收口进 `AppConfig`，包括片段版本、字幕稳定标记、自适应实时策略、修正原因/撤销/大幅阈值、会话问答、Markdown/HTML 导出和评估路径。
- `export_session()` 支持按配置跳过 Markdown 或 HTML，同时默认保持 TXT/SRT/JSON/Markdown/HTML 全量导出。
- 会话问答、修正原因显示、字幕稳定标记和自适应实时策略均可通过配置关闭。
- 评估清单扩展到普通短句、技术术语句、会议/课程/噪声/虚拟输入音频占位。
- 新增轻量评估入口：`python -m src.siminterp --evaluation-report`，无需 OpenAI Key 即可加载素材清单并生成 JSON/Markdown 就绪度报告。

## 评估入口

默认：

```powershell
.\.venv\Scripts\python.exe -m src.siminterp --evaluation-report
```

自定义清单和输出目录：

```powershell
.\.venv\Scripts\python.exe -m src.siminterp --evaluation-report --evaluation-manifest tests\fixtures\evaluation_manifest.json --evaluation-output-dir eval\reports
```

音频 fixture 的大型文件不提交到仓库。缺失音频会在报告中记录跳过原因，不阻塞单元测试和本地回归。

## 仍需人工验证

- GUI 启动。
- 开始、暂停、继续、停止。
- 字幕更新和悬浮字幕窗。
- 输入校准和高风险串音确认。
- TTS 试听、停止当前播报、清空队列。
- 会话导出目录选择和 Markdown/HTML 文件打开。
- `--evaluation-report` 在真实 Windows 终端中的输出路径提示。

## 风险记录

- `revision_respect_locked_segments=False` 只在新增 consolidator 入口上放宽锁定保护；现有 `SegmentStore` 修正 API 仍默认尊重 locked，避免自动修正绕过用户锁定。
- `--no-segment-versioning` 仅用于兼容/诊断，会关闭 stale transcript 判断，不建议常规实时传译使用。
- 评估入口目前是 fixture readiness/report 入口，不替代真实 ASR/翻译质量跑分；真实音频回归仍需本地补充音频文件后执行。
