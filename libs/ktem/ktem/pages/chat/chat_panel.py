import gradio as gr
from decouple import config
from ktem.app import BasePage
from ktem.llms.manager import llms
from theflow.settings import settings as flowsettings
from kotaemon.indices.ingests.files import KH_DEFAULT_FILE_EXTRACTORS
from ktem.index.file.ui import File

KH_DEMO_MODE = getattr(flowsettings, "KH_DEMO_MODE", False)
KH_SSO_ENABLED = getattr(flowsettings, "KH_SSO_ENABLED", False)

if not KH_DEMO_MODE:
    PLACEHOLDER_TEXT = (
        "上传文件建立索引后即可开始提问。\n"
        "使用输入框左侧的“+”添加本地文件。\n"
        "模型和思考复杂度可在输入框上方选择。"
    )
else:
    PLACEHOLDER_TEXT = (
        "欢迎使用康尚知识问答助手。\n"
        "从知识库选择资料，或输入论文网址开始提问。"
    )


class ChatPanel(BasePage):
    def __init__(self, app):
        self._app = app
        self.on_building_ui()

    def on_building_ui(self):
        self.chatbot = gr.Chatbot(
            label=self._app.app_name,
            placeholder=PLACEHOLDER_TEXT,
            show_label=False,
            elem_id="main-chat-bot",
            show_copy_button=True,
            likeable=False,
            bubble_full_width=False,
        )

        model_setting = self._app.default_settings.reasoning.options["simple"].settings[
            "llm"
        ]
        model_value = model_setting.value
        try:
            model_value = model_value or llms.get_default_name()
        except ValueError:
            model_value = None

        model_choices = []
        for model_name, model_info in llms.info().items():
            spec = model_info.get("spec", {})
            display_name = spec.get("model") or spec.get("model_name") or model_name
            model_choices.append((str(display_name), model_name))
        if not model_choices:
            model_choices = [
                (str(label), value)
                for label, value in model_setting.choices
                if value
            ]

        reasoning_choices = [
            ("Low", "simple"),
            ("High", "complex"),
            ("ReAct", "ReAct"),
            ("ReWOO", "ReWOO"),
        ]

        with gr.Group(elem_id="chat-composer-shell"):
            with gr.Row(elem_id="chat-composer"):
                self.upload_button = gr.Button(
                    "+",
                    elem_id="chat-upload-button",
                    elem_classes=["flat-button"],
                    scale=0,
                    min_width=40,
                )
                self.quick_file_upload = File(
                    file_types=list(KH_DEFAULT_FILE_EXTRACTORS),
                    file_count="multiple",
                    show_label=False,
                    elem_id="quick-file-picker",
                    elem_classes=["chat-file-picker"],
                )
                self.text_input = gr.Textbox(
                    interactive=True,
                    lines=2,
                    max_lines=8,
                    scale=1,
                    min_width=0,
                    placeholder="输入问题，或添加文件后提问",
                    container=False,
                    show_label=False,
                    elem_id="chat-input",
                )
                with gr.Column(
                    scale=0,
                    min_width=86,
                    elem_classes=["chat-picker-column"],
                ):
                    self.reasoning_type = gr.Dropdown(
                        choices=reasoning_choices,
                        value="simple",
                        label="思考",
                        container=False,
                        elem_id="chat-thinking-picker",
                    )
                with gr.Column(
                    scale=0,
                    min_width=132,
                    elem_classes=["chat-picker-column", "chat-model-picker-column"],
                ):
                    self.model_type = gr.Dropdown(
                        choices=model_choices,
                        value=model_value,
                        label="◈",
                        container=False,
                        elem_id="chat-model-picker",
                        visible=not KH_DEMO_MODE and not KH_SSO_ENABLED,
                    )
                self.send_button = gr.Button(
                    "发送",
                    elem_id="chat-send-button",
                    elem_classes=["flat-button"],
                    scale=0,
                    min_width=66,
                )

            self.quick_file_upload_status = gr.Markdown(
                elem_id="quick-upload-status", elem_classes=["chat-status"]
            )
        self.upload_button.click(
            fn=None,
            js="""
            () => {
                const picker = document.querySelector(
                    '#quick-file-picker input[type="file"]'
                );
                if (picker) picker.click();
            }
            """,
        )
    def build_side_panel(self):
        """Build retrieval evidence and optional answer controls in the right rail."""
        language_setting = self._app.default_settings.reasoning.settings["lang"]
        citation_setting = self._app.default_settings.reasoning.options["simple"].settings[
            "highlight_citation"
        ]

        with gr.Accordion("更多选项", open=False, elem_id="chat-advanced-options") as self.chat_settings:
            with gr.Row(elem_id="chat-advanced-row"):
                self.language = gr.Dropdown(
                    choices=language_setting.choices,
                    value=language_setting.value,
                    label="回答语言",
                    container=False,
                    scale=1,
                )
                self.citation = gr.Dropdown(
                    choices=citation_setting.choices,
                    value=citation_setting.value,
                    label="引用样式",
                    container=False,
                    interactive=True,
                    scale=1,
                )
                default_mindmap = not config(
                    "USE_LOW_LLM_REQUESTS", default=False, cast=bool
                )
                self.use_mindmap = gr.State(value=default_mindmap)
                self.use_mindmap_check = gr.Checkbox(
                    label="生成思维导图",
                    value=default_mindmap,
                    container=False,
                    elem_id="use-mindmap-checkbox",
                )

        with gr.Accordion("检索依据", open=False, elem_id="chat-evidence") as self.info_column:
            self.modal = gr.HTML("<div id='pdf-modal'></div>")
            self.plot_panel = gr.Plot(visible=False)
            self.info_panel = gr.HTML(elem_id="html-info-panel")

        self.use_mindmap_check.change(
            lambda value: (value, gr.update(label="生成思维导图")),
            inputs=[self.use_mindmap_check],
            outputs=[self.use_mindmap, self.use_mindmap_check],
            show_progress="hidden",
        )

    def submit_msg(self, chat_input, chat_history):
        """Submit a message to the chatbot"""
        return "", chat_history + [(chat_input, None)]
