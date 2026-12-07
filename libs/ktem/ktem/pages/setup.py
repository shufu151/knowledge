import json

import gradio as gr
import requests
from decouple import config
from ktem.app import BasePage
from ktem.embeddings.manager import embedding_models_manager as embeddings
from ktem.llms.manager import llms
from ktem.rerankings.manager import reranking_models_manager as rerankers
from theflow.settings import settings as flowsettings

KH_OLLAMA_URL = getattr(flowsettings, "KH_OLLAMA_URL", "http://localhost:11434/v1/")
DEFAULT_OLLAMA_URL = KH_OLLAMA_URL.replace("v1", "api")
if DEFAULT_OLLAMA_URL.endswith("/"):
    DEFAULT_OLLAMA_URL = DEFAULT_OLLAMA_URL[:-1]


DEMO_MESSAGE = (
    "This is a public space. Please use the "
    '"Duplicate Space" function on the top right '
    "corner to setup your own space."
)


def pull_model(name: str, stream: bool = True):
    payload = {"name": name}
    headers = {"Content-Type": "application/json"}

    response = requests.post(
        DEFAULT_OLLAMA_URL + "/pull", json=payload, headers=headers, stream=stream
    )

    # Check if the request was successful
    response.raise_for_status()

    if stream:
        for line in response.iter_lines():
            if line:
                data = json.loads(line.decode("utf-8"))
                yield data
                if data.get("status") == "success":
                    break
    else:
        data = response.json()

    return data


