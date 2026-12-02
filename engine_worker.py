"""Runs inside the existing pdfmathtranslate container."""

import asyncio
import json
import os
import signal
import sys
import threading
from pathlib import Path
from parameters import apply_to_engine, check_values, cli_config, enabled_engines

PREFIX = "STUDIO_EVENT "


def emit(**event):
    print(PREFIX + json.dumps(event, ensure_ascii=False), flush=True)


def watch_parent():
    # The host owns stdin. A cancellation byte or a lost host ends this job
    # together with the BabelDOC processes it spawned.
    try:
        os.read(0, 1)
    finally:
        os.killpg(os.getpgrp(), signal.SIGKILL)


def readable_error(exc):
    detail = str(exc).lower()
    for terms, message in [
        (("401", "403", "unauthor", "authentication", "api key"), "翻译服务拒绝了凭据。请切换引擎或检查服务器上的密钥。"),
        (("402", "insufficient", "balance", "quota"), "翻译服务的可用额度不足，请检查余额或切换引擎。"),
        (("429", "rate limit"), "翻译服务暂时限流，请稍后重试。"),
        (("timeout", "timed out", "connection", "connecterror"), "服务器连接翻译服务超时，请稍后重试或切换引擎。"),
        (("scan", "no text"), "引擎未能识别文档中的可翻译文字，请检查 PDF 是否为扫描件。"),
        (("password", "encrypt"), "这份 PDF 已加密，请解锁后重新添加。"),
    ]:
        if any(term in detail for term in terms):
            return message
    # Upstream exceptions can include URLs, credentials and third-party payloads.
    return "pdf2zh2 未能完成翻译（" + type(exc).__name__ + "）。可尝试指定页码或切换引擎。"


async def translate(folder, options):
    from pdf2zh_next.high_level import do_translate_async_stream

    engine = options["engine"]
    cli = cli_config(engine)
    allowed = enabled_engines(cli)
    if engine not in allowed:
        raise ValueError("Unavailable translation engine")
    settings = cli.to_settings_model()
    settings.basic.gui = False
    settings.basic.input_files = set()
    settings.translation.lang_in = options["source"]
    settings.translation.lang_out = options["target"]
    settings.translation.output = str(folder / "output")
    settings.pdf.no_mono = options["output"] == "dual"
    settings.pdf.no_dual = options["output"] == "mono"
    settings.pdf.pages = options["pages"] or None
    apply_to_engine(cli, settings, check_values(options.get("advanced", {}), engine, allowed), folder)
    settings.report_interval = 0.8
    (folder / "output").mkdir(exist_ok=True)
    async for event in do_translate_async_stream(settings, folder / "source.pdf"):
        kind = event["type"]
        if kind in ("progress_start", "progress_update", "progress_end"):
            emit(type="progress", progress=event.get("overall_progress", 0),
                 stage=str(event.get("stage") or ""), current=event.get("stage_current"),
                 total=event.get("stage_total"))
        elif kind == "error":
            raise RuntimeError(event.get("error") or "Translation failed")
        elif kind == "finish":
            result = event["translate_result"]
            files = []
            for variant, path in (("mono", result.mono_pdf_path), ("dual", result.dual_pdf_path)):
                if path and Path(path).is_file():
                    Path(path).replace(folder / (variant + ".pdf"))
                    files.append(variant)
            glossary = result.auto_extracted_glossary_path
            if settings.translation.save_auto_extracted_glossary and glossary and Path(glossary).is_file():
                Path(glossary).replace(folder / "glossary-result.csv")
                files.append("glossary")
            emit(type="finish", files=files)
            return
    raise RuntimeError("No completion event")


if __name__ == "__main__":
    if os.getsid(0) != os.getpid():
        os.setsid()
    folder = Path(__file__).resolve().parent
    options = json.loads((folder / "options.json").read_text())
    threading.Thread(target=watch_parent, daemon=True).start()
    try:
        asyncio.run(translate(folder, options))
    except Exception as exc:
        emit(type="error", message=readable_error(exc))
        sys.exit(1)
