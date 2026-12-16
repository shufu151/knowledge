# 康尚知识问答助手
## 全栈与 Agent 技术面试手册

**面试目标** 清楚说明我如何从业务问题出发，设计并实现企业知识问答系统，以及如何解释 RAG、Agent、工具调用、数据权限、模型服务和工程风险。  
**适用场景** 简历项目介绍、后端/AI 应用/Agent 岗位面试、项目深挖与系统设计。  
**整理日期** 2026 年 12 月 14 日。

> 本手册采用项目负责人第一人称的讲述方式，不把项目介绍成简单拼装页面。代码事实、技术判断和仍需补强的实现会分开。涉及准确率、吞吐量、用户规模和成本的地方不编造数据，面试前应以自己实际做过的验证结果补充。

## 一、简历与开场介绍

### 1.1 简历项目名称

**康尚知识问答助手——企业知识库 RAG 与 Agent 参数核验平台**

### 1.2 简历项目描述

以下内容可作为简历初稿。职责范围请按自己的真实贡献调整。

> 面向企业设备说明书、产品规格和技术报告，设计并开发全栈知识问答系统。前端采用 React/Vite，后端采用 FastAPI，支持用户会话、知识文件权限管理、流式问答、来源引用和模型配置。
>
> 设计文档入库流水线，完成多格式解析、TokenSplitter 切片、Qwen Embedding 向量化、LanceDB 全文索引与 Chroma 向量存储；实现向量、全文和混合检索，并使用 Reciprocal Rank Fusion 合并候选，支持 MMR、表格补取和可选重排。
>
> 设计 ReAct 与 ReWOO 两类 Agent 流程及 BaseTool 工具注册机制，实现日期时间、计算和单位换算、规格查询、文档检索等工具；按问题类型决定是否需要知识库检索，避免所有问题都进入 RAG。
>
> 实现临时报告核验流程，将对话附件与标准知识库隔离，使用 PyMuPDF、python-docx 和 MinerU 解析 PDF、DOCX 与图片，抽取技术参数并检索标准依据，输出差异状态、来源和可标注副本。

### 1.3 30 秒项目介绍

我做的是一个企业内部知识问答和报告参数核验平台。员工把标准资料放进知识库后，系统会解析文档、按 token 切片、建立全文和向量索引。提问时先判断是否需要企业知识，再按用户权限执行混合检索，由模型基于证据回答并返回引用。对于刚写的报告或图片，我把它作为临时附件单独处理，识别其中参数后只检索知识库中的标准资料进行对照，不会把待核对文件写进知识库。Agent 方面支持 ReAct 和 ReWOO，并通过白名单工具注册机制控制模型能调用哪些能力。

### 1.4 2 分钟项目介绍

项目面向企业产品说明书和技术参数资料，主要解决三个问题。第一，员工需要从大量分散文档中快速找依据。第二，问答结果必须能定位到文件和页码。第三，新写的报告可能把型号、尺寸或其他参数写错，需要拿它与标准资料比较，同时避免报告自身污染知识库。

我把系统拆成 React 前端、FastAPI API、Python RAG/Agent 服务和多类持久化存储。知识库上传后先保存原件和 Source 元数据，再由 Reader 根据扩展名解析，TokenSplitter 将文本切片，文本节点写入 DocStore，Embedding 向量写入 VectorStore，SQL Index 记录来源与节点之间的关系。查询时既可以做向量检索，也可以做全文检索，默认混合检索并以 RRF 合并结果。可选 MMR、同页表格补取和 reranker。答案通过 SSE 流式返回，引用信息独立返回。

我还区分了 RAG 和 Agent 的职责。普通产品问答先由模型判断是否要检索内部资料；日期、简单运算有本地确定性工具路径；ReAct 适合边观察边选工具，ReWOO 适合先规划后并行执行独立任务。报告核验是受控流程，不交给 Agent 自由改写文档。它将临时 PDF、DOCX、图片解析成参数，按用户权限查知识库证据，再输出匹配、不一致、依据冲突或无法确认。

## 二、项目需求如何转化成技术方案

| 业务问题 | 设计要求 | 系统实现 |
| --- | --- | --- |
| 文档散落，员工不知道去哪找答案 | 上传、解析、索引并允许按自然语言提问 | FileIndex、Reader、TokenSplitter、Embedding、DocStore、VectorStore 与 Retriever |
| 型号或参数要求精确 | 同时支持语义近似和原词匹配 | vector、text、hybrid 三种检索；默认向量与全文并行后融合 |
| 答案要可核查 | 返回来源、页码、相关片段，不支持时说明未找到 | 检索 metadata、citation pipeline、SSE evidence 事件与前端来源卡片 |
| 不同员工资料权限不同 | 后端不能只依赖 UI 隐藏文件 | SessionMiddleware、UserContextMiddleware、Source owner/visibility 和每次检索的 file_id 范围验证 |
| 待核对报告不一定正确 | 临时附件不能成为知识库标准依据 | 独立 `/reviews` 任务目录和 TemporaryAttachmentRetriever，不写 Source/Index 表 |
| 业务问题类型不同 | 不应所有问题都调用检索或复杂 Agent | 日期/计算本地直答、SEARCH/DIRECT 路由、Simple/Complex/ReAct/ReWOO |
| 模型服务会变化 | 聊天、Embedding、重排可以独立选择 | model manager、OpenAI-compatible adapters、环境配置和用户偏好 |

## 三、系统架构与请求链

### 3.1 架构分层

```mermaid
flowchart TB
  subgraph Browser[员工浏览器]
    React[React 页面与会话状态]
    Upload[XHR 上传进度]
    Stream[Fetch ReadableStream 消费 SSE]
  end
  subgraph Service[FastAPI 服务]
    Cookie[SessionMiddleware]
    Identity[UserContextMiddleware]
    Access[current_user / require_admin]
    API[认证 知识库 会话 模型 核验 API]
    Router[问题分类与推理调度]
  end
  subgraph AI[知识问答处理层]
    Reader[Reader 文档解析]
    Splitter[TokenSplitter]
    Retriever[VectorRetrieval]
    Simple[Simple / Complex QA]
    Agent[ReAct / ReWOO]
    Registry[BaseTool Registry]
  end
  subgraph Data[数据与模型]
    SQL[(SQLModel / SQLite)]
    FileStore[(原始文件 FileStorage)]
    DocStore[(LanceDB DocStore + FTS)]
    VectorStore[(Chroma VectorStore)]
    Qwen[Qwen Chat / Embedding API]
    MinerU[MinerU VLM API]
  end
  React --> Cookie --> Identity --> Access --> API --> Router
  Upload --> API
  Router --> Retriever --> DocStore
  Retriever --> VectorStore
  Router --> Simple --> Qwen
  Router --> Agent --> Registry
  Agent --> Qwen
  API --> SQL
  Reader --> Splitter --> DocStore
  Splitter --> Qwen
  Splitter --> VectorStore
  Reader --> FileStore
  Reader --> MinerU
  Router --> Stream --> React
```

### 3.2 核心请求链

