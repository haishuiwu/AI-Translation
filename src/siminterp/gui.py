import tkinter as tk
from tkinter import ttk, scrolledtext, messagebox, filedialog, simpledialog
import threading
import os
import re
import time
from pathlib import Path
from typing import Callable, Optional

from openai import OpenAI
from dotenv import load_dotenv

from .config import AppConfig, PRESENTATION_MODES, normalize_presentation_mode
from .audio.devices import (
    AudioDevice,
    assess_crosstalk_risk,
    classify_input_source,
    classify_output_target,
    enumerate_devices,
    output_target_label,
    should_prompt_for_crosstalk,
    source_type_label,
)
from .audio.loopback import LOOPBACK_DEVICE_INDEX, LOOPBACK_SOURCE_NAME, detect_loopback_availability
from .audio.metrics import AudioMetrics, PipelineMetrics, build_audio_metrics, pcm16_rms, rms_to_dbfs
from .audio.frontend import AudioFrontendState
from .asr_presets import ASR_QUALITY_PRESETS, preset_values
from .demo import apply_realtime_demo_settings, apply_voice_demo_settings
from .pipeline import InterpretationPipeline
from .logging_utils import RichLogger
from .transcription.engines import create_transcriber
from .dictionary import (
    append_terminology_entry,
    build_asr_initial_prompt,
    load_terminology,
    terminology_source_terms,
)
from .exporters import export_session
from .languages import (
    INPUT_LANGUAGE_CODES,
    TARGET_LANGUAGE_CODES,
    language_label,
    language_selection_label,
    language_selection_labels,
    normalize_language_code,
)
from .metrics import CompetitionMetricsState
from .openai_models import TTS_MODELS, TRANSLATION_MODELS
from .presentation import PresentationCoordinator
from .revision_diff import REVISION_MAJOR, build_inline_diff, changed_text, strongest_revision_impact
from .scenario_presets import (
    SCENARIO_PRESET_LABELS,
    normalize_scenario_preset,
    scenario_label,
    scenario_values,
)
from .segments import SessionSnapshot
from .stability import ProviderHealth, friendly_error_message
from .subtitles import SubtitleBuffer
from .subtitle_window import SubtitleWindow
from .__main__ import build_translator, build_tts_engine

WHISPER_MODEL_OPTIONS = ("tiny", "base.en", "small", "medium")
ASR_PROVIDER_OPTIONS = ("local_faster_whisper", "cloud_openai", "dashscope_realtime")
TTS_PROVIDER_OPTIONS = ("openai", "edge-tts", "coqui")
TTS_VOICE_OPTIONS = (
    "alloy",
    "verse",
    "aria",
    "zh-CN-XiaoxiaoNeural",
    "zh-CN-YunxiNeural",
    "zh-CN-XiaoyiNeural",
    "zh-CN-YunjianNeural",
)
PRESENTATION_MODE_LABELS = {
    "subtitle_only": "仅字幕",
    "voice_only": "仅语音",
    "subtitle_voice": "字幕+语音",
}


class GuiLogger(RichLogger):
    def __init__(
        self,
        log_file,
        log_widget,
        subtitle_callback,
        revision_callback,
        terminology_callback,
        status_callback,
        audio_metrics_callback,
        pipeline_metrics_callback,
        subtitle_enabled_getter: Callable[[], bool] | None = None,
    ):
        super().__init__(log_file)
        self.log_widget = log_widget
        self.subtitle_callback = subtitle_callback
        self.revision_callback = revision_callback
        self.terminology_callback = terminology_callback
        self.status_callback = status_callback
        self.audio_metrics_callback = audio_metrics_callback
        self.pipeline_metrics_callback = pipeline_metrics_callback
        self.subtitle_enabled_getter = subtitle_enabled_getter or (lambda: True)
        self.last_transcript = ""

    def log_text(self, message: str) -> None:
        super().log_text(message)
        self._append_text(self.log_widget, message + "\n")

    def log_transcript(self, text: str) -> None:
        super().log_text(text)
        self.last_transcript = text
        self.status_callback("已识别原文，等待翻译...")

    def log_source(
        self,
        *,
        segment_id: str,
        source_text: str,
        status: str = "partial",
        version: int = 1,
        stability: str = "",
        locked: bool = False,
    ) -> None:
        source_text = str(source_text or "").strip()
        if not source_text:
            return
        self.last_transcript = source_text
        if self.subtitle_enabled_getter():
            self._emit_subtitle_callback(
                "update",
                segment_id,
                source_text,
                "",
                status,
                version,
                stability,
                locked,
            )
            if status == "partial":
                self.status_callback("正在识别原文")
            else:
                self.status_callback("已识别原文，等待翻译")
        elif status == "partial":
            self.status_callback("正在识别原文，仅语音模式不显示字幕")
        else:
            self.status_callback("已识别原文，仅语音模式不显示字幕")

    def log_translation(self, *args, **kwargs) -> None:
        translated = kwargs.get("translated_text")
        source_text = kwargs.get("source_text", self.last_transcript)
        segment_id = kwargs.get("segment_id", "")
        status = kwargs.get("status", "translated")
        version = max(1, int(kwargs.get("version", 1)))
        stability = str(kwargs.get("stability", "") or "")
        locked = bool(kwargs.get("locked", False))
        preview = bool(kwargs.get("preview", False))
        if translated is None and args:
            translated = args[0]
        translated = str(translated or "")
        if not preview:
            super().log_text(f"Translated: {translated}")
        action = "update" if status in {"partial", "final", "revised"} and segment_id else "append"
        if self.subtitle_enabled_getter():
            self._emit_subtitle_callback(action, segment_id, source_text, translated, status, version, stability, locked)
            if preview:
                self.status_callback("流式字幕更新中")
            elif status == "partial":
                self.status_callback("临时字幕已更新")
            elif status == "final":
                self.status_callback("最终字幕已更新")
            else:
                self.status_callback("中文字幕已更新")
        else:
            if preview:
                self.status_callback("流式译文已生成，仅语音模式不显示字幕")
            elif status == "partial":
                self.status_callback("临时译文已生成，仅语音模式不显示字幕")
            elif status == "final":
                self.status_callback("稳定译文已生成，等待语音播报")
            else:
                self.status_callback("译文已更新，等待语音播报")

    def log_revision(
        self,
        *,
        segment_id: str,
        source_text: str,
        translated_text: str,
        status: str,
        version: int = 1,
        stability: str = "",
        locked: bool = False,
        revision_type: str = "translation",
        previous_source_text: str = "",
        previous_translated_text: str = "",
        reason: str = "",
        revised_at: str = "",
    ) -> None:
        super().log_text(f"Revised: {translated_text}")
        if self.subtitle_enabled_getter():
            self._emit_subtitle_callback(
                "update",
                segment_id,
                source_text,
                translated_text,
                status,
                version,
                stability,
                locked,
            )
        self.revision_callback(
            {
                "segment_id": segment_id,
                "revision_type": revision_type,
                "previous_source_text": previous_source_text,
                "revised_source_text": source_text,
                "previous_translated_text": previous_translated_text,
                "revised_translated_text": translated_text,
                "reason": reason,
                "revised_at": revised_at,
                "locked": "true" if locked else "",
            }
        )
        self.status_callback("最近字幕已自动修正")

    def _emit_subtitle_callback(
        self,
        action: str,
        segment_id: str,
        source_text: str,
        translated_text: str,
        status: str,
        version: int,
        stability: str = "",
        locked: bool = False,
    ) -> None:
        try:
            self.subtitle_callback(
                action,
                segment_id,
                source_text,
                translated_text,
                status,
                version=version,
                stability=stability,
                locked=locked,
            )
        except TypeError:
            try:
                self.subtitle_callback(
                    action,
                    segment_id,
                    source_text,
                    translated_text,
                    status,
                    version=version,
                )
            except TypeError:
                self.subtitle_callback(action, segment_id, source_text, translated_text, status)

    def log_terminology_hits(
        self,
        *,
        segment_id: str,
        source_text: str,
        translated_text: str,
        status: str,
        hits: list[dict[str, str]],
    ) -> None:
        self.terminology_callback(
            {
                "segment_id": segment_id,
                "source_text": source_text,
                "translated_text": translated_text,
                "status": status,
                "hits": hits,
            }
        )
        terms = "、".join(hit.get("term", "") for hit in hits if hit.get("term"))
        if terms:
            self._append_text(self.log_widget, f"术语命中: {terms}\n")

    def log_queue_status(self, message: str) -> None:
        super().log_panel(message, "QUEUE", "yellow")
        self.status_callback("翻译队列积压，已丢弃过旧片段")
        self._append_text(self.log_widget, f"[QUEUE] {message}\n")

    def log_audio_metrics(self, metrics: AudioMetrics) -> None:
        self.audio_metrics_callback(metrics)

    def log_pipeline_metrics(self, metrics: PipelineMetrics) -> None:
        self.pipeline_metrics_callback(metrics)

    def log_provider_health(self, health: ProviderHealth) -> None:
        self.pipeline_metrics_callback(
            PipelineMetrics(
                stage="health",
                asr_status=health.message if health.name == "asr" else "",
                translation_status=health.message if health.name == "translation" else "",
                mic_status=health.message if health.name == "mic" else "",
                demo_status=health.message if health.name == "demo" else "",
                tts_status=health.message if health.name == "tts" else "",
            )
        )

    def log_panel(self, message: str, title: str, style: str) -> None:
        super().log_panel(message, title, style)
        if title == "ERROR":
            self.status_callback(f"错误：{friendly_error_message(message)}")
        elif title == "CORRECTION":
            self.status_callback("修正跳过，主字幕流程继续")
        elif title == "ASR":
            self.status_callback(message)
        elif title == "ACTION":
            self.status_callback(message)
        self._append_text(self.log_widget, f"[{title}] {message}\n")
    
    def _append_text(self, widget, text):
        def _update():
            current = widget.get("1.0", tk.END).strip()
            if current in {
                "运行日志将显示在这里...",
                "听到的内容和翻译将实时显示在这里...",
            }:
                widget.delete("1.0", tk.END)
            widget.insert(tk.END, text)
            widget.see(tk.END)
        widget.after(0, _update)

