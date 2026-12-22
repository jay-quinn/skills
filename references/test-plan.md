# 如何验证检索质量和延迟

使用同一台机器、同一个 Codex CLI、模型和提供商。运行会消耗模型额度并查询公开资料，无需切换账号。在技能根目录运行以下命令。每次对照新建目录，脚本拒绝覆盖已有结果。

~~~powershell
$d = Join-Path $env:TEMP ([guid]::NewGuid().ToString())
python -B -X utf8 -m unittest discover -s tests
python -B -X utf8 tests/benchmark.py native $d --case quick
python -B -X utf8 tests/benchmark.py paired $d
python -B -X utf8 tests/compare.py $d
python -B -X utf8 tests/compare.py $d --gate
~~~

如果系统的 codex 启动器无法接收标准输入，用 --codex 指向实际的 codex.exe。每题从新临时目录启动独立会话。默认把候选技能复制到临时目录，不含测试。验证用户级安装时，给 skill 加 --installed。不要在一组配对中混用版本和安装方式。--case 可重复指定。--timeout 默认 240 秒，是单题的进程时限。

paired 让同题两组相邻运行，每题交换先后顺序，减小不同时段的网络和模型负载差异。也可单独指定 normal 或 skill。普通组和技能组的启动参数哈希需一致。commands 只记录可识别的命令类别和退出码，不保存原始命令行。

要在同一轮比较原生搜索、普通联网和技能，可把 paired 换成 triple。六道题共启动 18 个进程，按题轮换三组的先后顺序。--gate 仍只判断普通联网组和技能组。原生组另列，只有三组实际完成的同题才能做三方比较。

对于默认没有可用 web_search 的自定义提供商，先检查当前 CLI 是否有 standalone_web_search 功能，以及提供商是否支持独立搜索端点。可在单次测试进程中尝试以下命令。把 NAME 换成当前 model_provider 的名称，无需提供密钥。不要填写服务网址。无需修改 config.toml。下列参数不会切换模型或提供商。

~~~powershell
python -B -X utf8 tests/benchmark.py triple $d --keep-session --standalone-provider NAME
python -B -X utf8 tests/compare.py $d
python -B -X utf8 tests/compare.py $d --gate
~~~

这是实验性选项，可能有启动警告或调用失败。默认的 native 模式使用只读沙箱。显式启用独立搜索时给三组传递同样的启动参数。若原生组调用其他检索工具、执行命令、没有有效 web_search 完成事件或回答 UNAVAILABLE，该题不能当作有效原生对照。

默认使用 --ephemeral。若宿主派发子任务时报 no rollout found，可给 paired 加 --keep-session，在两组中都使用 Codex 常规会话存储。此时 Codex 会在本机留下常规运行历史，临时工作目录仍在每题结束后清理。只用公开测试题。child_status 只记录宿主暴露的状态，空列表表示未观察到状态。spawn_agent 完成只代表派发调用完成，不能证明子任务成功交付。需结合子任务状态与最终回答判断。

## 三组的区别

- native 只允许内置 Web Search。必须有 web_search 完成事件、完整回答和正常退出。若返回 UNAVAILABLE 或没有相应事件，记为不可用，不给零分。可用时，在新目录去掉 --case quick 运行全组并逐题对比。--search 参数本身不能证明工具可用。
- normal 允许普通 Codex 使用公开接口，禁止调用技能和子 Agent。它单独作为可复测的普通联网基线。
- skill 点名 wide-search，由技能决定检索和分工。两组复杂题均限制为四次公开请求，翻页和核验也计数，答案最多列十二项。脚本只观察 CLI 暴露的事件和主进程返回的批量摘要。它无法拦截所有网络请求，需人工复查两组报告的次数、来源和证据。

[原始四题](../tests/cases.json)覆盖简单事实、仓库、论文和算法评估。[另两题](../tests/holdout.json)用于检查新领域。如果据此修改了方案，再用未参与修改的新问题复测。题目给出的样本是预选检查点。命中数只计算最终回答中的 GitHub 仓库、现代 arXiv 编号和 GitHub CLI 手册链接。去掉版本号和重复 ID，按核对过的仓库重定向合并。还需检查论文内容、仓库功能、指标口径和补充材料。命中率不能推断全网召回率。