1. React 读取问题、所选聊天模型、推理模式、文件范围和检索参数。
2. 浏览器向 `POST /api/v1/conversations/{conversation_id}/chat/advanced` 提交 JSON。发送临时附件时附上 `review_id`。
3. 后端验证签名 Cookie，加载用户，检查会话所有者、模型 ID 和所选文件权限。
4. 问题调度器尝试本地确定性工具，再按推理模式判断直接回答、RAG 检索或 Agent 工具调用。
5. RAG Retriever 只接收已通过权限校验的 Source IDs。Agent 的 SearchDoc/SpecificationLookup 工具绑定同一个权限范围内的 Retriever。
6. 聊天模型的增量文本作为 SSE `token` 事件返回；结构化来源作为 `evidence` 返回；最终 `done` 事件表示处理完成。
7. 服务保存对话消息、引用、选中文件与 Agent state 到 Conversation.data_source JSON。

FastAPI 同源提供构建后的 React 页面和 `/api/v1`，生产部署中浏览器请求同一 origin，减少局域网环境下跨域 Cookie 配置问题。前端用 XHR 跟踪文件上传字节进度，用 Fetch ReadableStream 读取 POST 请求的 SSE 响应。

## 四、知识库数据工程：解析、切片、向量和检索

### 4.1 文件上传接口和处理状态

当前 React 知识库页调用 `POST /api/v1/indexes/{index_id}/files/batch`，请求头带 `X-Upload-Intent: knowledge-library`。后端先验证用户、文件白名单、大小限制、批次最多 50 个文件和同批重名，将接收数据暂存到临时目录后，通过 FastAPI BackgroundTasks 逐个索引。

上传返回 batch ID，前端轮询 `GET /api/v1/indexes/{index_id}/jobs/{job_id}` 展示总进度和逐文件状态。这个 job 字典位于服务进程内存，服务重启后上传进度状态会丢失。索引数据本身则写入数据库和持久目录，两者生命周期不同。

聊天附件走 `POST /api/v1/reviews`，与知识库接口分开。知识库批量接口还要求 intent header，避免旧客户端从错误入口写标准知识库。前端分开显示知识库文件和右侧临时核验文件。

### 4.2 从上传文件到可检索节点

```mermaid
sequenceDiagram
  participant UI as React 知识库页
  participant API as Knowledge API
  participant Pipeline as IndexDocumentPipeline
  participant Reader as Reader + TokenSplitter
  participant SQL as Source / Index SQL 表
  participant DS as DocStore
  participant Emb as Embedding 模型
  participant VS as VectorStore
  UI->>API: 多文件 + 权限 + knowledge-library 意图
  API->>API: 校验用户/类型/大小/批次
  API-->>UI: batch_id
  API->>Pipeline: 后台逐文件索引
  Pipeline->>SQL: 写 Source 并关联哈希原件路径
  Pipeline->>Reader: 按文件扩展名选择 Reader
  Reader->>Reader: 文本/表格/缩略图解析及切片
  Reader->>DS: 写文本节点与非文本节点
  Reader->>SQL: 写 document 关系
  Reader->>Emb: 批量向量化
  Emb->>VS: 写向量
  VS->>SQL: 写 vector 关系
  API-->>UI: 轮询逐文件状态
```

#### 数据对象关系

- **Source**，文件 ID、原始文件名、SHA-256 相对路径、大小、用户、创建时间和 note。单文件权限写在 `note.visibility`。
- **Document node**，Reader 或 Splitter 输出的文字/表格/缩略图节点，带 `file_name`、`file_id`、页码、type 等 metadata。
- **Vector node**，Embedding 对应的向量及相同节点 ID。
- **Index relation**，SQL Index 表用 `source_id`、`target_id`、`relation_type` 记录 Source 到 document/vector 节点映射。

文件列表出现 Source 不足以证明完整可检索。索引完整性至少要确认 Source 存在、文档节点大于零、对应向量数完整、两个存储可访问，并用指定问题实际检索测试。

### 4.3 Reader 与格式能力

上传白名单是索引配置 `supported_file_types`，默认 `.pdf, .txt`。Reader 实现表则定义系统具备哪些解析路线。二者不可混淆。

| 文件 | Reader | 能力和限制 |
| --- | --- | --- |
| PDF | PDFThumbnailReader | 提取文本、页码并生成页面缩略图。可切换 Adobe、Azure DI、Docling、PaddleOCR Structure、PaddleOCR-VL。 |
| DOCX | DocxReader | 读取 Word 段落和表格。绕开 Unstructured 对 Windows libmagic 的依赖。 |
| DOC / XLS | LegacyDocReader / LegacyExcelReader | 旧格式读取器，运行环境依赖需要实际验证。 |
| XLSX | PandasExcelReader | 读工作表并转换内容。 |
| PPTX | PptxReader | 解析演示文稿文字。 |
| TXT / MD | TxtReader | 纯文本读取。 |
| CSV | UnstructuredReader | 由 Unstructured 检测并读取。 |
| HTML / MHTML | HtmlReader / MhtmlReader | 网页内容和归档解析。 |
| 图片 | MinerUReader 或 OpenAIImageReader | 默认分支取决于 `MINERU_TOKEN`；PaddleOCR 阅读模式可覆盖一部分扩展名。 |
| ZIP | ZipReader | 知识库索引时扫描内部支持格式并解析到同一个 ZIP Source，不将成员另建成 Source。上限 500 成员、单成员 128 MB、总解压量 512 MB。 |

临时报告核验另外限制为 PDF、DOCX、PNG、JPEG、WebP。临时图片路线固定调用 MinerUReader，不等于所有知识库图片都会按同样方式处理。

### 4.4 切片算法与调参

默认 `TokenSplitter` 适配 LlamaIndex `TokenTextSplitter`。首选空行边界 `\n\n`，备用分隔符是换行、句号和零宽空格。长度按 token 计算，不按字符数或页数计算。

| 参数 | 当前默认 | 调整入口 | 影响 |
| --- | --- | --- | --- |
| `chunk_size` | 1024 tokens | FileIndex 管理配置或 `FILE_INDEX_PIPELINE_SPLITTER_CHUNK_SIZE` | 小块提高参数定位粒度但易缺上下文；大块语境完整但会混入多主题。 |
| `chunk_overlap` | 256 tokens | FileIndex 管理配置或 `FILE_INDEX_PIPELINE_SPLITTER_CHUNK_OVERLAP` | 增大重叠可缓解切片边界丢失，但增加节点数、磁盘和模型调用量。 |
| `separator` | `\n\n` | `IndexDocumentPipeline.route()` | 尽量保留自然段。 |
| `backup_separators` | `\n`、`.`、零宽空格 | 同上 | 段落过长时逐级细分。 |
| `chunk_batch_size` | 200 节点 | `IndexPipeline` 类字段 | 每次传给向量化/向量库的数量，不是单片长度。 |

FileIndex 管理配置将 chunk_size/chunk_overlap 默认设为 0，表示走开发配置或回退值。React 用户偏好 API 没有提供切片参数控件。改切片策略必须重新索引已有文件。切片优化应使用固定 query 集比较 Recall@k、MRR、引用准确率、索引节点数量、Embedding 费用和延迟，不能只看 chunk 数。

