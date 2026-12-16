# 康尚知识问答助手项目技术开发报告

**报告用途** 供项目负责人和技术评审了解项目需求、功能、技术架构、数据流程、运行配置与开发问题。  
**整理日期** 2026年12月14日  
**报告依据** 当前工作区代码、配置样例、运行脚本、可见 Git 提交和项目需求对话。

## 阅读说明

本报告优先描述代码中实际执行的逻辑。需求目标、已实现功能、框架具备但当前界面未开放的能力、尚未修复的风险分别说明。代码中存在某个组件，不代表该组件已在当前产品界面开放或完成验收。

历史需求主要保存在项目对话中，当前 Git 历史只有少量备份和阶段性提交。因此，报告不能证明每个需求的提出时间、每次修改的准确日期，也不能把对话里曾出现的错误日志都视为已修复。`.env` 的实际密钥和运行时内容未读取，报告只引用仓库中的 `.env.example` 与代码默认值。

## 1. 项目目标与系统边界

### 1.1 项目解决的问题

本项目为企业内部资料提供统一的知识问答入口。员工上传标准文档后，系统解析文档、建立文本和向量索引，并根据用户权限检索资料回答问题。回答应尽量展示来源文件、页码和相关片段。

系统还支持在聊天中附带临时报告或图片，将其内容与知识库中的标准资料比较。聊天附件属于待核对材料，单独存放，不写入标准知识库。这个流程与知识库上传分离，目的是避免未经确认的报告内容成为检索依据。

### 1.2 从现有功能归纳出的核心需求

| 需求 | 系统提供的功能 |
| --- | --- |
| 按文档回答内部问题 | 文件解析、文本切片、Embedding、全文/向量/混合检索、模型生成和来源引用 |
| 管理标准资料 | 多文件上传、索引进度、公开/私有权限、所有者显示、重命名、删除和本地路径导入 |
| 核对新写报告 | 临时 PDF、DOCX 和图片识别，提取报告参数，检索标准资料，比较并生成结果 |
| 支持企业账号 | 注册、登录、管理员权限、会话所有权和知识文件访问控制 |
| 适配不同模型 | Qwen 兼容 API，聊天模型与 Embedding 模型分开配置，可添加聊天、嵌入和重排模型 |
| 降低使用门槛 | 中文界面、流式回答、可见上传状态、会话历史和检索设置 |

这些目标是根据界面、API、配置和对话整理出的需求视图，并非项目早期形成的正式 PRD。项目没有完整保存的需求变更单、逐项验收记录和发布日志。

## 2. 架构与模块职责

### 2.1 运行时结构

| 模块 | 代码位置 | 主要职责 |
| --- | --- | --- |
| React Web 客户端 | `frontend/src/` | 登录、聊天、会话、知识库、设置、帮助、附件状态和来源展示 |
| FastAPI 服务 | `libs/ktem/ktem/api/` | REST API、会话 Cookie、用户上下文、知识文件权限、聊天 SSE 和临时核验 |
| KTEM 应用层 | `libs/ktem/ktem/` | 应用生命周期、索引管理、用户偏好、推理配置和文件索引流程 |
| Kotaemon 组件层 | `libs/kotaemon/kotaemon/` | LLM/Embedding 适配器、Reader、Splitter、VectorRetrieval、Agent 与存储组件 |
| TheFlow 配置层 | `flowsettings.py` 与 TheFlow | 加载应用配置、模型池、存储路径及组件定义 |
| 关系数据层 | `libs/ktem/ktem/db/` | SQLModel/SQLAlchemy 数据表，默认连接 SQLite |
| 文件与检索存储 | `libs/ktem/ktem/components.py`、`FileIndex` | 原始文件、DocStore 文本节点、VectorStore 向量和节点关系 |

浏览器请求 `/api/v1/...`。FastAPI 的 `SessionMiddleware` 读取并验证 `kh_session` Cookie；`UserContextMiddleware` 根据 Cookie 中的 `user_id` 查询数据库用户；`current_user` 和 `require_admin` 在路由执行前做用户和管理员权限检查。会话接口另行校验会话归属，知识文件接口另行校验所有权或公开权限。

服务启动时 `lifespan()` 创建 KTEM `App`，初始化索引管理器并启动两个后台循环。一个每天检查数据保留期，另一个每五分钟清理临时核验目录。开发服务器由 Uvicorn 提供，React 构建产物由 FastAPI 根路由和静态文件路由提供。

### 2.2 主要业务数据流

```mermaid
flowchart LR
  U[员工浏览器] --> FE[React 页面]
  FE --> AUTH[FastAPI 用户与会话鉴权]
  AUTH --> CHAT[聊天路由与问题分流]
  CHAT -->|需要内部资料| RET[权限过滤后的检索器]
  RET --> VS[向量检索]
  RET --> DS[全文检索]
  VS --> EVID[候选证据]
  DS --> EVID
  EVID --> LLM[聊天模型生成]
  CHAT -->|日期或计算| TOOL[本地确定性工具]
  LLM --> SSE[SSE 流式回答]
  TOOL --> SSE
  SSE --> FE
  FE --> KB[知识库上传 API]
  KB --> INGEST[解析 切片 嵌入]
  INGEST --> STORE[原文件 DocStore VectorStore]
  FE --> REVIEW[临时核验 API]
  REVIEW --> MINERU[MinerU 图片识别]
  REVIEW --> RET
```

## 3. 知识库上传、索引与切片

### 3.1 上传接口和权限流程

