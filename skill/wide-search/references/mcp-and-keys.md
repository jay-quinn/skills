# MCP 和 API Key

## 不需要 Key 的基础路径

- Codex 原生 Web Search 是否可用取决于当前模型提供商和运行时。
- GitHub 公共 REST 可以匿名查询，但配额较低。GitHub Token 可提高稳定性和额度。
- arXiv API 不要求 API Key，但需要遵守请求间隔。
- grep.app MCP 可用于公共代码搜索，匿名配额以服务当前规则为准。

## 可选增强

- OpenAlex 的基础使用可以免 Key，规模较大时建议配置自己的免费 Key。
- Semantic Scholar 匿名请求共享低额度，Key 可以提高稳定性。
- Exa、Tavily 和 Parallel 可能提供匿名试用，但大规模调用通常需要自己的账户或付费额度。

第一版 Skill 不要求这些服务中的任何一个。配置 Key 时使用 Codex 的本机环境变量或 MCP 专用 `env` 字段。不要把 Key 写入 `SKILL.md`、脚本、测试 fixture、Git 配置或运行日志。

## 配置原则

先验证服务能返回一个小结果，再把它加入广度模式。Skill 应该报告某个来源未配置、限流或失败，而不是 silently skip 或把它当作零结果。不同服务的额度和定价会变化，交付时以各服务当前文档为准。