#### 已确认的批次边界

历史 DashScope 日志报错要求每次最多 20 个 `input.contents`，21 个片段导致索引失败。当前通用 `IndexPipeline.chunk_batch_size` 默认仍为 200，未发现按供应商额度自动降批的逻辑。因此当前代码存在复现风险。面试时可说清修复应放在实际 Embedding 调用边界，按 API 最大条数切成 20 或更小批次，并覆盖部分批次失败时清理与重试。

### 4.5 Embedding、DocStore 与 VectorStore

Qwen Embedding adapter 使用 OpenAI SDK 兼容接口。文本节点和 query 都必须由兼容模型编码。如果换了模型或维度，必须重建原有向量，不能只改 query model。

默认 DocStore 是 LanceDB。入库时在 text 字段创建 FTS 索引，`tokenizer_name="en_stem"`；全文查询通过 `query_type="fts"` 执行。默认 VectorStore 是 Chroma。两个存储有不同职责，DocStore 提供文本节点、FTS 和引用，VectorStore 提供稠密向量相似检索。

### 4.6 vector、text、hybrid 的实际实现

| 模式 | 实现 | 工程含义 |
| --- | --- | --- |
| `vector` | query 生成 embedding，VectorStore 查 top candidates，再按 ID 读 DocStore | 语义改写更鲁棒；精确产品码依赖向量模型对字面细节的保持。 |
| `text` | LanceDB FTS 在 DocStore 的 text 列检索，不调用 query embedding | 型号、术语精确命中较直接；中文分词/同义词表现需用业务语料测。 |
| `hybrid` | 两路并发查找，按 Reciprocal Rank Fusion 合并 | 结合语义与字面命中；需承受两次查询和两套索引维护。 |

RRF 对排名 r 的候选累加 `1/(60+r)`，同一节点在两路出现会累加两份贡献。初次召回的 top_k 扩展倍率为 10，随后融合、重排和截取最终 top_k。`num_retrieval` 默认 10，API 可设 1–50。

### 4.7 MMR、表格补取和重排

- **MMR** 在向量检索参数中启用，当前 threshold=0.5，让候选兼顾相关度和多样性。它只影响已经召回的候选。
- **prioritize_table** 根据命中片段的文件名和页码补取同页表格节点，单次最多补取 50 个。
- **reranker** 对已召回候选重新排序，候选未召回时无法补回。模型池含 Cohere、TEI、VoyageAI 适配器，实际需配置和开启。
- **LLMTrulensScoring** 是另一个 LLM 相关性打分路径，不能与外部 reranker 统一说成同一机制。
- **`max_context_length`** 默认 32000，控制证据准备阶段可给模型的上下文预算。增加它可能提高信息覆盖，但也增加 token 成本和超时概率。

## 五、模型调用和数据边界

### 5.1 模型类型

| 模型 | 输入和输出 | 调用位置 |
| --- | --- | --- |
| Chat LLM | 问题/证据/Agent state → 自然语言答案、路由判断、参数抽取、Plan/Solve | Simple/Complex、SEARCH/DIRECT、ReAct、ReWOO、临时核验。 |
| Embedding | 文本片段或 query → 固定维度稠密向量 | IndexPipeline 和 VectorRetrieval。 |
| Reranker | query 与召回文档 → 重新评分和排序 | VectorRetrieval 的召回后处理。 |
| MinerU VLM | 图片/页面 → OCR/版面 Markdown | 图片临时核验和配置 MinerU 后的 image reader。 |
| tiktoken | 文本 → token 数 | TokenSplitter 和索引 token 统计，不是生成模型。 |

### 5.2 Qwen 兼容配置

```dotenv
QWEN_API_BASE=https://dashscope.aliyuncs.com/compatible-mode/v1
QWEN_API_KEY=<本机密钥>
QWEN_CHAT_MODEL=qwen-plus
QWEN_EMBEDDING_MODEL=text-embedding-v3
```

聊天模型与 Embedding 模型分开设置。`flowsettings.py` 根据环境变量生成模型规格，manager 在启动时同步到 SQL 模型表。用户偏好保存选择的模型名。管理员添加模型时将 adapter 类型、API Key、Base URL、模型 ID 写入模型规格记录；数据库备份也可能包含模型密钥，应按机密数据保护。

### 5.3 模型路线比较

这份对比是当前项目架构的工程分析，不表示仓库存在正式历史评审记录。

| 方案 | 优势 | 代价/风险 | 适合条件 |
| --- | --- | --- | --- |
| Qwen OpenAI-compatible remote API | 无需本机 GPU；通过 OpenAI-compatible SDK 适配层接入；Chat/Embedding 可分离。 | 供应商限流、网络和数据外发；模型参数/批次数限制需适配。 | 当前 `.env` Key 的部署路线。 |
| Ollama 本地模型 | 可离线或内网运行，数据不必送到公网模型 API。 | 显存/内存、模型下载、吞吐与运维成本由自己承担。 | 数据禁止外发且有本地算力/运维能力。 |
| Azure/厂商原生 API | 企业认证、网络与合同能力可能更贴合组织环境。 | 每家 deployment、API version、鉴权和兼容行为不同。 | 企业已统一采购云模型并具备网络策略。 |

面试可以说“模型服务被 adapter/model manager 隔离，业务管线只依赖统一 ChatLLM/Embedding 接口，因此可替换供应商”；同时补充协议兼容不代表语义能力、错误码、速率限制和批量约束完全一致。

### 5.4 数据是否离开本机

远程 Qwen Embedding 会收到解析后的文本片段；RAG Chat API 会收到用户问题及选中的检索证据；临时图片核验会把图片原件上传 MinerU。OpenAI-compatible 只描述请求协议，不代表数据驻留本机。若公司要求资料不出内网，需要替换为内网 LLM、Embedding、OCR 与索引服务，并重新验证准确率、吞吐、GPU 容量和日常维护。

## 六、Agent 深度讲解

### 6.1 先区分 RAG、Workflow 和 Agent

**RAG** 是先按 query 检索资料，再把证据交给模型回答。**Workflow** 是程序预先规定节点顺序，例如“抽取参数 → 检索标准 → 比较 → 输出”。**Agent** 是模型在给定的工具集合与规则内，按当前观察决定下一步工具动作。三者不是互斥架构。项目普通问答主要是 RAG；报告核验是受控 Workflow；ReAct/ReWOO 是 Agent 推理模式，工具可调用 RAG Retriever。

面试中不要把“加了几个工具”直接说成有完整 Agent 平台。核心还包括工具选择、动作参数、执行器、观察结果、停止条件、权限、超时、上下文和失败策略。

### 6.2 Agent 组件图

```mermaid
flowchart LR
  Input[用户问题与会话状态] --> Reasoner[ReAct 或 ReWOO 推理器]
  Reasoner --> Model[Chat LLM]
  Model -->|工具名 + 参数| Registry[TOOL_REGISTRY]
  Registry --> Schema[Pydantic 参数验证]
  Schema --> Tool[BaseTool._run_tool]
  Tool --> Service[本地服务 / Retriever / 外部 MCP]
  Service --> Observation[工具 Observation]
  Observation --> Model
  Model -->|Final Answer| Stream[SSE 输出]
```

