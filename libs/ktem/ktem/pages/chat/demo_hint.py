from textwrap import dedent

import gradio as gr
from ktem.app import BasePage


class HintPage(BasePage):
    def __init__(self, app):
        self._app = app
        self.on_building_ui()

    def on_building_ui(self):
        with gr.Accordion(label="提示", open=False):
            gr.Markdown(
                dedent(
                    """
                - 选中回答中的文字，可在右侧面板中**高亮对应引用**。
                - **引用内容**可在 PDF 预览和原文中查看。
                - 可在**对话设置**中调整引用格式和推理方式。
                - 更多功能请查看**帮助**页面。
            """  # noqa
                )
            )
