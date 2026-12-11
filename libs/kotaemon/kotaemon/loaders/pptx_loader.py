from pathlib import Path, PurePosixPath
from zipfile import BadZipFile, ZipFile
import posixpath
import re
import xml.etree.ElementTree as ET
from typing import Optional

from llama_index.core.readers.base import BaseReader

from kotaemon.base import Document


PRESENTATION_NS = "http://schemas.openxmlformats.org/presentationml/2006/main"
DRAWING_NS = "http://schemas.openxmlformats.org/drawingml/2006/main"
RELATIONSHIP_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
PACKAGE_RELATIONSHIP_NS = "http://schemas.openxmlformats.org/package/2006/relationships"


class PptxReader(BaseReader):
    """Extract slide text and table cell text without optional Office packages."""

    def load_data(
        self, file: Path, extra_info: Optional[dict] = None, **kwargs
    ) -> list[Document]:
        file_path = Path(file).resolve()
        try:
            with ZipFile(file_path) as archive:
                presentation = ET.fromstring(archive.read("ppt/presentation.xml"))
                relationships = ET.fromstring(
                    archive.read("ppt/_rels/presentation.xml.rels")
                )
                targets = {
                    relation.attrib["Id"]: relation.attrib["Target"]
                    for relation in relationships.findall(
                        f"{{{PACKAGE_RELATIONSHIP_NS}}}Relationship"
                    )
                }
                documents = []
                for page_number, slide_ref in enumerate(
                    presentation.findall(
                        f".//{{{PRESENTATION_NS}}}sldId"
                    ),
                    start=1,
                ):
                    relation_id = slide_ref.attrib[f"{{{RELATIONSHIP_NS}}}id"]
                    target = targets[relation_id]
                    target = posixpath.normpath(
                        target.lstrip("/") if target.startswith("/") else posixpath.join("ppt", target)
                    )
                    if PurePosixPath(target).is_absolute() or ".." in PurePosixPath(target).parts:
                        raise ValueError("演示文稿包含无效的幻灯片路径。")
                    slide = ET.fromstring(archive.read(target))
                    paragraphs = []
                    for paragraph in slide.findall(f".//{{{DRAWING_NS}}}p"):
                        text = "".join(
                            node.text or ""
                            for node in paragraph.findall(f".//{{{DRAWING_NS}}}t")
                        ).strip()
                        if text:
                            paragraphs.append(text)
                    content = "\n".join(paragraphs).strip()
                    if content:
                        documents.append(
                            Document(
                                text=content,
                                metadata={
                                    "file_name": file_path.name,
                                    "file_path": str(file_path),
                                    "page_label": page_number,
                                    **(extra_info or {}),
                                },
                            )
                        )
        except (BadZipFile, KeyError, ET.ParseError) as error:
            raise ValueError("无法解析 PPTX 文件结构。") from error

        if not documents:
            raise ValueError("PPTX 中没有可检索的幻灯片文字。")
        return documents