知识库页面批量上传调用 `POST /api/v1/indexes/{index_id}/files/batch`。请求必须带 `X-Upload-Intent: knowledge-library`，这是用来隔离知识库上传与聊天临时核验的接口标记。后端校验登录用户、知识库编号、文件扩展名、单文件大小、单批最多 50 个文件及同批重名，然后将请求文件分块写入服务端临时目录。

接口返回批次任务 ID 后，由 `BackgroundTasks` 在后台逐个处理文件。前端轮询 `GET /api/v1/indexes/{index_id}/jobs/{job_id}` 读取总进度和各文件状态。任务对象保存在进程内 `_upload_jobs` 字典，不是数据库任务表。服务进程重启会丢失任务状态，但已经写入 SQL、DocStore、VectorStore 和 FileStorage 的索引数据不会仅因字典清空就消失。

单文件接口 `POST /api/v1/indexes/{index_id}/files` 同步接收并索引一个文件。当前 React 页面使用批量接口。两条路径均设置每个源文件的 `visibility`，值为 `private` 或 `public`。

### 3.2 从源文件到可检索节点

索引入口是 `IndexDocumentPipeline.stream()`。它对每个文件调用 `route()`，由扩展名和 `reader_mode` 选择 Reader，再构造 `IndexPipeline`。一次完整索引按以下顺序执行。

1. **重复检查**。按文件名和索引的私有配置检查已存在 Source。要求重建时删除旧 Source、DocStore 节点、VectorStore 向量和关系记录。
2. **保存原件**。计算文件内容 SHA-256，将原文件复制到 FileStorage 的哈希路径。SQL Source 行保存文件名、相对路径、大小、创建时间、用户 ID 和 note。每个文件的公开状态记录在 `note.visibility`。
3. **解析文件**。Reader 将文件变为 Kotaemon `Document` 列表。解析器应将页码、文件名、文件 ID、内容类型等写入 metadata，以便后续权限过滤、来源展示和页级定位。
4. **切分文本**。只有 `metadata.type == "text"` 的 Document 进入文本切片。表格、缩略图及其他非文本对象作为独立节点保留。PDF 文本块与页面缩略图通过 `thumbnail_doc_id` 关联。
5. **持久化文本节点**。切片和非文本节点写入 DocStore，并在 SQL Index 表建立 `relation_type="document"` 的 Source 到 node 关系。
6. **生成和写入向量**。向量批次调用 Embedding 模型，VectorStore 保存向量及 ID，SQL Index 表建立 `relation_type="vector"` 的关联。
7. **完成索引**。Source.note 记录 reader 和 token 数，接口返回成功。失败处理会查询部分 Source 并删除未完成记录和相关节点。

索引完成的判据不是“文件名出现在列表”。本项目的本地导入脚本还会检查 Source 存在、文本片段数量大于零、向量数量和文本片段数量一致，并可以对指定问题执行 top-k 检索。

### 3.3 Reader 与文件格式

代码中的默认 Reader 映射定义在 `libs/kotaemon/kotaemon/indices/ingests/files.py`。上传 API 的实际白名单取索引配置 `supported_file_types`，默认值是 `.pdf, .txt`。因此 Reader 支持范围与当前知识库页面允许上传的范围不是同一个配置。

| 格式 | 默认 Reader | 说明 |
| --- | --- | --- |
| PDF | `PDFThumbnailReader` | 提取页面文本并产生页面缩略图节点；可选择 Adobe、Azure Document Intelligence、Docling、PaddleOCR Structure、PaddleOCR-VL 等阅读模式。 |
| DOCX | `DocxReader` | 直接解析 Word 段落和表格。此实现规避过往 Windows Unstructured 解析 DOCX 时找不到 libmagic 的失败。 |
| DOC | `LegacyDocReader` | 旧式 Word reader，受安装组件影响，需在目标环境验证。 |
| XLSX | `PandasExcelReader` | 读取工作表并转为文档内容。 |
| XLS | `LegacyExcelReader` | 旧式 Excel reader。 |
| PPTX | `PptxReader` | 提取演示文稿内容。 |
| TXT、MD | `TxtReader` | 按文本读取。 |
| CSV | `UnstructuredReader` | 使用 Unstructured 自动检测和读取。 |
| HTML、MHTML | `HtmlReader`、`MhtmlReader` | 读取网页文本或网页归档。 |
| PNG、JPEG、TIFF、WebP、BMP、GIF、JP2 | `image_reader` | 配有 MinerU Token 时默认使用 MinerUReader，否则选择 OpenAIImageReader。PaddleOCR 模式会覆盖部分图像扩展名。 |
| ZIP | `ZipReader` | 在知识库文件索引管线中扫描归档内的受支持成员并解析，不把成员拆成独立 Source 文件记录。最多处理 500 个可识别成员，单成员上限 128 MB，总解压内容上限 512 MB。 |

临时核验是另一条业务流程。它只接收 PDF、DOCX、PNG、JPEG、WebP。图片核验固定使用 MinerUReader。知识库上传白名单、默认 Reader 表和临时核验白名单必须分别确认。

### 3.4 切片算法和参数

默认文件索引使用 `TokenSplitter`，其适配 LlamaIndex `TokenTextSplitter`。`route()` 传入的优先分隔符是空行 `\n\n`，备用分隔符依次为换行、句号和零宽空格。切分尽量沿段落和句子边界进行，目标长度仍按 token 计数；无法用分隔符满足长度时再拆开。

