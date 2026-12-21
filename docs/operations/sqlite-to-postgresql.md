# SQLite 切换到 PostgreSQL

React 与 FastAPI 应用使用 `KH_DATABASE_URL` 指定关系数据库。未配置时会继续使用 SQLite。PostgreSQL 保存用户、账号权限、会话元数据、模型配置、知识库文件记录及索引元数据。原始文档、DocStore、VectorStore 和后台任务数据库仍是独立存储，切换关系数据库不会自动搬迁或改变这些存储。

## 1. 创建 PostgreSQL 数据库

先安装并启动 PostgreSQL。由数据库管理员创建仅供应用使用的账号和空数据库，并授予该库的连接、建表和写入权限。不要让应用使用 PostgreSQL 超级用户。Windows 上若通过 `pg_hba.conf` 限制了认证方式，请保留密码认证，不要为了迁移改成 `trust`。

将连接地址写入本机 `.env`，不要提交到 Git：

```dotenv
KH_DATABASE_URL=postgresql+psycopg://kangshang:本机数据库密码@127.0.0.1:5432/kangshang
```

密码中如果有 `@`、`/`、`#`、`%` 等 URL 保留字符，必须进行 URL 编码。远程 PostgreSQL 应使用 TLS，并限制来源网段和账号权限。

本项目依赖已包含 `psycopg[binary]`。更新虚拟环境：

```powershell
uv sync --frozen --python 3.10
```

## 2. 迁移现有 SQLite 数据

先停止API 服务、本地索引脚本和其他写入任务。确认 `.env` 中的 `KH_DATABASE_URL` 指向一个**空的 PostgreSQL 数据库**，然后运行：

```powershell
.\.venv\Scripts\python.exe -Xutf8 scripts\migrate_sqlite_to_postgres.py `
  --sqlite "E:\SVN\kotaemon-main\ktem_app_data\react\user_data\sql.db" `
  --offline
```

迁移脚本从 `.env` 读取目标连接，不会输出连接密码。它先只读检查 SQLite 完整性，再把全部业务表、账号和会话数据复制到 PostgreSQL，按主键排序逐表比较行数和 SHA-256 内容摘要，并校准自增主键序列。发生错误时，PostgreSQL 事务会回滚，SQLite 源文件不会被修改。脚本拒绝写入已有业务表的目标数据库。

若 `KH_API_APP_DATA_PATH` 使用了其他位置，请将 `--sqlite` 改成该数据目录下的 `user_data\sql.db`。迁移前建议另做一次完整知识库快照，操作说明见[数据备份与数据库迁移](backup-and-migrations.md)。

## 3. 启动和验证

迁移成功后，保持 `.env` 中的 `KH_DATABASE_URL`，重新启动：

```powershell
.\scripts\start_new.ps1
```

登录后检查用户、历史会话、知识库文件列表和模型配置。然后用已有标准文档进行一次限定文件检索，确认结果、引用来源和文档权限均正常。首次使用 PostgreSQL 启动时，SQLModel 会在新数据库上补齐应用定义的表。

验证期间保留原 SQLite 文件和迁移前快照。业务确认完成且已做 PostgreSQL 备份前，不要删除源文件。

## 4. PostgreSQL 备份

原有 `scripts/knowledge_data.py` 备份程序针对 SQLite 数据库文件，不能把它当作 PostgreSQL 数据库备份。PostgreSQL 使用 `pg_dump` 备份关系数据，并继续备份原始文件、DocStore、VectorStore、临时任务目录及会话密钥：

```powershell
pg_dump --format=custom --file "E:\Backups\kangshang\database.dump" --dbname $env:KH_DATABASE_URL
```

生产环境应通过受限的 PostgreSQL 密码文件或密钥管理服务提供密码，避免把凭证写入脚本、命令历史或仓库。恢复前先在隔离数据库运行 `pg_restore`，再恢复文件、DocStore 和 VectorStore，并执行抽样检索验证。

SQLite 转 PostgreSQL 只迁移关系数据库内容。知识库原文和向量仍由项目现有的文件存储、LanceDB DocStore、Chroma VectorStore 保存。多用户部署还需要为这些组件配置共享且持久化的存储，并把它们和 PostgreSQL 一起纳入备份策略。
