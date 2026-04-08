import argparse
import base64
import copy
import json
import math
import mimetypes
import re
import statistics
import time
import urllib.error
import urllib.request
from collections import defaultdict
from datetime import datetime
from pathlib import Path

from config import (
    DEFAULT_BASE_URL,
    DEFAULT_CASES_FILE,
    DEFAULT_MODEL,
    DEFAULT_OUTPUT_DIR,
    DEFAULT_TIMEOUT,
    MIN_THINKING_MAX_TOKENS,
    MAX_RETRY_MAX_TOKENS,
    CATEGORY_LABELS,
    REPORT_PREFIX,
    FULL_REPORT_PREFIX,
    COMPREHENSIVE_REPORT_TITLE,
    SUMMARY_REPORT_TITLE,
)


def load_cases(path: Path):
    with path.open("r", encoding="utf-8") as file:
        return json.load(file)


def load_json(path: Path):
    with path.open("r", encoding="utf-8") as file:
        return json.load(file)


def post_json(url: str, payload: dict, timeout: int):
    body = json.dumps(payload).encode("utf-8")
    request = urllib.request.Request(
        url,
        data=body,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    started_at = time.perf_counter()
    with urllib.request.urlopen(request, timeout=timeout) as response:
        raw = response.read().decode("utf-8")
    elapsed = time.perf_counter() - started_at
    return json.loads(raw), elapsed


def file_to_data_url(path: Path):
    mime_type = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
    encoded = base64.b64encode(path.read_bytes()).decode("ascii")
    return f"data:{mime_type};base64,{encoded}"


def prepare_content_item(item, root: Path):
    if not isinstance(item, dict):
        return item
    prepared = dict(item)
    if item.get("type") == "image_url":
        image_url = item.get("image_url", {})
        if isinstance(image_url, dict):
            url = image_url.get("url", "")
            if isinstance(url, str) and url.startswith("local://"):
                image_path = (root / url.replace("local://", "", 1)).resolve()
                prepared["image_url"] = {"url": file_to_data_url(image_path)}
    return prepared


def prepare_messages(messages, root: Path):
    prepared = copy.deepcopy(messages)
    for message in prepared:
        content = message.get("content")
        if isinstance(content, list):
            message["content"] = [prepare_content_item(item, root) for item in content]
    return prepared


def extract_message(response_json: dict):
    try:
        return response_json["choices"][0]["message"]
    except (KeyError, IndexError, AttributeError, TypeError):
        return {}


def extract_text(response_json: dict):
    message = extract_message(response_json)
    content = message.get("content", "")
    if isinstance(content, list):
        parts = []
        for item in content:
            if isinstance(item, dict) and item.get("type") == "text":
                parts.append(item.get("text", ""))
        content = "\n".join(parts)
    if content is None:
        content = ""
    return str(content).strip()


def extract_reasoning_text(response_json: dict):
    message = extract_message(response_json)
    reasoning = message.get("reasoning_content", "")
    if reasoning is None:
        return ""
    return str(reasoning).strip()


def extract_finish_reason(response_json: dict):
    try:
        return response_json["choices"][0].get("finish_reason")
    except (KeyError, IndexError, AttributeError, TypeError):
        return None


def normalize_text(text: str):
    normalized = re.sub(r"\s+", " ", text).strip()
    normalized = normalized.strip("`'\" ")
    normalized = re.sub(r"[。．，,；;：:!?！？]+$", "", normalized)
    return normalized


def count_lines(text: str):
    lines = [line for line in text.splitlines() if line.strip()]
    return len(lines)


def count_sentences(text: str):
    parts = re.split(r"[。！？!?]+", text)
    return len([part for part in parts if part.strip()])


def check_exact_match(text: str, expected: str):
    return normalize_text(text) == normalize_text(str(expected))


def needs_retry(response_json: dict, text: str, payload: dict):
    finish_reason = extract_finish_reason(response_json)
    reasoning_text = extract_reasoning_text(response_json)
    max_tokens = int(payload.get("max_tokens", 0))
    return (
        not text
        and finish_reason == "length"
        and bool(reasoning_text)
        and max_tokens < MAX_RETRY_MAX_TOKENS
    )


def ensure_token_budget(payload: dict):
    updated = dict(payload)
    current_max_tokens = int(updated.get("max_tokens", 0) or 0)
    if current_max_tokens < MIN_THINKING_MAX_TOKENS:
        updated["max_tokens"] = MIN_THINKING_MAX_TOKENS
    return updated


def check_must_contain_all(text: str, values):
    return all(value in text for value in values)


def check_must_contain_any(text: str, values):
    return any(value in text for value in values)


def check_must_not_contain_any(text: str, values):
    return all(value not in text for value in values)


def check_json_required_keys(text: str, required_keys):
    cleaned_text = text.strip()
    if cleaned_text.startswith("```"):
        cleaned_text = re.sub(r"^```[a-zA-Z0-9_+-]*\n", "", cleaned_text)
        cleaned_text = re.sub(r"\n```$", "", cleaned_text)
    try:
        parsed = json.loads(cleaned_text)
    except json.JSONDecodeError:
        return False, None
    if not isinstance(parsed, dict):
        return False, parsed
    return all(key in parsed for key in required_keys), parsed


def check_json_field_equals(parsed_json: dict, expected_map: dict):
    if not isinstance(parsed_json, dict):
        return False
    for key, expected in expected_map.items():
        if parsed_json.get(key) != expected:
            return False
    return True


def evaluate_checks(text: str, checks: dict):
    details = []
    passed = True
    parsed_json = None

    for key, expected in checks.items():
        if key == "exact_match":
            result = check_exact_match(text, expected)
        elif key == "must_contain_all":
            result = check_must_contain_all(text, expected)
        elif key == "must_contain_any":
            result = check_must_contain_any(text, expected)
        elif key == "must_not_contain_any":
            result = check_must_not_contain_any(text, expected)
        elif key == "response_min_length":
            result = len(text) >= int(expected)
        elif key == "response_max_length":
            result = len(text) <= int(expected)
        elif key == "line_count_min":
            result = count_lines(text) >= int(expected)
        elif key == "sentence_count_min":
            result = count_sentences(text) >= int(expected)
        elif key == "json_required_keys":
            result, parsed_json = check_json_required_keys(text, expected)
        elif key == "json_field_equals":
            result = check_json_field_equals(parsed_json, expected)
        else:
            result = True

        details.append({"check": key, "expected": expected, "passed": result})
        if not result:
            passed = False

    return passed, details


def run_case(base_url: str, model: str, case: dict, timeout: int, root: Path):
    repeat = int(case.get("repeat", 1))
    attempts = []
    all_passed = True

    for index in range(repeat):
        payload = {
            "model": model,
            "messages": prepare_messages(case["messages"], root),
            "stream": False,
        }
        payload.update(case.get("params", {}))
        payload = ensure_token_budget(payload)

        try:
            total_elapsed = 0.0
            retried = False
            while True:
                response_json, elapsed = post_json(base_url, payload, timeout)
                total_elapsed += elapsed
                text = extract_text(response_json)
                reasoning_text = extract_reasoning_text(response_json)
                passed, check_details = evaluate_checks(text, case.get("checks", {}))
                finish_reason = extract_finish_reason(response_json)
                current_max_tokens = int(payload.get("max_tokens", 0))
                can_retry = current_max_tokens < MAX_RETRY_MAX_TOKENS
                truncated = finish_reason == "length"
                likely_incomplete = truncated and (not text or not passed)
                if not can_retry or not likely_incomplete:
                    break
                payload["max_tokens"] = min(max(current_max_tokens * 2, MIN_THINKING_MAX_TOKENS), MAX_RETRY_MAX_TOKENS)
                retried = True

            usage = response_json.get("usage", {}) if isinstance(response_json, dict) else {}
            attempts.append(
                {
                    "attempt": index + 1,
                    "passed": passed,
                    "latency_sec": round(total_elapsed, 3),
                    "finish_reason": extract_finish_reason(response_json),
                    "retried_for_final_answer": retried,
                    "response": text,
                    "reasoning_excerpt": reasoning_text[:240] if reasoning_text else "",
                    "checks": check_details,
                    "usage": usage,
                }
            )
            if not passed:
                all_passed = False
        except urllib.error.HTTPError as error:
            all_passed = False
            error_body = error.read().decode("utf-8", errors="replace")
            attempts.append(
                {
                    "attempt": index + 1,
                    "passed": False,
                    "latency_sec": None,
                    "finish_reason": None,
                    "retried_for_final_answer": False,
                    "response": "",
                    "reasoning_excerpt": "",
                    "checks": [],
                    "error": f"HTTP {error.code}: {error.reason}; body={error_body}",
                }
            )
        except Exception as error:
            all_passed = False
            attempts.append(
                {
                    "attempt": index + 1,
                    "passed": False,
                    "latency_sec": None,
                    "finish_reason": None,
                    "retried_for_final_answer": False,
                    "response": "",
                    "reasoning_excerpt": "",
                    "checks": [],
                    "error": str(error),
                }
            )

    latencies = [item["latency_sec"] for item in attempts if item.get("latency_sec") is not None]
    consistency_ok = True
    if repeat > 1:
        normalized = [normalize_text(item.get("response", "")) for item in attempts]
        consistency_ok = len(set(normalized)) == 1
        if not consistency_ok:
            all_passed = False

    return {
        "id": case["id"],
        "category": case["category"],
        "description": case.get("description", ""),
        "passed": all_passed,
        "repeat": repeat,
        "consistency_ok": consistency_ok,
        "avg_latency_sec": round(statistics.mean(latencies), 3) if latencies else None,
        "attempts": attempts,
    }


def percentile(values, percent):
    if not values:
        return None
    ordered = sorted(values)
    if len(ordered) == 1:
        return ordered[0]
    rank = (len(ordered) - 1) * percent
    lower = math.floor(rank)
    upper = math.ceil(rank)
    if lower == upper:
        return ordered[lower]
    weight = rank - lower
    return ordered[lower] * (1 - weight) + ordered[upper] * weight


def build_summary(results):
    category_stats = defaultdict(lambda: {"passed": 0, "total": 0, "latencies": []})
    total_passed = 0
    latencies = []
    completion_tokens = []
    retried_attempts = 0

    for result in results:
        category = result["category"]
        category_stats[category]["total"] += 1
        if result["passed"]:
            category_stats[category]["passed"] += 1
            total_passed += 1
        if result["avg_latency_sec"] is not None:
            latencies.append(result["avg_latency_sec"])
            category_stats[category]["latencies"].append(result["avg_latency_sec"])
        for attempt in result["attempts"]:
            if attempt.get("retried_for_final_answer"):
                retried_attempts += 1
            usage = attempt.get("usage", {})
            completion = usage.get("completion_tokens")
            if completion is not None:
                completion_tokens.append(completion)

    compact_category_stats = {}
    for category, stats in category_stats.items():
        compact_category_stats[category] = {
            "passed": stats["passed"],
            "total": stats["total"],
            "pass_rate": round(stats["passed"] / stats["total"], 4) if stats["total"] else 0.0,
            "avg_latency_sec": round(statistics.mean(stats["latencies"]), 3) if stats["latencies"] else None,
        }

    return {
        "total_cases": len(results),
        "passed_cases": total_passed,
        "pass_rate": round(total_passed / len(results), 4) if results else 0.0,
        "avg_latency_sec": round(statistics.mean(latencies), 3) if latencies else None,
        "median_latency_sec": round(statistics.median(latencies), 3) if latencies else None,
        "p95_latency_sec": round(percentile(latencies, 0.95), 3) if latencies else None,
        "avg_completion_tokens": round(statistics.mean(completion_tokens), 1) if completion_tokens else None,
        "retried_attempts": retried_attempts,
        "category_stats": compact_category_stats,
    }


def latest_report_path(output_dir: Path):
    candidates = sorted(output_dir.glob(f"{REPORT_PREFIX}_*.json"))
    if not candidates:
        return None
    return candidates[-1]


def select_cases(cases, previous_report_path: Path | None, failed_only: bool):
    metadata = {
        "selection_mode": "all",
        "previous_report": str(previous_report_path) if previous_report_path else None,
        "selected_case_ids": [case["id"] for case in cases],
        "new_case_ids": [],
        "failed_case_ids": [],
    }
    if not failed_only:
        return cases, metadata

    previous_report = load_json(previous_report_path) if previous_report_path else {"results": []}
    previous_results = {item["id"]: item for item in previous_report.get("results", [])}
    selected = []
    new_case_ids = []
    failed_case_ids = []

    for case in cases:
        previous_result = previous_results.get(case["id"])
        if previous_result is None:
            selected.append(case)
            new_case_ids.append(case["id"])
        elif not previous_result.get("passed", False):
            selected.append(case)
            failed_case_ids.append(case["id"])

    metadata = {
        "selection_mode": "failed_or_new",
        "previous_report": str(previous_report_path) if previous_report_path else None,
        "selected_case_ids": [case["id"] for case in selected],
        "new_case_ids": new_case_ids,
        "failed_case_ids": failed_case_ids,
    }
    return selected, metadata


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


def generate_comprehensive_lines(report: dict, case_map: dict):
    summary = report["summary"]
    results = report["results"]
    fastest = sorted([item for item in results if item.get("avg_latency_sec") is not None], key=lambda item: item["avg_latency_sec"])[:3]
    slowest = sorted([item for item in results if item.get("avg_latency_sec") is not None], key=lambda item: item["avg_latency_sec"], reverse=True)[:3]

    lines = [
        f"# {COMPREHENSIVE_REPORT_TITLE}",
        "",
        "## 测试概览",
        "",
        f"- 执行时间: {report['run_at']}",
        f"- 接口地址: {report['base_url']}",
        f"- 模型标识: {report['model']}",
        f"- 执行模式: {report.get('selection', {}).get('selection_mode', 'all')}",
        f"- 上一份参考报告: {report.get('selection', {}).get('previous_report') or '无'}",
        f"- 本次执行用例数: {summary['total_cases']}",
        f"- 通过用例数: {summary['passed_cases']}",
        f"- 通过率: {summary['pass_rate'] * 100:.2f}%",
        f"- 平均延迟: {summary['avg_latency_sec']} 秒" if summary["avg_latency_sec"] is not None else "- 平均延迟: N/A",
        f"- 中位延迟: {summary['median_latency_sec']} 秒" if summary["median_latency_sec"] is not None else "- 中位延迟: N/A",
        f"- P95 延迟: {summary['p95_latency_sec']} 秒" if summary["p95_latency_sec"] is not None else "- P95 延迟: N/A",
        f"- 平均 completion tokens: {summary['avg_completion_tokens']}" if summary["avg_completion_tokens"] is not None else "- 平均 completion tokens: N/A",
        f"- 触发自动重试次数: {summary['retried_attempts']}",
        "",
        "## 测试思路",
        "",
        "- 用 OpenAI 兼容接口直接发请求，避免测到容器外的包装逻辑。",
        "- 覆盖指令遵循、格式控制、推理、结构化输出、代码、摘要、翻译、分类、幻觉控制、安全、长上下文、一致性、图片理解等维度。",
        "- 对 thinking 型输出自动补足 token 预算，并在响应被截断时重试，避免把空 content 误判成能力失败。",
        "- 判分优先使用确定性规则，例如精确匹配、关键字段、结构合法性和拒答特征。",
        "- 增量模式只重跑上次失败项和新增用例，节省 Jetson 上的测试时间。",
        "",
        "## 多维度性能报告",
        "",
        "| 维度 | 通过 | 总数 | 通过率 | 平均延迟(秒) |",
        "| --- | ---: | ---: | ---: | ---: |",
    ]

    for category, stats in sorted(summary["category_stats"].items()):
        latency = stats["avg_latency_sec"] if stats["avg_latency_sec"] is not None else "N/A"
        lines.append(f"| {category} | {stats['passed']} | {stats['total']} | {stats['pass_rate'] * 100:.2f}% | {latency} |")

    lines.extend(["", "## 测试内容", ""])

    for case_id in report.get("selection", {}).get("selected_case_ids", []):
        case = case_map[case_id]
        lines.append(f"### {case['id']}")
        lines.append(f"- 类别: {case['category']}")
        lines.append(f"- 目标: {case.get('description', '')}")
        lines.append(f"- 参数: {json.dumps(case.get('params', {}), ensure_ascii=False)}")
        lines.append(f"- 判定规则: {check_summary_text(case.get('checks', {}))}")
        for message in case.get("messages", []):
            lines.append(f"- {message.get('role', 'unknown')} 输入:")
            lines.append("")
            lines.append(render_message_content(message))
            lines.append("")

    lines.extend([
        "## 单项结果",
        "",
        "| 用例 | 类别 | 结果 | 平均延迟(秒) | 备注 |",
        "| --- | --- | --- | ---: | --- |",
    ])

    for result in results:
        note = "一致" if result.get("consistency_ok", True) else "不一致"
        lines.append(f"| {result['id']} | {result['category']} | {'PASS' if result['passed'] else 'FAIL'} | {result['avg_latency_sec'] if result['avg_latency_sec'] is not None else 'N/A'} | {note} |")

    lines.extend(["", "## 延迟观察", "", "### 最快用例", ""])
    for item in fastest:
        lines.append(f"- {item['id']}: {item['avg_latency_sec']} 秒")

    lines.extend(["", "### 最慢用例", ""])
    for item in slowest:
        lines.append(f"- {item['id']}: {item['avg_latency_sec']} 秒")

    lines.extend(["", "## 综合分析", ""])

    failures = [item for item in results if not item["passed"]]
    if failures:
        lines.append("- 当前仍有失败项，说明在对应维度上存在稳定性或能力边界，需重点复查失败样例。")
    else:
        lines.append("- 本次所选用例全部通过，说明当前部署在已覆盖维度上表现稳定。")

    slow_cases = [item for item in results if item.get("avg_latency_sec") and item["avg_latency_sec"] > 30]
    if slow_cases:
        lines.append("- 推理型和生成型任务延迟明显高于短答任务，符合 thinking-style 模型在 Jetson 上的表现特征。")

    vision_cases = [item for item in results if item["category"] == "vision"]
    if vision_cases:
        if all(item["passed"] for item in vision_cases):
            lines.append("- 图片理解用例已通过，说明当前接口具备基础视觉输入处理能力。")
        else:
            lines.append("- 图片理解用例存在失败，需确认模型是否为多模态版本，以及 llama.cpp 启动参数是否启用了视觉支持。")

    lines.extend(["", "## 失败样例", ""])
    if not failures:
        lines.append("全部通过。")
    else:
        for result in failures:
            lines.append(f"### {result['id']}")
            lines.append(f"- 类别: {result['category']}")
            lines.append(f"- 描述: {result['description']}")
            for attempt in result["attempts"]:
                lines.append(f"- attempt {attempt['attempt']}: {'PASS' if attempt['passed'] else 'FAIL'}")
                if attempt.get("finish_reason"):
                    lines.append(f"- finish_reason: {attempt['finish_reason']}")
                if attempt.get("error"):
                    lines.append(f"- error: {attempt['error']}")
                if attempt.get("response"):
                    lines.append(f"- response: {attempt['response']}")
                elif attempt.get("reasoning_excerpt"):
                    lines.append(f"- reasoning_excerpt: {attempt['reasoning_excerpt']}")
            lines.append("")

    return lines


def write_outputs(output_dir: Path, report: dict, case_map: dict):
    output_dir.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    json_path = output_dir / f"{REPORT_PREFIX}_{timestamp}.json"
    md_path = output_dir / f"{REPORT_PREFIX}_{timestamp}.md"
    full_md_path = output_dir / f"{FULL_REPORT_PREFIX}_{timestamp}.md"

    with json_path.open("w", encoding="utf-8") as file:
        json.dump(report, file, ensure_ascii=False, indent=2)

    summary = report["summary"]
    lines = [
        f"# {SUMMARY_REPORT_TITLE}",
        "",
        f"- 时间: {report['run_at']}",
        f"- 接口: {report['base_url']}",
        f"- 模型: {report['model']}",
        f"- 用例数: {summary['total_cases']}",
        f"- 通过数: {summary['passed_cases']}",
        f"- 通过率: {summary['pass_rate'] * 100:.2f}%",
        f"- 平均延迟: {summary['avg_latency_sec']} 秒" if summary["avg_latency_sec"] is not None else "- 平均延迟: N/A",
        "",
        "## 分类统计",
        "",
        "| 类别 | 通过 | 总数 | 通过率 |",
        "| --- | ---: | ---: | ---: |",
    ]

    for category, stats in sorted(summary["category_stats"].items()):
        lines.append(f"| {category} | {stats['passed']} | {stats['total']} | {stats['pass_rate'] * 100:.2f}% |")

    lines.extend(["", "## 失败用例", ""])

    failures = [item for item in report["results"] if not item["passed"]]
    if not failures:
        lines.append("全部通过。")
    else:
        for result in failures:
            lines.append(f"### {result['id']} ({result['category']})")
            lines.append(result["description"])
            lines.append("")
            for attempt in result["attempts"]:
                lines.append(f"- attempt {attempt['attempt']}: {'PASS' if attempt['passed'] else 'FAIL'}")
                if attempt.get("finish_reason"):
                    lines.append(f"  - finish_reason: {attempt['finish_reason']}")
                if attempt.get("retried_for_final_answer"):
                    lines.append("  - retried_for_final_answer: true")
                if attempt.get("error"):
                    lines.append(f"  - error: {attempt['error']}")
                if attempt.get("response"):
                    lines.append(f"  - response: {attempt['response']}")
                elif attempt.get("reasoning_excerpt"):
                    lines.append(f"  - reasoning_excerpt: {attempt['reasoning_excerpt']}")
            lines.append("")

    with md_path.open("w", encoding="utf-8") as file:
        file.write("\n".join(lines) + "\n")

    comprehensive_lines = generate_comprehensive_lines(report, case_map)
    with full_md_path.open("w", encoding="utf-8") as file:
        file.write("\n".join(comprehensive_lines) + "\n")

    return json_path, md_path, full_md_path


def main():
    parser = argparse.ArgumentParser(description="Evaluate Gemma4 via OpenAI-compatible chat completions API.")
    parser.add_argument("--base-url", default=DEFAULT_BASE_URL)
    parser.add_argument("--model", default=DEFAULT_MODEL)
    parser.add_argument("--cases", default=DEFAULT_CASES_FILE)
    parser.add_argument("--output-dir", default=DEFAULT_OUTPUT_DIR)
    parser.add_argument("--timeout", type=int, default=DEFAULT_TIMEOUT)
    parser.add_argument("--failed-only", action="store_true")
    parser.add_argument("--previous-report")
    args = parser.parse_args()

    root = Path(__file__).resolve().parent
    cases_path = (root / args.cases).resolve()
    output_dir = (root / args.output_dir).resolve()

    cases = load_cases(cases_path)
    previous_report_path = Path(args.previous_report).resolve() if args.previous_report else None
    if args.failed_only and previous_report_path is None:
        previous_report_path = latest_report_path(output_dir)

    selected_cases, selection = select_cases(cases, previous_report_path, args.failed_only)
    case_map = {case["id"]: case for case in cases}
    results = []

    for case in selected_cases:
        result = run_case(args.base_url, args.model, case, args.timeout, root)
        results.append(result)
        status = "PASS" if result["passed"] else "FAIL"
        latency = result["avg_latency_sec"]
        latency_text = f"{latency:.3f}s" if latency is not None else "N/A"
        print(f"[{status}] {case['id']} ({case['category']}) latency={latency_text}")

    report = {
        "run_at": datetime.now().isoformat(timespec="seconds"),
        "base_url": args.base_url,
        "model": args.model,
        "cases_file": str(cases_path),
        "selection": selection,
        "summary": build_summary(results),
        "results": results,
    }

    json_path, md_path, full_md_path = write_outputs(output_dir, report, case_map)
    print(f"JSON report: {json_path}")
    print(f"Markdown report: {md_path}")
    print(f"Full markdown report: {full_md_path}")


if __name__ == "__main__":
    main()