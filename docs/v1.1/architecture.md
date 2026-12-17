# V1.1 本地架构与数据

React/TypeScript/Vite 前端连接只监听回环地址的 FastAPI 服务。Python 数值层包含 `engineering-v1` engine、optimizer、分层 evaluation/cache、diagnostics、analysis groups 和 pure calibration；服务层负责任务、不可变实验、项目与分析持久化。Three.js 场景、帮助页和延迟加载模块来自本地发行资源，不调用云端仿真服务。

## 保存边界

- Project `schemaVersion=1` 的工程数据与编辑/草稿状态分离；分析、相机和实验列表不写入工程编辑历史。
- 仿真和优化任务使用提交时的工程快照。实验 metadata 保存软件/模型版本、输入哈希、种子及完整快照引用；优化可额外保存 `algorithmVersion` 和共享预算字段。
- 收敛/多高度 analysis group 及 calibration record 是独立、不可覆盖的 `analysis-v1.1` 记录。校准不自动修改 project；只有显式应用才把拟合 `n` 作为单步工程编辑。
- summary API 只返回页内轻量摘要；详情与结果仍按实验 ID读取旧的不可变快照。摘要游标绑定筛选条件和快照上界。

## 版本与哈希

软件新记录版本为 `1.1.0`，模型仍为 `engineering-v1`；历史实验继续显示创建时的旧版本。仿真/优化 `inputHash` 与旧定义兼容，`commonInputHash` 用于相同公共输入的比较，并非完整响应缓存键。分析组记录 `normalizedInputHash`；校准记录保存工程 `inputHash` 与独立的 `measurementsHash`，两者含义不可互换。内部 cache key 必须覆盖每层真实物理依赖；显示名称、tx power 与评分门限在对应缓存层之外处理。

## 本地备份和恢复

默认数据根 `data/`（或 `WIRELESS_DATA_DIR` 指定目录）包含 `wireless.sqlite3`、项目和实验 JSON，以及 `analysis/` 下的分析/校准 JSON。SQLite 保存元数据、分页索引和相对文件引用；每个引用文件都必须随库保存。服务停止后备份整个数据根并保留相对路径。恢复也在服务停止状态下替换完整数据根，启动后检查项目、旧实验详情及 analysis 记录。

首次为旧库增加 `analysis_records` schema 或 `experiments_created_id` 索引时，启动迁移会在 `migration-backups/pre-analysis-*` 或 `migration-backups/pre-pagination-*` 写入一致 SQLite 副本、当时相关的 project/experiment/analysis JSON 与 SHA-256 manifest。迁移备份用于故障恢复，不要把多个时点的数据库/JSON 目录合并。