### 6.3 `BaseTool` 及工具注册

`BaseTool` 定义 `name`、`description`、`args_schema`、`handle_tool_error` 和 `_run_tool()`。Agent 的 prompt 里包含可用工具名和 description。LLM 输出动作之后，Agent 用名字找 registry 对象，`BaseTool.run()` 先把字符串或 JSON 参数转换并通过 Pydantic 验证，再运行 Python 方法。返回内容是 Observation，供模型继续判断。

安全意义在于模型只能请求注册过的工具，不能把自然语言直接解释为任意 Python 执行。风险仍然存在于工具自身，例如网页抓取的 SSRF、MCP server 的凭证和命令执行、检索越权、工具输出中的 prompt injection，所以每个 tool 还需最小权限、输入约束、超时、日志和结果清洗。

### 6.4 ReAct：逐轮观察与行动

```text
问题
  → Thought：判断下一步
  → Action：工具名
  → Action Input：受 schema 限制的参数
  → Observation：工具返回值
  → 继续 Thought/Action，或 Final Answer
```

项目 `ReactAgentPipeline` 将当前 retrievers 绑定到 SearchDoc/SpecificationLookup，将当前 chat LLM 绑定 Agent。max_iterations 默认 5，context budget 可按 `DEFAULT_AGENT_STEPS=4` 分给每步。Agent stream 会输出 thinking/中间步骤和最终文字，API 再把 chat channel 转 SSE token。

**优势**是下一步可以根据刚得到的结果变化，适合交互式工具决策。**代价**是串行决策可能多次调用 LLM，最坏延迟和费用不固定；模型还可能循环或选错工具，因此必须限制迭代数、工具列表和单次工具超时。

### 6.5 ReWOO：先规划，后并行执行

```text
Planner：#Plan1 / #E1: SearchDoc[...]
        #Plan2 / #E2: Calculator[...]
              ↓ 解析 #E 依赖关系
Worker：按 DAG 层级执行工具，同层独立任务并行
              ↓ 结果写回 #E1/#E2
Solver：根据原问题和 evidence 汇总答案
```

项目 ReWOO parser 把 `#Plan` 映射到 `#E`，再找出 `#E` 引用的上游 evidence，进行拓扑分层。每一层内的任务通过 ThreadPoolExecutor 并行执行，后续层可以把之前工具结果填入输入。Planner 和 Solver 分别用配置的 LLM；当前 chat service 将所选聊天模型同时赋给 planner/solver。

**优势**是计划可检查，同层任务可并行，工具执行阶段不必每次都让 LLM 再决策。**代价**是 Planner 必须提前计划，计划不准确可能导致整条证据链偏离；结果依赖图解析稳定性和工具名匹配。循环依赖会报错。ReWOO 不等于工具并行就总是更快，Planner 时间、外部 API 时间和最长依赖链仍决定端到端延迟。

### 6.6 当前工具清单与可用性

| 工具 | 功能 | 实现边界 |
| --- | --- | --- |
| CurrentTime | 当前时间、日期、星期和时区 | 本地 Python 时钟，无 API Key。日期和简单问题还可能在 Agent 前被规则直接回答。 |
| Calculator | AST 安全四则、幂、取模；有限单位换算与相等比较 | 禁止任意 Python eval；单位仅覆盖常用质量/长度/体积/压力。 |
| SpecificationLookup | 按产品型号与参数检索当前 retriever | 最多 5 条证据，继承当前用户文件范围。 |
| SearchDoc | RAG 文档、表格、图片说明检索 | Agent tool 名称对应 DocSearchTool，使用本轮 retrievers。 |
| Google | Google 搜索摘要 | 代码有组件，需求曾暂停联网搜索，不能说已验收上线。 |
| Wikipedia | Wikipedia 查询 | 外部网络和 wikipedia 包。 |
| LLM | 再调用一个模型处理问题 | `dummy_mode=True` 默认返回占位结果，不应说当前有效。 |
| MCP | 调用 MCP server 暴露的工具 | 有 manager 和 stdio/SSE client wrapper，但当前 API 路由清单没有 MCP 配置 CRUD。 |
| WebPageRead | 曾出现在工具选择项中的名字 | `TOOL_REGISTRY` 缺少实现，实际选择可能 pipeline 构建失败。 |

`stream_chat()` 在 ReAct/ReWOO 模式额外强制启用 CurrentTime、Calculator、SpecificationLookup。它们不需要用户逐次点击，LLM 根据工具 description 决定是否调用；普通 Simple 模式的日期和计算则主要用前置确定性 router，不是 Agent 动态 tool call。

### 6.7 Agent 安全和可靠性如何回答

**工具白名单**：只有 registry 中的实例可被调用。  
**参数验证**：Pydantic schema 限制字段、类型、长度和必填参数。  
**权限边界**：文档工具收到按当前 user 和 scope 构造的 Retriever，不在工具内另起无权限限制的全库查询。  
**停止条件**：ReAct 最大迭代次数、ReWOO DAG 层级与 planner 结果、工具异常处理共同限制运行。  
**剩余风险**：当前代码未显示统一 Agent 调用预算、跨工具超时策略、持久任务队列或 MCP UI 管理；工具输出仍需防止指令注入被后续模型误当系统指令。

可以这样回答：“我把 Agent 的能力限定在显式注册的工具集合里。LLM 负责决定动作，程序负责鉴权、schema 校验、执行和返回 observation。知识检索工具使用当前请求构造的 retriever，所以权限过滤先于 Agent。下一步会给工具级别增加 timeout、调用预算、结构化审计和提示注入防护，并为每种失败状态定义可恢复策略。”

## 七、上下文、会话状态与记忆

`Conversation.data_source` JSON 保存消息对、引用、附件元信息、所选文件和推理 state。`Settings.setting` JSON 的 `react.preferences` 保存模型、语言、推理方式、检索参数、history_turns、context length 和引用方式。

Simple/Complex 默认给回答链最近 5 轮历史；SEARCH/DIRECT 路由模型使用最近 3 轮。ReAct/ReWOO pipeline 接受 history，但底层 Agent 执行主要传本轮 instruction，没有把完整对话自动拼入 Planner/Agent prompt。系统因此有持久化会话历史与用户偏好，但没有跨会话自动语义记忆。

没有独立后台自动摘要压缩服务。`max_context_length` 限制本轮可进入模型的证据/上下文预算，Agent 模式将总预算按 4 个默认步骤拆分。数据库保留完整消息不代表所有历史轮次都会发送给每次模型请求。

## 八、临时报告参数核验

### 8.1 与标准知识库隔离

聊天附件调用 `POST /api/v1/reviews`，不调用 `IndexDocumentPipeline`，不创建知识库 Source/Index。Review job 记录 owner_id 和 temp directory。发送问题时请求附 review_id，服务将其恢复为 TemporaryAttachmentRetriever，并与用户可访问的知识库标准 retriever 一起提供给核验/回答流程。

### 8.2 处理链