class SetupPage(BasePage):

    public_events = ["onFirstSetupComplete"]

    def __init__(self, app):
        self._app = app
        self.on_building_ui()

    def on_building_ui(self):
        openai_api_key = config(
            "QWEN_API_KEY", default=config("OPENAI_API_KEY", default="")
        )
        openai_api_base = config(
            "QWEN_API_BASE",
            default=config("OPENAI_API_BASE", default="https://dashscope.aliyuncs.com/compatible-mode/v1"),
        )
        default_provider = "qwen"

        with gr.Column(elem_id="first-setup-page"):
            gr.Markdown(f"# 欢迎使用 {self._app.app_name}")
            gr.Markdown("首次设置 · 配置聊天模型和向量模型")

            gr.Markdown("### 选择模型服务")
            self.radio_model = gr.Radio(
                [
                    ("通义千问", "qwen"),
                ],
                label="模型服务商",
                value=default_provider,
                info="模型服务可在后续设置中更改。",
                interactive=True,
                elem_id="setup-provider-choice",
            )

            gr.Markdown("### 配置连接")
            with gr.Column(visible=default_provider == "qwen") as self.openai_option:
                gr.Markdown("配置千问 API。聊天模型与向量模型可以使用不同的模型名称。")
                with gr.Row():
                    self.openai_api_base = gr.Textbox(
                        label="API 地址",
                        value=openai_api_base,
                        placeholder="https://api.example.com/v1",
                        scale=2,
                    )
                    self.openai_api_key = gr.Textbox(
                        label="API Key",
                        value=openai_api_key,
                        placeholder="输入 API Key",
                        type="password",
                        scale=1,
                    )
                with gr.Row():
                    self.openai_chat_model = gr.Textbox(
                        label="聊天模型名称",
                        value=config(
                            "QWEN_CHAT_MODEL",
                            default=config("OPENAI_CHAT_MODEL", default="qwen-plus"),
                        ),
                        placeholder="例如 qwen-plus",
                    )
                    self.openai_embedding_model = gr.Textbox(
                        label="向量模型名称",
                        value=config(
                            "QWEN_EMBEDDING_MODEL",
                            default=config(
                                "OPENAI_EMBEDDINGS_MODEL",
                                default="text-embedding-v3",
                            ),
                        ),
                        placeholder="例如 text-embedding-v3",
                    )

            with gr.Column(visible=default_provider == "cohere") as self.cohere_option:
                gr.Markdown("输入 Cohere API Key 以连接聊天、向量化和重排序模型。")
                self.cohere_api_key = gr.Textbox(
                    label="Cohere API Key",
                    placeholder="输入 API Key",
                    type="password",
                )

            with gr.Column(visible=False) as self.google_option:
                gr.Markdown("输入 Google AI API Key 以连接聊天和向量模型。")
                self.google_api_key = gr.Textbox(
                    label="Google AI API Key",
                    placeholder="输入 API Key",
                    type="password",
                )

            with gr.Column(visible=False) as self.ollama_option:
                gr.Markdown(
                    "请先安装并启动 Ollama。模型列表见 [Ollama Library](https://ollama.com/library)。"
                )
                with gr.Row():
                    self.ollama_model_name = gr.Textbox(
                        label="聊天模型名称",
                        value=config("LOCAL_MODEL", default="qwen2.5:7b"),
                    )
                    self.ollama_emb_model_name = gr.Textbox(
                        label="向量模型名称",
                        value=config(
                            "LOCAL_MODEL_EMBEDDINGS", default="nomic-embed-text"
                        ),
                    )

            self.setup_log = gr.HTML(show_label=False, elem_id="setup-status")

            with gr.Row(elem_id="setup-actions"):
                self.btn_finish = gr.Button("测试并保存", variant="primary")
                self.btn_skip = gr.Button("跳过，稍后配置")

    def on_register_events(self):
        onFirstSetupComplete = gr.on(
            triggers=[
                self.btn_finish.click,
                self.cohere_api_key.submit,
                self.openai_api_key.submit,
                self.openai_api_base.submit,
                self.openai_chat_model.submit,
                self.openai_embedding_model.submit,
                self.google_api_key.submit,
            ],
            fn=self.update_model,
            inputs=[
                self.cohere_api_key,
                self.openai_api_key,
                self.google_api_key,
                self.openai_api_base,
                self.openai_chat_model,
                self.openai_embedding_model,
                self.ollama_model_name,
                self.ollama_emb_model_name,
                self.radio_model,
            ],
            outputs=[self.setup_log],
            show_progress="hidden",
        )
        onSkipSetup = gr.on(
            triggers=[self.btn_skip.click],
            fn=lambda: None,
            inputs=[],
            show_progress="hidden",
            outputs=[self.radio_model],
        )

        for event in self._app.get_event("onFirstSetupComplete"):
            onSkipSetup = onSkipSetup.success(**event)

        onFirstSetupComplete = onFirstSetupComplete.success(
            fn=self.update_default_settings,
            inputs=[self.radio_model, self._app.settings_state],
            outputs=self._app.settings_state,
        )
        for event in self._app.get_event("onFirstSetupComplete"):
            onFirstSetupComplete = onFirstSetupComplete.success(**event)

        self.radio_model.change(
            fn=self.switch_options_view,
            inputs=[self.radio_model],
            show_progress="hidden",
            outputs=[
                self.cohere_option,
                self.openai_option,
                self.ollama_option,
                self.google_option,
            ],
        )

    def update_model(
        self,
        cohere_api_key,
        openai_api_key,
        google_api_key,
        openai_api_base,
        openai_chat_model,
        openai_embedding_model,
        ollama_model_name,
        ollama_emb_model_name,
        radio_model_value,
    ):
        log_content = ""
        if not radio_model_value:
            gr.Info("已跳过模型设置。")
            yield gr.value(visible=False)
            return

        if radio_model_value == "cohere":
            if cohere_api_key:
                llms.update(
                    name="cohere",
                    spec={
                        "__type__": "kotaemon.llms.chats.LCCohereChat",
                        "model_name": "command-r-plus-08-2024",
                        "api_key": cohere_api_key,
                    },
                    default=True,
                )
                embeddings.update(
                    name="cohere",
                    spec={
                        "__type__": "kotaemon.embeddings.LCCohereEmbeddings",
                        "model": "embed-multilingual-v3.0",
                        "cohere_api_key": cohere_api_key,
                        "user_agent": "default",
                    },
                    default=True,
                )
                rerankers.update(
                    name="cohere",
                    spec={
                        "__type__": "kotaemon.rerankings.CohereReranking",
                        "model_name": "rerank-v4.0-fast",
                        "cohere_api_key": cohere_api_key,
                    },
                    default=True,
                )
        elif radio_model_value == "qwen":
            if (
                openai_api_key
                and openai_api_base
                and openai_chat_model
                and openai_embedding_model
            ):
                llms.update(
                    name="qwen",
                    spec={
                        "__type__": "kotaemon.llms.ChatOpenAI",
                        "base_url": openai_api_base.rstrip("/"),
                        "model": openai_chat_model,
                        "api_key": openai_api_key,
                        "timeout": 20,
                    },
                    default=True,
                )
                embeddings.update(
                    name="qwen",
                    spec={
                        "__type__": "kotaemon.embeddings.OpenAIEmbeddings",
                        "base_url": openai_api_base.rstrip("/"),
                        "model": openai_embedding_model,
                        "api_key": openai_api_key,
                        "timeout": 10,
                    },
                    default=True,
                )
            else:
                raise gr.Error("请填写 API 地址、API Key、聊天模型和向量模型。")
        elif radio_model_value == "google":
            if google_api_key:
                llms.update(
                    name="google",
                    spec={
                        "__type__": "kotaemon.llms.chats.LCGeminiChat",
                        "model_name": "gemini-1.5-flash",
                        "api_key": google_api_key,
                    },
                    default=True,
                )
                embeddings.update(
                    name="google",
                    spec={
                        "__type__": "kotaemon.embeddings.LCGoogleEmbeddings",
                        "model": "models/text-embedding-004",
                        "google_api_key": google_api_key,
                    },
                    default=True,
                )
        elif radio_model_value == "ollama":
            llms.update(
                name="ollama",
                spec={
                    "__type__": "kotaemon.llms.ChatOpenAI",
                    "base_url": KH_OLLAMA_URL,
                    "model": ollama_model_name,
                    "api_key": "ollama",
                },
                default=True,
            )
            embeddings.update(
                name="ollama",
                spec={
                    "__type__": "kotaemon.embeddings.OpenAIEmbeddings",
                    "base_url": KH_OLLAMA_URL,
                    "model": ollama_emb_model_name,
                    "api_key": "ollama",
                },
                default=True,
            )

            # download required models through ollama
            llm_model_name = llms.get("ollama").model  # type: ignore
            emb_model_name = embeddings.get("ollama").model  # type: ignore

            try:
                for model_name in [emb_model_name, llm_model_name]:
                    log_content += f"- 正在从 Ollama 下载模型 `{model_name}`<br>"
                    yield log_content

                    pre_download_log = log_content

                    for response in pull_model(model_name):
                        complete = response.get("completed", 0)
                        total = response.get("total", 0)
                        if complete > 0 and total > 0:
                            ratio = int(complete / total * 100)
                            log_content = (
                                pre_download_log
                                + f"- {response.get('status')}: {ratio}%<br>"
                            )
                        else:
                            if "pulling" not in response.get("status", ""):
                                log_content += f"- {response.get('status')}<br>"

                        yield log_content
            except Exception as e:
                log_content += (
                    "请确认已正确安装并启动 Ollama。"
                    f"错误信息：{str(e)}"
                )
                yield log_content
                raise gr.Error("Ollama 模型下载失败。")

        # test models connection
        llm_output = emb_output = None

        # LLM model
        log_content += f"- 正在测试聊天模型：{radio_model_value}<br>"
        yield log_content

        llm = llms.get(radio_model_value)  # type: ignore
        log_content += "- 正在发送测试消息<br>"
        yield log_content
        try:
            llm_output = llm("Hi")
        except Exception as e:
            log_content += (
                f"<mark style='color: yellow; background: red'>- 连接失败："
                f"{str(e)}</mark>"
            )

        if llm_output:
            log_content += (
                "<mark style='background: green; color: white'>- 连接成功。"
                "</mark><br>"
            )
        yield log_content

        if llm_output:
            # embedding model
            log_content += f"- 正在测试向量模型：{radio_model_value}<br>"
            yield log_content

            emb = embeddings.get(radio_model_value)
            assert emb, f"Embedding model {radio_model_value} not found."

            log_content += "- 正在发送测试文本<br>"
            yield log_content
            try:
                emb_output = emb("Hi")
            except Exception as e:
                log_content += (
                    f"<mark style='color: yellow; background: red'>"
                    "- 连接失败："
                    f"{str(e)}</mark>"
                )

            if emb_output:
                log_content += (
                    "<mark style='background: green; color: white'>"
                    "- 连接成功。"
                    "</mark><br>"
                )
            yield log_content

        if llm_output and emb_output:
            gr.Info("模型设置完成。")
        else:
            raise gr.Error(
                "模型设置失败，请检查服务地址、模型名称和 API Key。"
            )

    def update_default_settings(self, radio_model_value, default_settings):
        # revise default settings
        # reranking llm
        default_settings["index.options.1.reranking_llm"] = radio_model_value
        if radio_model_value == "ollama":
            default_settings["index.options.1.use_llm_reranking"] = False

        return default_settings

    def switch_options_view(self, radio_model_value):
        components_visible = [gr.update(visible=False) for _ in range(4)]

        values = ["cohere", "qwen", "ollama", "google", None]
        assert radio_model_value in values, f"Invalid value {radio_model_value}"

        if radio_model_value is not None:
            idx = values.index(radio_model_value)
            components_visible[idx] = gr.update(visible=True)

        return components_visible
