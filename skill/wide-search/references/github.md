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