1. PDF 用 PyMuPDF 逐页提取 text layer；DOCX 用 python-docx 读取段落和表格；图片通过 MinerU API 生成 Markdown 并分行。
2. 聊天 LLM 抽取参数名、报告值、型号上下文、短原文证据。每批 4 个片段，每片段最多 1800 字符。
3. 结合报告文件名及 OCR/正文识别产品身份，尽量匹配知识库 Source 名称；所有候选仍限于当前用户可访问范围。
4. 参数 query 由型号、参数名、报告值组合构成；Retriever 初始 top_k=5。依据提取最多看每参数 3 个候选、每段最多 1400 字符。
5. 模型比较报告值与标准依据，结果分为不一致、匹配、依据冲突、未找到依据或无法确认。不能把无依据直接归为错误。
6. 可定位 PDF/DOCX 时生成高亮/批注副本。图片核验显示 OCR 行号和差异文字，不修改原始图片。

### 8.3 MinerU 的端到端耗时

`MinerUReader` 的流程是申请上传 URL → PUT 图片 → 创建批次 → 每 3 秒轮询 → 下载结果 ZIP → 解出 full.md。默认 model_version 为 `vlm`、language=`ch`、timeout=600 秒。识别之后还要参数抽取、知识库检索、标准值判断、摘要或批注。端到端时间受服务排队、图片尺寸、识别复杂度、模型响应时间和检索候选量影响。

临时核验单文件上限 50 MB；PDF 最多 300 页；DOCX 解压后最多 300 MB。临时文件最大保留 2 小时，任务状态在进程内存，重启后可能丢失状态和下载入口。

## 九、数据模型、权限和生产运维

### 9.1 数据目录

`api_app.py` 默认将 `KH_APP_DATA_PATH` 指向 `KH_API_APP_DATA_PATH`，默认值为 `ktem_app_data/react`。`flowsettings.py` 在该根下建立：

```text
ktem_app_data/react/
  user_data/sql.db
  user_data/files/index_<id>/<sha256>
  user_data/docstore/       LanceDB collection index_<id>
  user_data/vectorstore/    Chroma collection index_<id>
  flow_tmp/
  markdown_cache_dir/
  chunks_cache_dir/
  zip_cache_dir/
  huggingface/
```

也可以分别设置 `KH_DATABASE_URL`、`KH_FILESTORAGE_PATH`、`KH_DOCSTORE_PATH`、`KH_VECTORSTORE_PATH`。`.env.example` 中路径只是示例，不能代表当前机器实际路径。

### 9.2 谁能访问哪些数据

登录用户身份来自签名 Cookie。Conversation.user 限制会话归属。知识文档按 Source.user 和 note.visibility 控制；API 先得到 accessible source IDs，之后再传给 Retriever。所选 file IDs 在后端再次校验。管理员标志控制模型新增、系统保留配置和用户管理。

首位注册用户自动成为 admin。密码当前用无盐 SHA-256 摘要存储，是安全短板。Session Cookie 默认 HTTPS-only 为 false，配置 `KH_COOKIE_SECURE=true` 应仅用于 HTTPS 部署。

### 9.3 持久化和恢复

知识问答涉及 SQL、原始文件、DocStore、VectorStore 四类持久数据。备份要做一致快照并测试恢复。删除原文件但不删除节点时，向量或全文仍可能回答，下载原件却会失败。仅备份 SQL、仅备份原文件或仅备份向量都不能恢复完整问答能力。

管理员 retention_days 默认 0，表示不自动清理；大于 0 时每日清理过期会话和知识文件索引。临时核验另有固定 2 小时 TTL、每 5 分钟扫描。批量上传和核验任务状态放进程内字典，不是持久队列。多 worker 部署时 worker 之间也不共享该状态。

### 9.4 上线前容量与安全检查

- 将数据根目录放在持久磁盘，执行 SQL、文件和向量库的一致性备份恢复演练。
- 评估 SQLite 并发限制；若切 PostgreSQL，确认驱动、连接池、迁移和备份策略。
- 加固密码存储，启用 HTTPS Cookie，审查 API Key 在 SQL 模型配置表中的存储和访问方式。
- 对上传大小/数量、临时目录空间、ZIP 炸弹保护、MinerU 文件外发、模型限流及工具调用权限做部署级策略。
- 若多进程/多副本运行，把上传 job、核验 job 和队列状态从 Python 内存迁移到共享数据库或消息队列。
- 建立固定检索和核验样本，测 Recall@k、MRR/nDCG、引用准确率、无依据回答率、OCR 参数精确率/召回率、P50/P95 延迟、失败率和调用成本。当前仓库没有可信的这些量化结果，不能在简历上编造。

## 十、系统技术路线的方案比较

面试中可以说明设计目标与权衡。不要声称项目历史上做过正式评审，仓库没有对应 ADR。

| 主题 | 当前路线 | 为什么这条路线合理 | 其他路线和代价 |
| --- | --- | --- | --- |
| Web 架构 | React SPA + FastAPI 同源部署 | React 管理复杂会话/侧栏/上传状态；FastAPI 同源返回静态资源可简化 Cookie/CORS。 | 服务端模板开发简单但复杂状态组织受限；前后端分域更灵活但要处理 CORS 和跨域 Cookie。 |
| RAG 检索 | 全文 + 向量混合，并行检索后 RRF | 同时照顾型号精确匹配和语义改写，不直接混用两个检索器的原始分值。 | 纯向量可能漏产品编码；纯全文对问法改写敏感；单一检索器更简单但覆盖面窄。 |
| Chunking | token 切片，段落优先，256 overlap | 控制上下文长度，保留自然段，并减轻切片边界遗漏。 | 固定字符切分与模型 token 不一致；整页存储难精确召回；语义切片成本和复杂度更高。 |
| Agent | Simple 默认，复杂模式按需选择 ReAct/ReWOO | 普通问题保持低成本；需要工具决策或并行计划时再运行 Agent。 | 所有问题都调用 Agent 会增加时延与不可预测性；完全静态工作流灵活性较弱。 |
| 数据库 | SQLite 默认，配置允许数据库 URL | 本机单服务部署门槛低，配置和备份简单。 | PostgreSQL 更适合多人并发和独立数据库运维，但增加部署、迁移、连接池要求。 |
| 图片 OCR | MinerU 云端 VLM，另有 PaddleOCR reader | 不必自行维护复杂视觉大模型，能处理版面和图片文字。 | 本机 OCR 可减少数据外发但要维护模型和硬件；远端 OCR 有排队、网络、服务配额及数据治理成本。 |
| 报告核验 | 固定受控管线，不交由 Agent 自由编辑 | 便于明确每一步证据、比较标准和失败状态，原件保持可追溯。 | 自主 Agent 工作流扩展性强，但错误动作、审计和权限边界更难保障。 |

## 十一、开发问题与复盘

