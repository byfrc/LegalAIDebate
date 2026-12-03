# 基础阶段：数据归属与权限边界

本文记录下一阶段 Agent、教学记录和个人知识库的数据归属方案。当前版本仍使用 `username` 标识账号，平台课程资料仍由管理员统一管理；本文不会预先创建尚未使用的业务表。

## 当前基线

- `users.username` 是现有账号标识；会话以 `conversations.username` 归属用户。
- 消息、评分和训练样本通过会话关联。API 读取或修改这些资源前，必须先校验会话属于当前用户。
- 当前 AI/Java 课程资料是平台级共享资料，只有管理员能上传或重建索引。
- Agent、学习目标/进度、个人知识库目前尚未实现。

## 后续建议的数据模型

| 实体 | 关键归属字段 | 访问规则 |
|---|---|---|
| `users` | 稳定的 `user_id` | 账号注册产生；后续逐步从可变用户名迁移到不可变 ID |
| `agents` | `owner_user_id`、`visibility` | 私有 Agent 只对所有者可读写；平台模板由管理员维护；分享能力单独授权 |
| `conversations` | `owner_user_id`、可空 `agent_id` | 用户只能访问自己的会话；已有固定模式会话允许 `agent_id` 为空 |
| `learning_goals` / `learning_events` | `owner_user_id`、`subject`、可空 `agent_id` | 目标、测验成绩、错题和复习记录均按用户隔离 |
| `knowledge_bases` | `owner_user_id` 可空、`visibility` | `owner_user_id` 为空仅用于平台公共知识库；个人知识库必须明确所有者 |
| `knowledge_documents` | `knowledge_base_id`、上传者 | 文档和索引归属知识库；删除文档后索引必须同步更新 |

## 实施约束

1. API 每次通过当前登录账号解析所有者；不能信任请求正文传来的 owner 字段。
2. 对外查询使用资源 ID 与 owner 一起过滤；未授权资源统一返回 404，减少 ID 探测。
3. Agent 只能绑定当前用户拥有或平台明确公开的知识库。
4. RAG 文件路径由服务端根据知识库 ID 生成，不能把用户输入直接拼接成路径。
5. 引入 `user_id` 时先添加新列、为既有账号生成稳定 ID 并迁移外键，验证完成后再移除对用户名外键的依赖；迁移需可事务回滚并保留数据库备份。
6. 新实体的 schema 通过按版本递增的 SQLite 迁移加入，禁止在业务请求中隐式修改 schema。
