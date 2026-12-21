# 复核检索质量

固定题目和样本在 [cases.json](../tests/cases.json)。四题分别检查简单事实、GitHub 项目、研究论文和算法评测。首次运行前固定样本，提示中只传题目。每组使用同一 Codex CLI、模型与提供商，独立临时目录和新会话。建议用未安装本技能的测试环境，避免全局技能影响对照。不要为测试切换生产账号。

在技能根目录运行。会调用当前 Codex，消耗模型额度并联网。结果保留在独立目录，重复执行请换目录。Windows 找不到可执行文件时用 --codex 指定 codex.exe 的完整路径。

~~~powershell
$d = Join-Path $env:TEMP ([guid]::NewGuid().ToString())
python -B -X utf8 tests/benchmark.py native $d
python -B -X utf8 tests/benchmark.py normal $d
python -B -X utf8 tests/benchmark.py skill $d
python -B -X utf8 tests/compare.py $d
~~~

- native 仅允许内置 web_search，要求 live 模式。若工具不可用或无完成事件，将命中数记为 null。不能据此判定召回率为零。
- normal 允许普通 Codex 访问公开接口，禁用本技能和子 Agent。skill 在临时目录加载本技能。两组都限制复杂题展示 12 项，提示预算 8 次请求，超时 550 秒。预算由模型执行，需要另外核对请求记录。运行器只保留事件摘要、用时和最终答案，不记录命令参数或网页全文。
- [评分脚本](../tests/compare.py) 只统计答案中的 GitHub 仓库、现代 arXiv 编号和 CLI 文档链接。检查完整运行的题目数，缺失文件和超时要单列。快答另核对具体数值 30。人工检查相关性、原文位置和指标定义。RAGAS 与 ARES 是相关框架样本，其他正确的基准也有价值。
- 每路另核验请求回执、分页和缺口。没有回执的工具调用不能推断访问了几个网页。一个样本的命中变化无法证明整体召回率提高。单独从 T3 检查并发时间、回执、补漏轮次和主 Agent 核验。
