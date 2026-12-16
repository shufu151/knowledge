<div align="center">
  <img src="kangshang-logo2.svg" alt="康尚标志" width="88" />

  <h1>康尚知识问答助手</h1>

  <p>面向企业内部资料的知识检索、问答与报告参数核验系统。</p>

  <p><a href="#快速开始">快速开始</a> · <a href="#功能介绍">功能介绍</a> · <a href="#系统架构">系统架构</a> · <a href="#数据与安全">数据与安全</a> · <a href="#开发与维护">开发说明</a></p>
</div>

## 项目介绍

康尚知识问答助手用于整理和查询企业标准资料。用户将文档加入知识库后，系统会解析内容、切分文本并建立全文和向量索引。提问时，系统先判断问题是否需要知识库资料，再按用户权限检索相关内容，交给配置的语言模型组织答案，并展示引用来源。

聊天窗口也可以附加待检查的报告或图片。附件只用于当前会话的摘要与参数核对，不会进入标准知识库。系统把报告中的参数与用户可访问的标准资料进行比对，展示判断结果和来源，便于人工复核。

本仓库基于 Kotaemon 与 KTEM 代码组织，提供康尚品牌的中文使用界面和面向本地运行的配置。主要使用 React、FastAPI 和 Python，可连接 Qwen 兼容接口，也保留其他模型适配能力。

## 功能介绍

- **知识文档管理**：批量上传文档，查看上传及索引进度，管理文档名称，并设置私有或公开权限。
- **按权限检索问答**：支持向量语义检索、全文关键词检索和混合检索，可选择检索范围、结果数量及重排序模型。
- **来源引用**：回答可附带相关文档片段、来源文件和页码，便于检查依据。
- **临时报告核验**：在聊天中附加 PDF、DOCX 或图片，提取其中的参数并与知识库资料比较。临时附件不会成为标准知识，也不会写入知识库索引。
- **模型配置**：聊天模型、Embedding 模型和重排模型分开配置。支持在界面中管理模型，也可用环境变量提供初始配置。
- **账号与会话**：支持注册和登录、管理员权限、会话历史、用户偏好和数据保留设置。
- **本地工具**：提供当前日期与时间、四则运算、常见单位换算和知识库规格查询。
- **运维辅助**：提供数据库迁移、知识库数据备份与校验、检索评测接口及并发基线脚本。

## 系统架构

```mermaid
flowchart LR
    U[浏览器用户] --> R[React 前端]
    R --> A[FastAPI 接口]
    A --> I[用户认证与权限校验]
    A --> C[会话和问题分流]
    C --> T[本地工具]
    C --> Q[知识库检索]
    Q --> F[全文检索]
    Q --> V[向量检索]
    F --> E[候选证据]
    V --> E
    E --> L[聊天模型]
    L --> S[SSE 流式响应]
    S --> R
    R --> K[知识库上传]
    K --> P[文档解析、切片、向量化]
    P --> D[原始文件、DocStore、VectorStore]
    R --> X[临时文档核验]
    X --> Q
```

| 模块 | 主要职责 |
| --- | --- |
| `frontend/` | React 页面、登录、对话、文档管理、设置和帮助内容 |
| `libs/ktem/ktem/api/` | FastAPI 路由、认证、会话、知识库、临时核验与任务接口 |
| `libs/ktem/ktem/index/` | 文件索引流程、读取器、文本切片及索引组件 |
| `libs/kotaemon/kotaemon/` | 模型适配、Embedding、检索器、Agent 和工具实现 |
| `flowsettings.py` | TheFlow 组件配置、模型池和存储组件装配 |
| `scripts/` | 本地导入、数据库迁移、数据备份校验及并发基线脚本 |

项目提供两个运行入口，以适应不同使用场景：`api_app.py` 启动 React 与 FastAPI 组成的应用，`app.py` 启动 Gradio 界面。它们共享 Python 组件和配置，端口及数据目录应按实际部署分别设置。

## 知识库处理流程

1. 用户通过知识库页面上传文件，并选择私有或公开权限。
2. 后端检查文件类型、用户权限及上传限制，将文件登记为索引任务。
3. 读取器从 PDF、Word、表格、网页或其他已启用格式中提取文本和元数据。支持格式取决于安装的读取器和服务器依赖。
4. 文本按索引配置切分为片段。片段保留来源文件、页码等元数据，用于后续引用。
5. Embedding 模型把片段转换为向量，系统分别写入 DocStore 与 VectorStore；原始文件保存在文件存储中。
6. 用户提问时，后端根据用户身份过滤可访问文件，再执行全文、向量或混合检索，并可对候选结果重排序。
7. 模型根据问题和检索证据生成答案，前端以流式方式展示内容与引用。

上传建立的知识库内容是供多人问答使用的标准资料。聊天附件属于临时核验材料，处理路径与知识库索引分离。

## 快速开始

以下命令以 Windows PowerShell 和 Python 3.10 为例。模型 API Key 请填写在本机 `.env` 文件中，不要提交到代码仓库。

### 1. 安装 Python 环境

