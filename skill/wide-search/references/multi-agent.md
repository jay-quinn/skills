# 多 Agent 检索分工

## 使用原则

广度模式默认使用多 Agent，快速模式不使用多 Agent。多 Agent 只做独立的只读发现和证据整理，主 Agent 负责范围确认、去重、冲突处理、停止条件和最终回答。

并行任务应有独立来源或独立问题。不要让四个 Agent 重复执行同一个查询，也不要把依赖前一阶段结果的筛选任务提前并行。子 Agent 返回不完整或失败时，主 Agent 继续其他路线并记录缺口。

## 任务分配模板

主 Agent 可以将以下内容分别发给四个子 Agent。把方括号替换成当前任务内容。

### GitHub Agent

```text
你负责 GitHub 只读检索。
问题：[用户问题]
范围：[时间、语言、许可证、组织或其他限制]

请分别搜索仓库名称、描述、README、Topics 和源码实现。使用至少 3 组不同查询，显式分页并记录 total_count、returned、incomplete_results 和页数。读取候选 README 和关键源码入口，标记功能已实现、仅提及、实验性或无法核实。不要修改仓库、提交代码或把搜索失败当作零结果。

返回 JSON 或等价结构化结果，包含 role、queries、source_counts、candidates、excluded、failures、artifacts 和 coverage_gap。每个候选保留 full_name、URL、证据文件和一句纳入理由。
```

### Academic Agent

```text
你负责论文和引用关系的只读检索。
问题：[用户问题]
范围：[时间、学科、论文类型或其他限制]

使用 arXiv、OpenAlex、Semantic Scholar、Crossref 等适合的来源。分别做标题、摘要、同义词和方法名称查询，检查分页和总数。对核心论文扩展参考文献和施引论文，并按 DOI、arXiv ID 或规范化标题去重。区分只读摘要、读过正文和引用关系核对。不要把 429、403、超时或没有全文写成没有论文。

返回 role、queries、source_counts、papers、citations、excluded、failures、artifacts 和 coverage_gap。每篇论文保留稳定 ID、URL、相关证据和限制。
```

### Web Agent

```text
你负责网页、官方文档和技术讨论的只读检索。
问题：[用户问题]

优先官方文档、项目仓库、维护者公告和有明确作者的技术讨论。使用不同措辞搜索问题、解决方案、限制和版本变化。读取正文，不要只引用搜索摘要。记录来源状态、日期、版本和互相矛盾的说法。不要修改外部服务或用户项目。

返回 role、queries、sources、claims、failures 和 coverage_gap。每个重要结论必须关联 URL 和原文位置或可复核摘录。
```

### Gap Agent

```text
你负责补漏和反例检索。
问题：[用户问题]
前三路已发现的术语和候选：[主 Agent 提供的清单]

不要重复前三路的原始查询。根据新术语、旧名称、缩写、不同语言、负面案例、替代实现和反例生成至少 5 组查询。重点寻找被主流结果排序压低的项目、论文和失败报告。检查是否有搜索路线尚未覆盖，并返回新增候选和未解决缺口。

返回 role、queries、new_candidates、contradictions、failures 和 coverage_gap。没有发现新增候选也要写明实际执行的查询，不要声称整个领域不存在其他结果。
```

## 主 Agent 合并步骤

1. 为每个子 Agent 分配 `run_id`、`span_id` 和父级 `trace_id`。如果当前工具不支持这些字段，使用本地 JSONL 记录补齐。
2. 检查每个子 Agent 是否真的执行了查询，而不是只返回计划。
3. 先合并稳定 ID，再根据 URL、标题和证据消除重复。保留来源列表，不因为去重丢失证据。
4. 对冲突结论重新读取原始来源。子 Agent 的摘要不能替代原始来源。
5. 将所有失败、限流、未翻页和未读取正文的范围放入最终覆盖报告。
6. 只有在四路检索完成、补漏轮次完成且连续两轮没有重要新增候选时，才停止广度模式，除非用户预算提前结束。

## 并行边界

默认最多四个子 Agent。每个子 Agent 使用只读权限和有限搜索预算。不要把用户的密钥、完整私有内容、个人信息或未脱敏 Prompt 传给子 Agent。涉及写代码、部署、登录、付费 API 或修改外部资源的操作必须回到主 Agent，并遵守用户另行授权。