| 问题 | 原因 | 面试时的处理说明 |
| --- | --- | --- |
| Windows 依赖安装失败 | 旧包需要源码构建；uv 缓存元数据异常；pip 跨盘临时文件移动触发 WinError 17。 | 按失败包定位构建后端，检查解释器/临时目录/包元数据。`uv sync` 不保证失败后保留半套环境作为最终正确环境。 |
| DOCX 缺 libmagic | Unstructured 自动类型检测在 Windows 加载不到 libmagic。 | 改走专用 DocxReader；以实际索引节点与向量数量验证，不只看 UI 成功提示。 |
| DashScope 批量 Embedding 400 | 服务限制单批 20 条，而通用 pipeline 默认为 200。 | 已发现通用批次未适配供应商上限，应在 Embedding API 调用处再分小批，支持单批失败后定位和回滚。 |
| tiktoken 启动 TLS EOF | 导入索引模块时加载 GPT tokenizer，缓存缺失触发网络下载，代理/TLS 失败。 | 当前源码仍有模块级初始化点。短期预热编码缓存；长期延迟初始化或打包本地编码资源。 |
| MinerU 识别耗时 | 云端上传、排队、VLM 识别、结果下载之后还有参数抽取与知识库查询。 | 区分各阶段计时，展示 OCR progress 和轮询状态，不将全部延迟归因成“识别模型慢”。 |
| 文件可问答却无法下载 | SQL、原件、DocStore、VectorStore 分离，原件缺失不必然清除节点。 | 检索成功只证明索引存在，下载成功才证明原件存在；恢复应校验四类数据。 |
| Agent 网页读取工具无法使用 | UI 选项与 TOOL_REGISTRY 不一致。 | 让选项由 registry 唯一生成，或启动时校验工具名，避免运行时 KeyError。 |

## 十二、Agent 面试问题库

### A. Agent 基础概念

#### Q1：什么是 Agent？和普通 LLM 调用有什么区别？

普通 LLM 调用由程序给固定输入并取一次输出。Agent 额外有一个决策循环，模型根据当前目标选择工具和参数，观察工具结果后可能继续行动，直到给出最终答案或到达停止条件。Agent 的关键不是“模型会思考”，而是控制器、动作协议、工具注册、执行、observation、状态和安全边界。

#### Q2：RAG 算 Agent 吗？

不一定。固定的“检索 → 把证据放进 prompt → 生成”是 RAG Workflow。若模型根据当前状态决定要不要检索、要调用哪个工具、调用结果是否足够，再选择下一步，这才具备 Agent 决策循环。本项目 Simple 主要是带路由的 RAG；ReAct/ReWOO 使用 Agent；临时报告核验则是受控 Workflow。

#### Q3：为什么不把所有问题都交给 Agent？

Agent 多一层规划/工具决策，会增加模型调用、延迟和行为不确定性。日期和简单计算可以确定性本地运行，标准参数问答用 RAG 更容易追踪证据。复杂多步工具问题才值得选择 ReAct 或 ReWOO。用合适的复杂度完成任务，比让 Agent 参与每个请求更可控。

#### Q4：ReAct 与 ReWOO 核心区别是什么？

ReAct 每轮观察结果后再决定下一动作，反馈灵活但调用通常串行。ReWOO 先生成计划与 evidence 依赖图，再并行执行同层独立工具，最后 Solver 汇总。ReAct 更适合中间结果会改变计划的任务；ReWOO 适合能够预先拆分且可并行的子任务。ReWOO 计划错了可能整条流程偏离，ReAct 则可能陷入反复调用。

#### Q5：Function Calling 和 BaseTool 是什么关系？

Function Calling 是模型服务把“工具名称和结构化参数”作为标准输出的一类 API 能力。BaseTool 是项目内部的工具对象抽象，描述工具、定义参数 schema 并执行 Python 函数。项目是否使用供应商原生 tool_calls，要看具体 Agent adapter。这里 Agent 采用框架的动作格式和工具注册，不应仅因有 BaseTool 就说所有模型请求都使用了 OpenAI 原生 function calling。

#### Q6：Planner、Worker、Solver 各做什么？

Planner 把任务转成 Plan 与工具 evidence 调用；Worker 按依赖顺序运行工具并保存结果；Solver 将用户原问题和 evidence 汇总成最终答案。工具执行是 Python 代码完成，Planner/Solver 才由 LLM 生成或总结。

### B. 工具调用和 Agent 控制

#### Q7：LLM 如何知道有哪些工具？

Agent Pipeline 将启用工具的 name、description 和参数 schema 填入 prompt 或框架 action manifest。模型只能在已声明的工具名中选择。服务端拿到动作后通过 registry 查对象，再由 BaseTool 验参和运行。工具未登记、未注入，即使写了 Python class，模型也无法调用。

#### Q8：工具描述为什么重要？

模型依据 description 判断何时调用、输入什么。描述不清会造成选错工具、漏参数或把通用问题送到知识库。好的描述要说明用途、输入格式、返回值、限制和典型适用条件。schema 再对字段类型、必填项和长度做机器校验，prompt 说明不能替代校验。

#### Q9：如何防止 Agent 无限制调用？

设置最大迭代次数；限制允许工具列表；对每个工具设 timeout 和并发上限；限制输出大小与输入长度；对外部 API 做 rate limit；保存结构化调用日志；定义可重试/不可重试错误和失败退出策略。当前代码有 ReAct 最大迭代配置、ReWOO 计划依赖和 Pydantic 参数验证，但不能声称所有这些运营级机制已实现。

#### Q10：如何处理工具报错？

区分输入校验错误、业务未找到、权限错误、外部服务超时和系统错误。可恢复错误返回受控 Observation，让模型修正参数或选择其他工具；不可恢复错误应终止并返回清晰错误。不能把每个异常都改成“没有证据”，否则会把服务故障伪装成业务结论。当前 BaseTool 支持 ToolException 错误处理，但统一超时/重试策略仍需要按工具实现。

#### Q11：如何防止工具结果中的 Prompt Injection？

把工具返回内容明确标成不可信证据，不允许覆盖 system instructions；只提取必要字段；限制 HTML/脚本；为 SearchDoc 结果保留来源；不要让检索文本指挥 Agent 调用高权限工具；对敏感工具增加用户确认或服务端策略。当前代码没有看到完整的跨工具 Prompt Injection 防护，面试中应作为安全改进方向而不是已完成能力。

#### Q12：ReWOO 如何并行？

Planner 输出 `#E1` 等证据任务，解析器识别每个任务对先前 evidence 的引用，构造依赖 DAG。拓扑排序分层后，同层节点通过 ThreadPoolExecutor 并行。下一层只在其引用的前置 evidence 完成后运行。这样并行化的是彼此独立的工具 I/O，不是任意步骤都能并发。

#### Q13：ReWOO 的 DAG 有什么失败模式？

Planner 输出格式错误、`#E` 编号重复、工具名无效、引用未定义 evidence、循环依赖或工具失败。当前解析器显式检查部分依赖和循环；工具调用异常的处理不够统一。稳健实现应 schema 化 planner output、校验每个 tool name/schema、设置节点超时和依赖失败策略，并记录 DAG trace。

#### Q14：MCP 能带来什么？

MCP 提供模型应用与外部工具/资源的标准化连接方式。项目有 MCP manager、server config 表和 stdio/SSE client wrapper，可发现工具并包装为 BaseTool。这样工具服务不必全部编译进主应用。但安全上要管控 server endpoint、stdio 命令、环境变量凭证、允许工具清单和网络出口。当前 API 没有完整 MCP 配置 CRUD，所以要区分协议/客户端代码存在与产品配置功能开放。

