# CodeGuard 评测报告

- 评测 Agent: coordinator
- 样本数: 15
- 总耗时: 422.0s
- 生成时间: 2026-07-04 16:04:53

## 核心指标

| 指标 | 值 | 含义 |
|---|---|---|
| 召回率 (Recall) | **100.0%** | 应检出的真问题中，Agent 实际检出的比例 |
| 误报率 (FPR) | 0.0% | 干净样本被报告存在问题的比例 |
| 特异度 (Specificity) | 100.0% | 干净样本被正确判为无问题的比例 |
| F1* (近似) | 100.0% | 召回与特异度的调和平均，近似整体质量 |
| 应检出 | 25 | 人工标注的真问题总数 |
| 实检出 | 25 | Agent 实际检出数 |
| 漏检 | 0 | Agent 漏掉的真问题数 |

## 分 Agent 召回率

| Agent | 召回率 | 检出 | 漏检 |
|---|---|---|---|
| coordinator | 100.0% | 25 | 0 |

## 分问题类别召回率

| 类别 | 召回率 | 检出 | 漏检 |
|---|---|---|---|
| 文档可读性 | 100.0% | 5 | 0 |
| 代码质量 | 100.0% | 10 | 0 |
| 安全 | 100.0% | 10 | 0 |

## 分严重度召回率（高危问题最关键）

| 严重度 | 召回率 | 检出 | 漏检 |
|---|---|---|---|
| 高 (high) | 100.0% | 6 | 0 |
| 中 (medium) | 100.0% | 11 | 0 |
| 低 (low) | 100.0% | 8 | 0 |

## 逐样本明细

| 样本 | 类别 | Agent | 预期问题 | 是否检出 |
|---|---|---|---|---|
| S01 sql_injection_fstring | security | coordinator | SQL注入(high) | ✅ |
| S01 sql_injection_fstring | security | coordinator | 参数化(medium) | ✅ |
| S02 command_injection_subprocess | security | coordinator | 命令注入(high) | ✅ |
| S02 command_injection_subprocess | security | coordinator | shell=True(medium) | ✅ |
| S03 pickle_deserialization | security | coordinator | pickle(high) | ✅ |
| S04 hardcoded_secret | security | coordinator | 硬编码(high) | ✅ |
| S04 hardcoded_secret | security | coordinator | 环境变量(medium) | ✅ |
| S05 yaml_unsafe_load | security | coordinator | yaml(high) | ✅ |
| S05 yaml_unsafe_load | security | coordinator | safe_load(medium) | ✅ |
| S06 eval_user_input | security | coordinator | eval(high) | ✅ |
| Q01 mutable_default_arg | quality | coordinator | 可变默认参数(medium) | ✅ |
| Q01 mutable_default_arg | quality | coordinator | None(low) | ✅ |
| Q02 bare_except | quality | coordinator | except(medium) | ✅ |
| Q02 bare_except | quality | coordinator | Exception(low) | ✅ |
| Q03 high_complexity | quality | coordinator | 复杂度(medium) | ✅ |
| Q03 high_complexity | quality | coordinator | 重构(low) | ✅ |
| Q04 resource_not_closed | quality | coordinator | close(medium) | ✅ |
| Q04 resource_not_closed | quality | coordinator | with(low) | ✅ |
| Q05 broad_exception_swallow | quality | coordinator | pass(medium) | ✅ |
| Q05 broad_exception_swallow | quality | coordinator | 日志(low) | ✅ |
| D01 missing_docstrings | docs | coordinator | docstring(medium) | ✅ |
| D02 bad_naming | docs | coordinator | 命名(medium) | ✅ |
| D02 bad_naming | docs | coordinator | 大写(low) | ✅ |
| D03 magic_numbers | docs | coordinator | 魔法数字(low) | ✅ |
| D03 magic_numbers | docs | coordinator | 常量(low) | ✅ |
| C01 clean_code_control | 对照 | coordinator | (干净样本) | ✅ 无误报 |

## 漏检明细（需重点改进）

无漏检 🎉

---
*F1* 为近似值：由于 Agent 输出是自由文本，无法精确枚举其所有 claim，故用召回率与特异度（1-误报率）的调和平均近似。真正精确的 precision 需要枚举 Agent 报告的每条 claim 并逐一验证，可作为后续工作。*