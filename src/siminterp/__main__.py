from __future__ import annotations

from pathlib import Path

from openai import OpenAI
from rich.console import Console

from .audio.devices import print_devices
from .cli import parse_args
from .config import AppConfig, build_config
from .dictionary import (
    TranslationTerminology,
    build_asr_initial_prompt,
    load_terminology,
    terminology_source_terms,
)
from .logging_utils import RichLogger
from .pipeline import InterpretationPipeline
from .transcription.engines import create_transcriber
from .translation.openai_translator import OpenAITranslator
from .tts.speech import OpenAITTSEngine, CoquiTTSEngine, EdgeTTSEngine, TTSEngineProtocol


def build_translator(
    config: AppConfig,
    client: OpenAI,
    terminology: TranslationTerminology | None = None,
) -> OpenAITranslator | None:
    if not config.enable_translation:
        return None
    return OpenAITranslator(
        client=client,
        model=config.openai_model,
        partial_model=config.partial_translation_model,
        temperature=config.translation_temperature,
        scenario_preset=config.scenario_preset,
        terminology=terminology or TranslationTerminology(),
        source_language=config.input_language,
    )


def build_tts_engine(config: AppConfig, client: OpenAI) -> TTSEngineProtocol | None:
    if not config.enable_tts:
        return None
    
    if config.tts_provider == "coqui":
        # Use user-provided model or default to XTTS v2
        model_name = config.tts_model if config.tts_model != "tts-1" else "tts_models/multilingual/multi-dataset/xtts_v2"
        return CoquiTTSEngine(model_name=model_name, speed=config.tts_speed)

    if config.tts_provider == "edge-tts":
        # Use user-provided voice or default to en-US-AriaNeural if default "alloy" is still set
        voice = config.tts_voice if config.tts_voice != "alloy" else "en-US-AriaNeural"
        return EdgeTTSEngine(voice=voice, speed=config.tts_speed)

    return OpenAITTSEngine(client=client, model=config.tts_model, voice=config.tts_voice, speed=config.tts_speed)


def main() -> None:
    args = parse_args()

    if args.list_devices:
        console = Console()
        print_devices(console)
        return

    if getattr(args, "evaluation_report", False):
        from .evaluation import build_fixture_readiness_evaluation_report, load_evaluation_manifest
        from .exporters import export_evaluation_report

        manifest_path = Path(args.evaluation_manifest_path or "tests/fixtures/evaluation_manifest.json").expanduser()
        output_dir = Path(args.evaluation_output_dir or "eval/reports").expanduser()
        manifest = load_evaluation_manifest(manifest_path)
        report = build_fixture_readiness_evaluation_report(
            manifest,
            config={
                "evaluation_manifest_path": manifest_path,
                "evaluation_output_dir": output_dir,
                "evaluation_compare_baseline": args.evaluation_compare_baseline or "",
            },
            run_id=args.evaluation_run_id or "fixture-readiness",
            baseline_report_path=args.evaluation_compare_baseline,
        )
        result = export_evaluation_report(report, output_dir, basename=args.evaluation_run_id or "evaluation-report")
        Console().print(f"Evaluation report written to {result.directory}")
        return

    config = build_config(args)

    if args.gui:
        from .gui import run_gui
        run_gui(config)
        return

    logger = RichLogger(log_file=config.log_file)

    terminology = load_terminology(config.dictionary_path)
    dictionary = terminology.mappings
    if not terminology.is_empty():
        logger.log_panel(
            f"Loaded {len(dictionary)} custom terms and {len(terminology.preserve_terms)} preserve terms from {config.dictionary_path}",
            "INFO",
            "cyan",
        )
    config.whisper_initial_prompt = build_asr_initial_prompt(
        user_prompt=config.whisper_initial_prompt,
        topic=config.topic,
        terms=terminology_source_terms(terminology),
        max_chars=config.whisper_prompt_max_chars,
    )
    if config.whisper_initial_prompt:
        logger.log_panel(
            f"Prepared ASR prompt ({len(config.whisper_initial_prompt)} chars).",
            "INFO",
            "cyan",
        )

    client = OpenAI(api_key=config.api_key, base_url=config.base_url)
    transcriber = create_transcriber(config)
    fallback_reason = getattr(transcriber, "fallback_reason", "")
    if fallback_reason:
        logger.log_panel(
            f"{fallback_reason} 已降级到本地 faster-whisper。",
            "ASR",
            "yellow",
        )
    if getattr(config, "demo_mode", False):
        logger.log_panel("Demo mode enabled with recommended realtime settings.", "DEMO", "cyan")
    translator = build_translator(config, client, terminology)
    tts_engine = build_tts_engine(config, client)

    if config.enable_translation and translator is None:
        logger.log_panel("Translation disabled because no translator could be created.", "WARN", "yellow")
    if config.enable_tts and tts_engine is None:
        logger.log_panel("TTS disabled because no engine could be created.", "WARN", "yellow")

    pipeline = InterpretationPipeline(
        config=config,
        logger=logger,
        transcriber=transcriber,
        dictionary=dictionary,
        translator=translator,
        tts_engine=tts_engine,
        terminology=terminology,
    )
    pipeline.run()


if __name__ == "__main__":
    main()
