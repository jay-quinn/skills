# 检索质量与延迟对照

固定题目和样本在 [cases.json](../tests/cases.json)。四题分别检查简单事实、GitHub 项目、研究论文和算法评测。每组使用同一 Codex CLI、模型与提供商、独立临时目录和新会话。不要为测试切换生产账号。

~~~powershell
$d = Join-Path $env:TEMP ([guid]::NewGuid().ToString())
python -B -X utf8 tests/benchmark.py native $d
python -B -X utf8 tests/benchmark.py normal $d
python -B -X utf8 tests/benchmark.py skill $d
python -B -X utf8 tests/compare.py $d
~~~

评分脚本只统计答案中的 GitHub 仓库、现代 arXiv 编号和 CLI 文档链接。它不把未命中当成零召回，也不把相关但未命中预设样本的结果判为错误。原生 Web Search 不可用时记录 `UNAVAILABLE`，不能计为零分。

本技能的性能门槛如下。

- fast 题不启动子 Agent，目标不高于普通联网组的 1.2 倍。
- standard 复杂题目标墙钟时间不超过 180 秒，固定样本命中数不低于普通联网基线。
- broad 复杂题目标墙钟时间不超过 240 秒，固定样本命中数不低于普通联网基线。
- 任何一次超过截止时间都必须在结果中记录 `timed_out` 和 `stop_reason=deadline`。

比较时同时记录最终引用数量、预设样本命中、唯一候选数、Agent 数量、工具事件和实际耗时。一次同题复测不能证明总体召回率提升。至少再用一个未参与调参的新问题检查是否回归。