| 参数 | 实际默认 | 配置入口 | 作用 |
| --- | --- | --- | --- |
| `chunk_size` | 1024 tokens | FileIndex 管理配置；或 `FILE_INDEX_PIPELINE_SPLITTER_CHUNK_SIZE` | 每个文本节点的目标 token 数。管理配置为 0 时回退到开发配置，再回退到 1024。 |
| `chunk_overlap` | 256 tokens | FileIndex 管理配置；或 `FILE_INDEX_PIPELINE_SPLITTER_CHUNK_OVERLAP` | 相邻文本节点之间保留的重叠 token，减少边界处上下文断裂。0 代表沿同一回退路径取默认值。 |
| `separator` | `\n\n` | `IndexDocumentPipeline.route()` | 优先按段落空行切分。 |
| `backup_separators` | `\n`、`.`、零宽空格 | `IndexDocumentPipeline.route()` | 主分隔符不能形成目标长度片段时逐步尝试。 |
| tokenizer | `tiktoken.encoding_for_model("gpt-3.5-turbo")` | `libs/ktem/ktem/index/file/pipelines.py` 模块级变量 | 将内容换算成 token 长度。模块导入时即初始化，首次使用若需联网下载编码文件，可能导致启动阶段 TLS 错误。 |
| `chunk_batch_size` | 200 条 | `IndexPipeline.chunk_batch_size` 类字段 | 一次提交到向量化和 VectorStore 的节点条数，不是单个文本块的长度。DocStore 写入批次为它的 4 倍。 |

当前 React 用户偏好 API 没有暴露切片参数。切片长度要通过 FileIndex 索引配置或 `flowsettings.py` 开发设置调整，之后重新索引既有文件才会生成新片段。切片参数和用户侧检索 top-k 是两种不同设置。

**已知 Embedding 批量限制风险**。本项目历史日志中的 DashScope 错误明确指出单次 `input.contents` 不得超过 20 条。当前通用 IndexPipeline 的 `chunk_batch_size` 仍是 200，且当前源码未见按供应商限制自动调小的通用分批逻辑。21 个切片的 PDF 可能再次失败。应将实际 Embedding 请求批次限制在供应商允许数量，并以超过 20 个片段的文件验证后再称此问题已解决。

### 3.5 上传参数与可调整项全表

| 参数 | 所在位置 | 当前默认或边界 | 改动影响 |
| --- | --- | --- | --- |
| `supported_file_types` | FileIndex 管理配置 | `.pdf, .txt` | 控制上传 API 白名单。配置未开放的扩展名即使 Reader 存在也会被拒绝。 |
| `max_file_size` | FileIndex 管理配置 | 1000 MB；0 表示不限制 | 限制单文件接收体积。实际还受代理服务器和部署环境请求大小限制。 |
| `max_number_of_files` | FileIndex 管理配置 | 0 表示不限 | 配置说明为总文件数量限制。当前知识文件上传路由没有读取该字段进行总数校验；批量 API 另有每批最多 50 个文件的硬限制。 |
| `visibility` | 上传 API 参数 | private | 每份文件记录公开或私有权限。公开意味着其他已登录用户可以读取和检索，仍由权限过滤逻辑执行。 |
| `reader_mode` | 用户索引偏好 | default | 选择默认、Adobe、Azure DI、Docling、PaddleOCR Structure 或 PaddleOCR-VL 解析链路。服务是否可用取决于依赖和对应外部服务配置。 |
| `chunk_size`、`chunk_overlap` | 索引配置或开发配置 | 0 表示沿回退链取默认值 | 改变片段粒度和边界重叠，需要重建索引。 |
| `embedding` | 知识库索引配置 | 模型池默认值 | 用于生成写入向量库的向量。更换模型通常需要重建向量，确保库内和查询侧维度与语义空间一致。 |

本地导入脚本不走 HTTP 上传，但会按传入的本地路径、用户名、索引配置和权限直接执行同一个索引管线。它要求运行脚本的机器能访问正确数据库和数据目录。局域网生产部署中，应在服务器或挂载了同一持久卷的机器运行，不能把员工电脑路径当作服务器可访问路径。

## 4. 检索、回答和引用

### 4.1 用户问题如何进入检索

聊天入口为 `POST /api/v1/conversations/{conversation_id}/chat/advanced`，请求包含问题、模型、推理方式和过滤条件。服务先检查会话属于当前用户，加载会话 JSON 和用户 Settings，再校验模型与文件 ID 权限。

Simple 和 Complex 模式在主检索前调用 `_should_search_knowledge()`。所选聊天模型收到最近 3 轮上下文及当前问题，只需返回 `SEARCH` 或 `DIRECT`。涉及公司内部、产品参数、说明书或文件内容时应检索；常识、闲聊、写作请求可以直答。预判模型报错或输出无法识别时默认检索。ReAct 和 ReWOO 会构造 Retriever，之后由 Agent 选择是否调用 `SearchDoc`。日期、时间、明确算式和受支持的单位换算先走本地确定性规则，命中时不构造 RAG 流程。

```mermaid
flowchart TD
  Q[用户问题] --> D{本地日期 计算 单位规则命中}
  D -->|命中| T[本地函数返回结果]
  D -->|未命中| M{推理方式}
  M -->|Simple 或 Complex| C[模型预判 SEARCH 或 DIRECT]
  C -->|DIRECT| L[聊天模型直接回答]
  C -->|SEARCH| R[权限过滤后的知识库检索]
  M -->|ReAct 或 ReWOO| A[Agent 使用已注册工具判断是否检索]
  R --> E[组织检索证据]
  A --> E
  E --> L
  T --> SSE[SSE 流式回答与引用]
  L --> SSE
```

检索器遍历当前应用中的 FileIndex，只使用当前用户可访问来源。scope 为 all 时取全部可访问 Source ID；scope 为 select 时先验证每个 file_id 是否属于用户或为公开文档。临时报告核验可把检索范围进一步缩小为根据文件名/产品名匹配的标准文件，并附加一个只在当前请求中有效的 TemporaryAttachmentRetriever。