## 判定

--gate 比较完整的 normal 和 skill 两组。任一题缺失、超时、提示词不符、未完成、没有可识别链接，或观察到超预算时，均不能通过。只接受同一份入口文件、相同启动参数、预算和超时设置。评分命令返回 0 表示通过，1 表示未通过。三组试验命令的退出码另记。原生组不可用时整批试验会返回 1，即使普通和技能两组单独通过。试验命令退出 0 也不能代替评分和内容检查。

回答明确标记 UNAVAILABLE、声明所有检索都失败，或明确说没有可读内容且整份答案来自已有知识时，不把凭记忆列出的链接算作命中。评分器只识别部分常见说法。须人工检查是否取得可读证据、检索结果能否支持回答、是否超出请求上限。部分失败时把能证实的结论、仅供查阅的链接和遗漏分别列出。只取得标题不等于读过论文正文或项目实现。主查和补查分开核对，收到完成事件也可能只有错误信息。

observed_requests 合计主进程可见的批量请求数和 web_search 完成事件数。派发子任务后，主进程的可见请求最多三次。该数值是下限，普通命令里的 HTTP 请求和子 Agent 内部调用可能没有单独事件。还要查看答案中的实际查询说明。核验链接是否可达、标题是否对应、是否支持结论，均需单独检查。

- fast 答案和官方链接正确，不启动子 Agent，耗时不高于普通联网组的 1.2 倍。
- standard 每道复杂题恰好启动一个子 Agent，从启动 CLI 到进程退出不超过 180 秒，命中数不低于同题普通组。
- 在逐题条件全部满足后，五道复杂题合计用时还需减少至少 20%，或多命中至少三个预设样本且总用时没有增加。单次通过只说明这一轮的结果，复测不能只保留最快的轮次。
- broad 需另行明确要求全面调研，目标不超过 240 秒，命中数不低于同题普通组。本套六题不覆盖该模式。

## 排查

遇到多条答复时，answer 保存最后一条正文，answer_item_id 对应其事件。earlier_citations 只保留前面消息的事件编号和可识别的公开来源 ID。子任务晚到时，最后一条有时只写补充，核对这些 ID 可发现正文被覆盖的情形。评分仍只用最后一条正文。

每个可见批次的 checks 统计 README 和摘要核验次数，errors 只记录识别出的 HTTP 状态码和常见错误类别。命令输出截断、脚本格式变化或子任务未回传时，这两项可能漏记。空列表不代表所有请求成功。评分不使用这两个诊断字段。

review_paper_labels 会在去重前列出同一个 arXiv 编号对应的多个 Markdown 链接名，略过“论文”“摘要”等通用字样。缩写和全名也可能触发提示。先核对论文标题及链接，确认是否误引。该字段只供人工复核，不改动命中数和速度门槛。它不能识别只出现一次的错链或链接外写错的论文名。

每题的 JSON 包含 run_id、UTC 开始时间、入口与提示词哈希、事件、答案和用时。events 的每项依次记录事件类型、项目类型、工具、状态、项目 ID、用量和相对秒数。按项目 ID 配对开始和结束，派发只统计成功完成的唯一项目。进程被时限终止时保留已收到的事件，timed_out 为 true，stop_reason 为 deadline。超过 standard 目标但在进程时限内完成时，over_target 为 true，stop_reason 为 deadline，timed_out 为 false。errors 只记录按错误文本识别的类别，unknown 表示无法分类。旧记录缺少的字段不能据此推断。

past_timeout 比较进程实际用时和时限。系统待机期间定时器可能无法终止进程。即使恢复后正常退出，只要用时超过时限，评分器就拒绝该题。

batches 仅含实际观测到的批量摘要，可用 run_id 对应批量脚本的 --output 文件。received 是各次列表返回量之和，unique 是脚本内去重数量，shown 是展示给模型的列表项数。直接读 README 属于核验，不计入列表。不同进程的 unique 不能直接相加。总数未知、部分覆盖和接口失败需要分别检查 queries 的 total、partial 和 error。CLI 的命令事件可能因脚本以 1 标注部分覆盖而显示 failed，读取已返回的证据后再判断。日志和原始答案留在本机，不提交公开仓库。
