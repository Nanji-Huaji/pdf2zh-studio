"""Job options shared by the HTTP service and the installed pdf2zh2 worker."""

import csv
import io
import json
import math
import os
import re
import sys
from importlib.metadata import version
from pathlib import Path

ENGINES = {"DeepSeek": "deepseek", "OpenAI": "openai", "Bing": "bing"}
GROUPS = {"engine": "引擎与速度", "text": "翻译与术语", "layout": "排版与输出", "scan": "扫描件与公式"}


def field(group, path, label, kind, **options):
    section, attr = path.split(".")
    return dict(group=group, section=section, attr=attr, key=options.pop("key", attr),
                label=label, kind=kind, **options)


FIELDS = [
    field("engine", "OpenAI.openai_model", "OpenAI 模型", "text", limit=200),
    field("engine", "DeepSeek.deepseek_model", "DeepSeek 模型", "text", limit=200),
    field("engine", "translation.qps", "每秒请求数（QPS）", "int", min=1),
    field("engine", "translation.pool_max_workers", "最大并发数", "int", min=1, fallback="跟随 QPS"),
    field("engine", "OpenAI.openai_timeout", "请求超时（秒）", "number", min=0.01),
    field("engine", "OpenAI.openai_temperature", "采样温度", "number", min=0, max=2),
    field("engine", "OpenAI.openai_reasoning_effort", "推理强度", "choice",
          choices={"off":"不发送", "minimal":"最低", "low":"低", "medium":"中", "high":"高"}),
    field("engine", "OpenAI.openai_enable_json_mode", "JSON 响应模式", "bool"),
    field("engine", "DeepSeek.deepseek_enable_json_mode", "JSON 响应模式", "bool"),
    field("text", "translation.min_text_length", "最短翻译文本（字符）", "int", min=0),
    field("text", "translation.ignore_cache", "重新翻译已有缓存的文本", "bool"),
    field("text", "translation.custom_system_prompt", "自定义系统提示词", "long", limit=12000, llm=True,
          hint="可指定论文领域、术语习惯或译文风格。"),
    field("text", "extra.glossary_csv", "自定义术语表", "csv", limit=262144,
          hint="UTF-8 CSV，必需列为 source、target，可选列为 tgt_lng。"),
    field("text", "translation.no_auto_extract_glossary", "自动提取术语", "bool", key="auto_extract_glossary", invert=True),
    field("text", "extra.term_engine", "术语提取引擎", "choice",
          choices={"main":"跟随翻译引擎", "DeepSeek":"DeepSeek", "OpenAI":"OpenAI"}),
    field("text", "translation.term_qps", "术语提取 QPS", "int", min=1, fallback="跟随翻译 QPS"),
    field("text", "translation.term_pool_max_workers", "术语提取并发数", "int", min=0, fallback="跟随翻译并发数"),
    field("text", "translation.save_auto_extracted_glossary", "提供提取后的术语 CSV 下载", "bool",
          hint="引擎提取到术语后，可在阅读器内下载。"),
    field("layout", "pdf.use_alternating_pages_dual", "双语 PDF 版式", "bool", labels=["左右并排","原译文交替页"]),
    field("layout", "pdf.dual_translate_first", "双语阅读顺序", "bool", labels=["原文在前","译文在前"]),
    field("layout", "pdf.only_include_translated_page", "指定页码时的输出", "bool", labels=["保留整篇","仅保留所选页"]),
    field("layout", "translation.primary_font_family", "译文字体", "choice",
          choices={"auto":"自动匹配","serif":"衬线","sans-serif":"无衬线","script":"手写 / 斜体"}),
    field("layout", "pdf.watermark_output_mode", "PDF 水印", "choice",
          choices={"watermarked":"带水印","no_watermark":"无水印"}),
    field("layout", "pdf.translate_table_text", "翻译表格文字", "bool"),
    field("layout", "pdf.max_pages_per_part", "长文分块页数", "int", min=50, fallback="不分块"),
    field("layout", "pdf.enhance_compatibility", "增强兼容性", "bool", hint="启用时跳过 PDF 清理并关闭富文本翻译。"),
    field("layout", "pdf.disable_rich_text_translate", "保留富文本样式", "bool", key="rich_text", invert=True),
    field("layout", "pdf.skip_clean", "跳过 PDF 清理", "bool"),
    field("scan", "extra.scan_mode", "扫描件处理", "choice",
          choices={"detect":"常规检测","auto":"自动启用 OCR 兼容处理","force":"强制黑字白底","skip":"跳过扫描检测"},
          hint="黑字白底用于已有文字层的扫描件。"),
    field("scan", "pdf.formular_font_pattern", "公式字体匹配规则", "regex", limit=1000),
    field("scan", "pdf.formular_char_pattern", "公式字符匹配规则", "regex", limit=1000),
    field("scan", "pdf.split_short_lines", "短行单独分段", "bool"),
    field("scan", "pdf.short_line_split_factor", "短行分段系数", "number", min=0.1),
    field("scan", "pdf.no_merge_alternating_line_numbers", "合并交替行号", "bool", key="merge_line_numbers", invert=True),
    field("scan", "pdf.no_remove_non_formula_lines", "移除非公式线条", "bool", key="remove_non_formula_lines", invert=True),
    field("scan", "pdf.non_formula_line_iou_threshold", "非公式线条 IoU 阈值", "number", min=0, max=1),
    field("scan", "pdf.figure_table_protection_threshold", "图表保护阈值", "number", min=0, max=1),
    field("scan", "pdf.skip_formula_offset_calculation", "跳过公式偏移计算", "bool"),
]
BY_KEY = {item["key"]: item for item in FIELDS}