### 4.2 三种检索模式的代码行为

实现位置是 `VectorRetrieval.run()`。用户设置 schema 支持 `vector`、`text`、`hybrid`，默认值为 `hybrid`。

| 模式 | 实际查询 | 适用特点 |
| --- | --- | --- |
| vector | 将查询向量化，向 VectorStore 按向量相似度取候选，再从 DocStore 读取文字 | 更适合问法不同但语义接近的提问，效果依赖 Embedding 模型和索引向量一致。 |
| text | LanceDB DocStore 建立 FTS 索引，查询时以 `query_type="fts"` 搜索 `text` 字段，不生成查询向量 | 更依赖原文中的词、型号、缩写和精确参数文本。当前 reader 使用 Tantivy `en_stem` tokenizer，英语词干化配置需针对中文和产品编码做效果验证。 |
| hybrid | 并行查询向量库和 DocStore，随后按 Reciprocal Rank Fusion 合并排序 | 同时利用语义相似和词项命中，降低单一路径的偏差。当前融合按 `1/(60+rank)` 累加两个排序贡献。 |

在文档检索管线中，`do_extend=True` 会令首轮候选数量乘以 `first_round_top_k_mult=10`，之后融合/重排，再截取最终 `top_k`。用户 `num_retrieval` 默认 10，API 范围 1–50。混合模式两条查询分别在线程中执行。两条都报错且没有任何结果时才抛整体混合检索失败。

### 4.3 MMR、表格优先和重排

- **MMR**。在向量检索调用中设置 MMR 查询模式，代码阈值为 0.5，目标是在相关性与候选多样性之间折中。它不能凭空找回首轮候选集中完全没有的内容。对全文模式不产生语义多样化效果。
- **表格优先**。先检索常规候选，再用命中页面的文件名和页码补取同页表格节点，最多向底层查询 50 条。对于规格表、型号参数表有帮助。
- **模型重排**。首轮检索/融合后调用已选 reranker 调整候选顺序。支持池包括 Cohere、TEI 和 VoyageAI 等实现，但可用性取决于配置。`use_reranking` 默认 false 或由索引默认值决定。
- **LLM 相关性评分**。`use_llm_reranking` 配置会构造 `LLMTrulensScoring` 对检索结果评分，用途包括相关性展示。它与供应商 reranker 的排序管线不是同一个开关，会额外消耗聊天模型请求。
- **模型限制**。重排只重新排序已经召回的候选，不能修复错误的权限筛选、切片缺失、Embedding 不兼容或首轮召回不到。

### 4.4 证据进入提示词与前端

RAG 生成链把候选节点转换为文本、表格或图像证据格式，按 `max_context_length` 限制上下文，再发送给聊天模型。默认 QA 提示要求只依据上下文回答，资料没提及就明确说没找到，不应臆测。

回答管线可启用高亮引用、行内引用或关闭引用。服务端捕获检索阶段的结构化 evidence metadata，包括 source、file_id、page、excerpt 和 score，并通过 SSE 分别发出 `token`、`evidence`、`done` 事件。前端逐 token 追加回答，随后显示来源卡片。文档预览/下载由带权限校验的知识文件接口提供。

## 5. 推理与 Agent 框架

### 5.1 组件结构

KTEM 推理接口定义在 `ktem/reasoning/base.py`。每个 BaseReasoning 接收 message、conversation ID、history 和 retrievers，并实现 `get_info()`、`get_user_settings()`、`get_pipeline()` 及 `stream()`。应用把流程注册到 `reasonings` 字典，聊天 API 根据 `reasoning` 字段选择类并创建本轮 pipeline。

Simple/Complex 属于 RAG QA pipeline。ReAct 使用 Kotaemon `ReactAgent` 和 LangChain 风格工具接口。ReWOO 使用 `RewooAgent` 的 Planner、Worker、Solver 结构。底层不是一个“自由运行的通用 Agent 平台”，而是有限的推理流程与注册工具集合。

### 5.2 ReAct 调用过程

ReAct 提示包含可用工具的名称和 description。LLM 产生 Thought、Action、Action Input；框架查找对应工具对象，调用 `BaseTool.run()`，先由 Pydantic schema 验参，再执行 `_run_tool()`，结果作为 Observation 加回模型上下文。模型继续判断是否下一次调用，最多迭代次数由 `reasoning.options.ReAct.max_iterations` 控制，代码设置默认 5。最终答案经 Agent 输出，并以聊天 SSE 流式返回。中间步骤可生成 info 事件用于呈现。

### 5.3 ReWOO 调用过程

ReWOO 的 Planner 一次生成多个计划和证据任务，例如 `#Plan1`、`#E1: SearchDoc[...]`。解析器建立计划与证据映射和依赖关系图。没有依赖关系的同层任务通过 ThreadPoolExecutor 并行调用工具，有依赖的任务等待上一层结果。Worker 结果按 `#E1` 等变量写回 scratchpad，Solver 最后根据原问题和 evidence 汇总答案。代码使用 `DEFAULT_AGENT_STEPS=4` 将总 context 预算折算给 Agent 每步。

### 5.4 工具清单与边界

`BaseTool` 定义 name、description、Pydantic 参数 schema、错误处理策略和 `_run_tool()`。LLM 只输出动作指令，Python registry 负责将名称映射到已加载的可信函数对象。Agent 不能因为用户在自然语言中要求，就直接执行未注册任意代码。

