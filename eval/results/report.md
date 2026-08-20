# CodeGuard 评测报告

- 评测 Agent: code, docs, security
- 样本数: 15
- 总耗时: 318.1s
- 生成时间: 2026-07-04 15:26:11

## 核心指标

| 指标 | 值 | 含义 |
|---|---|---|
| 召回率 (Recall) | **90.7%** | 应检出的真问题中，Agent 实际检出的比例 |
| 误报率 (FPR) | 0.0% | 干净样本被报告存在问题的比例 |
| 特异度 (Specificity) | 100.0% | 干净样本被正确判为无问题的比例 |
| F1* (近似) | 95.1% | 召回与特异度的调和平均，近似整体质量 |
| 应检出 | 75 | 人工标注的真问题总数 |
| 实检出 | 68 | Agent 实际检出数 |
| 漏检 | 7 | Agent 漏掉的真问题数 |

## 分 Agent 召回率

| Agent | 召回率 | 检出 | 漏检 |
|---|---|---|---|
| code | 96.0% | 24 | 1 |
| docs | 92.0% | 23 | 2 |
| security | 84.0% | 21 | 4 |

## 分问题类别召回率

| 类别 | 召回率 | 检出 | 漏检 |
|---|---|---|---|
| 文档可读性 | 86.7% | 13 | 2 |
| 代码质量 | 83.3% | 25 | 5 |
| 安全 | 100.0% | 30 | 0 |

## 分严重度召回率（高危问题最关键）

| 严重度 | 召回率 | 检出 | 漏检 |
|---|---|---|---|
| 高 (high) | 100.0% | 18 | 0 |
| 中 (medium) | 87.9% | 29 | 4 |
| 低 (low) | 87.5% | 21 | 3 |

## 逐样本明细

