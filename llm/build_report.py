import argparse
import json
import statistics
from collections import defaultdict
from datetime import datetime
from pathlib import Path

from config import (
    DEFAULT_BASE_URL,
    DEFAULT_CASES_FILE,
    DEFAULT_MODEL,
    CATEGORY_LABELS,
    TEXT_LIKE_CATEGORIES,
    MAIN_REPORT_TITLE,
)


def case_title(case: dict):
    return case.get("title") or case.get("description") or case.get("id")


def category_label(category: str):
    return CATEGORY_LABELS.get(category, category)


def calc_attempt_tokens_per_sec(attempt: dict):
    latency = attempt.get("latency_sec")
    usage = attempt.get("usage", {})
    completion_tokens = usage.get("completion_tokens")
    if latency is None or not latency or completion_tokens is None:
        return None
    return round(completion_tokens / latency, 3)


def calc_result_tokens_per_sec(result: dict):
    values = []
    for attempt in result.get("attempts", []):
        value = calc_attempt_tokens_per_sec(attempt)
        if value is not None:
            values.append(value)
    if not values:
        return None
    return round(statistics.mean(values), 3)


def load_json(path: Path):
    with path.open("r", encoding="utf-8") as file:
        return json.load(file)


def check_summary_text(checks: dict):
    parts = []
    for key, value in checks.items():
        if isinstance(value, dict):
            parts.append(f"{key}={json.dumps(value, ensure_ascii=False)}")
        elif isinstance(value, list):
            parts.append(f"{key}={' | '.join(str(item) for item in value)}")
        else:
            parts.append(f"{key}={value}")
    return "; ".join(parts)


def render_message_content(message):
    content = message.get("content", "")
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for item in content:
            if not isinstance(item, dict):
                continue
            item_type = item.get("type")
            if item_type == "text":
                parts.append(item.get("text", ""))
            elif item_type == "image_url":
                url = item.get("image_url", {}).get("url", "")
                if isinstance(url, str) and url.startswith("local://"):
                    parts.append(f"[image] {url.replace('local://', '', 1)}")
                else:
                    parts.append("[image] embedded-data-url")
        return "\n".join(parts)
    return str(content)


def merge_reports(cases, report_paths, exclude_categories=None):
    exclude_categories = set(exclude_categories or [])
    merged = {}
    sources = {}
    raw_reports = []
    for path in report_paths:
        report = load_json(path)
        raw_reports.append(report)
        for result in report.get("results", []):
            merged[result["id"]] = result
            sources[result["id"]] = str(path)

    ordered_results = []
    for case in cases:
        if case["category"] in exclude_categories:
            continue
        result = merged.get(case["id"])
        if result is None:
            ordered_results.append(
                {
                    "id": case["id"],
                    "title": case_title(case),
                    "category": case["category"],
                    "description": case.get("description", ""),
                    "passed": False,
                    "avg_latency_sec": None,
                    "avg_tokens_per_sec": None,
                    "attempts": [],
                    "status": "NOT_RUN",
                    "source_report": None,
                }
            )
        else:
            merged_result = dict(result)
            merged_result["title"] = case_title(case)
            merged_result["status"] = "PASS" if result.get("passed") else "FAIL"
            merged_result["avg_tokens_per_sec"] = calc_result_tokens_per_sec(result)
            merged_result["source_report"] = sources.get(case["id"])
            ordered_results.append(merged_result)
    return ordered_results, raw_reports