| 工具 | 功能和实现 | 当前边界 |
| --- | --- | --- |
| `CurrentTime` | 返回 Asia/Shanghai 当前时间、日期和星期，工具可接受 IANA 时区。日期差与已标注日期星期计算也有静态方法。 | 当前日期/时间问题优先由 `resolve_utility_query()` 规则直接调用，避免等待 Agent 选择。 |
| `Calculator` | Python AST 安全解析，仅允许数值、括号、加减乘除、幂和取模。识别到等式时尝试复用参数比较；单位换算覆盖质量、长度、体积、压力的一组常用单位。 | 非数学表达式、任意 Python 表达式不执行。单位表有限，不能覆盖所有单位、公差和领域量纲。 |
| `SpecificationLookup` | 以型号与参数 query 调用当前会话 retriever，最多取 5 条结果并附来源、页码、片段。 | 要求已构造且权限正确的 retriever。 |
| `SearchDoc` | ReAct/ReWOO 中的 DocSearchTool，汇总检索段落、表格和图片说明。 | 可搜索范围由当前用户可访问文件及筛选项决定。 |
| `Google` | 调用 googlesearch-python 获取公开搜索结果摘要。 | 需求中曾要求暂停联网搜索开发。代码中有工具实现不代表其作为默认能力上线或完成数据外发审查。 |
| `Wikipedia` | 调用 wikipedia 包搜索百科页面。 | 需安装依赖并能访问互联网。 |
| `LLM` | 把输入再交给已选聊天模型。 | `LLMTool.dummy_mode` 默认 true，默认行为返回占位结果，不应当作现成有效工具宣传。 |
| MCP | 从 MCPManager 载入 MCP 配置，发现 server tools 并封装成 BaseTool；代码支持 stdio/SSE 传输。 | 当前 API 路由列表不含 MCP server 管理 CRUD，部署 UI 未必能配置 MCP。 |
| `WebPageRead` | ReAct/ReWOO 设置选项代码中存在名称。 | `TOOL_REGISTRY` 中没有该工具实例，选择后可能创建 Agent 时 KeyError；这是需要修复的注册不一致。 |

`CurrentTime`、`Calculator`、`SpecificationLookup` 会在 ReAct/ReWOO 本轮强制追加到启用工具清单。其余工具由配置清单决定。自定义工具流程是建立 BaseTool 子类、登记 registry、暴露配置选择或由后端注入、绑定当前 retriever/模型、实现参数校验和权限约束。

## 6. 模型与环境配置

### 6.1 模型类型与调用位置

| 模型 | 用途 | 绑定方式 |
| --- | --- | --- |
| 聊天模型 | 检索路由判断、参数抽取、答案生成、ReAct 决策或 ReWOO 计划/总结 | `QWEN_CHAT_MODEL` 等环境配置，或管理员通过 `/api/v1/models` 新增；会话偏好选用。 |
| Embedding 模型 | 索引时将文本片段转成向量，查询时将问题转成同一向量空间 | 与聊天模型分开配置。`.env.example` 的 Qwen 样例为 `text-embedding-v3`。 |
| 重排模型 | 对初次召回候选再次评分和排序 | 配置 Cohere、TEI、VoyageAI 等模型池中的可用实例，并打开 use_reranking。 |
| MinerU VLM | 图片/文档临时核验 OCR，知识库图像解析默认 reader 也可根据 token 使用 MinerU | `MINERU_TOKEN`、`MINERU_BASE_URL`、`MINERU_MODEL_VERSION`、`MINERU_LANGUAGE`、`MINERU_TIMEOUT`。 |

Qwen 使用 OpenAI 兼容 SDK adapter。这表示传输接口按 OpenAI 风格请求，不表示聊天与向量服务必须使用同一个模型。现有配置允许分开设置 API Key、Base URL、聊天 model 和 embedding model。新增模型配置把模型规格存入模型数据库表；不要将真实 API Key 写入项目报告或 Git。

### 6.2 `.env.example` 中与项目直接相关的配置

```dotenv
QWEN_API_BASE=https://dashscope.aliyuncs.com/compatible-mode/v1
QWEN_API_KEY=<本机密钥>
QWEN_CHAT_MODEL=qwen-plus
QWEN_EMBEDDING_MODEL=text-embedding-v3

MINERU_TOKEN=<本机密钥>
MINERU_BASE_URL=https://mineru.net
MINERU_MODEL_VERSION=vlm
MINERU_LANGUAGE=ch
MINERU_TIMEOUT=600

KH_API_HOST=0.0.0.0
KH_API_PORT=8000
KH_COOKIE_SECURE=false
KH_API_APP_DATA_PATH=E:/kotaemon-data/react
KH_DATABASE_URL=sqlite:///...
KH_FILESTORAGE_PATH=...
KH_DOCSTORE_PATH=...
KH_VECTORSTORE_PATH=...
```

代码中 Qwen LLM 使用 `ChatOpenAI` adapter，Embedding 使用 `OpenAIEmbeddings` adapter。若模型服务对单次 Embedding 数量或 token 数有限制，需要在 Embedding 调用批次中体现该限制。目前通用索引批次默认值为 200，没有发现根据 Qwen 20 条上限自动切批的逻辑。

### 6.3 MinerU 图片识别为什么可能耗时

临时核验图片走远程 MinerU API，而非本机 Tesseract/PaddleOCR。`MinerUReader.load_data()` 先申请批量上传地址，再向对象存储 PUT 图片，随后每 3 秒查询批次结果，直至 done/failed 或超过 `MINERU_TIMEOUT`，之后下载 ZIP、读取 `full.md`。默认 `MINERU_MODEL_VERSION=vlm`、语言 `ch`、超时 600 秒。