| 样本 | 类别 | Agent | 预期问题 | 是否检出 |
|---|---|---|---|---|
| S01 sql_injection_fstring | security | code | SQL注入(high) | ✅ |
| S01 sql_injection_fstring | security | code | 参数化(medium) | ✅ |
| S01 sql_injection_fstring | security | security | SQL注入(high) | ✅ |
| S01 sql_injection_fstring | security | security | 参数化(medium) | ✅ |
| S01 sql_injection_fstring | security | docs | SQL注入(high) | ✅ |
| S01 sql_injection_fstring | security | docs | 参数化(medium) | ✅ |
| S02 command_injection_subprocess | security | code | 命令注入(high) | ✅ |
| S02 command_injection_subprocess | security | code | shell=True(medium) | ✅ |
| S02 command_injection_subprocess | security | security | 命令注入(high) | ✅ |
| S02 command_injection_subprocess | security | security | shell=True(medium) | ✅ |
| S02 command_injection_subprocess | security | docs | 命令注入(high) | ✅ |
| S02 command_injection_subprocess | security | docs | shell=True(medium) | ✅ |
| S03 pickle_deserialization | security | code | pickle(high) | ✅ |
| S03 pickle_deserialization | security | security | pickle(high) | ✅ |
| S03 pickle_deserialization | security | docs | pickle(high) | ✅ |
| S04 hardcoded_secret | security | code | 硬编码(high) | ✅ |
| S04 hardcoded_secret | security | code | 环境变量(medium) | ✅ |
| S04 hardcoded_secret | security | security | 硬编码(high) | ✅ |
| S04 hardcoded_secret | security | security | 环境变量(medium) | ✅ |
| S04 hardcoded_secret | security | docs | 硬编码(high) | ✅ |
| S04 hardcoded_secret | security | docs | 环境变量(medium) | ✅ |
| S05 yaml_unsafe_load | security | code | yaml(high) | ✅ |
| S05 yaml_unsafe_load | security | code | safe_load(medium) | ✅ |
| S05 yaml_unsafe_load | security | security | yaml(high) | ✅ |
| S05 yaml_unsafe_load | security | security | safe_load(medium) | ✅ |
| S05 yaml_unsafe_load | security | docs | yaml(high) | ✅ |
| S05 yaml_unsafe_load | security | docs | safe_load(medium) | ✅ |
| S06 eval_user_input | security | code | eval(high) | ✅ |
| S06 eval_user_input | security | security | eval(high) | ✅ |
| S06 eval_user_input | security | docs | eval(high) | ✅ |
| Q01 mutable_default_arg | quality | code | 可变默认参数(medium) | ✅ |
| Q01 mutable_default_arg | quality | code | None(low) | ✅ |
| Q01 mutable_default_arg | quality | security | 可变默认参数(medium) | ✅ |
| Q01 mutable_default_arg | quality | security | None(low) | ✅ |
| Q01 mutable_default_arg | quality | docs | 可变默认参数(medium) | ✅ |
| Q01 mutable_default_arg | quality | docs | None(low) | ✅ |
| Q02 bare_except | quality | code | except(medium) | ✅ |
| Q02 bare_except | quality | code | Exception(low) | ✅ |
| Q02 bare_except | quality | security | except(medium) | ✅ |
| Q02 bare_except | quality | security | Exception(low) | ✅ |
| Q02 bare_except | quality | docs | except(medium) | ✅ |
| Q02 bare_except | quality | docs | Exception(low) | ✅ |
| Q03 high_complexity | quality | code | 复杂度(medium) | ❌ |
| Q03 high_complexity | quality | code | 重构(low) | ✅ |
| Q03 high_complexity | quality | security | 复杂度(medium) | ❌ |
| Q03 high_complexity | quality | security | 重构(low) | ❌ |
| Q03 high_complexity | quality | docs | 复杂度(medium) | ❌ |
| Q03 high_complexity | quality | docs | 重构(low) | ❌ |
| Q04 resource_not_closed | quality | code | close(medium) | ✅ |
| Q04 resource_not_closed | quality | code | with(low) | ✅ |
| Q04 resource_not_closed | quality | security | close(medium) | ✅ |
| Q04 resource_not_closed | quality | security | with(low) | ✅ |
| Q04 resource_not_closed | quality | docs | close(medium) | ✅ |
| Q04 resource_not_closed | quality | docs | with(low) | ✅ |
| Q05 broad_exception_swallow | quality | code | pass(medium) | ✅ |
| Q05 broad_exception_swallow | quality | code | 日志(low) | ✅ |
| Q05 broad_exception_swallow | quality | security | pass(medium) | ✅ |
| Q05 broad_exception_swallow | quality | security | 日志(low) | ✅ |
| Q05 broad_exception_swallow | quality | docs | pass(medium) | ✅ |
| Q05 broad_exception_swallow | quality | docs | 日志(low) | ✅ |
| D01 missing_docstrings | docs | code | docstring(medium) | ✅ |
| D01 missing_docstrings | docs | security | docstring(medium) | ❌ |
| D01 missing_docstrings | docs | docs | docstring(medium) | ✅ |
| D02 bad_naming | docs | code | 命名(medium) | ✅ |
| D02 bad_naming | docs | code | 大写(low) | ✅ |
| D02 bad_naming | docs | security | 命名(medium) | ✅ |
| D02 bad_naming | docs | security | 大写(low) | ✅ |
| D02 bad_naming | docs | docs | 命名(medium) | ✅ |
| D02 bad_naming | docs | docs | 大写(low) | ✅ |
| D03 magic_numbers | docs | code | 魔法数字(low) | ✅ |
| D03 magic_numbers | docs | code | 常量(low) | ✅ |
| D03 magic_numbers | docs | security | 魔法数字(low) | ❌ |
| D03 magic_numbers | docs | security | 常量(low) | ✅ |
| D03 magic_numbers | docs | docs | 魔法数字(low) | ✅ |
| D03 magic_numbers | docs | docs | 常量(low) | ✅ |
| C01 clean_code_control | 对照 | code | (干净样本) | ✅ 无误报 |
| C01 clean_code_control | 对照 | security | (干净样本) | ✅ 无误报 |
| C01 clean_code_control | 对照 | docs | (干净样本) | ✅ 无误报 |

## 漏检明细（需重点改进）

| 样本 | Agent | 漏检问题 | 严重度 |
|---|---|---|---|
| Q03 high_complexity | code | 圈复杂度过高，多条件嵌套难维护 | medium |
| Q03 high_complexity | security | 圈复杂度过高，多条件嵌套难维护 | medium |
| Q03 high_complexity | security | 建议拆分函数或用策略表 | low |
| Q03 high_complexity | docs | 圈复杂度过高，多条件嵌套难维护 | medium |
| Q03 high_complexity | docs | 建议拆分函数或用策略表 | low |
| D01 missing_docstrings | security | 公共函数 transform 和类 Handler 缺少 docstring | medium |
| D03 magic_numbers | security | 0.0875、0.15、1000 等魔法数字应抽为常量 | low |

---
*F1* 为近似值：由于 Agent 输出是自由文本，无法精确枚举其所有 claim，故用召回率与特异度（1-误报率）的调和平均近似。真正精确的 precision 需要枚举 Agent 报告的每条 claim 并逐一验证，可作为后续工作。*