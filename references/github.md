# GitHub 检索参考

## 推荐顺序

1. 使用 GitHub REST 的 repository search 获取总数和分页结果。
2. 用 `in:name,description,readme`、`topic:`、语言、时间和组织条件拆分查询。
3. 对候选仓库读取 README、目录和源码入口。
4. 用 GitHub code search 和 grep.app 搜索实现特征，例如 API URL、工具名或配置字段。
5. 读取 Issue 和 PR，确认功能状态、已知限制和最近活动。

## 重要限制

GitHub Search API 每个查询最多提供 1,000 个结果。查询超时会把 `incomplete_results` 设为 `true`。单页最多 100 条，`gh search repos` 默认只取 30 条。

不要只搜仓库名称。一个项目可能只在描述、README 或源码中提及目标功能。仓库搜索和代码搜索的结果来自不同索引，不能互相替代。

## 记录字段

建议保留 `query`、`page`、`per_page`、`total_count`、`incomplete_results`、`returned`、`repository_id`、`full_name`、`html_url`、`default_branch` 和 `retrieved_at`。

## 批量命令

--repo 对三个词及以上的简单查询省略末尾的 tool、project、library、framework、server 及其复数形式。这样可找到名称只含领域词、简介没有写明软件类型的项目。含引号、限定符或其他标点的查询按原样传入。若每个词都必须匹配，请用 github_search.py。执行后核对 Q 行中的实际检索词。

--readme 指定公开仓库 owner/repo，用默认分支的 README.md 核验，最多读取 256000 字节。--focus 提供需要核对的功能词。片段可能提及其他项目或比较对象，不能直接据此认定当前项目有该功能。若文件不存在或太长，另行核对 README 实际路径和源码。--check 对排名靠前的候选做同样的读取。每份文档计一次请求。

README license 从同一份说明里摘录至多两段许可相关文字，优先保留使用限制。它可能谈的是模型、数据或依赖。不要据此推断整个仓库的授权。GitHub 的 ? 和 NOASSERTION 都表示没有明确的许可标识。遇到非商业条款、商用选型或许可冲突时，应在预算内优先核对许可原文。未核实的实现只能当作候选。

--focus 也用于本地排序，不会把功能词追加到 GitHub 查询里。普通查询保留接口的前四项，包含 in:readme 时保留前六项，以免漏掉只在 README 提及功能的仓库。后续位置优先展示名称和简介同时符合主题与功能的项目。星数只影响排序，不作为筛选条件。--limit 只改变向模型展示的数量，不增加请求。

例如，找有本地部署条件的软件时，先用领域名找候选。仓库简介可能没写语言、硬件或模型路径。把这些条件放进 --focus，配合两份 --readme 核对。中文项目可加上对应的中文功能词。脚本最多摘出三段，匹配连续中文中的关键词并跳过常见语言切换和图片徽章。界面翻译、贡献者列表或路线图提到某种语言，不能证明软件已经支持处理这种语言的数据。