OCR 后流程仍要由聊天模型抽参数、检索知识库、提取标准值、比较结果、可选批注 PDF/DOCX 和生成摘要。因此界面显示“识别图片文字”期间可能包含远程排队和 VLM 解析，并非纯粹图像上传。对话中已要求显示 MinerU 阶段和页数进度，源码为 reader 暴露进度 callback。

## 7. 临时报告参数核验

### 7.1 为什么附件不进入知识库

聊天加号调用 `POST /api/v1/reviews`，知识库界面调用 `/api/v1/indexes/.../files`。Review API 只接收并校验文件、创建临时 job，再用 FastAPI BackgroundTasks 调用 `run_review()`。它不调用 `IndexDocumentPipeline`，也不创建 Source/Index 记录。聊天发送时将 `review_id` 传给 Chat API，聊天服务恢复该用户的临时 job 和已抽取文本片段，并临时附加 TemporaryAttachmentRetriever。

### 7.2 核验算法

1. PDF 使用 PyMuPDF 按页提取文本；DOCX 提取段落和表格单元；图像经 MinerU 得到 Markdown 并按行分组。
2. 聊天模型逐批识别可能的技术参数，保存参数名、报告值、型号上下文、原文短引和原文所在片段 ID。当前每批 4 个片段，每段输入最多 1800 字符。
3. 根据报告文件名和 OCR/正文内容匹配标准文件名称。选出的标准文件仍须属于用户可访问集合。无匹配时退回所选/可访问范围进行检索。
4. 每项参数使用型号、参数名和报告值形成检索词。向检索器取 top_k 5。标准证据提取每参数最多 3 段，每段最多 1400 字符。
5. 模型比较报告值和知识库依据，分类为不一致、匹配、依据冲突、未找到依据或无法确认。证据不充分时不应判定错误。
6. 可标注 PDF/DOCX 时生成带批注副本。图片只在前端显示差异和 OCR 行位置，不尝试修改加密原图。

### 7.3 任务和文件生命周期

单文件上限 50 MB；PDF 最多 300 页；DOCX 解压内容最多 300 MB。Review job 归当前用户所有，临时文件和结果最长保留 2 小时。文件存放在操作系统临时目录前缀 `ktem-review-*`，任务状态放在 Python 进程内存。服务重启可能导致尚未过期的 job 状态无法恢复。临时附件上传完成并发送后，消息元数据仅保存 `review_id`、文件名和图像标志；前端用受登录保护的缩略图接口恢复图片预览。

## 8. 数据模型、目录和保留策略

### 8.1 默认路径

`api_app.py` 将 `KH_APP_DATA_PATH` 设为 `KH_API_APP_DATA_PATH`，默认项目目录 `ktem_app_data/react`。`flowsettings.py` 用该根目录产生默认配置。示意结构如下。

```text
ktem_app_data/react/
  user_data/
    sql.db
    files/index_<id>/<sha256>
    docstore/
    vectorstore/
  flow_tmp/
  markdown_cache_dir/
  chunks_cache_dir/
  zip_cache_dir/
  huggingface/
```

| 数据类别 | 保存内容 | 默认持久化位置 |
| --- | --- | --- |
| 用户、会话、设置、账号恢复 | User、Conversation、Settings、AccountRecovery 等 SQL 表 | `user_data/sql.db` |
| 原始知识文件 | 按内容 SHA-256 命名的源文件 | `user_data/files/index_<id>/` |
| 文本片段 | Reader 输出及切片节点，含来源 metadata | LanceDB DocStore，默认 `user_data/docstore/` |
| 向量 | Embedding 数组和节点 ID | Chroma VectorStore，默认 `user_data/vectorstore/` |
| Source/Index 关联 | 源文件到 DocStore/VectorStore 节点关系，visibility note | `sql.db` 对应动态索引表 |
| 用户偏好 | 模型、推理方式、语言、检索开关、上下文轮数等 JSON | `Settings.setting` |
| 模型配置 | 模型规格 JSON，可能包括 API Key、Base URL 和模型 ID | LLM/Embedding/Reranking 对应 SQL 模型表 |
| 临时附件 | 临时图片/文档、摘要和标注结果 | 系统临时目录，最长 2 小时 |
| 临时任务进度 | 上传/索引/核验进度和状态 | 进程内字典 `_upload_jobs`、`review_jobs` |

环境变量可分别覆盖数据根目录、关系数据库、文件目录、文档库和向量库路径。`.env.example` 给出 `E:/kotaemon-data/react` 的配置示例，但本报告没有读取实际 `.env`，不能断言运行主机已使用该路径。

### 8.2 公私权限与文件失效

文件目录中的原件、SQL Source 元数据、DocStore 节点和 VectorStore 向量相互独立。只要文本节点和向量仍存在，检索可能继续成功；原始文件丢失后，下载/预览会失败。因此数据库仍在、向量仍能问答，并不证明原文件完整。备份恢复要覆盖 SQL、原文件目录、DocStore 和 VectorStore，并测试同一文件 ID 的关联可恢复。

### 8.3 用户、会话和长期记忆

Conversation.data_source JSON 保存消息对、retrieval_messages、message_attachments、所选文件和 agent state。Settings.setting JSON 保存 `react.preferences` 用户偏好。Simple/Complex 回答链默认纳入最近 5 轮历史，检索路由模型单独查看最近 3 轮。ReAct/ReWOO 的 pipeline 接收 history，但目前调用底层 Agent 时使用本轮问题作为 instruction，没有将完整历史自动注入 Planner/Executor。

所以系统实现的是可持久化的多轮会话历史和每用户偏好，不是把对话自动总结并跨新会话检索的语义长期记忆。也没有发现后台自动上下文摘要压缩服务。证据 token 长度由 `max_context_length` 限制；简单 Agent 把该值按 4 步预算折分。完整历史留在数据库中，不意味着每次都全部发给模型。

