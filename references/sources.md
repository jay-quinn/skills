# 来源

本技能中的检索边界和接口名称根据以下资料整理。它们用于解释工具行为，不表示第三方项目由本仓库维护。

- [GitHub REST Search API](https://docs.github.com/en/rest/search/search)
- [GitHub 搜索仓库](https://docs.github.com/en/search-github/searching-on-github/searching-for-repositories)
- [GitHub CLI repository search](https://cli.github.com/manual/gh_search_repos)
- [arXiv API user manual](https://info.arxiv.org/help/api/user-manual.html)
- [OpenAlex API paging](https://help.openalex.org/api/paging/)
- [Semantic Scholar API tutorial](https://www.semanticscholar.org/product/api/tutorial)
- [Codex web search](https://learn.chatgpt.com/docs/web-search.md)
- [Codex config reference](https://learn.chatgpt.com/docs/config-file/config-reference.md)
- [Codex 配置字段与默认值](https://developers.openai.com/codex/config-schema.json)
- [Codex 子 Agent](https://developers.openai.com/codex/multi-agent/)
- [Hugging Face Paper Pages](https://huggingface.co/docs/hub/paper-pages)
- [PyMuPDF 读取与文本提取](https://pymupdf.readthedocs.io/en/latest/the-basics.html)
- [GitHub MCP Server](https://github.com/github/github-mcp-server)
- [grep.app GitHub MCP](https://vercel.com/blog/grep-a-million-github-repositories-via-mcp)
- [Exa MCP Server](https://github.com/exa-labs/exa-mcp-server)
- [arxiv-mcp-server](https://github.com/blazickjp/arxiv-mcp-server)
- [paper-search-mcp](https://github.com/openags/paper-search-mcp)
- [Ai2 Paper Finder](https://allenai.org/blog/paper-finder)
- [Ai2 Asta plugins](https://github.com/allenai/asta-plugins)

接口额度、搜索索引、MCP 工具名和免费额度会变化。运行时以来源当前文档和实际返回为准。脚本不会把搜索失败解释成没有结果。

## 分工设计参考

参考 [Codex Wide Research](https://github.com/grapeot/codex_wide_research/blob/master/wide_research_prompt_cn.md) 的独立检索与汇总流程，以及 [Deep Research 的网页研究员配置](https://github.com/Weizhena/Deep-Research-skills/blob/master/agents-codex/web-researcher.toml) 的角色边界。主 Agent 负责核心主题，补查按来源或方向分工。全面调研时才根据缺口决定是否再查一轮。不需要安装第三方提示词或修改全局角色。