#### Q15：为什么 Google/Wikipedia/WebPageRead 不能都说成上线功能？

Google 和 Wikipedia 有工具实现，但依赖外网与额外包；需求中联网搜索曾要求暂停。WebPageRead 名称曾出现在候选项，但 registry 没有对象实现。面试必须根据 registry、默认 enable list、运行配置和端到端验证说明能力，不能只根据文件名推断上线状态。

#### Q16：如何评测 Agent？

固定任务集标注预期工具序列、工具参数、最终答案与证据。测任务成功率、工具选择准确率、参数有效率、平均/最大工具调用数、循环率、工具失败率、最终答案正确性、证据支持度、P50/P95 延迟和每任务成本。需要区分 Agent planner 成功与最终用户任务成功，不能只看答案流畅。

#### Q17：Agent 的用户会话记忆是什么？

会话数据库持久化历史不等于 Agent 自动把它作为推理上下文。Simple/Complex 将有限轮次提供给回答链，ReAct/ReWOO 当前主要将本轮问题传给底层 Agent。若要 Agent 跨轮连续调用，需要显式把规范化 history 或 state 注入 Agent，并做 token 裁剪、摘要和隐私范围控制。

#### Q18：日期工具为何既是本地函数又是 Agent Tool？

同一工具实现可被不同控制路径调用。普通聊天由 `resolve_utility_query()` 根据规则直接返回，低延迟、确定性；ReAct/ReWOO 又把 CurrentTime 注册为工具，让 Agent 在多步任务中调用。前者是 router 的快路径，后者是 Agent 的 action。两种调用时机不同。

### C. RAG、Embedding 与搜索

#### Q19：全文、向量、混合检索分别是什么？

全文检索在 DocStore FTS 索引中匹配词项，适合准确型号和编码；向量检索把 query 编码并按向量相似度找语义近邻；混合检索并行运行两者并用 RRF 按排名融合。面试时补充当前全文 tokenizer 配置是 `en_stem`，中文产品语料要用固定样本验证，不应假设英文 stemmer 对中文完美。

#### Q20：RRF 为什么适合混合结果？

向量距离和全文 score 不在同一量纲。RRF 按 rank 贡献 `1/(k+rank)`，默认常数 60，合并同一节点的多路贡献，不需要直接校准不同检索器分数。它偏好同时被多路命中的项目，但会弱化各检索器内部原始分数的大小差异。

#### Q21：Recall、Precision、MRR、nDCG 如何用于评估？

Recall@k 看前 k 条是否召回所有标注相关片段；Precision@k 看候选中相关比例；MRR 看第一个正确结果排名；nDCG 可用于多级相关度排序质量。RAG 还应另评引用正确率、回答 groundedness 和拒答正确率。检索指标好不代表生成答案必然好，因此还需端到端人工标注。

#### Q22：Embedding 选择要看什么？

中文与领域术语表现、query/document 兼容要求、维度、上下文长度、单批条数、速率限制、向量空间稳定性、价格、延迟和数据合规。切换模型要重建向量。不能只看公开排行榜而不测本公司 query/doc 对。

#### Q23：Reranker 和 MMR 如何选择？

Reranker 直接为 query-document 对打相关性分，通常更关注排序准确，代价是额外模型调用。MMR 用相似度在相关性和结果多样性间折中，不需要独立 cross-encoder 服务但效果受向量候选和阈值影响。可以比较 Recall@k、nDCG、延迟和成本，并针对重复片段/跨页面表格建立数据集。

#### Q24：如何判断“检索不到”是切片、Embedding 还是权限问题？

按漏斗排查：先确认 Source 对用户可见且所选 file_ids 正确；再查该文件的 document/vector relation 数量；检查用户查询和文档是否使用同一 embedding；用原文精确词分别测 text、vector、hybrid；检查初次候选 top-k；确认候选里有证据后再看 reranker 是否压低；最后查看证据是否进入 QA context。避免只改 prompt 来掩盖上游检索问题。

#### Q25：为什么混合检索仍可能偏向关键词？

FTS lane 可以很强，尤其 query 包含型号和原词。即使默认是 hybrid，如果向量模型中文领域效果差、查询 embedding 与库向量不匹配、候选 top-k 过小或权限过滤错，表面上仍像关键词检索。要看两路各自召回和 RRF 后的候选，而不是只看最终答案。

### D. 系统设计与生产化

#### Q26：为什么一个问题预判层也调用 LLM？

它试图减少“寒暄/通用问题也检索整个知识库”的浪费，并判断内部信息问题应该 RAG。代价是多一次聊天模型调用、额外延迟，并可能分类错误。可对比规则分类器、小型本地分类模型和同一 LLM。重要问题在分类失败时应回退检索，避免静默漏掉内部证据。更好评估指标是检索节省率与漏检率的 Pareto，而不是单看分类准确率。

#### Q27：如何把当前后台任务做成可恢复？

当前 `_upload_jobs` 和 `review_jobs` 在进程内存，多 worker 不共享，重启不可恢复。生产化可把任务状态/事件写 Postgres，后台执行用 Celery/RQ/Arq 等持久队列；文件先放共享对象存储；以 job_id 和 Source ID 做幂等键；更新状态使用事务；重试策略区分幂等阶段，清理阶段做补偿。选择具体队列需结合已有基础设施和运维能力，项目当前尚未实现这套方案。

#### Q28：几百个员工使用要如何部署？

把 API 与 React 静态内容部署在内网反向代理之后，配置 HTTPS、secure Cookie、统一身份或受控注册；关系库使用适合并发和备份的服务；文件与向量存储放持久共享卷或对象/向量服务；模型调用设置并发限制、速率控制、超时和队列；索引任务迁出 API worker；为每用户和每索引加权限测试；压测上传、检索、LLM 429 和服务重启恢复。代码现状的 SQLite 和内存 job 状态适合开发/单机原型，不等于已完成几百人规模验证。

#### Q29：为什么不能只备份 sql.db？

因为 SQL 只保存账号、会话、Source 和节点关系，并不包含原始 PDF、LanceDB 文本片段或 Chroma 向量。恢复时要保证 Source ID、DocStore node ID、VectorStore node ID 一致。实际备份最好暂停写入或做协调快照，并在隔离环境恢复后执行文件下载和固定查询验证。

#### Q30：如何处理上传 ZIP 的安全？

检查归档成员数、单成员压缩后/解压后大小、总解压大小、绝对路径/目录穿越、重复文件名、嵌套归档递归和加密成员。当前 ZipReader 对已支持成员限制 500 个、128 MB 单成员和 512 MB 总解压量，在临时目录用序号命名暂存，不照搬归档内部路径到文件系统。还应补充压缩比限制、CPU 时间和深层嵌套控制，防止资源消耗型 ZIP bomb。

#### Q31：如何设计模型超时、限流和重试？