### 8.4 数据清理

管理员可设置 retention_days，0 表示不按保留期自动删除。大于 0 时，后台每天按会话更新时间和 Source 创建时间删除过期会话和知识文件索引关系，随后删除源文件。临时核验任务另按 2 小时 TTL 清理，每五分钟检查一次。上传批次 job 状态保存在进程内存，没有独立持久队列。

## 9. 前端、API 和数据契约

### 9.1 前端页面

`frontend/src/main.jsx` 是主要 React 单页应用，`style.css` 定义布局与响应式样式，Markdown 组件负责公式和 Markdown 回答渲染。页面包括登录/注册、问答、知识库、设置和帮助。客户端通过 JSON REST 调用普通 API，通过 XHR 显示文件传输进度，通过 Fetch ReadableStream 读取 SSE 聊天事件。

### 9.2 API 目录

| 路由组 | 主要接口 | 用途 |
| --- | --- | --- |
| `/auth` | `/me`、`/login`、`/register`、`/logout`、`/password`、`/users` | 账号会话、注册、改密和管理员用户管理。源码还包含 SMTP 邮箱验证与重置接口，部署和 UI 暴露情况需单独核对。 |
| `/conversations` | CRUD、`/{id}/chat`、`/{id}/chat/advanced` | 会话管理、SSE 问答、检索证据保存。 |
| `/indexes` | index list、files、batch upload、jobs、download、rename、visibility、delete | 知识库文件管理、权限和索引进度。 |
| `/reviews` | POST、job status、thumbnail、original、annotated | 临时文件上传、核验状态、图片预览和批注文件。 |
| `/models` | GET/POST | 查询模型池、管理员新增聊天/Embedding/重排模型。 |
| `/preferences` | GET/PUT | 读取并保存用户检索、推理、模型及引用偏好。 |
| `/admin/settings` | GET/PUT | 管理员设置数据保留天数。 |

## 10. 运行与维护命令

### 10.1 环境和服务

仓库使用 uv workspace 和 `uv.lock`，Python 要求 3.10 及以上。前端位于 `frontend`，依赖由 npm lockfile 管理，生产构建命令为 `npm.cmd run build`。

```powershell
Set-Location E:\SVN\kotaemon-main
uv python install 3.10
uv sync --frozen --python 3.10
.\scripts\start_new.ps1
```

启动脚本会构建前端，然后启动 `api_app.py`。默认监听 `0.0.0.0:8000`，启动成功时打印本机和局域网地址。可通过 `$env:KH_API_PORT='8001'` 改端口，但应先确认端口未被占用。实际模型 Key 放在本机 `.env`，不可提交 Git。

### 10.2 服务器本地导入文件并检索验证

```powershell
Set-Location E:\SVN\kotaemon-main
.\.venv\Scripts\python.exe -Xutf8 scripts\local_index.py `
  --file "E:\资料\设备说明.pdf" `
  --username "user1" `
  --visibility private `
  --query "设备的额定压力是多少？"
```

| 参数 | 用法 |
| --- | --- |
| `--file` | 要纳入知识库的本地文件完整路径，必填。 |
| `--username` | 已创建的系统用户名，必填，脚本据此决定文件所有者和设置。 |
| `--visibility` | `private` 或 `public`，默认 private。 |
| `--query` | 索引后立即对该文件执行一次检索验证，可重复指定。省略则不运行 query。 |
| `--index` | 显式选择知识库 ID，不传则选择主 FileIndex。 |
| `--reindex` | 覆盖当前用户同名文件并重新建立索引。 |
| `--top-k` | 每个验证 query 输出片段数，默认 5。 |

该脚本必须连接正确的 SQL 和 FileStorage/DocStore/VectorStore。多用户服务器环境应由服务器或连接到同一持久卷的管理终端运行，不能把员工电脑本地目录误认为服务器共享路径。

## 11. 开发过程问题、解决情况与未闭环风险

