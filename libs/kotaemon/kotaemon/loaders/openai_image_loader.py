import base64
from io import BytesIO
from pathlib import Path
from typing import Optional

from decouple import config
from llama_index.core.readers.base import BaseReader
from openai import OpenAI
from PIL import Image, ImageOps

from kotaemon.base import Document


class OpenAIImageReader(BaseReader):
    """Extract searchable text and visual descriptions from an image."""

    def load_data(
        self, file: Path, extra_info: Optional[dict] = None, **kwargs
    ) -> list[Document]:
        api_key = config("QWEN_API_KEY", default=config("OPENAI_API_KEY", default=""))
        base_url = config(
            "QWEN_API_BASE",
            default=config(
                "OPENAI_API_BASE",
                default="https://dashscope.aliyuncs.com/compatible-mode/v1",
            ),
        )
        model = config("QWEN_CHAT_MODEL", default=config("OPENAI_CHAT_MODEL", default=""))
        if not api_key or not model:
            raise ValueError("请先在 .env 中配置 QWEN_API_KEY 和 QWEN_CHAT_MODEL")

        with Image.open(file) as image:
            image = ImageOps.exif_transpose(image).convert("RGB")
            image.thumbnail((2560, 2560))
            image_buffer = BytesIO()
            image.save(image_buffer, format="JPEG", quality=90, optimize=True)

        image_data = base64.b64encode(image_buffer.getvalue()).decode("ascii")
        client = OpenAI(api_key=api_key, base_url=base_url, timeout=60)
        response = client.chat.completions.create(
            model=model,
            temperature=0,
            max_tokens=2000,
            messages=[
                {
                    "role": "system",
                    "content": (
                        "你是中文文档识别器。将图片中的文字完整、准确地转写为可检索文本。"
                        "保留标题、段落、表格结构、编号、单位和数值。英文原文请保留。"
                        "对流程图、示意图、产品图片等补充简明的中文说明。"
                        "不要猜测图片中不存在的信息，不要生成寒暄或回答用户问题。"
                    ),
                },
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": "提取图片内的文字和有助于检索的图表信息。"},
                        {
                            "type": "image_url",
                            "image_url": {
                                "url": f"data:image/jpeg;base64,{image_data}",
                                "detail": "high",
                            },
                        },
                    ],
                },
            ],
        )

        text = response.choices[0].message.content
        if not text or not text.strip():
            raise ValueError("视觉模型没有从图片中提取到可索引内容")

        metadata = dict(extra_info or {})
        metadata["file_name"] = Path(file).name
        metadata["loader"] = "QwenVisionReader"
        return [Document(text=text.strip(), metadata=metadata)]

    def run(self, file: Path, extra_info: Optional[dict] = None, **kwargs):
        return self.load_data(file, extra_info=extra_info, **kwargs)