def applicable(item, engine):
    if item["section"] in ENGINES:
        return item["section"] == engine
    return not item.get("llm") or engine != "Bing"


def check_values(values, engine=None, enabled=None):
    if not isinstance(values, dict):
        raise ValueError("详细参数的格式无效。")
    result = {}
    for key, value in values.items():
        item = BY_KEY.get(key)
        if not item or (engine and not applicable(item, engine)):
            raise ValueError("包含当前引擎不支持的详细参数。")
        label, kind = item["label"], item["kind"]
        if kind == "bool":
            valid = type(value) is bool
        elif kind in ("int", "number"):
            valid = (type(value) in ((int,) if kind == "int" else (int, float)) and
                     -1e12 < value < 1e12 and math.isfinite(value) and
                     item.get("min", -math.inf) <= value <= item.get("max", math.inf))
        elif kind == "choice":
            valid = isinstance(value, str) and value in item["choices"]
            if key == "term_engine" and enabled is not None:
                valid = valid and (value == "main" or value in enabled)
        else:
            valid = isinstance(value, str) and len(value.encode("utf-8")) <= item["limit"] and "\x00" not in value
            if valid:
                value = value.lstrip("\ufeff").strip()
                valid = bool(value)
        if not valid:
            raise ValueError(f"请检查「{label}」的取值。")
        if kind == "regex":
            try:
                re.compile(value)
            except re.error:
                raise ValueError(f"「{label}」的正则表达式无效。")
        if kind == "csv":
            try:
                reader = csv.DictReader(io.StringIO(value), strict=True)
                if not {"source", "target"}.issubset(reader.fieldnames or []):
                    raise ValueError("术语 CSV 需要包含 source 和 target 两列。")
                rows = list(reader)
                if not rows or any(None in row or not (row["source"] or "").strip()
                                   or not (row["target"] or "").strip() for row in rows):
                    raise ValueError("请为术语表的每一行填写原词与译词。")
            except csv.Error:
                raise ValueError("术语 CSV 的格式无效。")
        result[key] = value
    return result


def cli_config(engine=None):
    from pdf2zh_next.config import ConfigManager

    args = ["pdf2zh_next"]
    if engine:
        args.append("--" + ENGINES[engine])
    configured_path = os.environ.get("STUDIO_ENGINE_CONFIG")
    config = Path(configured_path or "/app/config.toml")
    if configured_path and (not config.is_absolute() or not config.is_file()):
        raise ValueError("STUDIO_ENGINE_CONFIG must name an existing absolute path inside the container")
    if config.is_file():
        args += ["--config-file", str(config)]
    previous, sys.argv = sys.argv, args
    try:
        return ConfigManager().initialize_cli_config()
    finally:
        sys.argv = previous


def enabled_engines(cli):
    enabled = cli.gui_settings.enabled_services
    flags = {s.strip().lower() for s in enabled.split(",")} if enabled else set(ENGINES.values())
    return [name for name, flag in ENGINES.items() if flag in flags]


def default_value(cli, item):
    section, attr = item["section"], item["attr"]
    if attr in ("glossary_csv", "custom_system_prompt"):
        return None
    if attr == "term_engine":
        return next((e for e in ("OpenAI", "DeepSeek") if getattr(cli, "term_" + ENGINES[e], False)), "main")
    if attr == "scan_mode":
        pdf = cli.pdf
        for flag, mode in ((pdf.auto_enable_ocr_workaround,"auto"), (pdf.ocr_workaround,"force"), (pdf.skip_scanned_detection,"skip")):
            if flag:
                return mode
        return "detect"
    container = getattr(cli, ENGINES[section] + "_detail" if section in ENGINES else section)
    value = getattr(container, attr)
    if attr == "openai_temperature" and not container.openai_send_temprature:
        return None
    if attr == "openai_reasoning_effort" and not container.openai_send_reasoning_effort:
        return "off"
    if attr == "primary_font_family":
        return value or "auto"
    return not value if item.get("invert") else value


def describe():
    cli = cli_config()
    engines = enabled_engines(cli)
    default = next((name for name in engines if getattr(cli, ENGINES[name])), None)
    return dict(version=version("pdf2zh-next"), engines=engines, default=default or next(iter(engines), None),
                defaults={f["key"]: default_value(cli, f) for f in FIELDS})


def apply_to_engine(cli, settings, values, folder):
    for key, value in values.items():
        item = BY_KEY[key]
        section, attr = item["section"], item["attr"]
        if attr == "glossary_csv":
            path = folder / "glossary.csv"
            path.write_text(value, encoding="utf-8")
            settings.translation.glossaries = str(path)
        elif attr == "term_engine":
            settings.term_extraction_engine_settings = (None if value == "main" else
                getattr(cli, ENGINES[value] + "_detail").model_copy(deep=True))
        elif attr == "scan_mode":
            settings.pdf.auto_enable_ocr_workaround = value == "auto"
            settings.pdf.ocr_workaround = value == "force"
            settings.pdf.skip_scanned_detection = value in ("force", "skip")
        elif section in ENGINES:
            provider = settings.translate_engine_settings
            if attr == "openai_temperature":
                provider.openai_send_temprature = True
            if attr == "openai_reasoning_effort":
                provider.openai_send_reasoning_effort = value != "off"
                if value == "off":
                    continue
            setattr(provider, attr, str(value) if attr in ("openai_timeout", "openai_temperature") else value)
        else:
            if attr == "primary_font_family" and value == "auto":
                value = None
            setattr(getattr(settings, section), attr, not value if item.get("invert") else value)


if __name__ == "__main__":
    print("STUDIO_EVENT " + json.dumps(describe(), ensure_ascii=False), flush=True)
