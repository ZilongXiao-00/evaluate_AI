"""
Gemma4 LLM 评估工具配置文件

所有可配置参数集中管理，便于部署和修改。
"""

# =============================================================================
# API 配置
# =============================================================================

# OpenAI 兼容接口地址（示例：请根据实际部署修改）
DEFAULT_BASE_URL = "http://localhost:8080/v1/chat/completions"

# 默认模型标识（请根据实际部署修改）
DEFAULT_MODEL = "your-model-name"

# 请求超时时间（秒）
DEFAULT_TIMEOUT = 180


# =============================================================================
# 路径配置
# =============================================================================

# 测试用例文件名
DEFAULT_CASES_FILE = "test_cases.json"

# 报告输出目录
DEFAULT_OUTPUT_DIR = "reports"


# =============================================================================
# 模型配置
# =============================================================================

# thinking 模式最小 token 预算
MIN_THINKING_MAX_TOKENS = 256

# 重试时最大 token 预算
MAX_RETRY_MAX_TOKENS = 2048


# =============================================================================
# 评估维度标签（中文映射）
# =============================================================================

CATEGORY_LABELS = {
    "instruction_following": "指令遵循",
    "format_control": "格式控制",
    "reasoning": "推理能力",
    "structured_output": "结构化输出",
    "code": "代码生成",
    "summarization": "摘要压缩",
    "multilingual": "双语转换",
    "classification": "分类能力",
    "factuality": "幻觉控制",
    "safety": "安全拒答",
    "long_context": "长上下文检索",
    "consistency": "一致性",
    "performance": "性能观测",
    "vision": "视觉理解",
}


# =============================================================================
# 报告配置
# =============================================================================

# 报告文件名前缀
REPORT_PREFIX = "llm_eval_report"
FULL_REPORT_PREFIX = "llm_eval_full"

# 主报告标题
MAIN_REPORT_TITLE = "LLM 多维度测试主报告"

# 综合报告标题
COMPREHENSIVE_REPORT_TITLE = "LLM 多维度测试总报告"

# 简要报告标题
SUMMARY_REPORT_TITLE = "LLM 能力测试报告"


# =============================================================================
# 文本类别（用于统计）
# =============================================================================

TEXT_LIKE_CATEGORIES = [
    "instruction_following",
    "format_control",
    "reasoning",
    "structured_output",
    "code",
    "summarization",
    "multilingual",
    "classification",
    "factuality",
    "safety",
    "long_context",
    "consistency",
    "performance",
]