确保已安装 Git、Python 环境管理器 uv 和 Node.js。克隆项目后，在仓库根目录运行：

```powershell
git clone https://github.com/shufu151/knowledge.git
Set-Location knowledge
uv python install 3.10
uv sync --frozen --python 3.10
```

部分原生依赖在 Windows 上需要 C++ 编译工具或对应的预编译包。若依赖安装失败，请根据错误包及项目环境单独处理。

### 2. 配置模型

```powershell
Copy-Item .env.example .env
```

编辑 `.env` 中的 Qwen 配置：

同时将 `KH_API_APP_DATA_PATH` 改为本机的持久化目录。示例文件中的 `E:/kotaemon-data/react` 是示例路径，未配置该变量时使用项目内的 `ktem_app_data/react`。

```dotenv
QWEN_API_BASE=https://dashscope.aliyuncs.com/compatible-mode/v1
QWEN_API_KEY=填写你的模型服务密钥
QWEN_CHAT_MODEL=qwen-plus
QWEN_EMBEDDING_MODEL=text-embedding-v3
```

首次启动时，`.env` 可用于初始化模型配置。数据库已存在时，请在应用的“设置—模型管理”中检查或更新模型。聊天、向量和重排模型可分别配置。

### 3. 启动应用

启动 React 与 FastAPI 应用：

```powershell
$env:KH_API_PORT = '8000'
.\scripts\start_new.ps1
```

启动后访问终端输出的本机地址，默认是 `http://127.0.0.1:8000`。如需在局域网访问，请使用终端显示的局域网地址，并确认防火墙开放对应端口。

如需使用 Gradio 界面，可在另一个终端运行：

```powershell
.\.venv\Scripts\python.exe -Xutf8 app.py
```

默认情况下，React 与 FastAPI 数据位于 `ktem_app_data/react`，Gradio 应用数据由 `flowsettings.py` 配置。请在投入使用前核对数据目录、模型配置和账号权限。

## 模型和环境变量

| 变量 | 用途 |
| --- | --- |
| `QWEN_API_BASE` | Qwen 兼容接口地址 |
| `QWEN_API_KEY` | 模型服务访问密钥 |
| `QWEN_CHAT_MODEL` | 聊天生成模型标识 |
| `QWEN_EMBEDDING_MODEL` | 文档向量化模型标识 |
| `KH_API_HOST` / `KH_API_PORT` | FastAPI 监听地址和端口 |
| `KH_API_APP_DATA_PATH` | React 与 FastAPI 应用数据目录 |
| `KH_DATABASE_URL` | 可选关系数据库连接地址 |
| `KH_FILESTORAGE_PATH` | 可选原始文件存储位置 |
| `KH_DOCSTORE_PATH` | 可选文本节点存储位置 |
| `KH_VECTORSTORE_PATH` | 可选向量存储位置 |
| `KH_EMBEDDING_BATCH_SIZE` | 每次发送给 Embedding 接口的片段数量 |
| `MINERU_TOKEN` | 可选 MinerU 文档解析与 OCR 服务凭证 |

完整变量说明见 [`.env.example`](.env.example)。密钥应保存在本地环境或专门的密钥管理服务中。公开仓库只应保留空值和示例，不要提交真实凭证。

## 数据与安全

React 与 FastAPI 的默认数据根目录是 `ktem_app_data/react`。用户和应用配置写入关系数据库，默认数据库及其他文件存储位置由配置和数据根目录决定。原始文件、文本节点、向量索引和会话任务分别存储，备份时需要一起处理。

文档分为私有和公开两种权限。私有文档只允许所有者访问，公开文档可供其他已登录用户检索。聊天中的临时报告不写入知识库。上传文件、账户和检索接口应通过当前登录用户的权限进行访问控制。

单机部署可使用默认 SQLite 配置。切换 PostgreSQL、独立文件存储或独立向量服务时，应同时落实对应服务的访问控制、备份和恢复流程。备份脚本说明见 [`docs/operations/backup-and-migrations.md`](docs/operations/backup-and-migrations.md)。

## 开发与维护

常用命令：

```powershell
# 构建 React 前端
npm.cmd --prefix frontend run build

# 运行前端浏览器验收
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\scripts\test_frontend_e2e.ps1

# 查看检索评测接口和评测参数
# 启动服务后访问 /docs 查看 FastAPI 接口文档

# 创建知识库备份示例，实际路径按环境修改
.\.venv\Scripts\python.exe scripts\knowledge_data.py --help

# 查看数据库迁移脚本参数
.\.venv\Scripts\python.exe scripts\migrate_database.py --help
```

更多项目资料：

- [项目技术总览](docs/operations/project-technical-overview.html)
- [项目开发报告](docs/project-development-report.md)
- [技术面试指南](docs/interview-technical-guide.md)
- [数据备份与数据库迁移](docs/operations/backup-and-migrations.md)

## 项目许可

本项目的上游许可证为 Apache License 2.0，详见 [`LICENSE.txt`](LICENSE.txt)。康尚品牌、图形标识及企业资料按其各自权利和授权使用。
