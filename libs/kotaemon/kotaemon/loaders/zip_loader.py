from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import BadZipFile, ZipFile
from typing import Optional

from llama_index.core.readers.base import BaseReader

from kotaemon.base import Document


MAX_ARCHIVE_FILES = 500
MAX_ARCHIVE_MEMBER_SIZE = 128 * 1024 * 1024
MAX_ARCHIVE_TOTAL_SIZE = 512 * 1024 * 1024


class ZipReader(BaseReader):
    """Index supported files inside a ZIP archive without extracting paths."""

    def __init__(self, readers: dict[str, BaseReader]):
        super().__init__()
        self.readers = {suffix.lower(): reader for suffix, reader in readers.items() if suffix != ".zip"}

    def load_data(
        self, file: Path, extra_info: Optional[dict] = None, **kwargs
    ) -> list[Document]:
        archive_path = Path(file).resolve()
        base_metadata = dict(extra_info or {})
        extracted_documents = []
        total_size = 0
        processed_files = 0

        try:
            with ZipFile(archive_path) as archive, TemporaryDirectory() as directory:
                for item in archive.infolist():
                    if item.is_dir():
                        continue
                    suffix = Path(item.filename).suffix.lower()
                    reader = self.readers.get(suffix)
                    if reader is None or item.filename.startswith("__MACOSX/"):
                        continue

                    processed_files += 1
                    total_size += item.file_size
                    if processed_files > MAX_ARCHIVE_FILES:
                        raise ValueError("ZIP 中可识别的文件数量超过 500。")
                    if item.file_size > MAX_ARCHIVE_MEMBER_SIZE:
                        raise ValueError("ZIP 内的单个文件超过 128 MB。")
                    if total_size > MAX_ARCHIVE_TOTAL_SIZE:
                        raise ValueError("ZIP 内可识别文件的解压总量超过 512 MB。")

                    staged_file = Path(directory) / f"{processed_files:04d}{suffix}"
                    staged_file.write_bytes(archive.read(item))
                    member_metadata = {
                        **base_metadata,
                        "file_name": archive_path.name,
                        "file_path": str(archive_path),
                        "archive_member": item.filename,
                    }
                    documents = reader.load_data(
                        staged_file, extra_info=member_metadata
                    )
                    for document in documents:
                        extracted_documents.append(
                            Document(
                                text=document.text,
                                metadata={
                                    **(document.metadata or {}),
                                    **member_metadata,
                                },
                            )
                        )
        except BadZipFile as error:
            raise ValueError("ZIP 文件已损坏或格式无效。") from error

        if not extracted_documents:
            raise ValueError("ZIP 中没有可读取的支持格式文件。")
        return extracted_documents