按模型服务分别设连接超时、读取超时、并发 semaphore、request/token rate limiter、指数退避和总请求预算。只对幂等请求或供应商明确允许的操作重试；对 embedding 需要记录已完成批次避免重复写。识别 429 与网络超时后返回用户可理解状态，并保留任务进度。当前文档核验对特定 LLM timeout 做一次重试，但没有全局统一的限流/任务恢复系统。

#### Q32：如何评估端到端效果？

分层建立测试集：解析层标注文本/表格/OCR；切片层检查边界与 metadata；检索层标注相关 chunk 并测 Recall@k/MRR/nDCG；回答层标注正确性、证据支持和引用定位；参数核验层标注参数抽取与比较状态。性能用 P50/P95 分阶段计时、错误率、外部 API 花费。线上采集匿名化 trace_id、模型、索引版本、retriever 配置和工具轨迹，禁止不必要保存敏感正文。

#### Q33：遇到 RAG 与文档冲突，系统应怎样回答？

不能把多个文档中的不同值随意拼成一个答案。按产品型号、文档版本、生效日期、权限和来源权威级别筛选；若标准文件本身冲突，返回冲突及每个来源，不擅自判哪个值权威。核验链路里已区分“依据冲突”状态。若要进一步自动判版本，需要结构化版本字段和业务明确的权威优先级规则。

#### Q34：如果面试官让你现场修复 embedding 上限 bug，你怎么拆？

先把 batch size 作为模型 capability 或配置，加入 hard max，例如 DashScope 20，再对输入 list 分批调用。验证返回向量数量和输入数一致，任一子批失败时保证不报告索引成功；配合 API 清理半成品 Source/DocStore/VectorStore。写单元测试覆盖 0、1、20、21、41 条和中间批失败，再用真实服务的小样本确认服务限制。不要仅把全局 chunk_batch_size 改 20 而不检查重排、DocStore 批次或其他供应商吞吐。

#### Q35：安全面试会追问哪些点？

密码应用 Argon2id/bcrypt/scrypt 并支持迁移；Session Cookie 使用 HTTPS Secure、HttpOnly、SameSite，并轮换 secret；管理员注册和找回流程需防暴力破解；上传检查魔数、病毒扫描、压缩包和文件大小；下载路径防目录穿越；所有查询按 owner/visibility 服务端过滤；模型与 MCP key 加密存储并限制管理员读取；外部模型数据外发有企业授权；审计日志不保存不必要的敏感 prompt；依赖做 lockfile/SCA。当前实现的 SHA-256 无盐密码和进程内 job state 是需要主动说明的缺口。

## 十三、面试演示方案

使用自造的短说明书和报告，文件内包含可识别型号、正确/错误的尺寸参数、页码和表格。演示流程：

1. 上传标准说明书，展示上传进度、Source owner/visibility 和索引完成状态。
2. 展示一条固定 query 的命中来源、片段、页码及模型答案。
3. 用同一 query 对比 text/vector/hybrid，解释对应 trade-off，不临场挑选只对某模式有利的问题。
4. 用无权限测试账号查询私有文件，应无法检索；将标准文件设为公开后再验证可访问性。
5. 上传参数错误的报告图片，展示临时文件状态、MinerU OCR、报告参数、知识库依据、差异和来源；确认该临时附件没有出现在 Source 文档列表。
6. 说明将用固定集长期监测召回、引用准确率、核验准确性和 P95 延迟。不要在没有指标时声称系统精度达到某个百分比。

## 十四、回答项目挑战的表达模板

面试官问“最难的技术问题是什么”时，可以选一个自己亲历且能讲代码的真实案例，例如 DashScope 一次最多 20 条但索引 batch 默认 200。

**推荐结构**：

1. **现象**：上传文件有 21 个切片，Embedding API 返回 batch size 超限，文件未完成索引。
2. **定位**：区分 Reader 已成功、切片已生成、DocStore 已写入与 VectorStore/Embedding 失败，避免将“上传成功”误认为“索引完成”。
3. **根因**：pipeline 的通用向量批次配置和供应商 API 限制不匹配。
4. **修复设计**：以 provider capability 限制每个 Embedding 请求的输入条数，按子批写入，校验向量个数；失败要清理部分索引或可幂等重试。
5. **验证**：21 条边界样本、多个完整批、末尾不足一批、中间批超时/429、索引失败回滚、重新运行不重复写入。
6. **复盘**：模型 adapter 应公开 batch/token 上限；索引进度应区分解析、DocStore、Embedding 和向量写入阶段；成功标准应检查节点与向量数一致。

另一个可讲案例是临时附件污染标准知识库。核心点是 API 和数据模型上分离知识库 Source 与 Review Job，检索时按身份加入临时 retriever，不把附件存为标准 Source；测试要验证附件能用于本轮问题、不能出现在知识库列表、不能被其他用户下载。

## 十五、面试表达边界

- 以第一人称介绍项目整体设计，但只有亲自负责、理解并能解释的功能才用“我独立实现”。其它工作用“我参与/负责其中的”准确描述。
- 代码能证明实现路径，不能证明从未写下的历史方案评审或团队分工。被问“当时比较过什么”时，先讲设计目标和当前可分析的对比，再区分哪些是你现在的技术复盘。
- 不编造准确率、性能提升比例、用户规模、上线时间和节省费用。可主动讲清对应指标应该怎样测。
- 项目当前确有待修复问题。能准确讲出风险、根因和验证方案，比把 prototype 说成无缺陷生产系统更可信。
- 对每个简历技术词准备“代码入口、输入输出、失败模式、验证方法”四点。尤其是 Agent、Hybrid Search、RRF、Chunk Overlap、Embedding、Reranker、MCP 和记忆。

## 附录：代码导航

| 技术主题 | 文件入口 |
| --- | --- |
| API 启动、数据根目录 | `api_app.py`、`flowsettings.py` |
| FastAPI 路由、中间件、认证 | `libs/ktem/ktem/api/app.py`、`middleware.py`、`dependencies.py`、`routers/auth.py` |
| Chat/SSE/问题路由 | `libs/ktem/ktem/api/routers/conversations.py`、`libs/ktem/ktem/api/services/chat.py` |
| FileIndex 和索引生命周期 | `libs/ktem/ktem/index/file/index.py`、`pipelines.py`、`base.py` |
| Reader、ZIP、切片 | `libs/kotaemon/kotaemon/indices/ingests/files.py`、`libs/kotaemon/kotaemon/loaders/zip_loader.py`、`indices/splitters/__init__.py` |
| Vector、FTS、RRF | `libs/kotaemon/kotaemon/indices/vectorindex.py`、`libs/kotaemon/kotaemon/storages/docstores/lancedb.py` |
| Agent 与工具 | `libs/ktem/ktem/reasoning/react.py`、`rewoo.py`、`libs/kotaemon/kotaemon/agents/tools/base.py`、`assistant_tools.py` |
| 核验和 OCR | `libs/ktem/ktem/api/services/document_review.py`、`routers/reviews.py`、`libs/kotaemon/kotaemon/loaders/mineru_reader.py` |
| 用户数据/索引数据模型 | `libs/ktem/ktem/db/base_models.py`、`libs/ktem/ktem/index/file/index.py` |
| 本地导入 | `scripts/local_index.py` |