class SimInterpGUI:
    def __init__(self, root: tk.Tk, config: AppConfig):
        self.root = root
        self.root.title("AI 同声传译助手")
        self.root.geometry("1280x820")
        self.root.minsize(1080, 720)
        self.root.configure(bg="#f4f7fb")
        self.config = config
        self.pipeline: Optional[InterpretationPipeline] = None
        self.is_paused = False
        self.subtitle_font_size_var = tk.StringVar(value=str(self.config.subtitle_font_size))
        self.status_var = tk.StringVar(value="就绪")
        self.audio_level_var = tk.StringVar(value="音量：等待输入")
        self.audio_quality_var = tk.StringVar(value="质量：等待输入")
        self.audio_noise_var = tk.StringVar(value="噪声：等待采样")
        self.audio_recommendation_var = tk.StringVar(value="建议：让音量保持在 -45 到 -12 dBFS")
        self.audio_meter_var = tk.DoubleVar(value=0.0)
        self.input_device_state_var = tk.StringVar(value="设备：等待选择")
        self.speech_state_var = tk.StringVar(value="人声：等待检测")
        self.segment_state_var = tk.StringVar(value="片段：0.0s")
        self.latency_state_var = tk.StringVar(value="耗时：等待数据")
        self.queue_state_var = tk.StringVar(value="队列：音频 0 / 识别 0 / 翻译 0 / 策略 normal")
        self.asr_mode_var = tk.StringVar(value="ASR：等待启动")
        self.language_state_var = tk.StringVar(value=self._language_status_text())
        self.subtitle_language_var = tk.StringVar(value=self._subtitle_language_text())
        self.presentation_mode_var = tk.StringVar(value=self._presentation_selection_label(self.config.presentation_mode))
        self.presentation_state_var = tk.StringVar(value=self._presentation_status_text())
        self.tts_state_var = tk.StringVar(value="语音：关闭")
        self.voice_demo_state_var = tk.StringVar(value="语音演示：待命")
        self.competition_latency_var = tk.StringVar(value="实时延迟：首临时 -- / Final -- / 平均 --")
        self.competition_count_var = tk.StringVar(value="会话统计：修正 0 / 术语 0 / 导出 0 / 片段 0")
        self.subtitle_session_count_var = tk.StringVar(value="本次录音已翻译 0 条")
        self.asr_health_var = tk.StringVar(value="ASR：等待启动")
        self.translation_health_var = tk.StringVar(value="翻译：等待启动")
        self.mic_health_var = tk.StringVar(value="麦克风：等待启动")
        self.header_latency_var = tk.StringVar(value="延迟：等待数据")
        self.demo_health_var = tk.StringVar(
            value="演示：已启用" if getattr(self.config, "demo_mode", False) else "演示：未启用"
        )
        self.revision_summary_var = tk.StringVar(value="修正 0（原0/译0） · 术语 0")
        self.recap_status_var = tk.StringVar(value="复盘：等待会话")
        self.qa_status_var = tk.StringVar(value="问答：等待会话")
        self.session_question_var = tk.StringVar(value="")
        self.revision_records: list[dict[str, str]] = []
        self.terminology_hit_records: list[dict[str, object]] = []
        self.terminology_hit_total = 0
        self.terminology_hit_terms: list[str] = []
        self.competition_metrics = CompetitionMetricsState()
        self.subtitle_buffer = SubtitleBuffer(max_lines=self.config.subtitle_max_lines)
        self._subtitle_follow_latest = True
        self._rendering_subtitles = False
        self._subtitle_session_version = 0
        self._subtitle_render_signature: tuple[tuple[str, str], ...] | None = None
        self.session_snapshot: SessionSnapshot | None = None
        self._is_generating_recap = False
        self._is_answering_session_question = False
        self.subtitle_window = SubtitleWindow(
            root=self.root,
            buffer=self.subtitle_buffer,
            font_size=self.config.subtitle_font_size,
            always_on_top=self.config.subtitle_always_on_top,
            show_source=self.config.subtitle_bilingual,
            show_stability=bool(getattr(self.config, "subtitle_show_stability", True)),
        )
        
        self.input_devices, self.output_devices = enumerate_devices()
        self.loopback_availability = detect_loopback_availability()
        if bool(getattr(self.config, "enable_loopback_input", False)) and self.loopback_availability.available:
            self.input_devices.append(
                AudioDevice(
                    LOOPBACK_DEVICE_INDEX,
                    LOOPBACK_SOURCE_NAME,
                    self.loopback_availability.pcm_format.channels,
                    self.loopback_availability.pcm_format.sample_rate,
                    "loopback",
                )
            )
        self.input_device_state_var.set(self._device_status_text())
        self._is_testing_microphone = False
        self._is_testing_tts = False
        self._last_realtime_strategy = "normal"
        self._last_calibration_metrics: AudioMetrics | None = None
        self._configure_styles()

        header = tk.Frame(self.root, bg="#102a43", height=74, bd=0, highlightthickness=1, highlightbackground="#0b1f33")
        header.pack(fill="x")
        header.pack_propagate(False)
        tk.Label(
            header,
            text="AI 同声传译助手",
            bg="#102a43",
            fg="#f8fafc",
            font=("", 13, "bold"),
        ).pack(side=tk.LEFT, padx=(28, 22), pady=(18, 0), anchor="n")
        health_strip = tk.Frame(header, bg="#102a43")
        health_strip.pack(side=tk.LEFT, fill="x", expand=True, padx=(0, 16), pady=(16, 0), anchor="n")
        health_chips = (
            (self.mic_health_var, "#dcfce7", "#14532d"),
            (self.asr_health_var, "#dbeafe", "#1e3a8a"),
            (self.translation_health_var, "#ede9fe", "#4c1d95"),
            (self.header_latency_var, "#fef3c7", "#78350f"),
            (self.demo_health_var, "#ccfbf1", "#134e4a"),
            (self.revision_summary_var, "#ffedd5", "#7c2d12"),
        )
        for variable, chip_bg, chip_fg in health_chips:
            tk.Label(
                health_strip,
                textvariable=variable,
                bg=chip_bg,
                fg=chip_fg,
                font=("", 8, "bold"),
                padx=9,
                pady=5,
                anchor="w",
            ).pack(side=tk.LEFT, padx=(0, 8))

        # Setup Notebook (Tabs)
        self.notebook = ttk.Notebook(self.root)
        self.notebook.pack(expand=True, fill='both')
        
        self.main_tab = ttk.Frame(self.notebook, style="App.TFrame")
        self.settings_tab = ttk.Frame(self.notebook, style="App.TFrame")
        self.recap_tab = ttk.Frame(self.notebook, style="App.TFrame")
        
        self.notebook.add(self.main_tab, text='  主界面  ')
        self.notebook.add(self.settings_tab, text='  设置  ')
        self.notebook.add(self.recap_tab, text='  复盘  ')
        
        self._create_runtime_tab()
        self._create_settings_tab_v2()
        self._create_recap_tab()

    def _configure_styles(self):
        style = ttk.Style(self.root)
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass

        style.configure("App.TFrame", background="#f4f7fb")
        style.configure("Panel.TFrame", background="#fbfcf8")
        style.configure("Muted.TFrame", background="#f4faf7")
        style.configure("TLabel", background="#f4f7fb", foreground="#111827", font=("", 10))
        style.configure("Panel.TLabel", background="#fbfcf8", foreground="#111827", font=("", 10))
        style.configure("Title.TLabel", background="#f4f7fb", foreground="#111827", font=("", 18, "bold"))
        style.configure("Section.TLabel", background="#fbfcf8", foreground="#374151", font=("", 10, "bold"))
        style.configure("Muted.TLabel", background="#fbfcf8", foreground="#6b7280", font=("", 9))
        style.configure("Status.TLabel", background="#dcfce7", foreground="#14532d", font=("", 10))
        style.configure("TNotebook", background="#f4f7fb", borderwidth=0, tabmargins=(24, 4, 0, 0))
        style.configure(
            "TNotebook.Tab",
            padding=(18, 9),
            font=("", 10, "bold"),
            background="#dbe3ef",
            foreground="#334155",
            borderwidth=0,
        )
        style.map(
            "TNotebook.Tab",
            background=[("selected", "#dbeafe"), ("active", "#ede9fe")],
            foreground=[("selected", "#1e3a8a"), ("active", "#5b21b6")],
            padding=[("selected", (22, 12)), ("active", (20, 10)), ("!selected", (18, 9))],
            font=[("selected", ("", 11, "bold")), ("!selected", ("", 10, "bold"))],
        )
        style.configure("TCombobox", padding=4)
        style.configure("Horizontal.TProgressbar", troughcolor="#e2e8f0", background="#2563eb", bordercolor="#e2e8f0")
        style.configure("Primary.TButton", padding=(14, 8), font=("", 10, "bold"))
        style.configure("Secondary.TButton", padding=(12, 8), font=("", 10))

    def _create_runtime_tab(self):
        surface = tk.Frame(self.main_tab, bg="#f4f7fb")
        surface.pack(fill="both", expand=True)
        surface.grid_columnconfigure(0, weight=1)
        surface.grid_rowconfigure(1, weight=1)

        def panel(parent, title, accent="#2563eb"):
            frame = tk.Frame(parent, bg="#fbfcf8", bd=0, highlightthickness=1, highlightbackground="#dbe3ef")
            frame.grid_columnconfigure(0, weight=1)
            header = tk.Frame(frame, bg="#fbfcf8")
            header.grid(row=0, column=0, sticky="ew", padx=16, pady=(14, 8))
            header.grid_columnconfigure(1, weight=1)
            tk.Frame(header, bg=accent, width=4, height=22).grid(row=0, column=0, sticky="nsw")
            tk.Label(
                header,
                text=title,
                bg="#fbfcf8",
                fg="#0f172a",
                font=("", 11, "bold"),
                anchor="w",
            ).grid(row=0, column=1, sticky="w", padx=(8, 0))
            return frame, header

        def scrollable_panel(parent, title, accent="#2563eb"):
            frame, header = panel(parent, title, accent)
            frame.grid_rowconfigure(1, weight=1)
            viewport = tk.Frame(frame, bg="#fbfcf8")
            viewport.grid(row=1, column=0, sticky="nsew", padx=0, pady=(0, 10))
            viewport.grid_columnconfigure(0, weight=1)
            viewport.grid_rowconfigure(0, weight=1)
            canvas = tk.Canvas(viewport, bg="#fbfcf8", bd=0, highlightthickness=0)
            scrollbar = ttk.Scrollbar(viewport, orient="vertical", command=canvas.yview)
            body = tk.Frame(canvas, bg="#fbfcf8")
            window_id = canvas.create_window((0, 0), window=body, anchor="nw")

            def update_scrollbar_visibility():
                bbox = canvas.bbox("all")
                if not bbox:
                    scrollbar.grid_remove()
                    canvas.yview_moveto(0)
                    return
                content_height = bbox[3] - bbox[1]
                viewport_height = max(1, canvas.winfo_height())
                if content_height <= viewport_height + 2:
                    scrollbar.grid_remove()
                    canvas.yview_moveto(0)
                else:
                    scrollbar.grid(row=0, column=1, sticky="ns", padx=(0, 6))

            def update_scroll_region(_event=None):
                canvas.configure(scrollregion=canvas.bbox("all"))
                canvas.after_idle(update_scrollbar_visibility)

            def update_body_width(event):
                canvas.itemconfigure(window_id, width=event.width)
                canvas.after_idle(update_scrollbar_visibility)

            body.bind("<Configure>", update_scroll_region)
            canvas.bind("<Configure>", update_body_width)
            canvas.configure(yscrollcommand=scrollbar.set)
            canvas.grid(row=0, column=0, sticky="nsew")
            scrollbar.grid(row=0, column=1, sticky="ns", padx=(0, 6))
            scrollbar.grid_remove()

            def bind_scroll_tree(widget):
                self._bind_module_scroll(widget, canvas)
                for child in widget.winfo_children():
                    bind_scroll_tree(child)

            self._bind_module_scroll(canvas, canvas)
            return frame, header, body, bind_scroll_tree

        def flat_button(parent, text, command, *, fg="#334155", active="#e2e8f0"):
            return tk.Button(
                parent,
                text=text,
                command=command,
                bg="#fbfcf8",
                fg=fg,
                activebackground=active,
                activeforeground=fg,
                relief="flat",
                padx=10,
                pady=4,
                font=("", 9, "bold"),
            )

        def status_row(parent, variable, row, *, fg="#475569", wrap=310, columnspan=1):
            tk.Label(
                parent,
                textvariable=variable,
                bg="#fbfcf8",
                fg=fg,
                font=("", 8),
                anchor="w",
                justify="left",
                wraplength=wrap,
            ).grid(row=row, column=0, columnspan=columnspan, sticky="ew", padx=16, pady=1)

        flow = tk.Frame(surface, bg="#102a43", height=92, bd=0, highlightthickness=1, highlightbackground="#0b1f33")
        flow.grid(row=0, column=0, sticky="ew")
        flow.grid_propagate(False)
        flow.grid_columnconfigure(0, weight=1)
        flow.grid_columnconfigure(2, weight=1)
        flow.grid_columnconfigure(4, weight=1)
        flow.grid_columnconfigure(6, weight=1)
        flow.grid_columnconfigure(8, weight=1)
        flow_items = (
            ("麦克风输入", self.mic_health_var, "#16a34a"),
            ("ASR识别", self.asr_health_var, "#2563eb"),
            ("AI翻译", self.translation_health_var, "#7c3aed"),
            ("字幕呈现", self.presentation_state_var, "#f59e0b"),
            ("中文语音", self.voice_demo_state_var, "#a855f7"),
        )
        for index, (label, variable, accent) in enumerate(flow_items):
            column = index * 2
            node = tk.Frame(flow, bg="#102a43")
            node.grid(row=0, column=column, sticky="ew", padx=(22 if index == 0 else 8, 8), pady=13)
            tk.Label(node, text=label, bg="#102a43", fg="#e2e8f0", font=("", 9, "bold")).pack(anchor="w")
            tk.Label(
                node,
                textvariable=variable,
                bg="#102a43",
                fg=accent,
                font=("", 8, "bold"),
                anchor="w",
                justify="left",
                wraplength=190,
            ).pack(anchor="w", pady=(5, 0))
            if index < len(flow_items) - 1:
                tk.Label(flow, text=">", bg="#102a43", fg="#64748b", font=("", 14, "bold")).grid(
                    row=0, column=column + 1, sticky="nsew", pady=30
                )

        main = tk.Frame(surface, bg="#f4f7fb")
        main.grid(row=1, column=0, sticky="nsew", padx=18, pady=16)
        main.grid_columnconfigure(0, weight=5)
        main.grid_columnconfigure(1, weight=2, minsize=360)
        main.grid_rowconfigure(0, weight=1)

        left = tk.Frame(main, bg="#f4f7fb")
        left.grid(row=0, column=0, sticky="nsew", padx=(0, 14))
        left.grid_columnconfigure(0, weight=1)
        left.grid_rowconfigure(0, weight=0, minsize=280)
        left.grid_rowconfigure(1, weight=1, minsize=180)

        subtitle_card, subtitle_header = panel(left, "中文字幕", "#2563eb")
        subtitle_card.grid(row=0, column=0, sticky="nsew", pady=(0, 14))
        subtitle_card.configure(height=280)
        subtitle_card.grid_propagate(False)
        subtitle_card.grid_rowconfigure(1, weight=1)
        tk.Label(
            subtitle_header,
            textvariable=self.subtitle_language_var,
            bg="#dbeafe",
            fg="#1e3a8a",
            font=("", 8, "bold"),
            padx=8,
            pady=4,
        ).grid(row=0, column=2, sticky="e", padx=(8, 4))
        flat_button(subtitle_header, "回到最新", self.scroll_subtitles_to_latest, active="#dbeafe").grid(
            row=0, column=3, sticky="e", padx=(4, 0)
        )
        flat_button(subtitle_header, "锁定", self.lock_latest_subtitle, fg="#92400e", active="#fef3c7").grid(
            row=0, column=4, sticky="e", padx=(4, 0)
        )
        flat_button(subtitle_header, "解锁", self.unlock_latest_subtitle, fg="#92400e", active="#fef3c7").grid(
            row=0, column=5, sticky="e", padx=(4, 0)
        )
        flat_button(subtitle_header, "书签", self.bookmark_latest_subtitle, fg="#7c2d12", active="#ffedd5").grid(
            row=0, column=6, sticky="e", padx=(4, 0)
        )
        flat_button(subtitle_header, "取消书签", self.clear_latest_bookmark, fg="#7c2d12", active="#ffedd5").grid(
            row=0, column=7, sticky="e", padx=(4, 0)
        )
        flat_button(subtitle_header, "复制", self.copy_subtitles, active="#dbeafe").grid(
            row=0, column=8, sticky="e", padx=(4, 0)
        )
        flat_button(subtitle_header, "加入术语", self.add_current_subtitle_term, fg="#0f766e", active="#ccfbf1").grid(
            row=0, column=9, sticky="e", padx=(4, 0)
        )
        self.subtitle_area = scrolledtext.ScrolledText(
            subtitle_card,
            wrap="word",
            relief="flat",
            borderwidth=0,
            font=("", self.config.subtitle_font_size),
            bg="#0f172a",
            fg="#f8fafc",
            insertbackground="#f8fafc",
            padx=26,
            pady=22,
        )
        self.subtitle_area.grid(row=1, column=0, sticky="nsew", padx=16, pady=(0, 16))
        self.subtitle_area.tag_configure("placeholder", foreground="#94a3b8")
        self.subtitle_area.tag_configure("subtitle_source", foreground="#9fb3c8", font=("", max(7, self.config.subtitle_font_size - 2)))
        self.subtitle_area.tag_configure("subtitle_partial", foreground="#94a3b8")
        self.subtitle_area.tag_configure("subtitle_unstable", foreground="#94a3b8")
        self.subtitle_area.tag_configure("subtitle_final", foreground="#f8fafc")
        self.subtitle_area.tag_configure("subtitle_translated", foreground="#f8fafc")
        self.subtitle_area.tag_configure("subtitle_stable", foreground="#dcfce7")
        self.subtitle_area.tag_configure("subtitle_revised", foreground="#fde68a", background="#7c2d12")
        self.subtitle_area.tag_configure("subtitle_locked", foreground="#fef3c7", background="#713f12")
        self.subtitle_area.tag_configure("subtitle_bookmark", foreground="#fed7aa", background="#7c2d12")
        self.subtitle_area.insert(tk.END, "听到的内容和翻译将实时显示在这里...", "placeholder")
        self.subtitle_area.bind("<MouseWheel>", self._on_subtitle_mousewheel, add="+")
        self.subtitle_area.bind("<Button-4>", self._on_subtitle_mousewheel, add="+")
        self.subtitle_area.bind("<Button-5>", self._on_subtitle_mousewheel, add="+")

        detail = tk.Frame(left, bg="#f4f7fb")
        detail.grid(row=1, column=0, sticky="nsew")
        detail.grid_columnconfigure(0, weight=3)
        detail.grid_columnconfigure(1, weight=2)
        detail.grid_rowconfigure(0, weight=1)

        def update_left_region_heights(event):
            total_height = max(0, int(event.height))
            gap = 14
            min_subtitle = 300
            max_subtitle = 430
            min_detail = 220
            preferred = int(total_height * 0.62)
            max_allowed = max(200, total_height - gap - min_detail)
            subtitle_height = max(min_subtitle, min(max_subtitle, preferred, max_allowed))
            if total_height < subtitle_height + gap + min_detail:
                subtitle_height = max(240, total_height - gap - min_detail)
            detail_height = max(200, total_height - gap - subtitle_height)
            subtitle_card.configure(height=subtitle_height)
            left.grid_rowconfigure(0, weight=0, minsize=subtitle_height)
            left.grid_rowconfigure(1, weight=1, minsize=detail_height)

        left.bind("<Configure>", update_left_region_heights, add="+")

        log_card, log_header = panel(detail, "运行日志", "#2563eb")
        log_card.grid(row=0, column=0, sticky="nsew", padx=(0, 7))
        log_card.grid_rowconfigure(1, weight=1)
        flat_button(log_header, "清空", self.clear_logs, active="#dbeafe").grid(row=0, column=2, sticky="e")
        flat_button(log_header, "复制", self.copy_logs, active="#dbeafe").grid(row=0, column=3, sticky="e", padx=(4, 0))
        self.log_area = scrolledtext.ScrolledText(
            log_card,
            wrap="word",
            relief="flat",
            borderwidth=0,
            font=("", 10),
            bg="#eef6ff",
            fg="#1e3a5f",
            insertbackground="#334155",
            padx=14,
            pady=12,
        )
        self.log_area.grid(row=1, column=0, sticky="nsew", padx=16, pady=(0, 16))
        self.log_area.tag_configure("placeholder", foreground="#94a3b8")
        self.log_area.insert(tk.END, "运行日志将显示在这里...", "placeholder")

        revision_card, revision_header = panel(detail, "修正记录", "#f59e0b")
        revision_card.grid(row=0, column=1, sticky="nsew", padx=(7, 0))
        revision_card.grid_rowconfigure(1, weight=1)
        flat_button(revision_header, "清空", self.clear_revisions, active="#ffedd5").grid(row=0, column=2, sticky="e")
        flat_button(revision_header, "复制", self.copy_revisions, active="#ffedd5").grid(row=0, column=3, sticky="e", padx=(4, 0))
        flat_button(revision_header, "加入术语", self.add_current_revision_term, fg="#0f766e", active="#ccfbf1").grid(
            row=0, column=4, sticky="e", padx=(4, 0)
        )
        self.revision_area = scrolledtext.ScrolledText(
            revision_card,
            wrap="word",
            relief="flat",
            borderwidth=0,
            font=("", 10),
            bg="#fff7ed",
            fg="#431407",
            insertbackground="#431407",
            padx=14,
            pady=12,
        )
        self.revision_area.grid(row=1, column=0, sticky="nsew", padx=16, pady=(0, 16))
        self.revision_area.tag_configure("placeholder", foreground="#c2410c")
        self.revision_area.tag_configure("revision_title", foreground="#9a3412", font=("", 10, "bold"))
        self.revision_area.tag_configure("revision_before", foreground="#7c2d12")
        self.revision_area.tag_configure("revision_after", foreground="#14532d")
        self.revision_area.tag_configure("revision_diff_before", foreground="#991b1b", background="#fed7aa")
        self.revision_area.tag_configure("revision_diff_after", foreground="#14532d", background="#bbf7d0")
        self.revision_area.tag_configure("revision_major", foreground="#7c2d12", background="#ffedd5", font=("", 10, "bold"))
        self.revision_area.tag_configure("terminology_hit", foreground="#0f766e", font=("", 10, "bold"))
        self.revision_area.insert(tk.END, "自动修正记录将显示在这里...", "placeholder")

        right = tk.Frame(main, bg="#f4f7fb")
        right.grid(row=0, column=1, sticky="nsew")
        right.grid_columnconfigure(0, weight=1)
        for row in range(4):
            right.grid_rowconfigure(row, weight=1, minsize=108)

        def update_right_module_heights(event):
            total_height = max(0, int(event.height))
            gap_total = 30
            targets = (150, 150, 145, 150)
            minimums = (108, 108, 108, 108)
            available = max(sum(minimums), total_height - gap_total)
            scale = min(1.0, available / max(1, sum(targets)))
            for index, (target, minimum) in enumerate(zip(targets, minimums)):
                right.grid_rowconfigure(index, minsize=max(minimum, int(target * scale)))

        right.bind("<Configure>", update_right_module_heights, add="+")

        input_panel, _input_header, input_body, bind_input_scroll = scrollable_panel(right, "输入音频", "#16a34a")
        input_panel.grid(row=0, column=0, sticky="nsew", pady=(0, 10))
        input_body.grid_columnconfigure(0, weight=1)
        self.audio_level_bar = ttk.Progressbar(
            input_body,
            variable=self.audio_meter_var,
            maximum=100,
            mode="determinate",
        )
        self.audio_level_bar.grid(row=1, column=0, sticky="ew", padx=16, pady=(0, 8))
        status_row(input_body, self.input_device_state_var, 2)
        status_row(input_body, self.audio_quality_var, 3)
        status_row(input_body, self.audio_level_var, 4)
        status_row(input_body, self.speech_state_var, 5)
        status_row(input_body, self.audio_recommendation_var, 6, fg="#0f766e")
        bind_input_scroll(input_body)

        ai_panel, _ai_header, ai_body, bind_ai_scroll = scrollable_panel(right, "AI 链路", "#2563eb")
        ai_panel.grid(row=1, column=0, sticky="nsew", pady=(0, 10))
        ai_body.grid_columnconfigure(0, weight=1)
        status_row(ai_body, self.asr_health_var, 1)
        status_row(ai_body, self.translation_health_var, 2)
        status_row(ai_body, self.language_state_var, 3)
        status_row(ai_body, self.latency_state_var, 4, fg="#1e3a8a")
        status_row(ai_body, self.queue_state_var, 5)
        status_row(ai_body, self.demo_health_var, 6, fg="#0f766e")
        bind_ai_scroll(ai_body)

        voice_panel, _voice_header, voice_body, bind_voice_scroll = scrollable_panel(right, "语音输出", "#7c3aed")
        voice_panel.grid(row=2, column=0, sticky="nsew", pady=(0, 10))
        voice_body.grid_columnconfigure(0, weight=1)
        voice_body.grid_columnconfigure(1, weight=1)
        status_row(voice_body, self.presentation_state_var, 1, columnspan=2)
        status_row(voice_body, self.tts_state_var, 2, fg="#5b21b6", columnspan=2)
        status_row(voice_body, self.voice_demo_state_var, 3, fg="#7c3aed", columnspan=2)
        self.stop_tts_btn = tk.Button(
            voice_body,
            text="停止播报",
            command=self.stop_current_tts,
            state=tk.DISABLED,
            bg="#e5e7eb",
            fg="#64748b",
            disabledforeground="#94a3b8",
            activebackground="#fee2e2",
            activeforeground="#991b1b",
            relief="solid",
            bd=1,
            padx=10,
            pady=7,
            font=("", 9, "bold"),
        )
        self.stop_tts_btn.grid(row=4, column=0, sticky="ew", padx=(16, 5), pady=(12, 16))
        self.clear_tts_queue_btn = tk.Button(
            voice_body,
            text="清空播报",
            command=self.clear_tts_queue,
            state=tk.DISABLED,
            bg="#e5e7eb",
            fg="#64748b",
            disabledforeground="#94a3b8",
            activebackground="#ede9fe",
            activeforeground="#5b21b6",
            relief="solid",
            bd=1,
            padx=10,
            pady=7,
            font=("", 9, "bold"),
        )
        self.clear_tts_queue_btn.grid(row=4, column=1, sticky="ew", padx=(5, 16), pady=(12, 16))
        bind_voice_scroll(voice_body)

        showcase_panel, _showcase_header, showcase_body, bind_showcase_scroll = scrollable_panel(right, "实时指标", "#f59e0b")
        showcase_panel.grid(row=3, column=0, sticky="nsew")
        showcase_body.grid_columnconfigure(0, weight=1)
        status_row(showcase_body, self.competition_latency_var, 1, fg="#92400e")
        status_row(showcase_body, self.competition_count_var, 2, fg="#92400e")
        status_row(showcase_body, self.subtitle_session_count_var, 3, fg="#0f766e")
        status_row(showcase_body, self.revision_summary_var, 4, fg="#c2410c")
        tk.Frame(showcase_body, bg="#dbe3ef", height=1).grid(row=5, column=0, sticky="ew", padx=16, pady=8)
        subtitle_tools = tk.Frame(showcase_body, bg="#fbfcf8")
        subtitle_tools.grid(row=6, column=0, sticky="ew", padx=16, pady=(0, 16))
        subtitle_tools.grid_columnconfigure(0, weight=1)
        subtitle_tools.grid_columnconfigure(1, weight=1)
        subtitle_tools.grid_columnconfigure(2, weight=1)
        self.subtitle_window_btn = tk.Button(
            subtitle_tools,
            text="字幕窗",
            command=self.open_subtitle_window,
            bg="#fef3c7",
            fg="#78350f",
            activebackground="#fde68a",
            relief="solid",
            bd=1,
            padx=10,
            pady=7,
            font=("", 9, "bold"),
        )
        self.subtitle_window_btn.grid(row=0, column=0, sticky="ew", padx=(0, 5))
        self.undo_revision_btn = tk.Button(
            subtitle_tools,
            text="撤销修正",
            command=self.undo_latest_revision,
            bg="#f0fdf4",
            fg="#166534",
            activebackground="#dcfce7",
            relief="solid",
            bd=1,
            padx=10,
            pady=7,
            font=("", 9, "bold"),
        )
        self.undo_revision_btn.grid(row=0, column=1, sticky="ew", padx=5)
        self.clear_subtitles_btn = tk.Button(
            subtitle_tools,
            text="清空字幕",
            command=self.clear_subtitles,
            bg="#f8fafc",
            fg="#334155",
            activebackground="#e2e8f0",
            relief="solid",
            bd=1,
            padx=10,
            pady=7,
            font=("", 9, "bold"),
        )
        self.clear_subtitles_btn.grid(row=0, column=2, sticky="ew", padx=(5, 0))
        bind_showcase_scroll(showcase_body)

        command_bar = tk.Frame(surface, bg="#fbfcf8", bd=0, highlightthickness=1, highlightbackground="#dbe3ef", height=58)
        command_bar.grid(row=2, column=0, sticky="ew")
        command_bar.grid_columnconfigure(1, weight=1)
        command_bar.grid_propagate(False)
        status_chip = tk.Frame(command_bar, bg="#ecfdf5")
        status_chip.grid(row=0, column=0, padx=(18, 10), pady=11, sticky="w")
        tk.Label(status_chip, text="●", bg="#ecfdf5", fg="#22c55e", font=("", 10, "bold")).pack(
            side=tk.LEFT, padx=(8, 4)
        )
        self.status_label = tk.Label(
            status_chip,
            textvariable=self.status_var,
            bg="#ecfdf5",
            fg="#334155",
            font=("", 9, "bold"),
            padx=8,
            pady=3,
        )
        self.status_label.pack(side=tk.LEFT)

        actions = tk.Frame(command_bar, bg="#fbfcf8")
        actions.grid(row=0, column=2, padx=18, pady=9, sticky="e")
        self.mic_test_btn = tk.Button(
            actions,
            text="输入校准",
            command=self.start_microphone_test,
            bg="#eff6ff",
            fg="#1e3a8a",
            activebackground="#dbeafe",
            activeforeground="#1e3a8a",
            relief="solid",
            bd=1,
            padx=10,
            pady=5,
            font=("", 9, "bold"),
        )
        self.mic_test_btn.pack(side=tk.LEFT, padx=(0, 8))
        self.start_btn = tk.Button(
            actions,
            text="开始收音",
            command=self.start_listening,
            bg="#2563eb",
            fg="#ffffff",
            activebackground="#1d4ed8",
            activeforeground="#ffffff",
            relief="flat",
            padx=15,
            pady=6,
            font=("", 9, "bold"),
        )
        self.start_btn.pack(side=tk.LEFT, padx=(0, 8))
        self.pause_btn = tk.Button(
            actions,
            text="暂停",
            command=self.toggle_pause,
            state=tk.DISABLED,
            bg="#e5e7eb",
            fg="#64748b",
            disabledforeground="#94a3b8",
            activebackground="#dbe3ef",
            activeforeground="#334155",
            relief="flat",
            padx=15,
            pady=6,
            font=("", 9, "bold"),
        )
        self.pause_btn.pack(side=tk.LEFT, padx=(0, 8))
        self.stop_btn = tk.Button(
            actions,
            text="停止",
            command=self.stop_listening,
            state=tk.DISABLED,
            bg="#e5e7eb",
            fg="#64748b",
            disabledforeground="#94a3b8",
            activebackground="#fee2e2",
            activeforeground="#991b1b",
            relief="flat",
            padx=15,
            pady=6,
            font=("", 9, "bold"),
        )
        self.stop_btn.pack(side=tk.LEFT, padx=(0, 14))
        self.demo_start_btn = tk.Button(
            actions,
            text="字幕演示",
            command=self.start_demo_listening,
            bg="#16a34a",
            fg="#ffffff",
            activebackground="#15803d",
            activeforeground="#ffffff",
            relief="flat",
            padx=13,
            pady=6,
            font=("", 9, "bold"),
        )
        self.demo_start_btn.pack(side=tk.LEFT, padx=(0, 8))
        self.voice_demo_start_btn = tk.Button(
            actions,
            text="语音演示",
            command=self.start_voice_demo_listening,
            bg="#7c3aed",
            fg="#ffffff",
            activebackground="#6d28d9",
            activeforeground="#ffffff",
            relief="flat",
            padx=13,
            pady=6,
            font=("", 9, "bold"),
        )
        self.voice_demo_start_btn.pack(side=tk.LEFT)

    def _create_recap_tab(self):
        surface = tk.Frame(self.recap_tab, bg="#f4f7fb")
        surface.pack(fill="both", expand=True, padx=20, pady=18)
        surface.grid_columnconfigure(0, weight=1)
        surface.grid_rowconfigure(2, weight=1)

        toolbar = tk.Frame(surface, bg="#fbfcf8", bd=0, highlightthickness=1, highlightbackground="#cbded6")
        toolbar.grid(row=0, column=0, sticky="ew", pady=(0, 14))
        toolbar.grid_columnconfigure(4, weight=1)

        self.export_session_btn = tk.Button(
            toolbar,
            text="导出记录",
            command=self.export_session_records,
            bg="#2563eb",
            fg="#ffffff",
            activebackground="#1d4ed8",
            activeforeground="#ffffff",
            relief="flat",
            padx=16,
            pady=9,
            font=("", 10, "bold"),
        )
        self.export_session_btn.grid(row=0, column=0, padx=(16, 8), pady=14, sticky="w")

        self.recap_btn = tk.Button(
            toolbar,
            text="生成复盘",
            command=self.generate_recap,
            bg="#ecfdf5",
            fg="#14532d",
            activebackground="#dcfce7",
            relief="solid",
            bd=1,
            padx=14,
            pady=8,
        )
        self.recap_btn.grid(row=0, column=1, padx=(0, 8), pady=14, sticky="w")

        tk.Button(
            toolbar,
            text="复制",
            command=self.copy_recap,
            bg="#eff6ff",
            fg="#1e3a8a",
            activebackground="#dbeafe",
            relief="solid",
            bd=1,
            padx=14,
            pady=8,
        ).grid(row=0, column=2, padx=(0, 8), pady=14, sticky="w")

        tk.Button(
            toolbar,
            text="清空",
            command=self.clear_recap,
            bg="#f8fafc",
            fg="#334155",
            activebackground="#f1f5f9",
            relief="solid",
            bd=1,
            padx=14,
            pady=8,
        ).grid(row=0, column=3, padx=(0, 8), pady=14, sticky="w")

        tk.Label(
            toolbar,
            textvariable=self.recap_status_var,
            bg="#fbfcf8",
            fg="#475569",
            font=("", 9, "bold"),
            anchor="e",
        ).grid(row=0, column=4, padx=(10, 16), pady=14, sticky="e")

        qa_card = tk.Frame(surface, bg="#fbfcf8", bd=0, highlightthickness=1, highlightbackground="#cbded6")
        qa_card.grid(row=1, column=0, sticky="ew", pady=(0, 14))
        qa_card.grid_columnconfigure(1, weight=1)

        tk.Label(
            qa_card,
            text="会话问答",
            bg="#fbfcf8",
            fg="#0f172a",
            font=("", 10, "bold"),
        ).grid(row=0, column=0, padx=(16, 10), pady=(14, 8), sticky="w")

        self.session_question_entry = tk.Entry(
            qa_card,
            textvariable=self.session_question_var,
            relief="solid",
            bd=1,
            bg="#ffffff",
            fg="#111827",
            insertbackground="#111827",
            font=("", 10),
        )
        self.session_question_entry.grid(row=0, column=1, padx=(0, 8), pady=(14, 8), sticky="ew")
        self.session_question_entry.bind("<Return>", lambda _event: self.ask_session_question())

        self.qa_ask_btn = tk.Button(
            qa_card,
            text="提问",
            command=self.ask_session_question,
            bg="#0f766e",
            fg="#ffffff",
            activebackground="#0d9488",
            activeforeground="#ffffff",
            relief="flat",
            padx=14,
            pady=7,
            font=("", 9, "bold"),
        )
        self.qa_ask_btn.grid(row=0, column=2, padx=(0, 8), pady=(14, 8), sticky="w")

        tk.Button(
            qa_card,
            text="清空问答",
            command=self.clear_session_qa,
            bg="#f8fafc",
            fg="#334155",
            activebackground="#f1f5f9",
            relief="solid",
            bd=1,
            padx=12,
            pady=7,
        ).grid(row=0, column=3, padx=(0, 12), pady=(14, 8), sticky="w")

        tk.Label(
            qa_card,
            textvariable=self.qa_status_var,
            bg="#fbfcf8",
            fg="#475569",
            font=("", 9),
        ).grid(row=1, column=0, padx=(16, 10), pady=(0, 14), sticky="nw")

        self.qa_area = scrolledtext.ScrolledText(
            qa_card,
            wrap="word",
            relief="flat",
            borderwidth=0,
            height=5,
            font=("", 10),
            bg="#f8fbf7",
            fg="#1f2937",
            insertbackground="#1f2937",
            padx=14,
            pady=10,
        )
        self.qa_area.grid(row=1, column=1, columnspan=3, sticky="ew", padx=(0, 16), pady=(0, 14))
        self.qa_area.tag_configure("placeholder", foreground="#94a3b8")
        self.qa_area.insert(tk.END, "问答结果将显示在这里...", "placeholder")

        recap_card = tk.Frame(surface, bg="#fbfcf8", bd=0, highlightthickness=1, highlightbackground="#cbded6")
        recap_card.grid(row=2, column=0, sticky="nsew")
        recap_card.grid_columnconfigure(0, weight=1)
        recap_card.grid_rowconfigure(0, weight=1)

        self.recap_area = scrolledtext.ScrolledText(
            recap_card,
            wrap="word",
            relief="flat",
            borderwidth=0,
            font=("", 11),
            bg="#f8fbf7",
            fg="#1f2937",
            insertbackground="#1f2937",
            padx=18,
            pady=16,
        )
        self.recap_area.grid(row=0, column=0, sticky="nsew", padx=18, pady=18)
        self.recap_area.tag_configure("placeholder", foreground="#94a3b8")
        self.recap_area.insert(tk.END, "会话复盘将显示在这里...", "placeholder")

    def _create_settings_tab_v2(self):
        surface = tk.Frame(self.settings_tab, bg="#f4f7fb")
        surface.pack(fill="both", expand=True)

        canvas = tk.Canvas(surface, bg="#f4f7fb", bd=0, highlightthickness=0)
        scrollbar = ttk.Scrollbar(surface, orient="vertical", command=canvas.yview)
        content = tk.Frame(canvas, bg="#f4f7fb")
        content_window = canvas.create_window((0, 0), window=content, anchor="nw")

        def update_scroll_region(_event):
            canvas.configure(scrollregion=canvas.bbox("all"))

        def update_content_width(event):
            canvas.itemconfigure(content_window, width=event.width)

        content.bind("<Configure>", update_scroll_region)
        canvas.bind("<Configure>", update_content_width)
        canvas.configure(yscrollcommand=scrollbar.set)

        def on_mousewheel(event):
            if self.notebook.select() != str(self.settings_tab):
                return
            steps = max(1, abs(event.delta) // 120)
            direction = -1 if event.delta > 0 else 1
            canvas.yview_scroll(direction * steps, "units")

        def on_scroll_up(_event):
            if self.notebook.select() == str(self.settings_tab):
                canvas.yview_scroll(-1, "units")

        def on_scroll_down(_event):
            if self.notebook.select() == str(self.settings_tab):
                canvas.yview_scroll(1, "units")

        canvas.bind_all("<MouseWheel>", on_mousewheel)
        canvas.bind_all("<Button-4>", on_scroll_up)
        canvas.bind_all("<Button-5>", on_scroll_down)

        canvas.pack(side=tk.LEFT, fill="both", expand=True, padx=(20, 0), pady=18)
        scrollbar.pack(side=tk.RIGHT, fill="y", padx=(8, 20), pady=18)

        content.grid_columnconfigure(0, weight=1, uniform="settings")
        content.grid_columnconfigure(1, weight=1, uniform="settings")

        def create_card(title, accent="#2563eb"):
            frame = tk.Frame(content, bg="#fbfcf8", bd=0, highlightthickness=1, highlightbackground="#cbded6")
            frame.grid_columnconfigure(1, weight=1)
            tk.Label(
                frame,
                text=title,
                bg="#fbfcf8",
                fg=accent,
                font=("", 12, "bold"),
                anchor="w",
            ).grid(row=0, column=0, columnspan=2, sticky="ew", padx=18, pady=(16, 10))
            return frame, {"value": 1}

        def entry(parent, variable):
            return tk.Entry(
                parent,
                textvariable=variable,
                relief="solid",
                bd=1,
                highlightthickness=1,
                highlightbackground="#dbe3ef",
                highlightcolor="#0f766e",
                bg="#ffffff",
                fg="#0f172a",
                insertbackground="#0f172a",
                font=("", 10),
            )

        def combo(parent, variable, values, readonly=False):
            return ttk.Combobox(
                parent,
                textvariable=variable,
                state="readonly" if readonly else tk.NORMAL,
                values=values,
                font=("", 10),
            )

        def check(parent, text, variable):
            return tk.Checkbutton(
                parent,
                text=text,
                variable=variable,
                bg="#fbfcf8",
                fg="#334155",
                activebackground="#fbfcf8",
                selectcolor="#ffffff",
                anchor="w",
                font=("", 9, "bold"),
            )

        def add_field(parent, row, label_text, widget):
            tk.Label(
                parent,
                text=label_text,
                bg="#fbfcf8",
                fg="#334155",
                font=("", 9, "bold"),
                anchor="w",
            ).grid(row=row["value"], column=0, sticky="w", padx=(18, 14), pady=5)
            widget.grid(row=row["value"], column=1, sticky="ew", padx=(0, 18), pady=5)
            row["value"] += 1

        def add_check(parent, row, widget):
            widget.grid(row=row["value"], column=0, columnspan=2, sticky="w", padx=18, pady=6)
            row["value"] += 1

        device_card, device_row = create_card("设备设置")
        device_card.grid(row=0, column=0, sticky="new", padx=(0, 8), pady=(0, 16))

        self.input_device_var = tk.StringVar()
        self.input_combo = combo(
            device_card,
            self.input_device_var,
            [f"{d.index}: {d.name}" for d in self.input_devices],
            True,
        )
        if self.config.input_device_index is not None:
            for val in self.input_combo["values"]:
                if val.startswith(f"{self.config.input_device_index}:"):
                    self.input_combo.set(val)
                    break
        if not self.input_combo.get() and self.input_devices:
            self.input_combo.current(0)
        self.input_combo.bind(
            "<<ComboboxSelected>>",
            self._on_input_device_selected,
        )
        self.input_device_state_var.set(self._device_status_text())
        add_field(device_card, device_row, "输入设备", self.input_combo)

        language_card, language_row = create_card("语言与模型")
        language_card.grid(row=0, column=1, sticky="new", padx=(8, 0), pady=(0, 16))

        self.scenario_preset_var = tk.StringVar(value=scenario_label(self.config.scenario_preset))
        self.scenario_preset_combo = combo(language_card, self.scenario_preset_var, SCENARIO_PRESET_LABELS, True)
        self.scenario_preset_combo.bind("<<ComboboxSelected>>", self._on_scenario_preset_selected)
        add_field(language_card, language_row, "场景预设", self.scenario_preset_combo)

        self.input_lang_var = tk.StringVar(value=language_selection_label(self.config.input_language))
        self.input_lang_combo = combo(
            language_card,
            self.input_lang_var,
            language_selection_labels(INPUT_LANGUAGE_CODES),
            True,
        )
        self.input_lang_combo.bind("<<ComboboxSelected>>", lambda _event: self._refresh_language_display())
        add_field(language_card, language_row, "输入语言", self.input_lang_combo)

        self.target_lang_var = tk.StringVar(value=language_selection_label(self.config.translation_language))
        self.target_lang_combo = combo(
            language_card,
            self.target_lang_var,
            language_selection_labels(TARGET_LANGUAGE_CODES),
            True,
        )
        self.target_lang_combo.bind("<<ComboboxSelected>>", lambda _event: self._refresh_language_display())
        add_field(language_card, language_row, "目标语言", self.target_lang_combo)

        self.asr_provider_var = tk.StringVar(value=self.config.asr_provider)
        self.asr_provider_combo = combo(language_card, self.asr_provider_var, ASR_PROVIDER_OPTIONS, True)
        add_field(language_card, language_row, "ASR Provider", self.asr_provider_combo)

        self.whisper_model_var = tk.StringVar(value=self.config.whisper_model)
        self.whisper_model_combo = combo(language_card, self.whisper_model_var, WHISPER_MODEL_OPTIONS)
        add_field(language_card, language_row, "识别模型", self.whisper_model_combo)

        cloud_model_value = (
            self.config.dashscope_asr_model
            if self.config.asr_provider == "dashscope_realtime"
            else self.config.cloud_asr_model
        )
        self.cloud_asr_model_var = tk.StringVar(value=cloud_model_value)
        self.cloud_asr_model_entry = entry(language_card, self.cloud_asr_model_var)
        add_field(language_card, language_row, "云端ASR模型", self.cloud_asr_model_entry)

        cloud_base_url_value = (
            self.config.dashscope_asr_base_url
            if self.config.asr_provider == "dashscope_realtime"
            else self.config.cloud_asr_base_url or ""
        )
        self.cloud_asr_base_url_var = tk.StringVar(value=cloud_base_url_value)
        self.cloud_asr_base_url_entry = entry(language_card, self.cloud_asr_base_url_var)
        add_field(language_card, language_row, "云端ASR地址", self.cloud_asr_base_url_entry)

        self.translation_model_var = tk.StringVar(value=self.config.openai_model)
        self.translation_model_combo = combo(language_card, self.translation_model_var, list(TRANSLATION_MODELS))
        add_field(language_card, language_row, "翻译模型", self.translation_model_combo)

        self.topic_var = tk.StringVar(value=self.config.topic)
        self.topic_entry = entry(language_card, self.topic_var)
        add_field(language_card, language_row, "主题提示", self.topic_entry)

        self.terminology_path_var = tk.StringVar(
            value=str(self.config.dictionary_path) if self.config.dictionary_path else ""
        )
        self.terminology_path_entry = entry(language_card, self.terminology_path_var)
        add_field(language_card, language_row, "术语表文件", self.terminology_path_entry)

        self.whisper_initial_prompt_var = tk.StringVar(value=self.config.whisper_initial_prompt)
        self.whisper_initial_prompt_entry = entry(language_card, self.whisper_initial_prompt_var)
        add_field(language_card, language_row, "识别提示", self.whisper_initial_prompt_entry)

        asr_card, asr_row = create_card("识别参数", "#7c3aed")
        asr_card.grid(row=1, column=0, sticky="new", padx=(0, 8), pady=(0, 16))

        self.asr_quality_preset_var = tk.StringVar(value=self.config.asr_quality_preset)
        self.asr_quality_preset_combo = combo(asr_card, self.asr_quality_preset_var, ASR_QUALITY_PRESETS, True)
        self.asr_quality_preset_combo.bind("<<ComboboxSelected>>", self._on_asr_preset_selected)
        add_field(asr_card, asr_row, "ASR 预设", self.asr_quality_preset_combo)

        self.pause_threshold_var = tk.StringVar(value=str(self.config.pause_threshold))
        self.pause_threshold_entry = entry(asr_card, self.pause_threshold_var)
        add_field(asr_card, asr_row, "停顿阈值 (秒)", self.pause_threshold_entry)

        self.device_var = tk.StringVar(value=self.config.whisper_device)
        self.device_combo = combo(asr_card, self.device_var, ["auto", "cpu", "cuda"], True)
        add_field(asr_card, asr_row, "推理设备", self.device_combo)

        self.whisper_beam_size_var = tk.StringVar(value=str(self.config.whisper_beam_size))
        self.whisper_beam_size_entry = entry(asr_card, self.whisper_beam_size_var)
        add_field(asr_card, asr_row, "Beam Size", self.whisper_beam_size_entry)

        self.whisper_best_of_var = tk.StringVar(value=str(self.config.whisper_best_of))
        self.whisper_best_of_entry = entry(asr_card, self.whisper_best_of_var)
        add_field(asr_card, asr_row, "Best Of", self.whisper_best_of_entry)

        self.whisper_temperature_var = tk.StringVar(value=str(self.config.whisper_temperature))
        self.whisper_temperature_entry = entry(asr_card, self.whisper_temperature_var)
        add_field(asr_card, asr_row, "识别温度", self.whisper_temperature_entry)

        self.whisper_prompt_max_chars_var = tk.StringVar(value=str(self.config.whisper_prompt_max_chars))
        self.whisper_prompt_max_chars_entry = entry(asr_card, self.whisper_prompt_max_chars_var)
        add_field(asr_card, asr_row, "提示长度", self.whisper_prompt_max_chars_entry)

        self.whisper_context_var = tk.BooleanVar(value=self.config.whisper_condition_on_previous_text)
        self.whisper_context_check = check(asr_card, "上下文记忆", self.whisper_context_var)
        add_check(asr_card, asr_row, self.whisper_context_check)

        self.whisper_internal_vad_var = tk.BooleanVar(value=self.config.whisper_internal_vad)
        self.whisper_internal_vad_check = check(asr_card, "内部 VAD", self.whisper_internal_vad_var)
        add_check(asr_card, asr_row, self.whisper_internal_vad_check)

        self.streaming_asr_var = tk.BooleanVar(value=self.config.streaming_asr_enabled)
        self.streaming_asr_check = check(asr_card, "准流式识别", self.streaming_asr_var)
        add_check(asr_card, asr_row, self.streaming_asr_check)

        self.partial_window_seconds_var = tk.StringVar(value=str(self.config.partial_window_seconds))
        self.partial_window_seconds_entry = entry(asr_card, self.partial_window_seconds_var)
        add_field(asr_card, asr_row, "临时窗口(s)", self.partial_window_seconds_entry)

        self.partial_update_interval_ms_var = tk.StringVar(value=str(self.config.partial_update_interval_ms))
        self.partial_update_interval_ms_entry = entry(asr_card, self.partial_update_interval_ms_var)
        add_field(asr_card, asr_row, "临时刷新(ms)", self.partial_update_interval_ms_entry)

        self.final_merge_window_var = tk.StringVar(value=str(self.config.final_merge_window))
        self.final_merge_window_entry = entry(asr_card, self.final_merge_window_var)
        add_field(asr_card, asr_row, "合并窗口", self.final_merge_window_entry)

        vad_card, vad_row = create_card("VAD 切段", "#0f766e")
        vad_card.grid(row=1, column=1, sticky="new", padx=(8, 0), pady=(0, 16))

        self.capture_mode_var = tk.StringVar(value="vad" if self.config.vad_enabled else self.config.audio_capture_mode)
        self.capture_mode_combo = combo(vad_card, self.capture_mode_var, ["legacy", "vad"], True)
        add_field(vad_card, vad_row, "采集模式", self.capture_mode_combo)

        self.vad_engine_var = tk.StringVar(value=self.config.vad_engine)
        self.vad_engine_combo = combo(vad_card, self.vad_engine_var, ["energy", "webrtcvad"], True)
        add_field(vad_card, vad_row, "VAD 引擎", self.vad_engine_combo)

        self.vad_aggressiveness_var = tk.StringVar(value=str(self.config.vad_aggressiveness))
        self.vad_aggressiveness_entry = entry(vad_card, self.vad_aggressiveness_var)
        add_field(vad_card, vad_row, "VAD 级别", self.vad_aggressiveness_entry)

        self.vad_pre_roll_ms_var = tk.StringVar(value=str(self.config.vad_pre_roll_ms))
        self.vad_pre_roll_ms_entry = entry(vad_card, self.vad_pre_roll_ms_var)
        add_field(vad_card, vad_row, "预录(ms)", self.vad_pre_roll_ms_entry)

        self.vad_end_silence_ms_var = tk.StringVar(value=str(self.config.vad_end_silence_ms))
        self.vad_end_silence_ms_entry = entry(vad_card, self.vad_end_silence_ms_var)
        add_field(vad_card, vad_row, "静音(ms)", self.vad_end_silence_ms_entry)

        self.min_segment_seconds_var = tk.StringVar(value=str(self.config.min_segment_seconds))
        self.min_segment_seconds_entry = entry(vad_card, self.min_segment_seconds_var)
        add_field(vad_card, vad_row, "最短片段(s)", self.min_segment_seconds_entry)

        self.max_segment_seconds_var = tk.StringVar(value=str(self.config.max_segment_seconds))
        self.max_segment_seconds_entry = entry(vad_card, self.max_segment_seconds_var)
        add_field(vad_card, vad_row, "最长片段(s)", self.max_segment_seconds_entry)

        correction_card, correction_row = create_card("修正能力", "#b45309")
        correction_card.grid(row=2, column=0, sticky="new", padx=(0, 8), pady=(0, 16))

        self.asr_correction_var = tk.BooleanVar(value=self.config.asr_correction_enabled)
        self.asr_correction_check = check(correction_card, "识别纠错", self.asr_correction_var)
        add_check(correction_card, correction_row, self.asr_correction_check)

        self.asr_correction_window_var = tk.StringVar(value=str(self.config.asr_correction_window))
        self.asr_correction_window_combo = combo(correction_card, self.asr_correction_window_var, ["1", "2", "3"], True)
        add_field(correction_card, correction_row, "识别纠错窗", self.asr_correction_window_combo)

        self.asr_correction_max_revisions_var = tk.StringVar(value=str(self.config.asr_correction_max_revisions))
        self.asr_correction_max_revisions_entry = entry(correction_card, self.asr_correction_max_revisions_var)
        add_field(correction_card, correction_row, "原文修正数", self.asr_correction_max_revisions_entry)

        subtitle_card, subtitle_row = create_card("呈现设置")
        subtitle_card.grid(row=2, column=1, sticky="new", padx=(8, 0), pady=(0, 16))

        self.presentation_mode_combo = combo(
            subtitle_card,
            self.presentation_mode_var,
            self._presentation_selection_labels(),
            True,
        )
        self.presentation_mode_combo.bind("<<ComboboxSelected>>", self._on_presentation_mode_selected)
        add_field(subtitle_card, subtitle_row, "呈现方式", self.presentation_mode_combo)

        self.subtitle_font_size_combo = combo(
            subtitle_card,
            self.subtitle_font_size_var,
            ["8", "10", "12", "14", "16", "18", "20", "22", "24", "26", "28", "30", "32", "34", "36"],
            True,
        )
        self.subtitle_font_size_combo.bind("<<ComboboxSelected>>", self._on_subtitle_font_size_selected)
        add_field(subtitle_card, subtitle_row, "中文字幕字号", self.subtitle_font_size_combo)

        self.subtitle_max_lines_var = tk.StringVar(value=str(self.config.subtitle_max_lines))
        self.subtitle_max_lines_combo = combo(subtitle_card, self.subtitle_max_lines_var, ["3", "4", "5", "6"], True)
        add_field(subtitle_card, subtitle_row, "悬浮字幕行数", self.subtitle_max_lines_combo)

        self.subtitle_bilingual_var = tk.BooleanVar(value=self.config.subtitle_bilingual)
        self.subtitle_bilingual_check = check(subtitle_card, "中英双语", self.subtitle_bilingual_var)
        self.subtitle_bilingual_check.config(command=self._apply_subtitle_options)
        add_check(subtitle_card, subtitle_row, self.subtitle_bilingual_check)

        self.subtitle_top_var = tk.BooleanVar(value=self.config.subtitle_always_on_top)
        self.subtitle_top_check = check(subtitle_card, "字幕窗置顶", self.subtitle_top_var)
        self.subtitle_top_check.config(command=self._apply_subtitle_options)
        add_check(subtitle_card, subtitle_row, self.subtitle_top_check)

        self.tts_queue_max_var = tk.StringVar(value=str(getattr(self.config, "tts_queue_max", 3)))
        self.tts_queue_max_entry = entry(subtitle_card, self.tts_queue_max_var)
        add_field(subtitle_card, subtitle_row, "播报队列", self.tts_queue_max_entry)

        self.tts_delay_buffer_ms_var = tk.StringVar(value=str(getattr(self.config, "tts_delay_buffer_ms", 600)))
        self.tts_delay_buffer_ms_entry = entry(subtitle_card, self.tts_delay_buffer_ms_var)
        add_field(subtitle_card, subtitle_row, "播报缓冲(ms)", self.tts_delay_buffer_ms_entry)

        voice_card, voice_row = create_card("语音设置", "#0f766e")
        voice_card.grid(row=3, column=0, columnspan=2, sticky="new", padx=0, pady=(0, 16))

        self.tts_provider_var = tk.StringVar(value=self.config.tts_provider)
        self.tts_provider_combo = combo(voice_card, self.tts_provider_var, TTS_PROVIDER_OPTIONS, True)
        add_field(voice_card, voice_row, "TTS Provider", self.tts_provider_combo)

        self.tts_model_var = tk.StringVar(value=self.config.tts_model)
        self.tts_model_combo = combo(voice_card, self.tts_model_var, list(TTS_MODELS))
        add_field(voice_card, voice_row, "TTS 模型", self.tts_model_combo)

        self.tts_voice_var = tk.StringVar(value=self.config.tts_voice)
        self.tts_voice_combo = combo(voice_card, self.tts_voice_var, TTS_VOICE_OPTIONS)
        add_field(voice_card, voice_row, "声音", self.tts_voice_combo)

        self.tts_speed_var = tk.StringVar(value=str(self.config.tts_speed))
        self.tts_speed_combo = combo(voice_card, self.tts_speed_var, ["0.75", "0.9", "1.0", "1.1", "1.25", "1.5"], True)
        add_field(voice_card, voice_row, "语速", self.tts_speed_combo)

        self.tts_speak_revisions_var = tk.BooleanVar(value=getattr(self.config, "tts_speak_revisions", False))
        self.tts_speak_revisions_check = check(voice_card, "播报修正版", self.tts_speak_revisions_var)
        add_check(voice_card, voice_row, self.tts_speak_revisions_check)

        self.tts_compaction_var = tk.BooleanVar(value=getattr(self.config, "tts_compaction_enabled", True))
        self.tts_compaction_check = check(voice_card, "压缩积压队列", self.tts_compaction_var)
        add_check(voice_card, voice_row, self.tts_compaction_check)

        self.tts_adaptive_speed_var = tk.BooleanVar(value=getattr(self.config, "tts_adaptive_speed_enabled", False))
        self.tts_adaptive_speed_check = check(voice_card, "积压时加速", self.tts_adaptive_speed_var)
        add_check(voice_card, voice_row, self.tts_adaptive_speed_check)

        self.voice_crosstalk_confirmation_var = tk.BooleanVar(
            value=getattr(self.config, "voice_crosstalk_confirmation_required", True)
        )
        self.voice_crosstalk_confirmation_check = check(
            voice_card,
            "高风险需确认",
            self.voice_crosstalk_confirmation_var,
        )
        add_check(voice_card, voice_row, self.voice_crosstalk_confirmation_check)

        self.output_device_var = tk.StringVar(value=self._output_device_selection_label(self.config.output_device_index))
        self.output_device_combo = combo(
            voice_card,
            self.output_device_var,
            self._output_device_selection_labels(),
            True,
        )
        add_field(voice_card, voice_row, "输出设备", self.output_device_combo)

        voice_actions = tk.Frame(voice_card, bg="#fbfcf8")
        voice_actions.grid(
            row=voice_row["value"],
            column=0,
            columnspan=2,
            sticky="e",
            padx=18,
            pady=(4, 14),
        )
        voice_row["value"] += 1
        self.tts_test_btn = tk.Button(
            voice_actions,
            text="试听语音",
            command=self.start_tts_test,
            bg="#0f766e",
            fg="#ffffff",
            activebackground="#115e59",
            activeforeground="#ffffff",
            relief="flat",
            padx=14,
            pady=7,
            font=("", 9, "bold"),
        )
        self.tts_test_btn.pack(side=tk.LEFT)

        terminology_card, terminology_row = create_card("术语表", "#2563eb")
        terminology_card.grid(row=4, column=0, columnspan=2, sticky="nsew", padx=0, pady=(0, 16))
        terminology_card.grid_rowconfigure(terminology_row["value"] + 3, weight=1)

        self.new_term_var = tk.StringVar()
        self.new_term_entry = entry(terminology_card, self.new_term_var)
        add_field(terminology_card, terminology_row, "源术语", self.new_term_entry)

        self.new_translation_var = tk.StringVar()
        self.new_translation_entry = entry(terminology_card, self.new_translation_var)
        add_field(terminology_card, terminology_row, "译法/留空保留", self.new_translation_entry)

        terminology_actions = tk.Frame(terminology_card, bg="#ffffff")
        terminology_actions.grid(
            row=terminology_row["value"],
            column=0,
            columnspan=2,
            sticky="e",
            padx=18,
            pady=(2, 10),
        )
        terminology_row["value"] += 1
        tk.Button(
            terminology_actions,
            text="加入术语",
            command=self.add_terminology_entry,
            bg="#2563eb",
            fg="#ffffff",
            activebackground="#1d4ed8",
            activeforeground="#ffffff",
            relief="flat",
            padx=12,
            pady=6,
            font=("", 9, "bold"),
        ).pack(side=tk.LEFT, padx=(0, 8))
        tk.Button(
            terminology_actions,
            text="预览术语",
            command=self.preview_terminology,
            bg="#ffffff",
            fg="#334155",
            activebackground="#f1f5f9",
            relief="solid",
            bd=1,
            padx=12,
            pady=6,
            font=("", 9, "bold"),
        ).pack(side=tk.LEFT)

        self.terminology_preview = scrolledtext.ScrolledText(
            terminology_card,
            height=7,
            relief="flat",
            borderwidth=0,
            bg="#f8fafc",
            fg="#1f2937",
            insertbackground="#1f2937",
            padx=14,
            pady=10,
            font=("Consolas", 10),
        )
        self.terminology_preview.grid(
            row=terminology_row["value"],
            column=0,
            columnspan=2,
            sticky="nsew",
            padx=18,
            pady=(0, 14),
        )
        terminology_row["value"] += 1
        self.terminology_preview.insert(tk.END, "术语表预览将显示在这里。")

        env_card, env_row = create_card("高级配置 / 环境变量", "#475569")
        env_card.grid(row=5, column=0, columnspan=2, sticky="nsew", padx=0, pady=(0, 16))
        env_card.grid_rowconfigure(env_row["value"], weight=1)

        self.env_text = scrolledtext.ScrolledText(
            env_card,
            height=14,
            relief="flat",
            borderwidth=0,
            bg="#f8fafc",
            fg="#1f2937",
            insertbackground="#1f2937",
            padx=14,
            pady=12,
            font=("Consolas", 10),
        )
        self.env_text.grid(row=env_row["value"], column=0, columnspan=2, sticky="nsew", padx=18, pady=(0, 12))
        env_row["value"] += 1

        if os.path.exists(".env"):
            try:
                with open(".env", "r", encoding="utf-8") as f:
                    self.env_text.insert(tk.END, f.read())
            except Exception as e:
                self.env_text.insert(tk.END, f"# Error loading .env: {e}")
        else:
            self.env_text.insert(tk.END, "# .env file not found. Create one here.\n")
            self.env_text.insert(tk.END, "OPENAI_API_KEY=your_key_here\n")
            self.env_text.insert(tk.END, "CLOUD_ASR_API_KEY=your_cloud_asr_key_here\n")
            self.env_text.insert(tk.END, "CLOUD_ASR_MODEL=whisper-1\n")

        actions = tk.Frame(env_card, bg="#ffffff")
        actions.grid(row=env_row["value"], column=0, columnspan=2, sticky="e", padx=18, pady=(0, 16))
        self.save_env_btn = tk.Button(
            actions,
            text="保存环境配置",
            command=self.save_settings,
            bg="#2563eb",
            fg="#ffffff",
            activebackground="#1d4ed8",
            activeforeground="#ffffff",
            relief="flat",
            padx=18,
            pady=9,
            font=("", 10, "bold"),
        )
        self.save_env_btn.pack()

    def _create_dashboard_tab(self):
        surface = tk.Frame(self.main_tab, bg="#f6f8fb")
        surface.pack(fill="both", expand=True)
        surface.grid_columnconfigure(1, weight=1)
        surface.grid_rowconfigure(0, weight=1)

        body = tk.Frame(surface, bg="#f6f8fb")
        body.grid(row=0, column=0, columnspan=2, sticky="nsew", padx=20, pady=(18, 12))
        body.grid_columnconfigure(1, weight=1)
        body.grid_rowconfigure(0, weight=1)

        settings_card = tk.Frame(
            body,
            bg="#ffffff",
            bd=0,
            highlightthickness=1,
            highlightbackground="#e2e8f0",
        )
        settings_card.grid(row=0, column=0, sticky="ns", padx=(0, 18))
        settings_card.grid_propagate(False)
        settings_card.configure(width=420)

        settings_canvas = tk.Canvas(settings_card, bg="#ffffff", bd=0, highlightthickness=0)
        settings_scrollbar = ttk.Scrollbar(settings_card, orient="vertical", command=settings_canvas.yview)
        settings_frame = tk.Frame(settings_canvas, bg="#ffffff")
        settings_window = settings_canvas.create_window((0, 0), window=settings_frame, anchor="nw")

        def update_scroll_region(_event):
            settings_canvas.configure(scrollregion=settings_canvas.bbox("all"))

        def update_settings_width(event):
            settings_canvas.itemconfigure(settings_window, width=event.width)

        settings_frame.bind("<Configure>", update_scroll_region)
        settings_canvas.bind("<Configure>", update_settings_width)
        settings_canvas.configure(yscrollcommand=settings_scrollbar.set)
        settings_canvas.pack(side=tk.LEFT, fill="both", expand=True, padx=(16, 0), pady=16)
        settings_scrollbar.pack(side=tk.RIGHT, fill="y", padx=(0, 8), pady=16)
        settings_frame.grid_columnconfigure(1, weight=1)

        row = {"value": 0}

        def section(title, accent="#2563eb"):
            if row["value"]:
                tk.Frame(settings_frame, bg="#e2e8f0", height=1).grid(
                    row=row["value"], column=0, columnspan=2, sticky="ew", padx=4, pady=(16, 12)
                )
                row["value"] += 1
            tk.Label(
                settings_frame,
                text=title,
                bg="#ffffff",
                fg=accent,
                font=("", 11, "bold"),
                anchor="w",
            ).grid(row=row["value"], column=0, columnspan=2, sticky="ew", padx=4, pady=(0, 10))
            row["value"] += 1

        def add_field(label_text, widget):
            tk.Label(
                settings_frame,
                text=label_text,
                bg="#ffffff",
                fg="#334155",
                font=("", 9, "bold"),
                anchor="w",
            ).grid(row=row["value"], column=0, sticky="w", padx=(4, 14), pady=5)
            widget.grid(row=row["value"], column=1, sticky="ew", padx=(0, 4), pady=5)
            row["value"] += 1

        def entry(variable):
            widget = tk.Entry(
                settings_frame,
                textvariable=variable,
                relief="solid",
                bd=1,
                highlightthickness=1,
                highlightbackground="#dbe3ef",
                highlightcolor="#2563eb",
                bg="#ffffff",
                fg="#0f172a",
                insertbackground="#0f172a",
                font=("", 10),
            )
            return widget

        def combo(variable, values, readonly=False):
            widget = ttk.Combobox(
                settings_frame,
                textvariable=variable,
                state="readonly" if readonly else tk.NORMAL,
                values=values,
                font=("", 10),
            )
            return widget

        def check(text, variable):
            return tk.Checkbutton(
                settings_frame,
                text=text,
                variable=variable,
                bg="#ffffff",
                fg="#334155",
                activebackground="#ffffff",
                selectcolor="#ffffff",
                anchor="w",
                font=("", 9, "bold"),
            )

        section("设备设置")
        self.input_device_var = tk.StringVar()
        self.input_combo = combo(self.input_device_var, [f"{d.index}: {d.name}" for d in self.input_devices], True)
        if self.config.input_device_index is not None:
            for val in self.input_combo["values"]:
                if val.startswith(f"{self.config.input_device_index}:"):
                    self.input_combo.set(val)
                    break
        if not self.input_combo.get() and self.input_devices:
            self.input_combo.current(0)
        add_field("输入设备", self.input_combo)

        section("语言与模型")
        self.input_lang_var = tk.StringVar(value=self.config.input_language)
        self.input_lang_combo = combo(self.input_lang_var, ["en", "zh", "fr", "es", "de", "ja", "ko"])
        add_field("输入语言", self.input_lang_combo)

        self.target_lang_var = tk.StringVar(value=self.config.translation_language)
        self.target_lang_combo = combo(self.target_lang_var, ["en", "zh", "fr", "es", "de", "ja", "ko"])
        add_field("目标语言", self.target_lang_combo)

        self.asr_provider_var = tk.StringVar(value=self.config.asr_provider)
        self.asr_provider_combo = combo(self.asr_provider_var, ASR_PROVIDER_OPTIONS, True)
        add_field("ASR Provider", self.asr_provider_combo)

        self.whisper_model_var = tk.StringVar(value=self.config.whisper_model)
        self.whisper_model_combo = combo(self.whisper_model_var, WHISPER_MODEL_OPTIONS)
        add_field("识别模型", self.whisper_model_combo)

        self.cloud_asr_model_var = tk.StringVar(value=self.config.cloud_asr_model)
        self.cloud_asr_model_entry = entry(self.cloud_asr_model_var)
        add_field("云端ASR模型", self.cloud_asr_model_entry)

        self.cloud_asr_base_url_var = tk.StringVar(value=self.config.cloud_asr_base_url or "")
        self.cloud_asr_base_url_entry = entry(self.cloud_asr_base_url_var)
        add_field("云端ASR地址", self.cloud_asr_base_url_entry)

        self.translation_model_var = tk.StringVar(value=self.config.openai_model)
        self.translation_model_combo = combo(self.translation_model_var, list(TRANSLATION_MODELS))
        add_field("翻译模型", self.translation_model_combo)

        self.topic_var = tk.StringVar(value=self.config.topic)
        self.topic_entry = entry(self.topic_var)
        add_field("主题提示", self.topic_entry)

        self.whisper_initial_prompt_var = tk.StringVar(value=self.config.whisper_initial_prompt)
        self.whisper_initial_prompt_entry = entry(self.whisper_initial_prompt_var)
        add_field("识别提示", self.whisper_initial_prompt_entry)

        section("高级参数", "#7c3aed")
        self.pause_threshold_var = tk.StringVar(value=str(self.config.pause_threshold))
        self.pause_threshold_entry = entry(self.pause_threshold_var)
        add_field("停顿阈值 (秒)", self.pause_threshold_entry)

        self.capture_mode_var = tk.StringVar(value="vad" if self.config.vad_enabled else self.config.audio_capture_mode)
        self.capture_mode_combo = combo(self.capture_mode_var, ["legacy", "vad"], True)
        add_field("采集模式", self.capture_mode_combo)

        self.vad_engine_var = tk.StringVar(value=self.config.vad_engine)
        self.vad_engine_combo = combo(self.vad_engine_var, ["energy", "webrtcvad"], True)
        add_field("VAD 引擎", self.vad_engine_combo)

        self.vad_aggressiveness_var = tk.StringVar(value=str(self.config.vad_aggressiveness))
        self.vad_aggressiveness_entry = entry(self.vad_aggressiveness_var)
        add_field("VAD 级别", self.vad_aggressiveness_entry)

        self.vad_pre_roll_ms_var = tk.StringVar(value=str(self.config.vad_pre_roll_ms))
        self.vad_pre_roll_ms_entry = entry(self.vad_pre_roll_ms_var)
        add_field("预录(ms)", self.vad_pre_roll_ms_entry)

        self.vad_end_silence_ms_var = tk.StringVar(value=str(self.config.vad_end_silence_ms))
        self.vad_end_silence_ms_entry = entry(self.vad_end_silence_ms_var)
        add_field("静音(ms)", self.vad_end_silence_ms_entry)

        self.min_segment_seconds_var = tk.StringVar(value=str(self.config.min_segment_seconds))
        self.min_segment_seconds_entry = entry(self.min_segment_seconds_var)
        add_field("最短片段(s)", self.min_segment_seconds_entry)

        self.max_segment_seconds_var = tk.StringVar(value=str(self.config.max_segment_seconds))
        self.max_segment_seconds_entry = entry(self.max_segment_seconds_var)
        add_field("最长片段(s)", self.max_segment_seconds_entry)

        self.device_var = tk.StringVar(value=self.config.whisper_device)
        self.device_combo = combo(self.device_var, ["auto", "cpu", "cuda"], True)
        add_field("推理设备", self.device_combo)

        self.whisper_beam_size_var = tk.StringVar(value=str(self.config.whisper_beam_size))
        self.whisper_beam_size_entry = entry(self.whisper_beam_size_var)
        add_field("Beam Size", self.whisper_beam_size_entry)

        self.whisper_best_of_var = tk.StringVar(value=str(self.config.whisper_best_of))
        self.whisper_best_of_entry = entry(self.whisper_best_of_var)
        add_field("Best Of", self.whisper_best_of_entry)

        self.whisper_temperature_var = tk.StringVar(value=str(self.config.whisper_temperature))
        self.whisper_temperature_entry = entry(self.whisper_temperature_var)
        add_field("识别温度", self.whisper_temperature_entry)

        self.whisper_prompt_max_chars_var = tk.StringVar(value=str(self.config.whisper_prompt_max_chars))
        self.whisper_prompt_max_chars_entry = entry(self.whisper_prompt_max_chars_var)
        add_field("提示长度", self.whisper_prompt_max_chars_entry)

        self.whisper_context_var = tk.BooleanVar(value=self.config.whisper_condition_on_previous_text)
        self.whisper_context_check = check("上下文记忆", self.whisper_context_var)
        self.whisper_context_check.grid(row=row["value"], column=1, sticky="w", padx=(0, 4), pady=6)
        row["value"] += 1

        self.asr_correction_var = tk.BooleanVar(value=self.config.asr_correction_enabled)
        self.asr_correction_check = check("识别纠错", self.asr_correction_var)
        self.asr_correction_check.grid(row=row["value"], column=1, sticky="w", padx=(0, 4), pady=6)
        row["value"] += 1

        self.asr_correction_window_var = tk.StringVar(value=str(self.config.asr_correction_window))
        self.asr_correction_window_combo = combo(self.asr_correction_window_var, ["1", "2", "3"], True)
        add_field("识别纠错窗", self.asr_correction_window_combo)

        self.asr_correction_max_revisions_var = tk.StringVar(value=str(self.config.asr_correction_max_revisions))
        self.asr_correction_max_revisions_entry = entry(self.asr_correction_max_revisions_var)
        add_field("原文修正数", self.asr_correction_max_revisions_entry)

        section("字幕设置", "#2563eb")
        self.subtitle_font_size_var = tk.StringVar(value=str(self.config.subtitle_font_size))
        self.subtitle_font_size_entry = entry(self.subtitle_font_size_var)
        add_field("字体大小", self.subtitle_font_size_entry)

        self.subtitle_max_lines_var = tk.StringVar(value=str(self.config.subtitle_max_lines))
        self.subtitle_max_lines_combo = combo(self.subtitle_max_lines_var, ["3", "4", "5", "6"], True)
        add_field("悬浮字幕行数", self.subtitle_max_lines_combo)

        self.subtitle_bilingual_var = tk.BooleanVar(value=self.config.subtitle_bilingual)
        self.subtitle_bilingual_check = check("中英双语", self.subtitle_bilingual_var)
        self.subtitle_bilingual_check.config(command=self._apply_subtitle_options)
        self.subtitle_bilingual_check.grid(row=row["value"], column=1, sticky="w", padx=(0, 4), pady=6)
        row["value"] += 1

        self.subtitle_top_var = tk.BooleanVar(value=self.config.subtitle_always_on_top)
        self.subtitle_top_check = check("字幕窗置顶", self.subtitle_top_var)
        self.subtitle_top_check.config(command=self._apply_subtitle_options)
        self.subtitle_top_check.grid(row=row["value"], column=1, sticky="w", padx=(0, 4), pady=6)
        row["value"] += 1

        section("运行状态", "#16a34a")
        for variable in (
            self.audio_level_var,
            self.speech_state_var,
            self.segment_state_var,
            self.latency_state_var,
            self.queue_state_var,
        ):
            tk.Label(
                settings_frame,
                textvariable=variable,
                bg="#ffffff",
                fg="#475569",
                font=("", 9),
                anchor="w",
                justify="left",
                wraplength=330,
            ).grid(row=row["value"], column=0, columnspan=2, sticky="ew", padx=4, pady=2)
            row["value"] += 1

        right = tk.Frame(body, bg="#f6f8fb")
        right.grid(row=0, column=1, sticky="nsew")
        right.grid_rowconfigure(0, weight=3)
        right.grid_rowconfigure(1, weight=2)
        right.grid_columnconfigure(0, weight=1)

        def card(parent, row_index, title, accent, dark=False):
            frame = tk.Frame(parent, bg="#ffffff", bd=0, highlightthickness=1, highlightbackground="#e2e8f0")
            frame.grid(row=row_index, column=0, sticky="nsew", pady=(0, 16) if row_index == 0 else (0, 0))
            frame.grid_columnconfigure(0, weight=1)
            frame.grid_rowconfigure(1, weight=1)
            header = tk.Frame(frame, bg="#ffffff")
            header.grid(row=0, column=0, sticky="ew", padx=18, pady=(14, 10))
            header.grid_columnconfigure(1, weight=1)
            tk.Label(
                header,
                text=accent,
                bg="#ffffff",
                fg="#2563eb",
                font=("", 12, "bold"),
                width=2,
            ).grid(row=0, column=0, sticky="w")
            tk.Label(
                header,
                text=title,
                bg="#ffffff",
                fg="#0f172a",
                font=("", 12, "bold"),
            ).grid(row=0, column=1, sticky="w", padx=(6, 0))
            return frame, header

        subtitle_card, subtitle_header = card(right, 0, "中文字幕", "A")
        tk.Button(
            subtitle_header,
            text="清空",
            command=self.clear_subtitles,
            bg="#ffffff",
            fg="#475569",
            activebackground="#f1f5f9",
            relief="flat",
            padx=10,
            pady=4,
        ).grid(row=0, column=2, sticky="e", padx=(0, 4))
        tk.Button(
            subtitle_header,
            text="复制",
            command=self.copy_subtitles,
            bg="#ffffff",
            fg="#475569",
            activebackground="#f1f5f9",
            relief="flat",
            padx=10,
            pady=4,
        ).grid(row=0, column=3, sticky="e")

        self.subtitle_area = scrolledtext.ScrolledText(
            subtitle_card,
            wrap="word",
            relief="flat",
            borderwidth=0,
            font=("", 21),
            bg="#0f172a",
            fg="#f8fafc",
            insertbackground="#f8fafc",
            padx=22,
            pady=18,
        )
        self.subtitle_area.grid(row=1, column=0, sticky="nsew", padx=18, pady=(0, 18))
        self.subtitle_area.tag_configure("placeholder", foreground="#94a3b8")
        self.subtitle_area.insert(tk.END, "听到的内容和翻译将实时显示在这里...", "placeholder")

        log_card, log_header = card(right, 1, "运行日志", "L")
        tk.Button(
            log_header,
            text="清空",
            command=self.clear_logs,
            bg="#ffffff",
            fg="#475569",
            activebackground="#f1f5f9",
            relief="flat",
            padx=10,
            pady=4,
        ).grid(row=0, column=2, sticky="e", padx=(0, 4))
        tk.Button(
            log_header,
            text="复制",
            command=self.copy_logs,
            bg="#ffffff",
            fg="#475569",
            activebackground="#f1f5f9",
            relief="flat",
            padx=10,
            pady=4,
        ).grid(row=0, column=3, sticky="e")

        self.log_area = scrolledtext.ScrolledText(
            log_card,
            wrap="word",
            relief="flat",
            borderwidth=0,
            font=("", 10),
            bg="#f8fafc",
            fg="#334155",
            insertbackground="#334155",
            padx=16,
            pady=14,
        )
        self.log_area.grid(row=1, column=0, sticky="nsew", padx=18, pady=(0, 18))
        self.log_area.tag_configure("placeholder", foreground="#94a3b8")
        self.log_area.insert(tk.END, "运行日志将显示在这里...", "placeholder")

        bottom = tk.Frame(surface, bg="#ffffff", bd=0, highlightthickness=1, highlightbackground="#e2e8f0", height=66)
        bottom.grid(row=1, column=0, columnspan=2, sticky="ew")
        bottom.grid_columnconfigure(2, weight=1)
        bottom.grid_propagate(False)

        status_chip = tk.Frame(bottom, bg="#ecfdf5")
        status_chip.grid(row=0, column=0, padx=(22, 10), pady=16, sticky="w")
        tk.Label(status_chip, text="●", bg="#ecfdf5", fg="#22c55e", font=("", 10, "bold")).pack(side=tk.LEFT, padx=(8, 4))
        self.status_label = tk.Label(
            status_chip,
            textvariable=self.status_var,
            bg="#ecfdf5",
            fg="#334155",
            font=("", 9, "bold"),
            padx=8,
            pady=5,
        )
        self.status_label.pack(side=tk.LEFT)

        tk.Label(
            bottom,
            text="设备已连接" if self.input_devices else "未检测到输入设备",
            bg="#f1f5f9",
            fg="#475569",
            font=("", 9, "bold"),
            padx=14,
            pady=7,
        ).grid(row=0, column=1, pady=16, sticky="w")

        actions = tk.Frame(bottom, bg="#ffffff")
        actions.grid(row=0, column=3, padx=22, pady=12, sticky="e")

        self.subtitle_window_btn = tk.Button(
            actions,
            text="打开字幕窗",
            command=self.open_subtitle_window,
            bg="#ffffff",
            fg="#334155",
            activebackground="#f1f5f9",
            relief="solid",
            bd=1,
            padx=14,
            pady=8,
        )
        self.subtitle_window_btn.pack(side=tk.LEFT, padx=(0, 8))

        self.clear_subtitles_btn = tk.Button(
            actions,
            text="清空字幕",
            command=self.clear_subtitles,
            bg="#ffffff",
            fg="#334155",
            activebackground="#f1f5f9",
            relief="solid",
            bd=1,
            padx=14,
            pady=8,
        )
        self.clear_subtitles_btn.pack(side=tk.LEFT, padx=(0, 8))

        self.start_btn = tk.Button(
            actions,
            text="开始收音",
            command=self.start_listening,
            bg="#2563eb",
            fg="#ffffff",
            activebackground="#1d4ed8",
            activeforeground="#ffffff",
            relief="flat",
            padx=18,
            pady=9,
            font=("", 10, "bold"),
        )
        self.start_btn.pack(side=tk.LEFT, padx=(0, 8))

        self.pause_btn = tk.Button(
            actions,
            text="暂停",
            command=self.toggle_pause,
            state=tk.DISABLED,
            bg="#e5e7eb",
            fg="#64748b",
            disabledforeground="#94a3b8",
            activebackground="#dbe3ef",
            activeforeground="#334155",
            relief="flat",
            padx=18,
            pady=9,
            font=("", 10, "bold"),
        )
        self.pause_btn.pack(side=tk.LEFT, padx=(0, 8))

        self.stop_btn = tk.Button(
            actions,
            text="停止",
            command=self.stop_listening,
            state=tk.DISABLED,
            bg="#e5e7eb",
            fg="#64748b",
            disabledforeground="#94a3b8",
            activebackground="#dbe3ef",
            activeforeground="#334155",
            relief="flat",
            padx=18,
            pady=9,
            font=("", 10, "bold"),
        )
        self.stop_btn.pack(side=tk.LEFT)
        
    def _create_main_tab(self):
        # Main container for 2-column layout
        container = ttk.Frame(self.main_tab, padding=(18, 16, 18, 18), style="App.TFrame")
        container.pack(fill="both", expand=True)

        # Left Panel: Settings
        settings_shell = tk.Frame(container, bg="#ffffff", bd=0, highlightthickness=1, highlightbackground="#e5e7eb")
        settings_shell.pack(side=tk.LEFT, fill="y", expand=False, padx=(0, 16))

        settings_canvas = tk.Canvas(
            settings_shell,
            bg="#ffffff",
            bd=0,
            highlightthickness=0,
            width=340,
        )
        settings_scrollbar = ttk.Scrollbar(settings_shell, orient="vertical", command=settings_canvas.yview)
        settings_frame = tk.Frame(settings_canvas, bg="#ffffff")
        settings_window = settings_canvas.create_window((0, 0), window=settings_frame, anchor="nw")

        def update_scroll_region(_event):
            settings_canvas.configure(scrollregion=settings_canvas.bbox("all"))

        def update_settings_width(event):
            settings_canvas.itemconfigure(settings_window, width=event.width)

        settings_frame.bind("<Configure>", update_scroll_region)
        settings_canvas.bind("<Configure>", update_settings_width)
        settings_canvas.configure(yscrollcommand=settings_scrollbar.set)
        settings_canvas.pack(side=tk.LEFT, fill="both", expand=True, padx=(10, 0), pady=10)
        settings_scrollbar.pack(side=tk.RIGHT, fill="y", padx=(0, 4), pady=10)
        
        # Configure grid weights for settings
        settings_frame.columnconfigure(1, weight=1)

        # Right Panel: Logs
        log_frame = ttk.Frame(container, style="App.TFrame")
        log_frame.pack(side=tk.LEFT, fill="both", expand=True)
        
        self.row_counter = 0
        
        def add_setting(label_text, component, col=1, sticky="ew"):
            # Label (Right aligned)
            if label_text:
                tk.Label(
                    settings_frame,
                    text=label_text,
                    bg="#ffffff",
                    fg="#4b5563",
                    font=("", 9),
                    anchor="w",
                    width=10,
                ).grid(
                    row=self.row_counter, column=0, padx=(8, 8), pady=5, sticky="w"
                )
            # Component
            component.grid(row=self.row_counter, column=col, padx=(0, 8), pady=5, sticky=sticky)
            self.row_counter += 1

        def add_separator(title):
            if self.row_counter:
                tk.Frame(settings_frame, bg="#e5e7eb", height=1).grid(
                    row=self.row_counter, column=0, columnspan=2, sticky="ew", padx=8, pady=(14, 10)
                )
                self.row_counter += 1
            tk.Label(
                settings_frame,
                text=title,
                bg="#ffffff",
                fg="#374151",
                font=("", 10, "bold"),
            ).grid(
                row=self.row_counter, column=0, columnspan=2, sticky="w", padx=8, pady=(4, 6)
            )
            self.row_counter += 1

        # --- Device Settings ---
        add_separator("设备设置")

        # Input Device
        self.input_device_var = tk.StringVar()
        self.input_combo = ttk.Combobox(settings_frame, textvariable=self.input_device_var, state="readonly")
        self.input_combo['values'] = [f"{d.index}: {d.name}" for d in self.input_devices]
        if self.config.input_device_index is not None:
            for val in self.input_combo['values']:
                if val.startswith(f"{self.config.input_device_index}:"):
                    self.input_combo.set(val)
                    break
        if not self.input_combo.get() and self.input_devices:
             self.input_combo.current(0)
        add_setting("输入设备", self.input_combo)

        # --- Language & Model Settings ---
        add_separator("语言与模型")

        # Input Language
        self.input_lang_var = tk.StringVar(value=self.config.input_language)
        self.input_lang_combo = ttk.Combobox(settings_frame, textvariable=self.input_lang_var)
        self.input_lang_combo['values'] = ['en', 'zh', 'fr', 'es', 'de', 'ja', 'ko']
        add_setting("输入语言", self.input_lang_combo)

        # Target Language
        self.target_lang_var = tk.StringVar(value=self.config.translation_language)
        self.target_lang_combo = ttk.Combobox(settings_frame, textvariable=self.target_lang_var)
        self.target_lang_combo['values'] = ['en', 'zh', 'fr', 'es', 'de', 'ja', 'ko']
        add_setting("目标语言", self.target_lang_combo)

        self.asr_provider_var = tk.StringVar(value=self.config.asr_provider)
        self.asr_provider_combo = ttk.Combobox(
            settings_frame,
            textvariable=self.asr_provider_var,
            state="readonly",
        )
        self.asr_provider_combo["values"] = ASR_PROVIDER_OPTIONS
        add_setting("ASR Provider", self.asr_provider_combo)

        self.whisper_model_var = tk.StringVar(value=self.config.whisper_model)
        self.whisper_model_combo = ttk.Combobox(settings_frame, textvariable=self.whisper_model_var)
        self.whisper_model_combo["values"] = WHISPER_MODEL_OPTIONS
        add_setting("识别模型", self.whisper_model_combo)

        self.cloud_asr_model_var = tk.StringVar(value=self.config.cloud_asr_model)
        self.cloud_asr_model_entry = tk.Entry(
            settings_frame,
            textvariable=self.cloud_asr_model_var,
            relief="solid",
            bd=1,
            highlightthickness=0,
        )
        add_setting("云端ASR模型", self.cloud_asr_model_entry)

        self.cloud_asr_base_url_var = tk.StringVar(value=self.config.cloud_asr_base_url or "")
        self.cloud_asr_base_url_entry = tk.Entry(
            settings_frame,
            textvariable=self.cloud_asr_base_url_var,
            relief="solid",
            bd=1,
            highlightthickness=0,
        )
        add_setting("云端ASR地址", self.cloud_asr_base_url_entry)

        # Translation Model
        self.translation_model_var = tk.StringVar(value=self.config.openai_model)
        self.translation_model_combo = ttk.Combobox(settings_frame, textvariable=self.translation_model_var)
        self.translation_model_combo['values'] = list(TRANSLATION_MODELS)
        add_setting("翻译模型", self.translation_model_combo)

        self.topic_var = tk.StringVar(value=self.config.topic)
        self.topic_entry = tk.Entry(
            settings_frame,
            textvariable=self.topic_var,
            relief="solid",
            bd=1,
            highlightthickness=0,
        )
        add_setting("主题提示", self.topic_entry)

        self.whisper_initial_prompt_var = tk.StringVar(value=self.config.whisper_initial_prompt)
        self.whisper_initial_prompt_entry = tk.Entry(
            settings_frame,
            textvariable=self.whisper_initial_prompt_var,
            relief="solid",
            bd=1,
            highlightthickness=0,
        )
        add_setting("识别提示", self.whisper_initial_prompt_entry)

        # --- Advanced Settings ---
        add_separator("高级参数")

        # Pause Threshold
        self.pause_threshold_var = tk.StringVar(value=str(self.config.pause_threshold))
        self.pause_threshold_entry = tk.Entry(
            settings_frame,
            textvariable=self.pause_threshold_var,
            relief="solid",
            bd=1,
            highlightthickness=0,
        )
        add_setting("停顿阈值 (秒)", self.pause_threshold_entry)

        self.capture_mode_var = tk.StringVar(
            value="vad" if self.config.vad_enabled else self.config.audio_capture_mode
        )
        self.capture_mode_combo = ttk.Combobox(
            settings_frame,
            textvariable=self.capture_mode_var,
            state="readonly",
        )
        self.capture_mode_combo["values"] = ["legacy", "vad"]
        add_setting("采集模式", self.capture_mode_combo)

        self.vad_engine_var = tk.StringVar(value=self.config.vad_engine)
        self.vad_engine_combo = ttk.Combobox(
            settings_frame,
            textvariable=self.vad_engine_var,
            state="readonly",
        )
        self.vad_engine_combo["values"] = ["energy", "webrtcvad"]
        add_setting("VAD 引擎", self.vad_engine_combo)

        self.vad_aggressiveness_var = tk.StringVar(value=str(self.config.vad_aggressiveness))
        self.vad_aggressiveness_entry = tk.Entry(
            settings_frame,
            textvariable=self.vad_aggressiveness_var,
            relief="solid",
            bd=1,
            highlightthickness=0,
        )
        add_setting("VAD 级别", self.vad_aggressiveness_entry)

        self.vad_pre_roll_ms_var = tk.StringVar(value=str(self.config.vad_pre_roll_ms))
        self.vad_pre_roll_ms_entry = tk.Entry(
            settings_frame,
            textvariable=self.vad_pre_roll_ms_var,
            relief="solid",
            bd=1,
            highlightthickness=0,
        )
        add_setting("预录(ms)", self.vad_pre_roll_ms_entry)

        self.vad_end_silence_ms_var = tk.StringVar(value=str(self.config.vad_end_silence_ms))
        self.vad_end_silence_ms_entry = tk.Entry(
            settings_frame,
            textvariable=self.vad_end_silence_ms_var,
            relief="solid",
            bd=1,
            highlightthickness=0,
        )
        add_setting("静音(ms)", self.vad_end_silence_ms_entry)

        self.min_segment_seconds_var = tk.StringVar(value=str(self.config.min_segment_seconds))
        self.min_segment_seconds_entry = tk.Entry(
            settings_frame,
            textvariable=self.min_segment_seconds_var,
            relief="solid",
            bd=1,
            highlightthickness=0,
        )
        add_setting("最短片段(s)", self.min_segment_seconds_entry)

        self.max_segment_seconds_var = tk.StringVar(value=str(self.config.max_segment_seconds))
        self.max_segment_seconds_entry = tk.Entry(
            settings_frame,
            textvariable=self.max_segment_seconds_var,
            relief="solid",
            bd=1,
            highlightthickness=0,
        )
        add_setting("最长片段(s)", self.max_segment_seconds_entry)

        # Inference Device
        self.device_var = tk.StringVar(value=self.config.whisper_device)
        self.device_combo = ttk.Combobox(settings_frame, textvariable=self.device_var, state="readonly")
        self.device_combo['values'] = ['auto', 'cpu', 'cuda']
        add_setting("推理设备", self.device_combo)

        self.whisper_beam_size_var = tk.StringVar(value=str(self.config.whisper_beam_size))
        self.whisper_beam_size_entry = tk.Entry(
            settings_frame,
            textvariable=self.whisper_beam_size_var,
            relief="solid",
            bd=1,
            highlightthickness=0,
        )
        add_setting("Beam Size", self.whisper_beam_size_entry)

        self.whisper_best_of_var = tk.StringVar(value=str(self.config.whisper_best_of))
        self.whisper_best_of_entry = tk.Entry(
            settings_frame,
            textvariable=self.whisper_best_of_var,
            relief="solid",
            bd=1,
            highlightthickness=0,
        )
        add_setting("Best Of", self.whisper_best_of_entry)

        self.whisper_temperature_var = tk.StringVar(value=str(self.config.whisper_temperature))
        self.whisper_temperature_entry = tk.Entry(
            settings_frame,
            textvariable=self.whisper_temperature_var,
            relief="solid",
            bd=1,
            highlightthickness=0,
        )
        add_setting("识别温度", self.whisper_temperature_entry)

        self.whisper_prompt_max_chars_var = tk.StringVar(value=str(self.config.whisper_prompt_max_chars))
        self.whisper_prompt_max_chars_entry = tk.Entry(
            settings_frame,
            textvariable=self.whisper_prompt_max_chars_var,
            relief="solid",
            bd=1,
            highlightthickness=0,
        )
        add_setting("提示长度", self.whisper_prompt_max_chars_entry)

        self.whisper_context_var = tk.BooleanVar(value=self.config.whisper_condition_on_previous_text)
        self.whisper_context_check = tk.Checkbutton(
            settings_frame,
            text="上下文记忆",
            variable=self.whisper_context_var,
            bg="#ffffff",
            fg="#374151",
            activebackground="#ffffff",
            selectcolor="#ffffff",
            anchor="w",
        )
        add_setting("", self.whisper_context_check)

        self.asr_correction_var = tk.BooleanVar(value=self.config.asr_correction_enabled)
        self.asr_correction_check = tk.Checkbutton(
            settings_frame,
            text="识别纠错",
            variable=self.asr_correction_var,
            bg="#ffffff",
            fg="#374151",
            activebackground="#ffffff",
            selectcolor="#ffffff",
            anchor="w",
        )
        add_setting("", self.asr_correction_check)

        self.asr_correction_window_var = tk.StringVar(value=str(self.config.asr_correction_window))
        self.asr_correction_window_combo = ttk.Combobox(
            settings_frame,
            textvariable=self.asr_correction_window_var,
            state="readonly",
        )
        self.asr_correction_window_combo["values"] = ["1", "2", "3"]
        add_setting("识别纠错窗", self.asr_correction_window_combo)

        self.asr_correction_max_revisions_var = tk.StringVar(
            value=str(self.config.asr_correction_max_revisions)
        )
        self.asr_correction_max_revisions_entry = tk.Entry(
            settings_frame,
            textvariable=self.asr_correction_max_revisions_var,
            relief="solid",
            bd=1,
            highlightthickness=0,
        )
        add_setting("原文修正数", self.asr_correction_max_revisions_entry)

        # --- Subtitle Settings ---
        add_separator("字幕设置")

        self.subtitle_font_size_var = tk.StringVar(value=str(self.config.subtitle_font_size))
        self.subtitle_font_size_entry = tk.Entry(
            settings_frame,
            textvariable=self.subtitle_font_size_var,
            relief="solid",
            bd=1,
            highlightthickness=0,
        )
        add_setting("字体大小", self.subtitle_font_size_entry)

        self.subtitle_max_lines_var = tk.StringVar(value=str(self.config.subtitle_max_lines))
        self.subtitle_max_lines_combo = ttk.Combobox(
            settings_frame,
            textvariable=self.subtitle_max_lines_var,
            state="readonly",
        )
        self.subtitle_max_lines_combo["values"] = ["3", "4", "5", "6"]
        add_setting("悬浮字幕行数", self.subtitle_max_lines_combo)

        self.subtitle_bilingual_var = tk.BooleanVar(value=self.config.subtitle_bilingual)
        self.subtitle_bilingual_check = tk.Checkbutton(
            settings_frame,
            text="中英双语",
            variable=self.subtitle_bilingual_var,
            command=self._apply_subtitle_options,
            bg="#ffffff",
            fg="#374151",
            activebackground="#ffffff",
            selectcolor="#ffffff",
            anchor="w",
        )
        add_setting("", self.subtitle_bilingual_check)

        self.subtitle_top_var = tk.BooleanVar(value=self.config.subtitle_always_on_top)
        self.subtitle_top_check = tk.Checkbutton(
            settings_frame,
            text="字幕窗置顶",
            variable=self.subtitle_top_var,
            command=self._apply_subtitle_options,
            bg="#ffffff",
            fg="#374151",
            activebackground="#ffffff",
            selectcolor="#ffffff",
            anchor="w",
        )
        add_setting("", self.subtitle_top_check)
        
        # --- Controls ---
        btn_frame = tk.Frame(settings_frame, bg="#ffffff")
        btn_frame.grid(row=self.row_counter, column=0, columnspan=2, sticky="ew", padx=8, pady=(18, 10))
        btn_frame.columnconfigure(0, weight=1)
        btn_frame.columnconfigure(1, weight=1)
        btn_frame.columnconfigure(2, weight=1)
        self.row_counter += 1
        
        self.start_btn = tk.Button(
            btn_frame,
            text="开始收音",
            command=self.start_listening,
            bg="#2563eb",
            fg="#ffffff",
            activebackground="#1d4ed8",
            activeforeground="#ffffff",
            relief="flat",
            padx=14,
            pady=9,
            font=("", 10, "bold"),
        )
        self.start_btn.grid(row=0, column=0, sticky="ew", padx=(0, 4))

        self.pause_btn = tk.Button(
            btn_frame,
            text="暂停",
            command=self.toggle_pause,
            state=tk.DISABLED,
            bg="#e5e7eb",
            fg="#6b7280",
            disabledforeground="#9ca3af",
            activebackground="#d1d5db",
            activeforeground="#374151",
            relief="flat",
            padx=14,
            pady=9,
            font=("", 10, "bold"),
        )
        self.pause_btn.grid(row=0, column=1, sticky="ew", padx=(4, 4))
        
        self.stop_btn = tk.Button(
            btn_frame,
            text="停止",
            command=self.stop_listening,
            state=tk.DISABLED,
            bg="#e5e7eb",
            fg="#374151",
            activebackground="#d1d5db",
            activeforeground="#111827",
            relief="flat",
            padx=14,
            pady=9,
            font=("", 10, "bold"),
        )
        self.stop_btn.grid(row=0, column=2, sticky="ew", padx=(4, 0))

        subtitle_btn_frame = tk.Frame(settings_frame, bg="#ffffff")
        subtitle_btn_frame.grid(row=self.row_counter, column=0, columnspan=2, sticky="ew", padx=8, pady=(0, 12))
        subtitle_btn_frame.columnconfigure(0, weight=1)
        subtitle_btn_frame.columnconfigure(1, weight=1)
        self.row_counter += 1

        self.subtitle_window_btn = tk.Button(
            subtitle_btn_frame,
            text="打开字幕窗",
            command=self.open_subtitle_window,
            bg="#f9fafb",
            fg="#374151",
            activebackground="#eef2ff",
            activeforeground="#1e40af",
            relief="solid",
            bd=1,
            padx=10,
            pady=8,
        )
        self.subtitle_window_btn.grid(row=0, column=0, sticky="ew", padx=(0, 6))

        self.clear_subtitles_btn = tk.Button(
            subtitle_btn_frame,
            text="清空字幕",
            command=self.clear_subtitles,
            bg="#f9fafb",
            fg="#374151",
            activebackground="#fef2f2",
            activeforeground="#991b1b",
            relief="solid",
            bd=1,
            padx=10,
            pady=8,
        )
        self.clear_subtitles_btn.grid(row=0, column=1, sticky="ew", padx=(6, 0))

        status_box = tk.Frame(settings_frame, bg="#eff6ff", bd=0, highlightthickness=1, highlightbackground="#bfdbfe")
        status_box.grid(row=self.row_counter, column=0, columnspan=2, sticky="ew", padx=8, pady=(0, 12))
        status_box.columnconfigure(0, weight=1)
        tk.Label(
            status_box,
            text="状态",
            bg="#eff6ff",
            fg="#1e40af",
            font=("", 9, "bold"),
        ).grid(row=0, column=0, sticky="w", padx=12, pady=(10, 2))
        self.status_label = tk.Label(
            status_box,
            textvariable=self.status_var,
            bg="#eff6ff",
            fg="#1e3a8a",
            wraplength=260,
            justify="left",
            anchor="w",
        )
        self.status_label.grid(row=1, column=0, sticky="ew", padx=12, pady=(0, 10))
        metrics_frame = tk.Frame(status_box, bg="#eff6ff")
        metrics_frame.grid(row=2, column=0, sticky="ew", padx=12, pady=(0, 10))
        metrics_frame.columnconfigure(0, weight=1)
        for row_index, variable in enumerate(
            (
                self.audio_level_var,
                self.speech_state_var,
                self.segment_state_var,
                self.latency_state_var,
                self.queue_state_var,
            )
        ):
            tk.Label(
                metrics_frame,
                textvariable=variable,
                bg="#eff6ff",
                fg="#1e3a8a",
                font=("", 9),
                anchor="w",
                justify="left",
            ).grid(row=row_index, column=0, sticky="ew", pady=1)
        self.row_counter += 1

        # --- Subtitle and Log Areas ---
        subtitle_card = tk.Frame(log_frame, bg="#ffffff", bd=0, highlightthickness=1, highlightbackground="#e5e7eb")
        subtitle_card.pack(fill="both", expand=True, pady=(0, 14))
        tk.Label(
            subtitle_card,
            text="中文字幕",
            bg="#ffffff",
            fg="#111827",
            font=("", 12, "bold"),
        ).pack(anchor="w", padx=16, pady=(14, 8))
        self.subtitle_area = scrolledtext.ScrolledText(
            subtitle_card,
            width=52,
            height=14,
            wrap="word",
            relief="flat",
            borderwidth=0,
            font=("", 20),
            bg="#111827",
            fg="#f9fafb",
            insertbackground="#f9fafb",
            padx=18,
            pady=16,
        )
        self.subtitle_area.pack(fill="both", expand=True, padx=16, pady=(0, 16))

        log_card = tk.Frame(log_frame, bg="#ffffff", bd=0, highlightthickness=1, highlightbackground="#e5e7eb")
        log_card.pack(fill="x", expand=False)
        tk.Label(
            log_card,
            text="运行日志",
            bg="#ffffff",
            fg="#374151",
            font=("", 10, "bold"),
        ).pack(anchor="w", padx=16, pady=(12, 6))
        self.log_area = scrolledtext.ScrolledText(
            log_card,
            width=52,
            height=9,
            wrap="word",
            relief="flat",
            borderwidth=0,
            font=("", 10),
            bg="#f9fafb",
            fg="#1f2937",
            insertbackground="#1f2937",
            padx=12,
            pady=10,
        )
        self.log_area.pack(fill="x", expand=False, padx=16, pady=(0, 14))

    def _create_settings_tab(self):
        settings_container = ttk.Frame(self.settings_tab, padding=(18, 16, 18, 18), style="App.TFrame")
        settings_container.pack(fill="both", expand=True)

        tk.Label(
            settings_container,
            text="环境配置",
            bg="#f3f4f6",
            fg="#111827",
            font=("", 14, "bold"),
        ).pack(anchor="w", pady=(0, 10))
        
        self.env_text = scrolledtext.ScrolledText(
            settings_container,
            width=80,
            height=25,
            relief="flat",
            borderwidth=0,
            bg="#ffffff",
            fg="#1f2937",
            insertbackground="#1f2937",
            padx=14,
            pady=12,
            font=("Consolas", 10),
        )
        self.env_text.pack(expand=True, fill="both")
        
        # Load .env content
        if os.path.exists(".env"):
            try:
                with open(".env", "r", encoding="utf-8") as f:
                    content = f.read()
                    self.env_text.insert(tk.END, content)
            except Exception as e:
                self.env_text.insert(tk.END, f"# Error loading .env: {e}")
        else:
             self.env_text.insert(tk.END, "# .env file not found. Create one here.\n")
             self.env_text.insert(tk.END, "OPENAI_API_KEY=your_key_here\n")
             self.env_text.insert(tk.END, "CLOUD_ASR_API_KEY=your_cloud_asr_key_here\n")
             self.env_text.insert(tk.END, "CLOUD_ASR_MODEL=whisper-1\n")

        btn_frame = tk.Frame(settings_container, bg="#f3f4f6")
        btn_frame.pack(anchor="e", pady=(12, 0))
        
        self.save_env_btn = tk.Button(btn_frame, text="保存配置", command=self.save_settings)
        self.save_env_btn.config(
            bg="#2563eb",
            fg="#ffffff",
            activebackground="#1d4ed8",
            activeforeground="#ffffff",
            relief="flat",
            padx=16,
            pady=9,
            font=("", 10, "bold"),
        )
        self.save_env_btn.pack()

    def save_settings(self):
        content = self.env_text.get("1.0", tk.END).strip()
        try:
            with open(".env", "w", encoding="utf-8") as f:
                f.write(content)
            
            # Reload environment variables
            load_dotenv(override=True)
            
            # Update config
            self.config.api_key = os.getenv("OPENAI_API_KEY", self.config.api_key)
            self.config.base_url = os.getenv("OPENAI_BASE_URL") or None
            self.config.openai_model = os.getenv("OPENAI_TRANSLATION_MODEL", self.config.openai_model)
            self.config.asr_provider = os.getenv("ASR_PROVIDER", self.config.asr_provider)
            self.config.scenario_preset = normalize_scenario_preset(
                os.getenv("SCENARIO_PRESET", self.config.scenario_preset)
            )
            dictionary_path_value = os.getenv("DICTIONARY_PATH")
            if dictionary_path_value:
                self.config.dictionary_path = Path(dictionary_path_value).expanduser()
            self.config.cloud_asr_api_key = os.getenv("CLOUD_ASR_API_KEY", self.config.cloud_asr_api_key)
            self.config.cloud_asr_base_url = os.getenv("CLOUD_ASR_BASE_URL") or None
            self.config.cloud_asr_model = os.getenv("CLOUD_ASR_MODEL", self.config.cloud_asr_model)
            self.config.dashscope_asr_api_key = os.getenv(
                "DASHSCOPE_ASR_API_KEY",
                self.config.dashscope_asr_api_key,
            )
            self.config.dashscope_asr_base_url = (
                os.getenv("DASHSCOPE_ASR_BASE_URL")
                or self.config.dashscope_asr_base_url
            )
            self.config.dashscope_asr_model = os.getenv(
                "DASHSCOPE_ASR_MODEL",
                self.config.dashscope_asr_model,
            )
            self.translation_model_var.set(self.config.openai_model)
            self.asr_provider_var.set(self.config.asr_provider)
            self.scenario_preset_var.set(scenario_label(self.config.scenario_preset))
            self.terminology_path_var.set(str(self.config.dictionary_path) if self.config.dictionary_path else "")
            if self.config.asr_provider == "dashscope_realtime":
                self.cloud_asr_model_var.set(self.config.dashscope_asr_model)
                self.cloud_asr_base_url_var.set(self.config.dashscope_asr_base_url)
            else:
                self.cloud_asr_model_var.set(self.config.cloud_asr_model)
                self.cloud_asr_base_url_var.set(self.config.cloud_asr_base_url or "")
            
            messagebox.showinfo("成功", "配置已保存并重新加载。")
        except Exception as e:
            messagebox.showerror("错误", f"保存配置失败: {e}")

    def _get_device_index(self, combo_value: str) -> int:
        return int(combo_value.split(":")[0])

    def _set_status(self, message: str) -> None:
        def _update():
            self.status_var.set(message)
        self.root.after(0, _update)

    def _current_input_language_code(self) -> str:
        value = getattr(self, "input_lang_var", None)
        raw = value.get() if value is not None else self.config.input_language
        return normalize_language_code(raw, default="en")

    def _current_target_language_code(self) -> str:
        value = getattr(self, "target_lang_var", None)
        raw = value.get() if value is not None else self.config.translation_language
        return normalize_language_code(raw, default="zh")

    def _language_status_text(self) -> str:
        source = language_label(getattr(self.config, "input_language", "en"))
        target = language_label(getattr(self.config, "translation_language", "zh"))
        return f"语言：{source} -> {target}"

    def _presentation_label(self, mode: str | None = None) -> str:
        normalized = normalize_presentation_mode(mode or getattr(self.config, "presentation_mode", "subtitle_only"))
        return PRESENTATION_MODE_LABELS.get(normalized, "仅字幕")

    def _presentation_selection_label(self, mode: str | None = None) -> str:
        normalized = normalize_presentation_mode(mode or getattr(self.config, "presentation_mode", "subtitle_only"))
        return f"{self._presentation_label(normalized)} ({normalized})"

    def _presentation_selection_labels(self) -> list[str]:
        return [self._presentation_selection_label(mode) for mode in PRESENTATION_MODES]

    def _current_presentation_mode_code(self) -> str:
        value = getattr(self, "presentation_mode_var", None)
        raw = value.get() if value is not None else getattr(self.config, "presentation_mode", "subtitle_only")
        return normalize_presentation_mode(raw, default="subtitle_only")

    def _presentation_status_text(self) -> str:
        return f"呈现：{self._presentation_label()}"

    def _apply_presentation_mode(self) -> None:
        mode = self._current_presentation_mode_code()
        coordinator = self._presentation_coordinator(mode)
        decision = coordinator.decision_for()
        enable_subtitle = decision.show_subtitle
        enable_tts = decision.create_tts_worker
        self.config.presentation_mode = mode
        self.config.enable_subtitle = enable_subtitle
        self.config.enable_tts = enable_tts
        self.presentation_mode_var.set(self._presentation_selection_label(mode))
        self.presentation_state_var.set(self._presentation_status_text())
        self.tts_state_var.set("语音：已开启，等待稳定译文" if enable_tts else "语音：关闭")
        if not enable_subtitle:
            self.subtitle_window.close()

    def _on_presentation_mode_selected(self, _event=None) -> None:
        self._apply_presentation_mode()

    def _presentation_coordinator(self, mode: str | None = None) -> PresentationCoordinator:
        return PresentationCoordinator.from_mode(
            mode or self._current_presentation_mode_code(),
            tts_speak_revisions=getattr(self.config, "tts_speak_revisions", False),
        )

    def _should_show_subtitles(self) -> bool:
        return self._presentation_coordinator().should_show_subtitle()

    def _subtitle_language_text(self) -> str:
        return f"输入：{language_label(getattr(self.config, 'input_language', 'en'))}"

    def _refresh_language_display(self) -> None:
        self.config.input_language = self._current_input_language_code()
        self.config.translation_language = self._current_target_language_code()
        self.language_state_var.set(self._language_status_text())
        self.subtitle_language_var.set(self._subtitle_language_text())

    def _selected_input_device(self) -> AudioDevice | None:
        selected_index = self.config.input_device_index
        combo = getattr(self, "input_combo", None)
        if combo is not None and combo.get():
            try:
                selected_index = self._get_device_index(combo.get())
            except (ValueError, IndexError):
                pass
        if selected_index is None and self.input_devices:
            return self.input_devices[0]
        for device in self.input_devices:
            if device.index == selected_index:
                return device
        return None

    def _output_device_selection_labels(self) -> list[str]:
        labels = ["默认输出设备"]
        labels.extend(f"{device.index}: {device.name}" for device in self.output_devices)
        return labels

    def _output_device_selection_label(self, selected_index: int | None) -> str:
        if selected_index is None:
            return "默认输出设备"
        for device in self.output_devices:
            if device.index == selected_index:
                return f"{device.index}: {device.name}"
        return "默认输出设备"

    def _current_output_device_index(self) -> int | None:
        value = getattr(self, "output_device_var", None)
        raw = value.get().strip() if value is not None else ""
        if not raw or raw == "默认输出设备":
            return None
        try:
            return int(raw.split(":", 1)[0])
        except (ValueError, IndexError):
            return None

    def _selected_output_device(self) -> AudioDevice | None:
        selected_index = self._current_output_device_index()
        if selected_index is None:
            return None
        for device in self.output_devices:
            if device.index == selected_index:
                return device
        return None

    def _current_output_target_type(self) -> str:
        selected = self._selected_output_device()
        if selected is None:
            return classify_output_target(None, is_default=True)
        return classify_output_target(selected.name)

    def _device_status_text(self, metrics: AudioMetrics | None = None) -> str:
        if metrics is not None and metrics.device_name:
            source_label = source_type_label(metrics.source_type)
            return f"设备：{metrics.device_name} / {metrics.sample_rate}Hz / {metrics.channels}ch / {source_label}"
        device = self._selected_input_device()
        if device is None:
            availability = getattr(self, "loopback_availability", None)
            if availability is not None and not availability.available:
                return f"设备：未检测到输入设备 / {availability.reason}"
            return "设备：未检测到输入设备"
        source_label = source_type_label(device.source_type)
        sample_rate = f"{device.default_sample_rate}Hz" if device.default_sample_rate else "采样率未知"
        return f"设备：{device.name} / {sample_rate} / {device.channels}ch / {source_label}"

    def _quality_label(self, quality: str) -> str:
        return {
            "good": "良好",
            "silent": "无输入",
            "low": "偏低",
            "high": "偏高",
            "clipping": "过载",
            "noisy": "噪声高",
            "unstable": "不稳定",
            "waiting": "等待",
        }.get(quality, "等待")

    def _hint_label(self, hint: str) -> str:
        return {
            "volume too low": "音量过低",
            "volume high": "音量偏高",
            "background noise high": "背景噪声高",
            "ok": "正常",
        }.get(hint, hint or "等待")

    def _on_audio_metrics(self, metrics: AudioMetrics) -> None:
        def _update():
            self.audio_meter_var.set(metrics.level_percent)
            quality = self._quality_label(metrics.quality)
            self.audio_quality_var.set(f"质量：{quality} / {self._hint_label(metrics.hint)}")
            self.audio_level_var.set(
                f"音量：{metrics.dbfs:.1f} dBFS / {metrics.level_percent:.0f}% / 峰值 {metrics.peak}"
            )
            noise = "等待采样" if metrics.noise_dbfs is None else f"{metrics.noise_dbfs:.1f} dBFS"
            self.audio_noise_var.set(f"噪声：{noise} / 削波 {metrics.clipping_ratio * 100:.1f}%")
            self.speech_state_var.set("VAD：人声触发" if metrics.is_speech else "VAD：静音/等待")
            self.segment_state_var.set(f"片段：{metrics.segment_ms / 1000:.1f}s")
            self.audio_recommendation_var.set(f"建议：{metrics.recommendation}")
            self.input_device_state_var.set(self._device_status_text(metrics))
        self.root.after(0, _update)

    def _on_pipeline_metrics(self, metrics: PipelineMetrics) -> None:
        def _update():
            snapshot = self.competition_metrics.observe_pipeline(metrics)
            parts = []
            if metrics.asr_ms is not None:
                parts.append(f"ASR {metrics.asr_ms:.0f}ms")
            if metrics.translation_ms is not None:
                parts.append(f"翻译 {metrics.translation_ms:.0f}ms")
            if metrics.tts_ms is not None:
                parts.append(f"TTS {metrics.tts_ms:.0f}ms")
            if metrics.total_ms is not None:
                parts.append(f"总延迟 {metrics.total_ms / 1000:.1f}s")
            latency_text = "耗时：" + (" / ".join(parts) if parts else "等待数据")
            self.latency_state_var.set(latency_text)
            if metrics.total_ms is not None:
                self.header_latency_var.set(f"延迟：{metrics.total_ms / 1000:.1f}s")
            strategy = metrics.realtime_strategy or snapshot.realtime_strategy
            self.queue_state_var.set(
                "队列：音频 {audio} / 识别 {transcript} / 翻译 {translation} / 策略 {strategy}".format(
                    audio=metrics.audio_queue,
                    transcript=metrics.transcription_queue,
                    translation=metrics.translation_queue,
                    strategy=strategy,
                )
            )
            if strategy and strategy != self._last_realtime_strategy:
                self._last_realtime_strategy = strategy
                self.status_var.set(f"实时策略：{strategy}")
            if metrics.asr_status:
                self.asr_health_var.set(f"ASR：{metrics.asr_status}")
            if metrics.translation_status:
                self.translation_health_var.set(f"翻译：{metrics.translation_status}")
            if metrics.mic_status:
                self.mic_health_var.set(f"麦克风：{metrics.mic_status}")
            if metrics.demo_status:
                self.demo_health_var.set(f"演示：{metrics.demo_status}")
            if metrics.tts_status:
                current_text = self._short_status_text(metrics.tts_current_text, 24)
                current = f" / 当前：{current_text}" if current_text else ""
                self.tts_state_var.set(
                    "语音：{status} / 队列 {queue} / 已播 {spoken} / 丢弃 {dropped} / 失败 {failed}{current}".format(
                        status=metrics.tts_status,
                        queue=metrics.tts_queue,
                        spoken=metrics.tts_spoken_count,
                        dropped=metrics.tts_dropped_count,
                        failed=metrics.tts_failed_count,
                        current=current,
                    )
                )
                self.voice_demo_state_var.set(f"语音演示：{self._voice_demo_stage_label(metrics)}")
            self._render_competition_metrics(snapshot)
        self.root.after(0, _update)

    def _reset_metrics_display(self) -> None:
        self.competition_metrics.reset()
        self.audio_level_var.set("音量：等待输入")
        self.audio_quality_var.set("质量：等待输入")
        self.audio_noise_var.set("噪声：等待采样")
        self.audio_recommendation_var.set("建议：让音量保持在 -45 到 -12 dBFS")
        self.audio_meter_var.set(0.0)
        self.input_device_state_var.set(self._device_status_text())
        self.speech_state_var.set("VAD：等待检测")
        self.segment_state_var.set("片段：0.0s")
        self.latency_state_var.set("耗时：等待数据")
        self._last_realtime_strategy = "normal"
        self.queue_state_var.set("队列：音频 0 / 识别 0 / 翻译 0 / 策略 normal")
        self.asr_mode_var.set("ASR：等待启动")
        self.language_state_var.set(self._language_status_text())
        self.subtitle_language_var.set(self._subtitle_language_text())
        self.presentation_state_var.set(self._presentation_status_text())
        self.asr_health_var.set("ASR：等待启动")
        self.translation_health_var.set("翻译：等待启动")
        self.mic_health_var.set("麦克风：等待启动")
        self.header_latency_var.set("延迟：等待数据")
        self.demo_health_var.set(
            "演示：已启用" if getattr(self.config, "demo_mode", False) else "演示：未启用"
        )
        self.tts_state_var.set("语音：已开启，等待稳定译文" if self.config.enable_tts else "语音：关闭")
        self.voice_demo_state_var.set("语音演示：待命" if self.config.enable_tts else "语音演示：关闭")
        self._render_competition_metrics(self.competition_metrics.snapshot())

    def _render_competition_metrics(self, snapshot) -> None:
        first_partial = self._format_ms(snapshot.first_partial_ms)
        final_latency = self._format_ms(snapshot.latest_final_ms)
        average_latency = self._format_ms(snapshot.average_total_ms)
        translation_ms = self._format_ms(snapshot.latest_translation_ms)
        tts_ms = self._format_ms(snapshot.latest_tts_ms)
        self.competition_latency_var.set(
            f"实时延迟：首临时 {first_partial} / Final {final_latency} / 翻译 {translation_ms} / TTS {tts_ms} / 平均 {average_latency}"
        )
        self.competition_count_var.set(
            "会话统计：修正 {corrections} / 术语 {terms} / 导出 {exports} / 片段 {segments} / 语音已播 {spoken} / 丢弃 {dropped} / 失败 {failed}".format(
                corrections=snapshot.correction_count,
                terms=snapshot.terminology_hit_count,
                exports=snapshot.exported_segment_count,
                segments=snapshot.stable_segment_count,
                spoken=snapshot.tts_spoken_count,
                dropped=snapshot.tts_dropped_count,
                failed=snapshot.tts_failed_count,
            )
        )

    def _format_ms(self, value: float | None) -> str:
        if value is None:
            return "--"
        if value >= 1000:
            return f"{value / 1000:.1f}s"
        return f"{value:.0f}ms"

    def _short_status_text(self, text: str, max_chars: int = 24) -> str:
        compact = re.sub(r"\s+", " ", text or "").strip()
        if len(compact) <= max_chars:
            return compact
        return compact[: max(0, max_chars - 1)] + "..."

    def _voice_demo_stage_label(self, metrics: PipelineMetrics) -> str:
        status_text = metrics.tts_status
        if metrics.stage == "tts_failed" or "失败" in status_text or "错误" in status_text:
            return "失败"
        if metrics.stage == "tts_running":
            return "生成/播放中"
        if metrics.stage == "tts_queued" or "加入语音播报队列" in status_text:
            return "生成中"
        if metrics.stage == "tts_dropped" or "队列已满" in status_text or "积压" in status_text:
            return "队列积压"
        if metrics.stage == "tts_spoken" or "播报完成" in status_text:
            return "待命"
        if "关闭" in status_text:
            return "关闭"
        return "待命"

    def start_microphone_test(self) -> None:
        if self.pipeline is not None:
            self._set_status("监听运行中，停止后可单独输入校准")
            return
        if self._is_testing_microphone:
            return
        self._is_testing_microphone = True
        self.mic_test_btn.config(state=tk.DISABLED, text="校准中")
        self._set_status("正在校准输入音频...")
        threading.Thread(target=self._microphone_test_worker, daemon=True).start()

    def _microphone_test_worker(self) -> None:
        audio = None
        stream = None
        try:
            import pyaudio

            device = self._selected_input_device()
            device_index = device.index if device is not None else None
            device_name = device.name if device is not None else "默认输入设备"
            source_type = device.source_type if device is not None else classify_input_source(device_name)
            sample_rate = 16000
            channels = 1
            frame_ms = 30
            frame_samples = int(sample_rate * frame_ms / 1000)
            frontend_state = AudioFrontendState(window_seconds=self._calibration_seconds())
            audio = pyaudio.PyAudio()
            stream = audio.open(
                format=pyaudio.paInt16,
                channels=channels,
                rate=sample_rate,
                input=True,
                input_device_index=device_index,
                frames_per_buffer=frame_samples,
            )
            noise_dbfs = None
            final_metrics = None
            deadline = time.monotonic() + self._calibration_seconds()
            while time.monotonic() < deadline:
                frame = stream.read(frame_samples, exception_on_overflow=False)
                current_dbfs = rms_to_dbfs(pcm16_rms(frame))
                is_speech = current_dbfs > -45
                if not is_speech and current_dbfs > -90:
                    noise_dbfs = current_dbfs if noise_dbfs is None else noise_dbfs * 0.85 + current_dbfs * 0.15
                final_metrics = frontend_state.update(
                    build_audio_metrics(
                        frame,
                        is_speech=is_speech,
                        segment_ms=0,
                        frame_ms=frame_ms,
                        noise_dbfs=noise_dbfs,
                        sample_rate=sample_rate,
                        channels=channels,
                        device_name=device_name,
                        source_type=source_type,
                    )
                )
                self._on_audio_metrics(final_metrics)
            if final_metrics is None:
                raise RuntimeError("未采集到有效输入帧")
            self.root.after(0, lambda metrics=final_metrics: self._finish_input_calibration(metrics))
        except Exception as error:
            self._set_status(f"输入校准失败：{error}")
            self.root.after(0, lambda: messagebox.showerror("错误", f"输入校准失败：{error}"))
        finally:
            if stream is not None:
                try:
                    stream.stop_stream()
                    stream.close()
                except Exception:
                    pass
            if audio is not None:
                audio.terminate()
            def _restore_button():
                self._is_testing_microphone = False
                self.mic_test_btn.config(state=tk.NORMAL, text="输入校准")
            self.root.after(0, _restore_button)

    def _calibration_seconds(self) -> float:
        return max(3.0, min(5.0, float(getattr(self.config, "audio_calibration_seconds", 3.0))))

    def _finish_input_calibration(self, metrics: AudioMetrics) -> None:
        self._last_calibration_metrics = metrics
        summary = self._calibration_status_text(metrics)
        self._set_status(f"输入校准完成：{summary}")
        if self._should_warn_audio_quality(metrics):
            messagebox.showwarning("输入质量风险", self._calibration_risk_message(metrics))

    def _calibration_status_text(self, metrics: AudioMetrics) -> str:
        quality = self._quality_label(metrics.quality)
        return f"{quality}，{metrics.dbfs:.1f} dBFS，{source_type_label(metrics.source_type)}"

    def _should_warn_audio_quality(self, metrics: AudioMetrics | None) -> bool:
        if metrics is None:
            return False
        return metrics.quality in {"silent", "low", "high", "clipping", "noisy", "unstable"}

    def _calibration_risk_message(self, metrics: AudioMetrics) -> str:
        quality_messages = {
            "silent": "未检测到有效输入，请检查输入设备、会议/视频播放状态或系统音量。",
            "low": "输入音量过低，ASR 可能漏字或延迟变高。",
            "high": "输入音量偏高，建议降低播放或麦克风增益。",
            "clipping": "检测到削波过载，请降低输入音量后再开始。",
            "noisy": "背景噪声偏高，ASR 准确率可能明显下降。",
            "unstable": "输入音量波动较大，建议固定声源或改用更稳定的输入。",
        }
        source_type = metrics.source_type
        source_message = {
            "microphone": "当前输入是麦克风；如果目标声音来自电脑，建议改用系统混音、虚拟声卡或 loopback。",
            "system": "当前输入是系统混音，请确认目标应用正在播放且系统音量适中。",
            "virtual": "当前输入是虚拟声卡，请确认音频路由已接到该虚拟输入。",
            "loopback": "当前输入是系统回放，请确认目标应用正在播放。",
        }.get(source_type, "请确认当前选择的输入设备能采集目标声音。")
        return f"{quality_messages.get(metrics.quality, '输入质量存在风险。')}\n\n{source_message}\n\n仍可继续启动，但建议先修正输入质量。"

    def _confirm_calibration_before_start(self) -> bool:
        if not bool(getattr(self.config, "audio_quality_warning_enabled", True)):
            return True
        metrics = getattr(self, "_last_calibration_metrics", None)
        if not self._should_warn_audio_quality(metrics):
            return True
        assert metrics is not None
        confirmed = messagebox.askyesno(
            "输入质量风险",
            f"{self._calibration_risk_message(metrics)}\n\n仍然开始监听吗？",
        )
        if not confirmed:
            self._set_status("已取消启动：请先完成输入校准或调整音频")
            return False
        return True

    def start_tts_test(self) -> None:
        if self.pipeline is not None:
            self._set_status("监听运行中，停止后可试听语音")
            return
        if self._is_testing_tts:
            return
        if not self._apply_tts_options():
            return
        self._is_testing_tts = True
        self.tts_test_btn.config(state=tk.DISABLED, text="试听中")
        self._set_status("正在试听语音...")
        threading.Thread(target=self._tts_test_worker, daemon=True).start()

    def _tts_test_worker(self) -> None:
        original_enable_tts = self.config.enable_tts
        try:
            self.config.enable_tts = True
            client = OpenAI(api_key=self.config.api_key, base_url=self.config.base_url)
            tts_engine = build_tts_engine(self.config, client)
            if tts_engine is None:
                raise RuntimeError("当前 TTS 配置未能创建语音引擎。")
            tts_engine.speak("语音播报测试成功。", self.config.output_device_index)
        except Exception as error:
            message = friendly_error_message(error, context="语音试听")
            self.root.after(0, lambda: self._finish_tts_test_error(message))
            return
        finally:
            self.config.enable_tts = original_enable_tts
        self.root.after(0, self._finish_tts_test_success)

    def _finish_tts_test_success(self) -> None:
        self._is_testing_tts = False
        self.tts_test_btn.config(state=tk.NORMAL, text="试听语音")
        self._set_status("语音试听完成")

    def _finish_tts_test_error(self, message: str) -> None:
        self._is_testing_tts = False
        self.tts_test_btn.config(state=tk.NORMAL, text="试听语音")
        self.log_area.insert(tk.END, f"语音试听失败：{message}\n")
        self.log_area.see(tk.END)
        self._set_status(f"语音试听失败：{message}")
        messagebox.showerror("语音试听失败", message)

    def _set_pause_ready(self) -> None:
        if self.pipeline is None:
            return
        self.pause_btn.config(
            state=tk.NORMAL,
            text="暂停",
            bg="#f59e0b",
            fg="#111827",
            disabledforeground="#9ca3af",
            activebackground="#d97706",
            activeforeground="#111827",
        )

    def _set_pause_paused(self) -> None:
        if self.pipeline is None:
            return
        self.pause_btn.config(
            state=tk.NORMAL,
            text="继续",
            bg="#16a34a",
            fg="#ffffff",
            disabledforeground="#9ca3af",
            activebackground="#15803d",
            activeforeground="#ffffff",
        )

    def _set_pause_disabled(self) -> None:
        self.pause_btn.config(
            state=tk.DISABLED,
            text="暂停",
            bg="#e5e7eb",
            fg="#6b7280",
            disabledforeground="#9ca3af",
            activebackground="#d1d5db",
            activeforeground="#374151",
        )

    def _set_tts_controls_running(self, enabled: bool) -> None:
        state = tk.NORMAL if enabled else tk.DISABLED
        self.stop_tts_btn.config(
            state=state,
            bg="#fff7ed" if enabled else "#e5e7eb",
            fg="#9a3412" if enabled else "#64748b",
        )
        self.clear_tts_queue_btn.config(
            state=state,
            bg="#f8fafc" if enabled else "#e5e7eb",
            fg="#334155" if enabled else "#64748b",
        )

    def _set_tts_controls_disabled(self) -> None:
        self.stop_tts_btn.config(state=tk.DISABLED, bg="#e5e7eb", fg="#64748b")
        self.clear_tts_queue_btn.config(state=tk.DISABLED, bg="#e5e7eb", fg="#64748b")

    def stop_current_tts(self) -> None:
        if self.pipeline is None:
            self._set_status("语音播报尚未启动")
            return
        stopped = self.pipeline.stop_current_tts()
        self._set_status("已请求停止当前播报" if stopped else "当前没有正在播报的译文")

    def clear_tts_queue(self) -> None:
        if self.pipeline is None:
            self._set_status("语音播报尚未启动")
            return
        dropped = self.pipeline.clear_tts_queue()
        self._set_status(f"已清空 {dropped} 条待播译文" if dropped else "播报队列为空")

    def _get_subtitle_font_size(self) -> int:
        return max(8, min(36, int(self.subtitle_font_size_var.get())))

    def _get_subtitle_max_lines(self) -> int:
        return max(3, min(6, int(self.subtitle_max_lines_var.get())))

    def _on_subtitle_font_size_selected(self, _event=None) -> None:
        self._apply_subtitle_options()

    def _apply_subtitle_text_style(self, font_size: int) -> None:
        if not hasattr(self, "subtitle_area"):
            return
        source_font_size = max(7, font_size - 2)
        self.subtitle_area.configure(font=("", font_size))
        self.subtitle_area.tag_configure("subtitle_source", foreground="#9fb3c8", font=("", source_font_size))
        self.subtitle_area.tag_configure("subtitle_partial", foreground="#7dd3fc")
        self.subtitle_area.tag_configure("subtitle_unstable", foreground="#7dd3fc")
        self.subtitle_area.tag_configure("subtitle_final", foreground="#f7f3e8")
        self.subtitle_area.tag_configure("subtitle_translated", foreground="#f7f3e8")
        self.subtitle_area.tag_configure("subtitle_stable", foreground="#dcfce7")
        self.subtitle_area.tag_configure("subtitle_revised", foreground="#fde68a", background="#7c2d12")
        self.subtitle_area.tag_configure("subtitle_locked", foreground="#fef3c7", background="#713f12")
        self.subtitle_area.tag_configure("subtitle_bookmark", foreground="#fed7aa", background="#7c2d12")

    def _subtitle_is_near_bottom(self) -> bool:
        if not hasattr(self, "subtitle_area"):
            return True
        try:
            _, bottom = self.subtitle_area.yview()
        except tk.TclError:
            return True
        return bottom >= 0.98

    def _refresh_subtitle_follow_state(self) -> None:
        if getattr(self, "_rendering_subtitles", False):
            return
        if self._subtitle_is_near_bottom():
            self._subtitle_follow_latest = True

    def _on_subtitle_mousewheel(self, event=None) -> None:
        delta = getattr(event, "delta", 0)
        button = getattr(event, "num", None)
        if delta > 0 or button == 4:
            self._subtitle_follow_latest = False
        self.root.after_idle(self._refresh_subtitle_follow_state)

    def _module_scroll_direction(self, event) -> tuple[int, int]:
        button = getattr(event, "num", None)
        if button == 4:
            return -1, 1
        if button == 5:
            return 1, 1
        delta = getattr(event, "delta", 0)
        if delta == 0:
            return 0, 0
        steps = max(1, abs(delta) // 120)
        return (-1 if delta > 0 else 1), steps

    def _scroll_module_canvas(self, canvas, event=None):
        direction, steps = self._module_scroll_direction(event)
        if direction == 0:
            return "break"
        try:
            top, bottom = canvas.yview()
        except tk.TclError:
            return "break"
        if bottom - top >= 0.999:
            return "break"
        if direction < 0 and top <= 0.001:
            return "break"
        if direction > 0 and bottom >= 0.999:
            return "break"
        canvas.yview_scroll(direction * steps, "units")
        return "break"

    def _bind_module_scroll(self, widget, canvas) -> None:
        widget.bind("<MouseWheel>", lambda event, target=canvas: self._scroll_module_canvas(target, event), add="+")
        widget.bind("<Button-4>", lambda event, target=canvas: self._scroll_module_canvas(target, event), add="+")
        widget.bind("<Button-5>", lambda event, target=canvas: self._scroll_module_canvas(target, event), add="+")

    def scroll_subtitles_to_latest(self) -> None:
        self._subtitle_follow_latest = True
        if hasattr(self, "subtitle_area"):
            self.subtitle_area.see(tk.END)
        self._set_status("已回到最新字幕")

    def _build_subtitle_render_signature(self, lines) -> tuple[tuple[str, str], ...]:
        return tuple((line.role, line.text) for line in lines)

    def _update_subtitle_session_count(self) -> None:
        if hasattr(self, "subtitle_session_count_var"):
            self.subtitle_session_count_var.set(f"本次录音已翻译 {self.subtitle_buffer.stable_entry_count()} 条")

    def _reset_subtitle_session_view(self) -> int:
        self._subtitle_session_version += 1
        self._subtitle_follow_latest = True
        self._subtitle_render_signature = None
        self.subtitle_buffer.clear()
        self._render_subtitles()
        return self._subtitle_session_version

    def _on_scenario_preset_selected(self, _event=None) -> None:
        scenario_key = normalize_scenario_preset(self.scenario_preset_var.get())
        scenario = scenario_values(scenario_key)
        self.asr_quality_preset_var.set(scenario.asr_quality_preset)
        self.vad_pre_roll_ms_var.set(str(scenario.vad_pre_roll_ms))
        self.vad_end_silence_ms_var.set(str(scenario.vad_end_silence_ms))
        self.min_segment_seconds_var.set(str(scenario.min_segment_seconds))
        self.max_segment_seconds_var.set(str(scenario.max_segment_seconds))
        self.partial_window_seconds_var.set(str(scenario.partial_window_seconds))
        self.partial_update_interval_ms_var.set(str(scenario.partial_update_interval_ms))
        self.asr_correction_window_var.set(str(scenario.asr_correction_window))
        self.asr_correction_max_revisions_var.set(str(scenario.asr_correction_max_revisions))
        self.final_merge_window_var.set(str(min(5, scenario.correction_window)))
        if not self.topic_var.get().strip():
            self.topic_var.set(scenario.topic_hint)
        self._on_asr_preset_selected()
        self.partial_window_seconds_var.set(str(scenario.partial_window_seconds))
        self.partial_update_interval_ms_var.set(str(scenario.partial_update_interval_ms))

    def _on_asr_preset_selected(self, _event=None) -> None:
        preset = preset_values(self.asr_quality_preset_var.get())
        self.whisper_model_var.set(preset.whisper_model)
        self.whisper_beam_size_var.set(str(preset.whisper_beam_size))
        self.whisper_best_of_var.set(str(preset.whisper_best_of))
        self.partial_window_seconds_var.set(str(preset.partial_window_seconds))
        self.partial_update_interval_ms_var.set(str(preset.partial_update_interval_ms))

    def _apply_realtime_demo_controls(self, *, voice: bool = False) -> None:
        settings = apply_voice_demo_settings(self.config) if voice else apply_realtime_demo_settings(self.config)
        if not voice:
            self.config.presentation_mode = "subtitle_only"
            self.config.enable_subtitle = True
            self.config.enable_tts = False
            self.config.enable_translation = True
        self.scenario_preset_var.set(scenario_label(settings.scenario_preset))
        self.asr_provider_var.set(settings.asr_provider)
        self.input_lang_var.set(language_selection_label(settings.input_language))
        self.target_lang_var.set(language_selection_label(settings.translation_language))
        self.translation_model_var.set(settings.openai_model)
        self.topic_var.set(settings.topic)
        self.whisper_initial_prompt_var.set(settings.whisper_initial_prompt)
        self.asr_quality_preset_var.set(settings.asr_quality_preset)
        self.capture_mode_var.set(settings.audio_capture_mode)
        self.vad_pre_roll_ms_var.set(str(settings.vad_pre_roll_ms))
        self.vad_end_silence_ms_var.set(str(settings.vad_end_silence_ms))
        self.min_segment_seconds_var.set(str(settings.min_segment_seconds))
        self.max_segment_seconds_var.set(str(settings.max_segment_seconds))
        self.streaming_asr_var.set(settings.streaming_asr_enabled)
        self.whisper_internal_vad_var.set(settings.whisper_internal_vad)
        self.asr_correction_var.set(settings.asr_correction_enabled)
        self.presentation_mode_var.set(self._presentation_selection_label(self.config.presentation_mode))
        self.tts_provider_var.set(self.config.tts_provider)
        self.tts_voice_var.set(self.config.tts_voice)
        self.tts_speed_var.set(str(self.config.tts_speed))
        self.tts_queue_max_var.set(str(self.config.tts_queue_max))
        self.tts_delay_buffer_ms_var.set(str(getattr(self.config, "tts_delay_buffer_ms", 600)))
        self.tts_compaction_var.set(getattr(self.config, "tts_compaction_enabled", True))
        self.tts_adaptive_speed_var.set(getattr(self.config, "tts_adaptive_speed_enabled", False))
        self.voice_crosstalk_confirmation_var.set(
            getattr(self.config, "voice_crosstalk_confirmation_required", True)
        )
        self.cloud_asr_model_var.set(self.config.dashscope_asr_model or "qwen3-asr-flash-realtime")
        self.cloud_asr_base_url_var.set(
            self.config.dashscope_asr_base_url or "wss://dashscope.aliyuncs.com/api-ws/v1/realtime"
        )
        self._on_asr_preset_selected()
        self.partial_window_seconds_var.set(str(self.config.partial_window_seconds))
        self.partial_update_interval_ms_var.set(str(self.config.partial_update_interval_ms))
        self.asr_mode_var.set("ASR：演示配置 / 技术分享模式")
        self.demo_health_var.set("演示：语音演示配置" if voice else "演示：字幕演示配置")
        self.voice_demo_state_var.set("语音演示：待命" if voice else "语音演示：关闭")
        self._refresh_language_display()

    def _current_crosstalk_context(self):
        input_device = self._selected_input_device()
        input_source = input_device.source_type if input_device is not None else "unknown"
        output_target = self._current_output_target_type()
        risk = assess_crosstalk_risk(
            input_source_type=input_source,
            output_target_type=output_target,
            presentation_mode=self._current_presentation_mode_code(),
        )
        return risk, input_source, output_target

    def _confirm_voice_crosstalk_before_start(self) -> bool:
        risk, input_source, output_target = self._current_crosstalk_context()
        if risk.level == "none":
            return True
        confirmation_required = bool(getattr(self.config, "voice_crosstalk_confirmation_required", True))
        if not should_prompt_for_crosstalk(risk, confirmation_required=confirmation_required):
            if risk.level != "low":
                self._set_status(f"防串音：{risk.message}")
            return True
        input_label = source_type_label(input_source)
        output_label = output_target_label(output_target)
        prompt = (
            f"{risk.message}\n\n"
            f"输入：{input_label}\n"
            f"输出：{output_label}\n\n"
            f"{risk.recommendation}"
        )
        confirmed = messagebox.askyesno("防串音确认", f"{prompt}\n\n确认继续语音播报吗？")
        if not confirmed:
            self._set_status("已取消启动：未确认串音风险")
            self.voice_demo_state_var.set("语音演示：已取消")
            return False
        return True

    def _validate_voice_demo_start(self) -> bool:
        if not self.output_devices:
            messagebox.showerror("错误", "未检测到可用输出设备，无法启动语音演示。")
            self._set_status("语音演示需要可用输出设备")
            return False
        if self.config.tts_provider not in TTS_PROVIDER_OPTIONS:
            messagebox.showerror("错误", f"不支持的 TTS Provider：{self.config.tts_provider}")
            self._set_status("语音演示 TTS Provider 不可用")
            return False
        return True

    def start_demo_listening(self) -> None:
        if self.pipeline is not None:
            self._set_status("监听运行中，停止后可重新开始演示")
            return
        if self._selected_input_device() is None:
            messagebox.showerror("错误", "演示收音需要可用的麦克风或输入设备。")
            self._set_status("演示收音需要麦克风或输入设备")
            return
        self._apply_realtime_demo_controls(voice=False)
        self._set_status("字幕演示配置已加载，正在使用麦克风实时收音...")
        self.start_listening()

    def start_voice_demo_listening(self) -> None:
        if self.pipeline is not None:
            self._set_status("监听运行中，停止后可重新开始语音演示")
            return
        if self._selected_input_device() is None:
            messagebox.showerror("错误", "语音演示需要可用的麦克风或输入设备。")
            self._set_status("语音演示需要麦克风或输入设备")
            return
        self._apply_realtime_demo_controls(voice=True)
        if not self._apply_tts_options():
            self._set_status("语音演示 TTS 配置无效")
            return
        if not self._validate_voice_demo_start():
            return
        self._set_status("语音演示配置已加载，正在使用麦克风实时收音...")
        self.start_listening()

    def _get_terminology_path(self) -> Path | None:
        value = self.terminology_path_var.get().strip()
        if not value:
            return None
        return Path(value).expanduser()

    def preview_terminology(self) -> None:
        path = self._get_terminology_path()
        self.terminology_preview.delete("1.0", tk.END)
        if path is None:
            self.terminology_preview.insert(tk.END, "未配置术语表文件。")
            return
        if not path.exists():
            self.terminology_preview.insert(tk.END, f"术语表文件不存在：{path}")
            return
        try:
            terminology = load_terminology(path)
        except Exception as error:
            self.terminology_preview.insert(tk.END, f"术语表读取失败：{error}")
            return

        lines = [f"文件：{path}", f"映射术语：{len(terminology.mappings)}", f"保留词：{len(terminology.preserve_terms)}", ""]
        if terminology.mappings:
            lines.append("映射：")
            for term, translation in list(terminology.mappings.items())[:40]:
                lines.append(f"- {term} => {translation}")
        if terminology.preserve_terms:
            if terminology.mappings:
                lines.append("")
            lines.append("保留：")
            for term in terminology.preserve_terms[:40]:
                lines.append(f"- {term}")
        if terminology.is_empty():
            lines.append("当前术语表为空。")
        self.terminology_preview.insert(tk.END, "\n".join(lines))

    def add_terminology_entry(self) -> None:
        path = self._get_terminology_path()
        term = self.new_term_var.get().strip()
        translation = self.new_translation_var.get().strip()
        if path is None:
            messagebox.showerror("错误", "请先填写术语表文件路径。")
            return
        if not term:
            messagebox.showerror("错误", "源术语不能为空。")
            return
        try:
            changed = append_terminology_entry(path, term, translation)
            self.config.dictionary_path = path
            self._refresh_live_terminology(path)
            self.new_term_var.set("")
            self.new_translation_var.set("")
            self.preview_terminology()
            self._set_status("术语已加入" if changed else "术语已存在")
        except Exception as error:
            messagebox.showerror("错误", f"加入术语失败：{error}")

    def _apply_asr_options(self) -> bool:
        whisper_model = self.whisper_model_var.get().strip()
        if not whisper_model:
            self.log_area.insert(tk.END, "错误：识别模型不能为空。\n")
            self.log_area.see(tk.END)
            return False

        try:
            beam_size = max(1, int(self.whisper_beam_size_var.get()))
            best_of = max(1, int(self.whisper_best_of_var.get()))
            temperature = max(0.0, float(self.whisper_temperature_var.get()))
            prompt_max_chars = max(0, int(self.whisper_prompt_max_chars_var.get()))
            vad_aggressiveness = max(0, min(3, int(self.vad_aggressiveness_var.get())))
            vad_pre_roll_ms = max(0, int(self.vad_pre_roll_ms_var.get()))
            vad_end_silence_ms = max(100, int(self.vad_end_silence_ms_var.get()))
            min_segment_seconds = max(0.1, float(self.min_segment_seconds_var.get()))
            max_segment_seconds = max(min_segment_seconds, float(self.max_segment_seconds_var.get()))
            asr_correction_window = max(1, min(3, int(self.asr_correction_window_var.get())))
            asr_correction_max_revisions = max(1, int(self.asr_correction_max_revisions_var.get()))
            partial_window_seconds = max(1.0, float(self.partial_window_seconds_var.get()))
            partial_update_interval_ms = max(200, int(self.partial_update_interval_ms_var.get()))
            final_merge_window = max(1, min(5, int(self.final_merge_window_var.get())))
        except ValueError:
            self.log_area.insert(tk.END, "错误：识别或 VAD 参数格式无效。\n")
            self.log_area.see(tk.END)
            return False

        asr_provider = self.asr_provider_var.get().strip() or "local_faster_whisper"
        cloud_asr_model = self.cloud_asr_model_var.get().strip() or "whisper-1"
        cloud_asr_base_url = self.cloud_asr_base_url_var.get().strip() or None
        fallback_enabled = bool(getattr(self.config, "asr_fallback_enabled", True))
        if asr_provider == "cloud_openai" and not (self.config.cloud_asr_api_key or "").strip():
            if fallback_enabled:
                self.log_area.insert(
                    tk.END,
                    "提示：云端 ASR 未配置 CLOUD_ASR_API_KEY，将自动降级到本地 faster-whisper。\n",
                )
                asr_provider = "local_faster_whisper"
            else:
                self.log_area.insert(
                    tk.END,
                    "错误：云端 ASR 需要在设置页配置 CLOUD_ASR_API_KEY，不会自动复用 OPENAI_API_KEY。\n",
                )
                self.log_area.see(tk.END)
                return False
        if asr_provider == "dashscope_realtime" and not (self.config.dashscope_asr_api_key or "").strip():
            if fallback_enabled:
                self.log_area.insert(
                    tk.END,
                    "提示：DashScope 实时 ASR 未配置 DASHSCOPE_ASR_API_KEY，将自动降级到本地 faster-whisper。\n",
                )
                asr_provider = "local_faster_whisper"
            else:
                self.log_area.insert(
                    tk.END,
                    "错误：DashScope 实时 ASR 需要在设置页配置 DASHSCOPE_ASR_API_KEY。\n",
                )
                self.log_area.see(tk.END)
                return False

        capture_mode = self.capture_mode_var.get().strip() or "legacy"
        if asr_provider == "dashscope_realtime":
            capture_mode = "vad"
        streaming_asr_enabled = bool(self.streaming_asr_var.get()) and capture_mode == "vad"
        if asr_provider == "dashscope_realtime":
            streaming_asr_enabled = True
        scenario_key = normalize_scenario_preset(self.scenario_preset_var.get())
        scenario = scenario_values(scenario_key)
        terminology_path = self._get_terminology_path()
        if terminology_path is not None and not terminology_path.exists():
            self.log_area.insert(tk.END, f"错误：术语表文件不存在：{terminology_path}\n")
            self.log_area.see(tk.END)
            return False
        self.config.scenario_preset = scenario_key
        self.config.dictionary_path = terminology_path
        self.config.topic = self.topic_var.get().strip()
        self.config.asr_provider = asr_provider
        self.config.asr_quality_preset = self.asr_quality_preset_var.get().strip() or "balanced"
        self.config.cloud_asr_model = cloud_asr_model
        self.config.cloud_asr_base_url = cloud_asr_base_url
        if asr_provider == "dashscope_realtime":
            self.config.dashscope_asr_model = cloud_asr_model or "qwen3-asr-flash-realtime"
            self.config.dashscope_asr_base_url = (
                cloud_asr_base_url or "wss://dashscope.aliyuncs.com/api-ws/v1/realtime"
            )
        self.config.whisper_model = whisper_model
        self.config.whisper_beam_size = beam_size
        self.config.whisper_best_of = best_of
        self.config.whisper_temperature = temperature
        self.config.whisper_condition_on_previous_text = bool(self.whisper_context_var.get())
        self.config.whisper_internal_vad = bool(self.whisper_internal_vad_var.get())
        self.config.whisper_initial_prompt = self.whisper_initial_prompt_var.get().strip()
        self.config.whisper_prompt_max_chars = prompt_max_chars
        self.config.streaming_asr_enabled = streaming_asr_enabled
        self.config.partial_window_seconds = partial_window_seconds
        self.config.partial_update_interval_ms = partial_update_interval_ms
        self.config.final_merge_window = final_merge_window
        self.config.audio_capture_mode = capture_mode
        self.config.vad_enabled = capture_mode == "vad"
        self.config.vad_engine = self.vad_engine_var.get().strip() or "energy"
        self.config.vad_aggressiveness = vad_aggressiveness
        self.config.vad_pre_roll_ms = vad_pre_roll_ms
        self.config.vad_end_silence_ms = vad_end_silence_ms
        self.config.min_segment_seconds = min_segment_seconds
        self.config.max_segment_seconds = max_segment_seconds
        self.config.asr_correction_enabled = bool(self.asr_correction_var.get())
        self.config.asr_correction_window = asr_correction_window
        self.config.asr_correction_max_revisions = asr_correction_max_revisions
        self.config.correction_window = scenario.correction_window
        self.config.chunk_history = scenario.chunk_history
        self.config.max_translation_queue = scenario.max_translation_queue
        mode = "准流式" if streaming_asr_enabled else "文件级"
        self.asr_mode_var.set(f"ASR：{mode} / {scenario.label}")
        return True

    def _apply_subtitle_options(self) -> bool:
        try:
            font_size = self._get_subtitle_font_size()
            max_lines = self._get_subtitle_max_lines()
        except ValueError:
            self.log_area.insert(tk.END, "错误：字幕字体大小或行数格式无效。\n")
            self.log_area.see(tk.END)
            return False

        self.config.subtitle_font_size = font_size
        self.config.subtitle_max_lines = max_lines
        self.config.subtitle_bilingual = bool(self.subtitle_bilingual_var.get())
        self.config.subtitle_always_on_top = bool(self.subtitle_top_var.get())
        self.subtitle_font_size_var.set(str(font_size))

        if self.subtitle_buffer.max_lines != max_lines:
            self.subtitle_buffer.set_max_lines(max_lines)
            self.subtitle_window.buffer = self.subtitle_buffer

        self._apply_subtitle_text_style(font_size)
        self.subtitle_window.set_font_size(font_size)
        self.subtitle_window.set_show_source(self.config.subtitle_bilingual)
        set_show_stability = getattr(self.subtitle_window, "set_show_stability", None)
        if callable(set_show_stability):
            set_show_stability(bool(getattr(self.config, "subtitle_show_stability", True)))
        self.subtitle_window.set_always_on_top(self.config.subtitle_always_on_top)
        self._render_subtitles()
        return True

    def _apply_tts_options(self) -> bool:
        try:
            queue_max = max(1, int(self.tts_queue_max_var.get()))
            delay_buffer_ms = max(0, int(self.tts_delay_buffer_ms_var.get()))
            speed = max(0.25, min(4.0, float(self.tts_speed_var.get())))
        except ValueError:
            self.log_area.insert(tk.END, "错误：播报队列上限、缓冲时间或语速格式无效。\n")
            self.log_area.see(tk.END)
            return False
        provider = self.tts_provider_var.get().strip() or "openai"
        if provider not in TTS_PROVIDER_OPTIONS:
            self.log_area.insert(tk.END, f"错误：不支持的 TTS Provider：{provider}\n")
            self.log_area.see(tk.END)
            return False
        self.config.tts_provider = provider
        self.config.tts_model = self.tts_model_var.get().strip() or self.config.tts_model
        self.config.tts_voice = self.tts_voice_var.get().strip() or self.config.tts_voice
        self.config.tts_speed = speed
        self.config.output_device_index = self._current_output_device_index()
        self.config.tts_queue_max = queue_max
        self.config.tts_delay_buffer_ms = delay_buffer_ms
        self.config.tts_compaction_enabled = bool(self.tts_compaction_var.get())
        self.config.tts_adaptive_speed_enabled = bool(self.tts_adaptive_speed_var.get())
        self.config.tts_speak_revisions = bool(self.tts_speak_revisions_var.get())
        self.config.voice_crosstalk_confirmation_required = bool(self.voice_crosstalk_confirmation_var.get())
        self._apply_presentation_mode()
        return True

    def _latest_subtitle_entry(self):
        entries = self.subtitle_buffer.entries()
        for entry in reversed(entries):
            if entry.segment_id and entry.status != "partial" and entry.translated_text.strip():
                return entry
        for entry in reversed(entries):
            if entry.segment_id and entry.translated_text.strip():
                return entry
        return None

    def _on_input_device_selected(self, _event=None) -> None:
        self._last_calibration_metrics = None
        self.input_device_state_var.set(self._device_status_text())

    def _segment_by_id(self, segment_id: str):
        if self.pipeline is None:
            return None
        for segment in self.pipeline.segment_store.entries():
            if segment.segment_id == segment_id:
                return segment
        return None

    def _sync_subtitle_from_segment(self, segment) -> None:
        self.subtitle_buffer.update(
            segment.segment_id,
            segment.source_text,
            segment.translated_text,
            segment.status,
            version=segment.version,
            stability=segment.stability,
            locked=segment.locked,
            bookmark=segment.bookmark,
            bookmark_note=segment.bookmark_note,
        )
        self._subtitle_render_signature = None
        self._render_subtitles()

    def lock_latest_subtitle(self) -> None:
        self._set_latest_subtitle_lock_state(True)

    def unlock_latest_subtitle(self) -> None:
        self._set_latest_subtitle_lock_state(False)

    def bookmark_latest_subtitle(self) -> None:
        self._set_latest_subtitle_bookmark()

    def clear_latest_bookmark(self) -> None:
        self._clear_latest_subtitle_bookmark()

    def undo_latest_revision(self) -> None:
        if not bool(getattr(self.config, "revision_undo_enabled", True)):
            self._set_status("撤销修正已在配置中关闭")
            return
        if self.pipeline is None:
            self._set_status("当前没有运行中的会话，无法撤销修正")
            return
        segment_id = self._latest_revision_segment_id()
        if not segment_id:
            self._set_status("没有可撤销的修正")
            return
        segment = self._segment_by_id(segment_id)
        if segment is None:
            self._set_status("没有找到对应字幕片段")
            return
        previous_source = segment.source_text
        previous_translation = segment.translated_text
        undone = self.pipeline.segment_store.undo_latest_revision(segment_id)
        if undone is None:
            self._set_status("没有可撤销的修正")
            return
        self._sync_subtitle_from_segment(undone)
        self._record_revision_undo_notice(
            undone,
            previous_source_text=previous_source,
            previous_translated_text=previous_translation,
        )
        self._set_status(f"已撤销最近修正：{undone.segment_id}")

    def _latest_revision_segment_id(self) -> str:
        for record in reversed(getattr(self, "revision_records", [])):
            revision_type = record.get("revision_type", "")
            if revision_type in {"lock", "unlock", "bookmark", "unbookmark", "undo"}:
                continue
            segment_id = record.get("segment_id", "")
            if segment_id:
                return segment_id
        if self.pipeline is None:
            return ""
        for segment in reversed(self.pipeline.segment_store.entries()):
            if segment.revision_history:
                return segment.segment_id
        return ""

    def _set_latest_subtitle_lock_state(self, locked: bool) -> None:
        if self.pipeline is None:
            self._set_status("当前没有运行中的会话，无法锁定字幕")
            return
        entry = self._latest_subtitle_entry()
        if entry is None:
            self._set_status("没有可锁定的字幕")
            return
        operation = self.pipeline.segment_store.lock if locked else self.pipeline.segment_store.unlock
        if not operation(entry.segment_id):
            self._set_status("没有找到对应字幕片段")
            return
        segment = self._segment_by_id(entry.segment_id)
        if segment is None:
            self._set_status("没有找到对应字幕片段")
            return
        self._sync_subtitle_from_segment(segment)
        self._record_subtitle_lock_notice(segment, locked)
        self._set_status(f"已{'锁定' if locked else '解锁'}当前字幕：{segment.segment_id}")

    def _set_latest_subtitle_bookmark(self) -> None:
        if self.pipeline is None:
            self._set_status("当前没有运行中的会话，无法添加书签")
            return
        entry = self._bookmark_target_entry()
        if entry is None:
            self._set_status("没有可添加书签的字幕")
            return
        note = simpledialog.askstring("添加书签", "备注（可选）：", parent=self.root)
        if note is None:
            return
        segment = self.pipeline.segment_store.set_bookmark(entry.segment_id, note)
        if segment is None:
            self._set_status("没有找到对应字幕片段")
            return
        self._sync_subtitle_from_segment(segment)
        self._record_subtitle_bookmark_notice(segment, bookmarked=True)
        self._set_status(f"已添加书签：{segment.segment_id}")

    def _clear_latest_subtitle_bookmark(self) -> None:
        if self.pipeline is None:
            self._set_status("当前没有运行中的会话，无法取消书签")
            return
        entry = self._bookmark_target_entry()
        if entry is None:
            self._set_status("没有可取消书签的字幕")
            return
        segment = self.pipeline.segment_store.clear_bookmark(entry.segment_id)
        if segment is None:
            self._set_status("没有找到对应字幕片段")
            return
        self._sync_subtitle_from_segment(segment)
        self._record_subtitle_bookmark_notice(segment, bookmarked=False)
        self._set_status(f"已取消书签：{segment.segment_id}")

    def _bookmark_target_entry(self):
        selected = self._selected_subtitle_entry()
        if selected is not None:
            return selected
        return self._latest_subtitle_entry()

    def _selected_subtitle_entry(self):
        if not hasattr(self, "subtitle_area"):
            return None
        selected_text = self._selected_text(self.subtitle_area)
        cleaned = self._clean_subtitle_selection(selected_text)
        if not cleaned:
            return None
        for entry in reversed(self.subtitle_buffer.entries()):
            if self._subtitle_entry_matches_selection(entry, cleaned):
                return entry
        return None

    @staticmethod
    def _clean_subtitle_selection(text: str) -> str:
        cleaned = str(text or "")
        for marker in ("[书签]", "[已锁定]", "[已修正]", "[临时]"):
            cleaned = cleaned.replace(marker, "")
        return " ".join(cleaned.split()).strip()

    @staticmethod
    def _subtitle_entry_matches_selection(entry, selected_text: str) -> bool:
        selected = selected_text.casefold()
        if not selected:
            return False
        candidates = (
            entry.source_text,
            entry.translated_text,
            entry.bookmark_note,
        )
        for candidate in candidates:
            normalized = " ".join(str(candidate or "").split()).strip().casefold()
            if normalized and (normalized in selected or selected in normalized):
                return True
        return False

    def _record_subtitle_lock_notice(self, segment, locked: bool) -> None:
        if not hasattr(self, "revision_records"):
            return
        self.revision_records.append(
            {
                "segment_id": segment.segment_id,
                "revision_type": "lock" if locked else "unlock",
                "previous_source_text": segment.source_text,
                "revised_source_text": segment.source_text,
                "previous_translated_text": segment.translated_text,
                "revised_translated_text": segment.translated_text,
                "revised_at": "刚刚",
                "locked": "true" if locked else "",
                "locked_skip": "true" if locked else "",
            }
        )
        self.revision_records = self.revision_records[-50:]
        if hasattr(self, "revision_summary_var"):
            self._update_showcase_summary()
        if hasattr(self, "revision_area"):
            self._render_revisions()

    def _record_subtitle_bookmark_notice(self, segment, *, bookmarked: bool) -> None:
        if not hasattr(self, "revision_records"):
            return
        self.revision_records.append(
            {
                "segment_id": segment.segment_id,
                "revision_type": "bookmark" if bookmarked else "unbookmark",
                "previous_source_text": segment.source_text,
                "revised_source_text": segment.source_text,
                "previous_translated_text": segment.translated_text,
                "revised_translated_text": segment.translated_text,
                "reason": segment.bookmark_note if bookmarked else "",
                "revised_at": "刚刚",
                "locked": "true" if segment.locked else "",
            }
        )
        self.revision_records = self.revision_records[-50:]
        if hasattr(self, "revision_summary_var"):
            self._update_showcase_summary()
        if hasattr(self, "revision_area"):
            self._render_revisions()

    def _record_revision_undo_notice(
        self,
        segment,
        *,
        previous_source_text: str,
        previous_translated_text: str,
    ) -> None:
        if not hasattr(self, "revision_records"):
            return
        self.revision_records.append(
            {
                "segment_id": segment.segment_id,
                "revision_type": "undo",
                "previous_source_text": previous_source_text,
                "revised_source_text": segment.source_text,
                "previous_translated_text": previous_translated_text,
                "revised_translated_text": segment.translated_text,
                "reason": "撤销最近一次修正",
                "revised_at": "刚刚",
                "locked": "true" if segment.locked else "",
            }
        )
        self.revision_records = self.revision_records[-50:]
        if hasattr(self, "revision_summary_var"):
            self._update_showcase_summary()
        if hasattr(self, "revision_area"):
            self._render_revisions()

    def open_subtitle_window(self):
        coordinator = PresentationCoordinator.from_mode(self._current_presentation_mode_code())
        if not coordinator.should_open_subtitle_window():
            self._set_status("仅语音模式不打开字幕窗")
            return
        if not self._apply_subtitle_options():
            return
        self.subtitle_window.open()

    def clear_subtitles(self):
        self._subtitle_follow_latest = True
        self._subtitle_render_signature = None
        self.subtitle_buffer.clear()
        self._render_subtitles()

    def copy_subtitles(self):
        content = self.subtitle_area.get("1.0", tk.END).strip()
        if not content or content == "听到的内容和翻译将实时显示在这里...":
            return
        self.root.clipboard_clear()
        self.root.clipboard_append(content)

    def clear_logs(self):
        self.log_area.delete("1.0", tk.END)
        self.log_area.insert(tk.END, "运行日志将显示在这里...", "placeholder")

    def copy_logs(self):
        content = self.log_area.get("1.0", tk.END).strip()
        if not content or content == "运行日志将显示在这里...":
            return
        self.root.clipboard_clear()
        self.root.clipboard_append(content)

    def clear_revisions(self):
        self._reset_showcase_stats()
        self._render_revisions()

    def copy_revisions(self):
        content = self.revision_area.get("1.0", tk.END).strip()
        if not content or content == "自动修正记录将显示在这里...":
            return
        self.root.clipboard_clear()
        self.root.clipboard_append(content)

    def add_current_subtitle_term(self) -> None:
        term = self._selected_text(self.subtitle_area)
        if not term:
            entries = self.subtitle_buffer.entries()
            if entries:
                latest = entries[-1]
                term = self._term_candidate_from_text(latest.source_text) or self._term_candidate_from_text(
                    latest.translated_text
                )
        self._append_live_terminology(term, source_label="当前字幕")

    def add_current_revision_term(self) -> None:
        term = self._selected_text(self.revision_area)
        if not term and self.revision_records:
            latest = self.revision_records[-1]
            previous_source = latest.get("previous_source_text", "")
            revised_source = latest.get("revised_source_text", "")
            previous_translation = latest.get("previous_translated_text", "")
            revised_translation = latest.get("revised_translated_text", "")
            if previous_source and previous_source != revised_source:
                term = changed_text(build_inline_diff(previous_source, revised_source).after)
            if not term and previous_translation and previous_translation != revised_translation:
                term = changed_text(build_inline_diff(previous_translation, revised_translation).after)
            term = self._term_candidate_from_text(term)
        self._append_live_terminology(term, source_label="修正记录")

    def _append_live_terminology(self, term: str, *, source_label: str) -> None:
        term = " ".join(str(term or "").strip().split())
        if not term:
            messagebox.showinfo("提示", f"没有可加入的术语，请先选中{source_label}中的术语。")
            return
        path = self._get_terminology_path() or self._default_live_terminology_path()
        try:
            changed = append_terminology_entry(path, term)
            self.config.dictionary_path = path
            self.terminology_path_var.set(str(path))
            self.new_term_var.set("")
            self.new_translation_var.set("")
            self._refresh_live_terminology(path)
            self.preview_terminology()
        except Exception as error:
            messagebox.showerror("错误", f"加入术语失败：{error}")
            return
        if changed:
            self._set_status(f"已从{source_label}加入术语：{term}")
        else:
            self._set_status(f"术语已存在：{term}")

    def _refresh_live_terminology(self, path: Path) -> None:
        terminology = load_terminology(path)
        if self.pipeline is not None:
            self.pipeline.terminology = terminology
            self.pipeline.dictionary = terminology.mappings
            if self.pipeline.translator is not None:
                self.pipeline.translator.terminology = terminology

    def _default_live_terminology_path(self) -> Path:
        return Path("tmp") / "live-terminology.txt"

    def _selected_text(self, widget) -> str:
        try:
            return widget.get(tk.SEL_FIRST, tk.SEL_LAST).strip()
        except tk.TclError:
            return ""

    def _term_candidate_from_text(self, text: str) -> str:
        cleaned = " ".join(str(text or "").replace("[已修正]", "").replace("[临时]", "").split())
        if not cleaned:
            return ""
        matches = []
        pattern = r"[A-Za-z][A-Za-z0-9_+#.\-]*(?:\s+[A-Za-z][A-Za-z0-9_+#.\-]*){0,3}"
        for match in re.finditer(pattern, cleaned):
            candidate = match.group(0).strip(" ,.;:()[]{}")
            if len(candidate) >= 2:
                matches.append(candidate)
        if matches:
            return max(matches, key=len)
        return cleaned[:80].strip()

    def clear_recap(self):
        self.recap_area.delete("1.0", tk.END)
        self.recap_area.insert(tk.END, "会话复盘将显示在这里...", "placeholder")
        self.recap_status_var.set("复盘：等待会话")

    def copy_recap(self):
        content = self.recap_area.get("1.0", tk.END).strip()
        if not content or content == "会话复盘将显示在这里...":
            return
        self.root.clipboard_clear()
        self.root.clipboard_append(content)

    def clear_session_qa(self):
        if hasattr(self, "session_question_var"):
            self.session_question_var.set("")
        if hasattr(self, "qa_area"):
            self.qa_area.delete("1.0", tk.END)
            self.qa_area.insert(tk.END, "问答结果将显示在这里...", "placeholder")
        if hasattr(self, "qa_status_var"):
            self.qa_status_var.set("问答：等待会话")

    def ask_session_question(self):
        if not bool(getattr(getattr(self, "config", None), "session_qa_enabled", True)):
            messagebox.showinfo("提示", "会话问答已在配置中关闭。")
            return
        if self._is_answering_session_question:
            return
        question = self.session_question_var.get().strip()
        if not question:
            messagebox.showinfo("提示", "请输入问题。")
            return
        snapshot = self._current_session_snapshot()
        if snapshot is None or snapshot.is_empty:
            messagebox.showinfo("提示", "当前没有可问答的会话记录。")
            return
        self.session_snapshot = snapshot
        self._is_answering_session_question = True
        self.qa_ask_btn.config(state=tk.DISABLED, text="回答中")
        self.qa_status_var.set("问答：正在回答")
        self.qa_area.delete("1.0", tk.END)
        self.qa_area.insert(tk.END, "正在基于当前会话回答...\n")
        threading.Thread(target=self._answer_session_question_worker, args=(snapshot, question), daemon=True).start()

    def _answer_session_question_worker(self, snapshot: SessionSnapshot, question: str) -> None:
        try:
            translator = self._current_translator()
            if translator is None:
                raise RuntimeError("翻译模型未启用，无法进行会话问答。")
            answer = translator.answer_session_question(
                snapshot,
                question,
                target_language=self.config.translation_language,
                topic=self.config.topic,
            ).strip()
        except Exception as error:
            error_message = str(error)
            self.root.after(0, lambda: self._finish_session_qa_error(error_message))
            return
        self.root.after(0, lambda: self._finish_session_qa_success(answer))

    def _finish_session_qa_success(self, answer: str) -> None:
        self._is_answering_session_question = False
        self.qa_ask_btn.config(state=tk.NORMAL, text="提问")
        self.qa_area.delete("1.0", tk.END)
        self.qa_area.insert(tk.END, answer or "当前会话中没有明确提到。")
        self.qa_area.see(tk.END)
        self.qa_status_var.set("问答：已回答")
        self._set_status("会话问答已生成")

    def _finish_session_qa_error(self, error: str) -> None:
        self._is_answering_session_question = False
        self.qa_ask_btn.config(state=tk.NORMAL, text="提问")
        self.qa_area.delete("1.0", tk.END)
        self.qa_area.insert(tk.END, f"问答失败：{error}")
        self.qa_status_var.set("问答：失败")
        self._set_status(f"问答失败：{error}")

    def export_session_records(self):
        snapshot = self._current_session_snapshot()
        if snapshot is None or snapshot.is_empty:
            messagebox.showinfo("提示", "当前没有可导出的会话记录。")
            return
        directory = filedialog.askdirectory(title="选择导出目录")
        if not directory:
            return
        try:
            result = export_session(
                snapshot,
                Path(directory),
                include_markdown=bool(getattr(self.config, "export_markdown_enabled", True)),
                include_html=bool(getattr(self.config, "export_html_enabled", True)),
            )
        except Exception as error:
            messagebox.showerror("错误", f"导出失败：{error}")
            self.recap_status_var.set("复盘：导出失败")
            return
        self.session_snapshot = snapshot
        self.recap_status_var.set(f"复盘：已导出 {len(result.files)} 个文件")
        exported_segments = len(snapshot.segments)
        self._render_competition_metrics(self.competition_metrics.set_exported_segment_count(exported_segments))
        self._set_status(f"会话已导出：{result.directory}")
        messagebox.showinfo("导出完成", f"已导出到：{result.directory}")

    def generate_recap(self):
        if self._is_generating_recap:
            return
        snapshot = self._current_session_snapshot()
        if snapshot is None or snapshot.is_empty:
            messagebox.showinfo("提示", "当前没有可复盘的会话记录。")
            return
        self.session_snapshot = snapshot
        self._is_generating_recap = True
        self.recap_btn.config(state=tk.DISABLED, text="生成中")
        self.recap_status_var.set("复盘：正在生成")
        self.recap_area.delete("1.0", tk.END)
        self.recap_area.insert(tk.END, "正在生成复盘...\n")
        threading.Thread(target=self._generate_recap_worker, args=(snapshot,), daemon=True).start()

    def _generate_recap_worker(self, snapshot: SessionSnapshot) -> None:
        try:
            translator = self._current_translator()
            if translator is None:
                raise RuntimeError("翻译模型未启用，无法生成复盘。")
            recap = translator.generate_session_recap(
                snapshot,
                target_language=self.config.translation_language,
                topic=self.config.topic,
            ).strip()
        except Exception as error:
            error_message = str(error)
            self.root.after(0, lambda: self._finish_recap_error(error_message))
            return
        self.root.after(0, lambda: self._finish_recap_success(recap))

    def _finish_recap_success(self, recap: str) -> None:
        self._is_generating_recap = False
        self.recap_btn.config(state=tk.NORMAL, text="生成复盘")
        self.recap_area.delete("1.0", tk.END)
        self.recap_area.insert(tk.END, recap or "无")
        self.recap_area.see(tk.END)
        self.recap_status_var.set("复盘：已生成")
        self._set_status("会话复盘已生成")

    def _finish_recap_error(self, error: str) -> None:
        self._is_generating_recap = False
        self.recap_btn.config(state=tk.NORMAL, text="生成复盘")
        self.recap_area.delete("1.0", tk.END)
        self.recap_area.insert(tk.END, f"复盘生成失败：{error}")
        self.recap_status_var.set("复盘：生成失败")
        self._set_status(f"复盘生成失败：{error}")

    def _current_session_snapshot(self) -> SessionSnapshot | None:
        if self.pipeline is not None:
            snapshot = self.pipeline.segment_store.snapshot()
            if not snapshot.is_empty:
                return snapshot
        return self.session_snapshot

    def _current_translator(self):
        if self.pipeline is not None and self.pipeline.translator is not None:
            return self.pipeline.translator
        client = OpenAI(api_key=self.config.api_key, base_url=self.config.base_url)
        terminology = load_terminology(self.config.dictionary_path)
        return build_translator(self.config, client, terminology)

    def _on_revision_record(self, record: dict[str, str]) -> None:
        def _update():
            self.revision_records.append(record)
            self.revision_records = self.revision_records[-50:]
            self.competition_metrics.record_revision()
            self._update_showcase_summary()
            self._render_revisions()
        self.root.after(0, _update)

    def _on_terminology_hits(self, record: dict[str, object]) -> None:
        def _update():
            hits = [hit for hit in record.get("hits", []) if isinstance(hit, dict)]
            if not hits:
                return
            self.terminology_hit_records.append(record)
            self.terminology_hit_records = self.terminology_hit_records[-80:]
            self.terminology_hit_total += len(hits)
            self.competition_metrics.record_terminology_hits(len(hits))
            seen_terms = {term.casefold() for term in self.terminology_hit_terms}
            for hit in hits:
                term = str(hit.get("term", "")).strip()
                if term and term.casefold() not in seen_terms:
                    self.terminology_hit_terms.append(term)
                    seen_terms.add(term.casefold())
            self.terminology_hit_terms = self.terminology_hit_terms[-20:]
            self._update_showcase_summary()
            self._render_revisions()
        self.root.after(0, _update)

    def _reset_showcase_stats(self) -> None:
        self.revision_records.clear()
        self.terminology_hit_records.clear()
        self.terminology_hit_total = 0
        self.terminology_hit_terms.clear()
        self.competition_metrics.reset()
        self._render_competition_metrics(self.competition_metrics.snapshot())
        self._update_showcase_summary()

    def _update_showcase_summary(self) -> None:
        revision_records = getattr(self, "revision_records", [])
        actual_revisions = [
            record
            for record in revision_records
            if record.get("revision_type") not in {"lock", "unlock", "bookmark", "unbookmark", "undo"}
        ]
        source_revisions = sum(1 for record in actual_revisions if record.get("revision_type") == "source")
        translation_revisions = sum(
            1 for record in actual_revisions if record.get("revision_type") != "source"
        )
        recent_terms = "、".join(getattr(self, "terminology_hit_terms", [])[-3:])
        terminology_hit_total = getattr(self, "terminology_hit_total", 0)
        summary = f"修正 {len(actual_revisions)}（原{source_revisions}/译{translation_revisions}） · 术语 {terminology_hit_total}"
        if hasattr(self, "subtitle_buffer"):
            locked_count = sum(1 for entry in self.subtitle_buffer.entries() if entry.locked)
            if locked_count:
                summary += f" · 锁定 {locked_count}"
            bookmark_count = sum(1 for entry in self.subtitle_buffer.entries() if getattr(entry, "bookmark", False))
            if bookmark_count:
                summary += f" · 书签 {bookmark_count}"
        if recent_terms:
            if len(recent_terms) > 36:
                recent_terms = recent_terms[:35].rstrip() + "..."
            summary += f" · {recent_terms}"
        self.revision_summary_var.set(summary)

    def _render_revisions(self):
        self.revision_area.delete("1.0", tk.END)
        if not self.revision_records:
            self.revision_area.insert(tk.END, "自动修正记录将显示在这里...", "placeholder")
            return
        config = getattr(self, "config", None)
        show_revision_reason = bool(getattr(config, "revision_reason_enabled", True))
        for index, record in enumerate(self.revision_records[-20:]):
            if index:
                self.revision_area.insert(tk.END, "\n")
            revision_type = record.get("revision_type", "translation")
            if revision_type == "lock":
                title = "字幕锁定"
            elif revision_type == "unlock":
                title = "解除锁定"
            elif revision_type == "bookmark":
                title = "添加书签"
            elif revision_type == "unbookmark":
                title = "取消书签"
            elif revision_type == "undo":
                title = "撤销修正"
            elif revision_type == "source":
                title = "原文修正"
            else:
                title = "译文修正"
            revised_at = record.get("revised_at") or "刚刚"
            segment_id = record.get("segment_id", "")
            previous_source = record.get("previous_source_text", "")
            revised_source = record.get("revised_source_text", "")
            previous_translation = record.get("previous_translated_text", "")
            revised_translation = record.get("revised_translated_text", "")
            reason = record.get("reason", "")
            header_tag = "revision_title"
            if revision_type not in {"lock", "unlock", "bookmark", "unbookmark", "undo"}:
                impact = strongest_revision_impact(
                    (previous_source, revised_source),
                    (previous_translation, revised_translation),
                    major_ratio_threshold=float(getattr(config, "revision_large_change_threshold", 0.45)),
                )
                impact_label = "大幅" if impact.level == REVISION_MAJOR else "轻微"
                title = f"{impact_label}{title}"
                if impact.level == REVISION_MAJOR:
                    header_tag = "revision_major"
            self.revision_area.insert(
                tk.END,
                f"{revised_at} · {title} · {segment_id}\n",
                header_tag,
            )
            if revision_type in {"lock", "unlock", "bookmark", "unbookmark"}:
                if revision_type == "lock":
                    self.revision_area.insert(tk.END, "已锁定，跳过自动修正。\n", "revision_after")
                elif revision_type == "unlock":
                    self.revision_area.insert(tk.END, "已解除锁定，可继续自动修正。\n", "revision_after")
                elif revision_type == "bookmark":
                    self.revision_area.insert(tk.END, "已标记为重要片段。\n", "revision_after")
                else:
                    self.revision_area.insert(tk.END, "已取消重要片段标记。\n", "revision_after")
                if revised_source:
                    self.revision_area.insert(tk.END, f"原文：{revised_source}\n", "revision_before")
                if revised_translation:
                    self.revision_area.insert(tk.END, f"译文：{revised_translation}\n", "revision_after")
                if reason:
                    self.revision_area.insert(tk.END, f"备注：{reason}\n", "revision_after")
                continue
            if previous_source and previous_source != revised_source:
                source_diff = build_inline_diff(previous_source, revised_source)
                self._insert_revision_diff_line("原文前：", source_diff.before, "revision_before", "revision_diff_before")
                self._insert_revision_diff_line("原文后：", source_diff.after, "revision_after", "revision_diff_after")
            if previous_translation and previous_translation != revised_translation:
                translation_diff = build_inline_diff(previous_translation, revised_translation)
                self._insert_revision_diff_line(
                    "译文前：",
                    translation_diff.before,
                    "revision_before",
                    "revision_diff_before",
                )
                self._insert_revision_diff_line(
                    "译文后：",
                    translation_diff.after,
                    "revision_after",
                    "revision_diff_after",
                )
            if reason and show_revision_reason:
                self.revision_area.insert(tk.END, f"原因：{reason}\n", "revision_after")
            hit_terms = self._terms_for_segment(segment_id)
            if hit_terms:
                self.revision_area.insert(tk.END, f"术语命中：{'、'.join(hit_terms)}\n", "terminology_hit")
            if not (
                (previous_source and previous_source != revised_source)
                or (previous_translation and previous_translation != revised_translation)
            ):
                self.revision_area.insert(tk.END, "字幕已根据上下文重新稳定。\n", "revision_after")
        self.revision_area.see(tk.END)

    def _insert_revision_diff_line(
        self,
        prefix: str,
        chunks,
        normal_tag: str,
        changed_tag: str,
    ) -> None:
        self.revision_area.insert(tk.END, prefix, normal_tag)
        for chunk in chunks:
            self.revision_area.insert(tk.END, chunk.text, changed_tag if chunk.changed else normal_tag)
        self.revision_area.insert(tk.END, "\n", normal_tag)

    def _terms_for_segment(self, segment_id: str) -> list[str]:
        terms: list[str] = []
        seen: set[str] = set()
        for record in self.terminology_hit_records:
            if record.get("segment_id") != segment_id:
                continue
            for hit in record.get("hits", []):
                if not isinstance(hit, dict):
                    continue
                term = str(hit.get("term", "")).strip()
                key = term.casefold()
                if term and key not in seen:
                    terms.append(term)
                    seen.add(key)
        return terms

    def _on_subtitle_entry(
        self,
        action: str,
        segment_id: str,
        source_text: str,
        translated_text: str,
        status: str = "translated",
        version: int = 1,
        stability: str | None = None,
        locked: bool | None = None,
        *,
        session_version: int | None = None,
    ) -> None:
        if not self._should_show_subtitles():
            return
        if session_version is not None and session_version != self._subtitle_session_version:
            return

        def _update():
            if session_version is not None and session_version != self._subtitle_session_version:
                return
            if action == "update":
                self.subtitle_buffer.update(
                    segment_id,
                    source_text,
                    translated_text,
                    status,
                    version=version,
                    stability=stability,
                    locked=locked,
                )
            else:
                self.subtitle_buffer.append(
                    segment_id,
                    source_text,
                    translated_text,
                    status,
                    version=version,
                    stability=stability,
                    locked=locked,
                )
            self._render_subtitles()
        self.root.after(0, _update)

    def _render_subtitles(self):
        if not hasattr(self, "subtitle_area"):
            return
        previous_yview = self.subtitle_area.yview()
        should_follow_latest = self._subtitle_follow_latest or self._subtitle_is_near_bottom()
        lines = self.subtitle_buffer.render_lines(
            show_source=True,
            show_stability=bool(getattr(self.config, "subtitle_show_stability", True)),
        )
        signature = self._build_subtitle_render_signature(lines)
        self._update_subtitle_session_count()
        if signature == self._subtitle_render_signature:
            self.subtitle_window.update()
            return

        self._rendering_subtitles = True
        try:
            self.subtitle_area.delete("1.0", tk.END)
            if lines:
                for index, line in enumerate(lines):
                    if index:
                        self.subtitle_area.insert(tk.END, "\n")
                    if line.text:
                        self.subtitle_area.insert(tk.END, line.text, f"subtitle_{line.role}")
            else:
                self.subtitle_area.insert(tk.END, "听到的内容和翻译将实时显示在这里...", "placeholder")
        finally:
            self._rendering_subtitles = False
        self._subtitle_render_signature = signature
        if not lines:
            self._subtitle_follow_latest = True
            self.subtitle_area.see(tk.END)
        elif should_follow_latest:
            self._subtitle_follow_latest = True
            self.subtitle_area.see(tk.END)
        else:
            self._subtitle_follow_latest = False
            try:
                self.subtitle_area.yview_moveto(previous_yview[0])
            except tk.TclError:
                pass
        self.subtitle_window.update()

    def start_listening(self):
        if not self.input_devices:
            messagebox.showerror("错误", "未检测到可用输入设备，请连接麦克风或选择系统/虚拟输入。")
            self._set_status("未检测到可用输入设备")
            return
        # Update config from UI first (Main Thread)
        input_val = self.input_combo.get()
        input_idx = self._get_device_index(input_val) if input_val else None
        selected_loopback = input_idx == LOOPBACK_DEVICE_INDEX
        if selected_loopback and not self.loopback_availability.available:
            messagebox.showerror("错误", f"Loopback 不可用：{self.loopback_availability.reason}")
            self._set_status("Loopback 不可用")
            return
        
        self.config.input_device_index = input_idx
        self.config.input_source_mode = "loopback" if selected_loopback else "device"
        self.config.input_language = self._current_input_language_code()
        self.config.translation_language = self._current_target_language_code()
        self._refresh_language_display()
        self.config.openai_model = self.translation_model_var.get()
        self.config.whisper_device = self.device_var.get()
        self.config.enable_translation = True
        self._apply_presentation_mode()
        if not self._apply_asr_options():
            return
        if selected_loopback:
            self.config.input_device_index = LOOPBACK_DEVICE_INDEX
            self.config.input_source_mode = "loopback"
            self.config.audio_capture_mode = "vad"
            self.config.vad_enabled = True
            self.config.whisper_internal_vad = False
        if not self._apply_tts_options():
            return
        try:
            self.config.pause_threshold = float(self.pause_threshold_var.get())
        except ValueError:
            self.log_area.insert(tk.END, "错误：停顿阈值格式无效。\n")
            return
        if not self._apply_subtitle_options():
            return
        if not self._confirm_voice_crosstalk_before_start():
            return
        if not self._confirm_calibration_before_start():
            return

        # Disable inputs immediately to prevent multiple clicks
        self.is_paused = False
        self.start_btn.config(state=tk.DISABLED)
        self.mic_test_btn.config(state=tk.DISABLED)
        self.demo_start_btn.config(state=tk.DISABLED)
        self.voice_demo_start_btn.config(state=tk.DISABLED)
        self._set_pause_disabled()
        self.stop_btn.config(
            bg="#dc2626",
            fg="#ffffff",
            activebackground="#b91c1c",
            activeforeground="#ffffff",
        )
        self.input_combo.config(state=tk.DISABLED)
        self.scenario_preset_combo.config(state=tk.DISABLED)
        self.input_lang_combo.config(state=tk.DISABLED)
        self.target_lang_combo.config(state=tk.DISABLED)
        self.asr_provider_combo.config(state=tk.DISABLED)
        self.whisper_model_combo.config(state=tk.DISABLED)
        self.cloud_asr_model_entry.config(state=tk.DISABLED)
        self.cloud_asr_base_url_entry.config(state=tk.DISABLED)
        self.translation_model_combo.config(state=tk.DISABLED)
        self.presentation_mode_combo.config(state=tk.DISABLED)
        self.topic_entry.config(state=tk.DISABLED)
        self.terminology_path_entry.config(state=tk.DISABLED)
        self.whisper_initial_prompt_entry.config(state=tk.DISABLED)
        self.asr_quality_preset_combo.config(state=tk.DISABLED)
        self.pause_threshold_entry.config(state=tk.DISABLED)
        self.capture_mode_combo.config(state=tk.DISABLED)
        self.vad_engine_combo.config(state=tk.DISABLED)
        self.vad_aggressiveness_entry.config(state=tk.DISABLED)
        self.vad_pre_roll_ms_entry.config(state=tk.DISABLED)
        self.vad_end_silence_ms_entry.config(state=tk.DISABLED)
        self.min_segment_seconds_entry.config(state=tk.DISABLED)
        self.max_segment_seconds_entry.config(state=tk.DISABLED)
        self.device_combo.config(state=tk.DISABLED)
        self.whisper_beam_size_entry.config(state=tk.DISABLED)
        self.whisper_best_of_entry.config(state=tk.DISABLED)
        self.whisper_temperature_entry.config(state=tk.DISABLED)
        self.whisper_prompt_max_chars_entry.config(state=tk.DISABLED)
        self.whisper_context_check.config(state=tk.DISABLED)
        self.whisper_internal_vad_check.config(state=tk.DISABLED)
        self.streaming_asr_check.config(state=tk.DISABLED)
        self.partial_window_seconds_entry.config(state=tk.DISABLED)
        self.partial_update_interval_ms_entry.config(state=tk.DISABLED)
        self.final_merge_window_entry.config(state=tk.DISABLED)
        self.asr_correction_check.config(state=tk.DISABLED)
        self.asr_correction_window_combo.config(state=tk.DISABLED)
        self.asr_correction_max_revisions_entry.config(state=tk.DISABLED)
        self.tts_provider_combo.config(state=tk.DISABLED)
        self.tts_model_combo.config(state=tk.DISABLED)
        self.tts_voice_combo.config(state=tk.DISABLED)
        self.tts_speed_combo.config(state=tk.DISABLED)
        self.output_device_combo.config(state=tk.DISABLED)
        self.tts_test_btn.config(state=tk.DISABLED)
        self.tts_queue_max_entry.config(state=tk.DISABLED)
        self.tts_delay_buffer_ms_entry.config(state=tk.DISABLED)
        self.tts_speak_revisions_check.config(state=tk.DISABLED)
        self.tts_compaction_check.config(state=tk.DISABLED)
        self.tts_adaptive_speed_check.config(state=tk.DISABLED)
        self.voice_crosstalk_confirmation_check.config(state=tk.DISABLED)
        self._set_tts_controls_running(self.config.enable_tts)
        
        # Clear the current recording view before starting a new session.
        self._reset_subtitle_session_view()
        self._reset_showcase_stats()
        self._render_revisions()
        self.session_snapshot = None
        self.clear_recap()
        self.clear_session_qa()
        self._reset_metrics_display()
        self.log_area.delete('1.0', tk.END)
        self.log_area.insert(tk.END, "正在初始化... 请稍候。\n")
        self.log_area.see(tk.END)
        self._set_status("正在初始化...")

        # Switch to main tab to show logs
        self.notebook.select(self.main_tab)

        threading.Thread(target=self._start_background, daemon=True).start()

    def _start_background(self):
        try:
            # Initialize components (Background Thread)
            # Note: GuiLogger uses root.after so it's thread-safe
            subtitle_session_version = self._subtitle_session_version

            def subtitle_callback(
                action,
                segment_id,
                source_text,
                translated_text,
                status,
                *,
                version: int = 1,
                stability: str | None = None,
                locked: bool | None = None,
            ):
                self._on_subtitle_entry(
                    action,
                    segment_id,
                    source_text,
                    translated_text,
                    status,
                    version=version,
                    stability=stability,
                    locked=locked,
                    session_version=subtitle_session_version,
                )

            logger = GuiLogger(
                self.config.log_file,
                self.log_area,
                subtitle_callback,
                self._on_revision_record,
                self._on_terminology_hits,
                self._set_status,
                self._on_audio_metrics,
                self._on_pipeline_metrics,
                subtitle_enabled_getter=self._should_show_subtitles,
            )
            logger.log_text("开始初始化...")
            
            client = OpenAI(api_key=self.config.api_key, base_url=self.config.base_url)
            logger.log_text("OpenAI 客户端已初始化。")
            
            terminology = load_terminology(self.config.dictionary_path)
            dictionary = terminology.mappings
            if not terminology.is_empty():
                logger.log_text(
                    f"术语表已加载：映射 {len(dictionary)} 条，保留词 {len(terminology.preserve_terms)} 条。"
                )
            self.config.whisper_initial_prompt = build_asr_initial_prompt(
                user_prompt=self.config.whisper_initial_prompt,
                topic=self.config.topic,
                terms=terminology_source_terms(terminology),
                max_chars=self.config.whisper_prompt_max_chars,
            )
            if self.config.whisper_initial_prompt:
                logger.log_text(
                    f"ASR 提示词已准备 ({len(self.config.whisper_initial_prompt)} 字符)。"
                )

            # Heavy lifting: loading models
            self._set_status("正在加载转录模型...")
            logger.log_text("正在加载转录模型... (可能需要一些时间)")
            transcriber = create_transcriber(self.config)
            fallback_reason = getattr(transcriber, "fallback_reason", "")
            if fallback_reason:
                logger.log_text(f"{fallback_reason} 已降级到本地 faster-whisper。")
                logger.log_provider_health(
                    ProviderHealth(
                        name="asr",
                        status="fallback",
                        message="已降级到本地 faster-whisper。",
                        last_error=str(fallback_reason),
                    )
                )
            self._set_status("转录模型已加载")
            logger.log_text("转录模型已加载。")

            translator = build_translator(self.config, client, terminology)
            try:
                tts_engine = build_tts_engine(self.config, client)
            except Exception as error:
                if self.config.enable_tts:
                    message = friendly_error_message(error, context="语音演示")
                    logger.log_provider_health(
                        ProviderHealth(name="tts", status="error", message=message, last_error=str(error))
                    )
                    raise RuntimeError(f"TTS Provider 不可用：{message}") from error
                raise

            self.pipeline = InterpretationPipeline(
                config=self.config,
                logger=logger,
                transcriber=transcriber,
                dictionary=dictionary,
                translator=translator,
                tts_engine=tts_engine,
                terminology=terminology,
            )
            
            logger.log_text("流水线已创建。正在启动...")
            
            # Enable stop button (Main Thread update)
            self.root.after(0, lambda: self.stop_btn.config(state=tk.NORMAL))
            self._set_status("正在启动监听...")
            
            # Start pipeline (this method blocks until stop is called? No, we changed it to non-blocking start)
            self.pipeline.start()
            self.root.after(0, self._set_pause_ready)
            
        except Exception as e:
            # Schedule error update on main thread
            print(f"Background thread error: {e}")  # Print to console for debugging
            self.root.after(0, lambda error=e: self._handle_start_error(error))

    def _handle_start_error(self, e):
        self.log_area.insert(tk.END, f"启动错误：{str(e)}\n")
        self.log_area.see(tk.END)
        self._set_status(f"启动错误：{str(e)}")
        self.stop_listening() # Reset UI state

    def toggle_pause(self):
        if not self.pipeline:
            return
        try:
            if self.pipeline.is_paused:
                self.pipeline.resume()
                self.is_paused = False
                self._set_pause_ready()
                self._set_status("继续监听...")
            else:
                self.pipeline.pause()
                self.is_paused = True
                self._set_pause_paused()
                self._set_status("已暂停，点击继续恢复")
        except Exception as e:
            self.log_area.insert(tk.END, f"暂停切换失败：{str(e)}\n")
            self.log_area.see(tk.END)
            self._set_status(f"暂停切换失败：{str(e)}")

    def stop_listening(self):
        self._set_status("正在停止...")
        self.stop_btn.config(state=tk.DISABLED)
        self._set_pause_disabled()
        threading.Thread(target=self._stop_background, daemon=True).start()

    def _stop_background(self):
        if self.pipeline:
            self.pipeline.stop()
            self.session_snapshot = self.pipeline.segment_store.snapshot()
            self.pipeline = None
        self.root.after(0, self._reset_controls_after_stop)
        self._set_status("已停止")

    def _reset_controls_after_stop(self):
        self.is_paused = False
        self._reset_metrics_display()
        self.start_btn.config(state=tk.NORMAL, bg="#2563eb", fg="#ffffff")
        self.mic_test_btn.config(state=tk.NORMAL, text="输入校准")
        self.demo_start_btn.config(state=tk.NORMAL)
        self.voice_demo_start_btn.config(state=tk.NORMAL)
        self._set_pause_disabled()
        self.stop_btn.config(
            state=tk.DISABLED,
            bg="#e5e7eb",
            fg="#374151",
            activebackground="#d1d5db",
            activeforeground="#111827",
        )
        self.input_combo.config(state="readonly")
        self.scenario_preset_combo.config(state="readonly")
        self.input_lang_combo.config(state="readonly")
        self.target_lang_combo.config(state="readonly")
        self.asr_provider_combo.config(state="readonly")
        self.whisper_model_combo.config(state=tk.NORMAL)
        self.cloud_asr_model_entry.config(state=tk.NORMAL)
        self.cloud_asr_base_url_entry.config(state=tk.NORMAL)
        self.translation_model_combo.config(state=tk.NORMAL)
        self.presentation_mode_combo.config(state="readonly")
        self.topic_entry.config(state=tk.NORMAL)
        self.terminology_path_entry.config(state=tk.NORMAL)
        self.whisper_initial_prompt_entry.config(state=tk.NORMAL)
        self.asr_quality_preset_combo.config(state="readonly")
        self.pause_threshold_entry.config(state=tk.NORMAL)
        self.capture_mode_combo.config(state="readonly")
        self.vad_engine_combo.config(state="readonly")
        self.vad_aggressiveness_entry.config(state=tk.NORMAL)
        self.vad_pre_roll_ms_entry.config(state=tk.NORMAL)
        self.vad_end_silence_ms_entry.config(state=tk.NORMAL)
        self.min_segment_seconds_entry.config(state=tk.NORMAL)
        self.max_segment_seconds_entry.config(state=tk.NORMAL)
        self.device_combo.config(state="readonly")
        self.whisper_beam_size_entry.config(state=tk.NORMAL)
        self.whisper_best_of_entry.config(state=tk.NORMAL)
        self.whisper_temperature_entry.config(state=tk.NORMAL)
        self.whisper_prompt_max_chars_entry.config(state=tk.NORMAL)
        self.whisper_context_check.config(state=tk.NORMAL)
        self.whisper_internal_vad_check.config(state=tk.NORMAL)
        self.streaming_asr_check.config(state=tk.NORMAL)
        self.partial_window_seconds_entry.config(state=tk.NORMAL)
        self.partial_update_interval_ms_entry.config(state=tk.NORMAL)
        self.final_merge_window_entry.config(state=tk.NORMAL)
        self.asr_correction_check.config(state=tk.NORMAL)
        self.asr_correction_window_combo.config(state="readonly")
        self.asr_correction_max_revisions_entry.config(state=tk.NORMAL)
        self.tts_provider_combo.config(state="readonly")
        self.tts_model_combo.config(state=tk.NORMAL)
        self.tts_voice_combo.config(state=tk.NORMAL)
        self.tts_speed_combo.config(state="readonly")
        self.output_device_combo.config(state="readonly")
        self.tts_test_btn.config(state=tk.NORMAL, text="试听语音")
        self.tts_queue_max_entry.config(state=tk.NORMAL)
        self.tts_delay_buffer_ms_entry.config(state=tk.NORMAL)
        self.tts_speak_revisions_check.config(state=tk.NORMAL)
        self.tts_compaction_check.config(state=tk.NORMAL)
        self.tts_adaptive_speed_check.config(state=tk.NORMAL)
        self.voice_crosstalk_confirmation_check.config(state=tk.NORMAL)
        self._set_tts_controls_disabled()

def run_gui(config: AppConfig):
    root = tk.Tk()
    app = SimInterpGUI(root, config)
    root.mainloop()