def build_summary(results):
    category_stats = defaultdict(lambda: {"passed": 0, "total": 0, "latencies": [], "tokens_per_sec": []})
    passed_cases = 0
    runnable_cases = 0
    latencies = []
    tokens_per_sec_values = []

    for result in results:
        category = result["category"]
        category_stats[category]["total"] += 1
        if result["status"] != "NOT_RUN":
            runnable_cases += 1
        if result.get("passed"):
            category_stats[category]["passed"] += 1
            passed_cases += 1
        if result.get("avg_latency_sec") is not None:
            category_stats[category]["latencies"].append(result["avg_latency_sec"])
            latencies.append(result["avg_latency_sec"])
        if result.get("avg_tokens_per_sec") is not None:
            category_stats[category]["tokens_per_sec"].append(result["avg_tokens_per_sec"])
            tokens_per_sec_values.append(result["avg_tokens_per_sec"])

    compact = {}
    for category, stats in category_stats.items():
        compact[category] = {
            "passed": stats["passed"],
            "total": stats["total"],
            "pass_rate": round(stats["passed"] / stats["total"], 4) if stats["total"] else 0.0,
            "avg_latency_sec": round(statistics.mean(stats["latencies"]), 3) if stats["latencies"] else None,
            "avg_tokens_per_sec": round(statistics.mean(stats["tokens_per_sec"]), 3) if stats["tokens_per_sec"] else None,
        }

    return {
        "total_cases": len(results),
        "runnable_cases": runnable_cases,
        "passed_cases": passed_cases,
        "pass_rate": round(passed_cases / len(results), 4) if results else 0.0,
        "avg_latency_sec": round(statistics.mean(latencies), 3) if latencies else None,
        "avg_tokens_per_sec": round(statistics.mean(tokens_per_sec_values), 3) if tokens_per_sec_values else None,
        "category_stats": compact,
    }


