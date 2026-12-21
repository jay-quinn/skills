# 工具与额度

基础检索只需 Python 3.10+ 和联网。脚本只查询公开仓库、arXiv 元数据和 Hugging Face Papers 公开索引，无需另购搜索服务或安装 MCP。GitHub 优先沿用 gh 登录。没有 gh 或 gh 明确提示未登录时，可用 REST，未提供令牌则匿名查询。遇到 403 或 429 不切换身份重试。Codex 及子 Agent 仍会消耗宿主模型额度。

原生 web_search 取决于宿主和提供商。即使有工具完成事件，也要检查是否拿到可用结果。只有网页读取功能的 fetch 需要先知道网址。

## 可选的扩展

- [OpenAlex](https://help.openalex.org/api/authentication/) 可匿名做小查询。需要继续按游标翻页时，在[账号设置](https://openalex.org/settings/api-key)申请免费 Key。以论文 DOI 查 works，再查 referenced_works 和 filter=cites:W…，注意单篇成功不代表列表可用。
- [Semantic Scholar](https://www.semanticscholar.org/product/api) 可申请 Key。用 graph/v1/paper/search/bulk 的 token 翻页，按论文 ID 分查 references 和 citations。匿名请求共用限额。
- [grep.app](https://vercel.com/blog/grep-a-million-github-repositories-via-mcp) 可搜公开源码，MCP 地址为 https://mcp.grep.app 。
- [Exa MCP](https://github.com/exa-labs/exa-mcp-server) 的托管搜索可匿名限量使用。Exa Agent 需要 OAuth 或 Key。
- [Parallel MCP](https://docs.parallel.ai/integrations/mcp/quickstart) 的基础网页搜索和读取可匿名限量使用。web_research 需要认证，认证请求可能计费。
- [Tavily](https://docs.tavily.com/documentation/api-credits) 提供免费额度，先在[控制台](https://app.tavily.com)取得 Key。是否开通付费由用户决定。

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
