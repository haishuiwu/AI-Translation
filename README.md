# AI 同声传译助手

Windows 桌面端 AI 同声传译工具。项目通过输入设备采集单向音频流，实时识别外语内容，并翻译为中文字幕展示。

当前主流程：

```text
输入设备音频
  -> VAD / 准流式 ASR
  -> 原文识别
  -> 中文翻译
  -> 字幕展示
  -> 最近字幕自动修正
```

## 功能

- Windows 桌面 GUI。
- 麦克风、虚拟声卡或系统混音输入。
- 本地 faster-whisper ASR。
- DashScope `qwen3-asr-flash-realtime` 实时 ASR。
- OpenAI 兼容翻译接口，例如阿里百炼 `qwen-plus`。
- 临时字幕、最终字幕和修正字幕。
- 技术分享、国际会议、网课、极速、高精度等场景预设。
- 术语表固定译法和保留词提示。
- 置顶字幕小窗。
- 开始、暂停、继续、停止。
- 音频质量、队列和延迟状态显示。

## 安装

建议使用项目内虚拟环境：

```powershell
cd D:\桌面\AI-Translation
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

如果没有虚拟环境：

```powershell
cd D:\桌面\AI-Translation
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

## 配置

在项目根目录创建 `.env`，或者在 GUI 的“设置 -> 高级配置 / 环境变量”中填写。

### 翻译模型

```env
OPENAI_API_KEY=你的翻译API Key
OPENAI_BASE_URL=https://dashscope.aliyuncs.com/compatible-mode/v1
OPENAI_TRANSLATION_MODEL=qwen-plus
```

### DashScope 实时 ASR

北京 / 中国内地默认配置：

```env
ASR_PROVIDER=dashscope_realtime
DASHSCOPE_ASR_API_KEY=你的百炼API Key
DASHSCOPE_ASR_MODEL=qwen3-asr-flash-realtime
DASHSCOPE_ASR_BASE_URL=wss://dashscope.aliyuncs.com/api-ws/v1/realtime
```

也可以使用本地 faster-whisper：

```env
ASR_PROVIDER=local_faster_whisper
```

`.env` 已被 `.gitignore` 忽略，不要把 API Key 提交到 Git。

### 场景预设

可在 GUI 设置页选择，也可以通过 `.env` 或 CLI 配置：

```env
SCENARIO_PRESET=technical
```

可选值：

- `technical`: 技术分享模式，保留技术术语和英文缩写。
- `conference`: 国际会议模式，中文表达更自然连贯。
- `course`: 网课模式，字幕稳定优先。
- `fast`: 极速模式，优先低延迟。
- `accurate`: 高精度模式，优先准确率和上下文一致性。

### 术语表

术语表文件支持两种格式：

```text
API=应用程序接口
Kubernetes=Kubernetes
React
Docker Compose=
```

- `源术语=固定译法`：要求翻译时按固定译法处理。
- `源术语` 或 `源术语=`：要求保留该词，不强行翻译。

可在 `.env` 中指定：

```env
DICTIONARY_PATH=terms.txt
```

## 运行

```powershell
cd D:\桌面\AI-Translation
.\.venv\Scripts\python.exe -m src.siminterp --gui --transcriber faster-whisper --whisper-device cpu --input-language en --target-language zh --audio-capture-mode vad
```

启动后进入“设置”页：

- 选择场景预设。
- 选择输入设备。
- 选择 `ASR Provider`。
- 设置输入语言和目标语言。
- 填写术语表文件，必要时加入术语并预览。
- 保存环境配置。
- 回到主界面点击“开始收音”。

## 推荐设置

本地 ASR：

- `ASR Provider`: `local_faster_whisper`
- `ASR 预设`: `balanced`
- `采集模式`: `vad`
- `内部 VAD`: 关闭
- `准流式识别`: 开启

DashScope 实时 ASR：

- `ASR Provider`: `dashscope_realtime`
- `云端ASR模型`: `qwen3-asr-flash-realtime`
- `云端ASR地址`: `wss://dashscope.aliyuncs.com/api-ws/v1/realtime`
- `采集模式`: `vad`

观看视频、会议或网课时，推荐使用虚拟音频设备或系统混音作为输入设备，效果通常优于外放声音再由物理麦克风采集。

## 测试

```powershell
cd D:\桌面\AI-Translation
.\.venv\Scripts\python.exe -m unittest discover -s tests
```

## 项目结构

```text
src/siminterp/        桌面端主程序
src/siminterp/audio/  音频采集、VAD、滚动缓冲和指标
src/siminterp/transcription/  ASR Provider
src/siminterp/translation/    翻译模块
tests/                单元测试
docs/                 设计方案和执行计划
```