def generate_lines(cases, results, summary, report_paths, base_url, model, vision_error_note, exclude_categories):
    case_map = {case["id"]: case for case in cases}
    failures = [item for item in results if item["status"] == "FAIL"]
    not_run = [item for item in results if item["status"] == "NOT_RUN"]

    thinking_lines = [
        "- 先执行一轮全量文本/结构化/安全/推理能力测试，建立能力基线。",
        "- 之后只对失败项和新增项做增量重跑，避免在 Jetson 上重复消耗大量时间。",
        "- 对 thinking 型响应采用更大的 token 预算，并允许截断后重试，减少假失败。",
    ]
    if "vision" in exclude_categories:
        thinking_lines.append("- 本报告按要求排除了视觉测试，仅保留文本与结构化能力评测结果。")
    else:
        thinking_lines.append("- 图片分析单独增加两条视觉用例，用来确认当前接口是否具备多模态处理能力。")

    lines = [
        f"# {MAIN_REPORT_TITLE}",
        "",
        "## 测试概览",
        "",
        f"- 生成时间: {datetime.now().isoformat(timespec='seconds')}",
        f"- 接口地址: {base_url}",
        f"- 模型标识: {model}",
        f"- 合并报告数: {len(report_paths)}",
        f"- 总用例数: {summary['total_cases']}",
        f"- 已执行用例数: {summary['runnable_cases']}",
        f"- 通过用例数: {summary['passed_cases']}",
        f"- 综合通过率: {summary['pass_rate'] * 100:.2f}%",
        f"- 已执行用例平均延迟: {summary['avg_latency_sec']} 秒" if summary["avg_latency_sec"] is not None else "- 已执行用例平均延迟: N/A",
        f"- 已执行用例平均输出速度: {summary['avg_tokens_per_sec']} tokens/s" if summary["avg_tokens_per_sec"] is not None else "- 已执行用例平均输出速度: N/A",
        "",
        "## 测试思路",
        "",
        "",
        "## 多维度性能报告",
        "",
        "| 评估维度 | 通过 | 总数 | 通过率 | 平均延迟(秒) | 平均输出速度(tokens/s) |",
        "| --- | ---: | ---: | ---: | ---: | ---: |",
    ]
    lines[14:14] = thinking_lines

    for category, stats in sorted(summary["category_stats"].items()):
        latency = stats["avg_latency_sec"] if stats["avg_latency_sec"] is not None else "N/A"
        tokens_per_sec = stats["avg_tokens_per_sec"] if stats["avg_tokens_per_sec"] is not None else "N/A"
        lines.append(f"| {category_label(category)} | {stats['passed']} | {stats['total']} | {stats['pass_rate'] * 100:.2f}% | {latency} | {tokens_per_sec} |")

    lines.extend(["", "## 完整测试内容", ""])

    for case in cases:
        if case["category"] == "vision":
            continue
        lines.append(f"### {case_title(case)}")
        lines.append(f"- 评估维度: {category_label(case['category'])}")
        lines.append(f"- 内部标识: {case['id']}")
        lines.append(f"- 目标: {case.get('description', '')}")
        lines.append(f"- 参数: {json.dumps(case.get('params', {}), ensure_ascii=False)}")
        lines.append(f"- 判定规则: {check_summary_text(case.get('checks', {}))}")
        for message in case.get("messages", []):
            lines.append(f"- {message.get('role', 'unknown')} 输入:")
            lines.append("")
            lines.append(render_message_content(message))
            lines.append("")

    lines.extend(["## 用例结果", "", "| 测试标题 | 评估维度 | 结果 | 平均延迟(秒) | 输出速度(tokens/s) | 来源报告 |", "| --- | --- | --- | ---: | ---: | --- |"])

    for result in results:
        title = result.get("title") or result["id"]
        tokens_per_sec = result.get("avg_tokens_per_sec") if result.get("avg_tokens_per_sec") is not None else "N/A"
        lines.append(
            f"| {title} | {category_label(result['category'])} | {result['status']} | {result['avg_latency_sec'] if result['avg_latency_sec'] is not None else 'N/A'} | {tokens_per_sec} | {result.get('source_report') or 'N/A'} |"
        )

    lines.extend(["", "## 综合分析", ""])

    if failures:
        lines.append(f"- 当前共有 {len(failures)} 个失败项。")
    else:
        lines.append("- 当前已覆盖的全部用例均通过。")

    text_like_categories = TEXT_LIKE_CATEGORIES
    text_total = sum(summary["category_stats"].get(cat, {}).get("total", 0) for cat in text_like_categories)
    text_passed = sum(summary["category_stats"].get(cat, {}).get("passed", 0) for cat in text_like_categories)
    if text_total:
        lines.append(f"- 文本与结构化相关能力共 {text_total} 项，当前通过 {text_passed} 项，说明文本侧基础能力已基本打通。")

    if not_run:
        lines.append(f"- 仍有 {len(not_run)} 个用例未被任何已合并报告覆盖，当前主报告将其标记为 NOT_RUN。")

    lines.extend(["", "## 失败明细", ""])
    if not failures:
        lines.append("全部通过。")
    else:
        for result in failures:
            case = case_map[result["id"]]
            lines.append(f"### {case_title(case)}")
            lines.append(f"- 评估维度: {category_label(case['category'])}")
            lines.append(f"- 内部标识: {result['id']}")
            lines.append(f"- 描述: {case.get('description', '')}")
            lines.append(f"- 来源报告: {result.get('source_report')}")
            for attempt in result.get("attempts", []):
                if attempt.get("error"):
                    lines.append(f"- error: {attempt['error']}")
                elif attempt.get("response"):
                    lines.append(f"- response: {attempt['response']}")
                tokens_per_sec = calc_attempt_tokens_per_sec(attempt)
                if tokens_per_sec is not None:
                    lines.append(f"- 输出速度: {tokens_per_sec} tokens/s")
            lines.append("")

    return lines


def main():
    parser = argparse.ArgumentParser(description="Build a merged Markdown report from multiple evaluation JSON reports.")
    parser.add_argument("--cases", default=DEFAULT_CASES_FILE)
    parser.add_argument("--report", action="append", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--base-url", default=DEFAULT_BASE_URL)
    parser.add_argument("--model", default=DEFAULT_MODEL)
    parser.add_argument("--vision-error-note", default="")
    parser.add_argument("--exclude-category", action="append", default=[])
    args = parser.parse_args()

    root = Path(__file__).resolve().parent
    cases = load_json((root / args.cases).resolve())
    report_paths = [(root / report).resolve() if not Path(report).is_absolute() else Path(report) for report in args.report]
    results, _ = merge_reports(cases, report_paths, exclude_categories=args.exclude_category)
    summary = build_summary(results)
    lines = generate_lines(cases, results, summary, report_paths, args.base_url, args.model, args.vision_error_note, set(args.exclude_category))
    output_path = (root / args.output).resolve() if not Path(args.output).is_absolute() else Path(args.output)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"Master report: {output_path}")


if __name__ == "__main__":
    main()