| 问题 | 原因和已知处理 | 当前代码核对结果 |
| --- | --- | --- |
| Windows uv/pip 安装失败 | llama-cpp-python 等需要本机编译工具；wikipedia、umap-learn、pypika 等旧源码包触发构建。uv 缓存元数据有 UTF-8 异常；pip 临时目录跨盘移动触发 WinError 17。对话中尝试跳过问题包、重建 pip/setuptools 元数据、逐项安装并切换 Windows 临时目录。 | 属于构建环境与旧依赖兼容问题。完成安装要用目标 Python 检查包实际状态。 |
| DOCX 报 libmagic 缺失 | Unstructured 在 Windows 找不到系统 libmagic。 | knowledge 默认 extractor 已使用专用 DocxReader；用户日志验证 word3.docx 成功建立 2 个文本节点和 2 个向量。 |
| Qwen Embedding 超过 20 条 | DashScope API 明确拒绝一次超过 20 个 input contents，失败文件有 21 个切片。 | 通用管线仍按默认 200 条分批，缺少 provider-aware batching，是当前可复现风险，不能标为已修复。 |
| 启动时 tiktoken SSL 错误 | `pipelines.py` 模块导入阶段调用 `encoding_for_model("gpt-3.5-turbo")`，缓存缺失会请求 OpenAI blob 下载编码文件。 | 用户曾遇到 TLS EOF。当前源码仍在导入阶段初始化，因此离线/受限网络存在风险。 |
| 图片核验慢 | MinerU 是远程上传与异步 VLM 解析，轮询间隔 3 秒，超时默认 600 秒。识别后还会抽参数、查询知识库和调用聊天模型。 | 前端/后端已加入 MinerU 阶段进度 callback，但总时间仍由云端服务和后续推理决定。 |
| 核验检索到其他产品文件 | 共享范围太宽时，不同产品说明可能同时进入候选。 | 当前代码按报告身份与 Source 文件名匹配产品候选，并在可匹配时收窄知识文件 ID。匹配不到会使用原先用户选定范围，因此人工选择正确标准文件仍重要。 |
| 旧文件可检索但下载报找不到 | 原文件、Source 行、DocStore 和 VectorStore 分开保存。 | 源文件丢失不一定删除数据库中的向量/片段，导致回答还可检索但原文件链接失效。需要一致备份和恢复校验。 |
| 端口 8001 冲突 | 已有进程监听 8001。 | 应关闭占用进程或使用空闲端口，修改 `KH_API_PORT` 不会释放原端口。 |
| WebPageRead 选项未注册 | ReAct/ReWOO 的工具选项曾包含 WebPageRead。 | 当前 `TOOL_REGISTRY` 没有该名字，选用时可能创建 pipeline 失败。应隐藏选项或实现并注册。 |
| ReAct/ReWOO 的对话上下文 | API 有完整会话 history，但 agent pipeline 调用底层 Agent 时传入当轮问题。 | 不能描述为 Agent 已自动继承完整历史对话；Simple/Complex 与 Agent 的上下文行为不同。 |
| 密码存储安全 | 登录模块以 SHA-256 摘要比较密码，未加盐。 | 这是源码现状；正式公司部署需升级为专用密码哈希方案并平滑迁移。 |

## 12. 容量、持久化与部署评审重点

几百名用户、数百至数千份文件时，必须将 `KH_API_APP_DATA_PATH`、数据库和原文/DocStore/VectorStore 放在持久磁盘，不能依赖临时目录或开发者电脑。SQLite 适合单服务验证，但多人并发和生产数据库需要根据锁竞争、备份恢复和部署拓扑评估 PostgreSQL 等外部数据库配置。即使关系库切换 PostgreSQL，文件和向量存储仍须单独配置并纳入备份。

备份应在停止写入或采用一致性快照的情况下协调 SQL 与文件/索引存储，保留相同 index ID、Source ID 和 node ID。恢复演练至少验证用户登录、文件列表、权限、原件下载、DocStore 片段取回、向量检索和引用文件定位。仅拷贝 `.db`、仅拷贝原文件或仅拷贝向量目录都不能完整恢复知识库。

并发规模还受外部 LLM/Embedding RPM/TPM 限流、MinerU 配额、单批 embedding 限制、CPU/内存、向量存储锁与本地磁盘空间影响。当前上传和核验 job 状态在进程内存，多个 Uvicorn worker 不共享这些字典。多 worker 或服务重启恢复任务前，应将异步任务状态迁移到共享数据库/队列，或保证单进程部署并接受状态不可恢复。

## 13. 尚缺失的项目过程记录

项目已实现功能可以根据代码恢复，需求形成过程和逐次修复证据不完整。当前 Git 可见的提交为 2026-12-07“首次本地备份”、2026-12-10“知识库备份与检索修复”、2026-12-11“知识问答界面与文档索引”、2026-12-14“文档核验与助手工具”。提交消息不包含完整需求、方案比较、验收结果和故障复盘。

要让后续开发报告能够准确回答“谁提出了什么、为何选择该方案、如何验收”，每个功能应至少记录需求编号、验收标准、关键实现文件、模型/第三方服务、配置变化、测试命令与结果、已知限制和对应提交号。当前报告把对话历史与代码核实结果分开说明，未把无法验证的时间线补写成事实。

## 附录 A：主要代码定位

| 模块 | 代码位置 |
| --- | --- |
| FastAPI 启动、Cookie 和路由注册 | `api_app.py`；`libs/ktem/ktem/api/app.py`；`middleware.py`；`dependencies.py` |
| React 页面与 SSE 消费 | `frontend/src/main.jsx`；`frontend/src/style.css` |
| Qwen 模型和数据目录 | `flowsettings.py`；`.env.example`；`libs/ktem/ktem/components.py` |
| 文件白名单和索引生命周期 | `libs/ktem/ktem/index/file/index.py`；`pipelines.py`；`base.py` |
| 默认 Reader 和 ZIP | `libs/kotaemon/kotaemon/indices/ingests/files.py`；`libs/kotaemon/kotaemon/loaders/zip_loader.py` |
| TokenSplitter | `libs/kotaemon/kotaemon/indices/splitters/__init__.py` |
| 向量、全文、混合检索 | `libs/ktem/ktem/index/file/pipelines.py`；`libs/kotaemon/kotaemon/indices/vectorindex.py` |
| RAG 答案与引用 | `libs/ktem/ktem/reasoning/simple.py`；`libs/kotaemon/kotaemon/indices/qa/citation_qa.py` |
| 路由、会话和工具注入 | `libs/ktem/ktem/api/services/chat.py` |
| Agent 工具实现与基类 | `libs/kotaemon/kotaemon/agents/tools/base.py`；`assistant_tools.py`；`libs/ktem/ktem/reasoning/react.py`；`rewoo.py` |
| 临时核验与 MinerU | `libs/ktem/ktem/api/services/document_review.py`；`libs/ktem/ktem/api/routers/reviews.py`；`libs/kotaemon/kotaemon/loaders/mineru_reader.py` |
| 数据表和路径 | `libs/ktem/ktem/db/base_models.py`；`db/engine.py`；`flowsettings.py` |
| 本地文件索引 | `scripts/local_index.py` |
