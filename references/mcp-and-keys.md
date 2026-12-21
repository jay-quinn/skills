# 工具与额度

基础检索只需 Python 3.10+ 和联网。仓库脚本优先调用已登录的 gh，其次使用 GitHub REST。仅检索公开仓库。arXiv 不需要 Key。原生 web_search 取决于运行环境，命令行开关不能证明实际调用。可查 Codex JSONL 中的 web_search 事件。fetch 只能读取指定网页。

## 可选的扩展

- [OpenAlex](https://help.openalex.org/api/authentication/) 可匿名做小查询。自己的免费 Key 可隔离共享额度，深分页需要 Key。以论文 DOI 查 works，再查 referenced_works 和 filter=cites:W…，注意单篇成功不代表列表可用。
- [Semantic Scholar](https://www.semanticscholar.org/product/api) 可申请 Key。用 graph/v1/paper/search/bulk 的 token 翻页，按论文 ID 分查 references 和 citations。匿名请求共用限额。
- [grep.app](https://mcp.grep.app) 可匿名搜公开源码。Exa 高级检索入口为 [Exa MCP](https://github.com/exa-labs/exa-mcp-server)，匿名额度有限。Tavily、Parallel 等按账号和用量计费。未经允许不启用付费调用。

在 T3 Code 中已有连接就用，不自动改设置。需要时在 T3 的 MCP 管理入口配置对应环境，检查新会话能否列出工具并用公开词实际查询。远程 MCP 会收到查询。密钥仅交给相应服务的安全配置入口。本地脚本不调用这些可选服务。

## Windows 本机配置

仅当额外的 API 客户端需要时设置对应变量。示例用 PowerShell 交互输入，替换变量名即可。OPENALEX_API_KEY、SEMANTIC_SCHOLAR_API_KEY、EXA_API_KEY 和 TAVILY_API_KEY 是约定名称，需由对应客户端读取。GitHub 可直接沿用 gh auth login。不要在聊天、URL 或脚本中写真实 Key。

~~~powershell
$name = 'OPENALEX_API_KEY'
$value = Read-Host 'Key' -AsSecureString
[Environment]::SetEnvironmentVariable($name, [Net.NetworkCredential]::new('', $value).Password, 'Process')
# 可选，用户级变量会以明文保存在本机。优先使用服务提供的 OAuth 或安全存储。
# [Environment]::SetEnvironmentVariable($name, [Environment]::GetEnvironmentVariable($name, 'Process'), 'User')
[bool][Environment]::GetEnvironmentVariable($name, 'Process')
~~~

Process 只影响当前终端和其子进程。User 需要重新启动终端和实际运行 Codex 的 T3 后端。只显示变量是否存在，确认服务可用仍需发起请求。HTTP 429、403、缺少工具和未配置分开记录，不计为零命中。
