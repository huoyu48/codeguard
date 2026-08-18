"""Agent 工具函数测试。"""
from app.agent.tools import analyze_code_structure, calculate_complexity, scan_security_issues
from app.agent.security_scanner import check_injection_risks


def test_analyze_code_structure_extracts_symbols():
    code = "import os\n\nclass Service:\n    pass\n\ndef handle():\n    return os.getcwd()\n"

    result = analyze_code_structure.invoke({"code": code})

    assert "Service" in result
    assert "handle" in result
    assert "os" in result


def test_calculate_complexity_flags_nested_branches():
    code = """
def price(items):
    total = 0
    for item in items:
        if item.active:
            if item.vip:
                total += 1
            else:
                total += 2
    return total
"""

    result = calculate_complexity.invoke({"code": code})

    assert "圈复杂度" in result
    assert "4" in result


def test_scan_security_issues_detects_eval_and_secret():
    code = 'api_key = "sk-test"\nvalue = eval(user_input)\n'

    result = scan_security_issues.invoke({"code": code})

    assert "eval" in result
    assert "硬编码密钥" in result


def test_check_injection_risks_detects_sql_fstring():
    code = 'query = f"SELECT * FROM users WHERE id = {request.args[\'id\']}"'

    result = check_injection_risks.invoke({"code": code})

    assert "SQL 字符串拼接" in result
