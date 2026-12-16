# 数据迁移与知识库备份

升级数据库或执行备份前，先停止所有应用进程和索引任务。数据库、原始文件、DocStore 和 VectorStore 分开保存，运行中的向量库不能用普通目录复制保证一致性。

## 迁移已有 SQLite 数据库

先确认 .env 中的数据库路径。默认路径是 ktem_app_data/user_data/sql.db。停止服务后运行：

    ./.venv/Scripts/python.exe scripts/migrate_database.py --sqlite "E:/SVN/kotaemon-main/ktem_app_data/user_data/sql.db" --offline

offline 是操作确认标记，要求所有写入进程已停止。迁移前会在同一目录生成 sql.db.pre-migration。脚本不会覆盖已有的迁移前副本。遇到迁移错误时，副本会保留。

## 创建知识库快照

默认快照包括 sql.db、api_tasks.db、api-session.secret、files、docstore、vectorstore、api_upload_jobs 和 api_review_jobs。创建新快照目录：

    ./.venv/Scripts/python.exe scripts/knowledge_data.py backup --user-data "E:/SVN/kotaemon-main/ktem_app_data/user_data" --snapshot "E:/Backups/kangshang-2026-12-15" --offline

如果 KH_FILESTORAGE_PATH、KH_DOCSTORE_PATH 或 KH_VECTORSTORE_PATH 指向其他位置，使用 --files、--docstore 或 --vectorstore 指定实际目录。

## 校验和恢复

    ./.venv/Scripts/python.exe scripts/knowledge_data.py verify --snapshot "E:/Backups/kangshang-2026-12-15"

    ./.venv/Scripts/python.exe scripts/knowledge_data.py restore --snapshot "E:/Backups/kangshang-2026-12-15" --user-data "E:/Restore/kangshang/user_data"

恢复只能写入一个不存在的空闲目标路径，避免覆盖正在使用的数据。恢复脚本会再次校验 SHA-256 和 SQLite 完整性。

## 并发基线

在隔离副本和专用测试账号上运行 API 并发基线。只测认证后的会话列表时：

    ./.venv/Scripts/python.exe scripts/load_test.py --base-url http://127.0.0.1:8000 --workers 5 --requests 50

需要测检索时，准备 JSON 文件并使用 --cases-json。每个样本需包含 query 和 expected_file_ids。脚本会报告请求成功率与 p50、p95 延迟，不会写入知识文档。

分别在 SQLite 和 PostgreSQL 环境、不同并发数、不同文档规模下运行并保存报告，再决定是否迁移数据库或增加对象存储。压测期间应同时观察进程内存、数据库锁等待、向量检索延迟及模型服务限流。

## 当前边界

目录快照用于本地停机备份。云对象存储、远程 PostgreSQL 与外部向量服务不在该脚本的自动快照范围内，需分别为相应服务配置快照和恢复方案。恢复后应在隔离副本启动应用并抽样验证文档列表、检索和引用。

模型 API Key 使用 Fernet 加密后写入模型配置表。默认加密密钥由数据目录中的 api-session.secret 派生。若设置 KH_SECRET_ENCRYPTION_KEY，必须将其纳入受控密钥备份。恢复模型配置数据库时必须同时恢复对应密钥，否则系统无法解密已有 API Key。旧明文模型密钥在模型池加载时会自动加密回写。
