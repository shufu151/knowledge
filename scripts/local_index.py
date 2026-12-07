"""Index a local file and verify it through the configured knowledge base."""

import argparse
import os
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "libs" / "ktem"))
sys.path.insert(0, str(ROOT / "libs" / "kotaemon"))
os.chdir(ROOT)

from ktem.main import App  # noqa: E402
from sqlalchemy import select  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402
from ktem.db.engine import engine  # noqa: E402
from ktem.db.models import User  # noqa: E402


def parse_args():
    parser = argparse.ArgumentParser(
        description="将本地文件写入康尚知识库，并按问题检索验证。"
    )
    parser.add_argument("--file", required=True, help="本地文件的完整路径")
    parser.add_argument(
        "--query",
        action="append",
        default=[],
        help="检索问题，可重复传入多个问题",
    )
    parser.add_argument("--index", type=int, default=1, help="知识库编号，默认为 1")
    parser.add_argument("--reindex", action="store_true", help="覆盖同名文件并重建索引")
    parser.add_argument("--top-k", type=int, default=5, help="每个问题显示的检索片段数")
    return parser.parse_args()


def drain_index_events(indexing_pipeline, file_path: Path, reindex: bool):
    events = indexing_pipeline.stream(file_path, reindex=reindex)
    while True:
        try:
            event = next(events)
            content = event.content
            if event.channel == "index":
                status = content.get("status", "")
                print(f"[{status}] {content.get('file_name', file_path.name)}")
                if status == "failed":
                    print(f"解析错误：{content.get('message', '未知错误')}")
            elif event.channel == "debug":
                print(content)
        except StopIteration as finished:
            return finished.value


def main():
    args = parse_args()
    file_path = Path(args.file).expanduser().resolve()
    if not file_path.is_file():
        raise FileNotFoundError(f"找不到文件：{file_path}")

    app = App()
    app.make()
    index = next(
        (candidate for candidate in app.index_manager.indices if candidate.id == args.index),
        None,
    )
    if index is None:
        available = ", ".join(str(item.id) for item in app.index_manager.indices)
        raise ValueError(f"知识库编号 {args.index} 不存在。可用编号：{available}")

    settings = app.default_settings.flatten()
    if app.f_user_management:
        with Session(engine) as session:
            admin_user = session.execute(
                select(User).where(User.admin.is_(True))
            ).scalars().first()
        if admin_user is None:
            raise RuntimeError("用户数据库中没有管理员账号，请先在网页中创建管理员。")
        user_id = admin_user.id
    else:
        user_id = "default"
    print(f"知识库：{index.name}（编号 {index.id}）")
    print(f"文件：{file_path}")

    indexing_pipeline = index.get_indexing_pipeline(settings, user_id)
    file_ids, errors, _ = drain_index_events(indexing_pipeline, file_path, args.reindex)
    file_id = next((item for item in file_ids if item), None)
    if not file_id:
        detail = next((item for item in errors if item), "未知错误")
        raise RuntimeError(f"知识库没有建立索引：{detail}")

    source_model = index._resources["Source"]
    index_model = index._resources["Index"]
    with Session(engine) as session:
        source = session.get(source_model, file_id)
        chunk_count = session.execute(
            select(index_model.id).where(
                index_model.source_id == file_id,
                index_model.relation_type == "document",
            )
        ).all()

    if source is None or not chunk_count:
        raise RuntimeError("索引流程结束，但数据库中没有文件记录或文本片段。")

    print(f"知识库校验通过：文件记录存在，文本片段 {len(chunk_count)} 个。")
    if not args.query:
        print("如需验证向量检索，请追加一个或多个 --query 参数。")
        return

    retrievers = index.get_retriever_pipelines(
        settings, user_id, ["all", [], user_id]
    )
    if not retrievers:
        raise RuntimeError("当前知识库没有可用的检索器。")

    for query in args.query:
        print(f"\n检索问题：{query}")
        results = retrievers[0](text=query)
        if not results:
            print("没有检索到相关内容。")
            continue
        for position, document in enumerate(results[: args.top_k], start=1):
            metadata = document.metadata or {}
            file_name = metadata.get("file_name", file_path.name)
            print(f"\n[{position}] {file_name}")
            print(document.text.strip())


if __name__ == "__main__":
    main()
