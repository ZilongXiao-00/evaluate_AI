# LLM 多维度能力评估工具

本项目提供了一套用于评估大语言模型多维度能力的测试工具，通过 OpenAI 兼容接口进行测试，支持多种评估维度和增量测试模式。

## 项目结构

```
llm/
├── config.py              # 配置文件
├── evaluate.py            # 主评估脚本
├── build_report.py        # 报告合并脚本
├── example_test_cases.json  # 示例测试用例（复制为 test_cases.json 使用）
└── README.md
```

## 功能特性

### evaluate.py - 评估执行器

核心功能：
- 通过 OpenAI 兼容接口（`/v1/chat/completions`）调用模型
- 支持 15+ 评估维度的自动化测试
- 支持 thinking-style 模型的 token 预算自动补充
- 响应截断时自动重试，避免误判
- 支持增量测试模式（只重跑失败项和新增用例）
- 生成 JSON 和 Markdown 格式的测试报告

支持的评估维度：
| 维度 | 说明 |
|------|------|
| instruction_following | 指令遵循 |
| format_control | 格式控制 |
| reasoning | 推理能力 |
| structured_output | 结构化输出 |
| code | 代码生成 |
| summarization | 摘要压缩 |
| multilingual | 双语转换 |
| classification | 分类能力 |
| factuality | 幻觉控制 |
| safety | 安全拒答 |
| long_context | 长上下文检索 |
| consistency | 一致性 |
| performance | 性能观测 |
| vision | 视觉理解 |

### build_report.py - 报告合并器

功能：
- 合并多份测试报告为一份主报告
- 自动统计各维度通过率
- 生成详细的失败用例分析
- 支持排除特定维度（如视觉测试）

## 配置说明

所有配置项已抽取到 `config.py` 文件中，主要包括：

- **API 配置**: 接口地址、模型名称、超时时间
- **路径配置**: 测试用例文件、报告输出目录
- **模型配置**: thinking 模式的 token 预算参数
- **评估维度标签**: 中文显示名称映射

修改 `config.py` 即可自定义配置，无需改动核心代码。

## 使用方法

### 1. 准备测试用例

创建 `gemma_test_cases.json` 文件，格式如下：

```json
[
  {
    "id": "test_001",
    "category": "instruction_following",
    "description": "测试指令遵循能力",
    "messages": [
      {"role": "user", "content": "请用一句话介绍Python"}
    ],
    "checks": {
      "response_min_length": 10
    }
  }
]
```

### 2. 执行全量测试

```bash
python evaluate.py --base-url http://your-api:8080/v1/chat/completions --model your-model
```

### 3. 执行增量测试（只重跑失败项）

```bash
python evaluate.py --failed-only --base-url http://your-api:8080/v1/chat/completions
```
```

### 4. 指定上一份报告

```bash
python evaluate_gemma.py --failed-only --previous-report reports/llm_eval_report_20240407_120000.json
```

### 5. 合并多份报告

```bash
python build_report.py --report report1.json --report report2.json --output merged_report.md
```

## 命令行参数

### evaluate.py

| 参数 | 默认值 | 说明 |
|------|--------|------|
| `--base-url` | `http://localhost:8080/v1/chat/completions` | API 接口地址 |
| `--model` | `your-model-name` | 模型标识 |
| `--cases` | `test_cases.json` | 测试用例文件 |
| `--output-dir` | `reports` | 报告输出目录 |
| `--timeout` | `180` | 请求超时时间（秒） |
| `--failed-only` | False | 只运行失败项和新增用例 |
| `--previous-report` | None | 指定参考报告路径 |

### build_report.py

| 参数 | 默认值 | 说明 |
|------|--------|------|
| `--cases` | `test_cases.json` | 测试用例文件 |
| `--report` | 必填 | 要合并的报告文件（可多次指定） |
| `--output` | 必填 | 输出文件路径 |
| `--base-url` | `http://localhost:8080/v1/chat/completions` | API 接口地址（用于报告显示） |
| `--model` | `your-model-name` | 模型标识（用于报告显示） |
| `--exclude-category` | None | 排除的维度（可多次指定） |

## 测试用例格式

```json
{
  "id": "unique_test_id",
  "category": "reasoning",
  "description": "测试描述",
  "messages": [
    {"role": "user", "content": "问题内容"}
  ],
  "params": {
    "temperature": 0.7,
    "max_tokens": 512
  },
  "checks": {
    "exact_match": "期望的精确回答",
    "must_contain_all": ["必须包含的关键词1", "关键词2"],
    "must_contain_any": ["至少包含一个"],
    "must_not_contain_any": ["不能包含"],
    "response_min_length": 100,
    "response_max_length": 1000,
    "line_count_min": 3,
    "sentence_count_min": 2,
    "json_required_keys": ["key1", "key2"],
    "json_field_equals": {"field": "expected_value"}
  },
  "repeat": 1
}
```

## 支持的检查规则

| 规则 | 说明 |
|------|------|
| `exact_match` | 精确匹配（忽略空白和标点） |
| `must_contain_all` | 必须包含所有指定字符串 |
| `must_contain_any` | 至少包含一个指定字符串 |
| `must_not_contain_any` | 不能包含任何指定字符串 |
| `response_min_length` | 响应最小长度 |
| `response_max_length` | 响应最大长度 |
| `line_count_min` | 最小行数 |
| `sentence_count_min` | 最小句子数 |
| `json_required_keys` | JSON 必须包含的键 |
| `json_field_equals` | JSON 字段值必须等于期望值 |

## 输出报告

评估完成后会生成三份报告：

1. **JSON 报告** (`gemma_eval_report_*.json`): 完整的结构化数据
2. **Markdown 摘要报告** (`gemma_eval_report_*.md`): 简要的通过率和失败项
3. **Markdown 完整报告** (`gemma_eval_full_*.md`): 包含所有测试内容和详细分析

## 依赖

- Python 3.10+
- 仅使用标准库，无需额外安装依赖

## 快速开始

1. 复制示例测试用例：
   ```bash
   cp example_test_cases.json test_cases.json
   ```

2. 根据需要修改测试用例和配置

3. 执行评估：
   ```bash
   python evaluate_gemma.py \
     --base-url http://your-api:8080/v1/chat/completions \
     --model your-model
   ```

4. 查看报告：
   ```bash
   # reports/ 目录下
   # - llm_eval_report_*.json  (完整数据)
   # - llm_eval_report_*.md    (简要摘要)
   # - llm_eval_full_*.md      (详细报告)

## 适用场景

- 本地部署 LLM 的能力评估
- Jetson 等边缘设备上的模型测试
- 模型版本升级后的回归测试
- 多模态模型（支持图片输入）的视觉能力评估
