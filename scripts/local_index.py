"""Index a local file and verify it through the configured knowledge base."""

import argparse
import os
import sys
from pathlib import Path

from decouple import config
from sqlalchemy.orm import Session

ROOT = Path(__file__).resolve().parents[1]
config.search_path = str(ROOT)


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
    parser.add_argument("--index", type=int, help="知识库编号，默认与新版网页一致")
    parser.add_argument(
        "--username",
        required=True,
        help="新版网页登录用户名，例如 user1",
    )
    parser.add_argument("--reindex", action="store_true", help="覆盖同名文件并重建索引")
    parser.add_argument(
        "--visibility",
        choices=("private", "public"),
        default="private",
        help="文件可见范围，默认为 private",
    )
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

    sys.path.insert(0, str(ROOT))
    sys.path.insert(0, str(ROOT / "libs" / "ktem"))
    sys.path.insert(0, str(ROOT / "libs" / "kotaemon"))
    os.chdir(ROOT)
    os.environ.setdefault(
        "KH_APP_DATA_PATH",
        config("KH_API_APP_DATA_PATH", default=str(ROOT / "ktem_app_data" / "react")),
    )
    os.environ.setdefault(
        "THEFLOW_TEMP_PATH", str(Path(os.environ["KH_APP_DATA_PATH"]) / "flow_tmp")
    )

    from ktem.api.services.common import (
        app_settings_for_user,
        file_index,
        primary_file_index,
    )
    from ktem.db.engine import engine
    from ktem.db.models import User
    from ktem.application import Application
    from sqlalchemy import select
    app = Application()
    index = primary_file_index(app) if args.index is None else file_index(app, args.index)
    if index is None:
        raise RuntimeError("新版服务尚未配置文件知识库。")

    with Session(engine) as session:
        user = session.scalars(select(User).where(
            User.username_lower == args.username.strip().lower()
        )).one_or_none()
        if user is None:
            raise RuntimeError("找不到导入账号，请使用新版网页的登录用户名。")
        user_id, username = user.id, user.username
    settings = app_settings_for_user(app, user_id)
    print(f"新版数据目录：{os.environ['KH_APP_DATA_PATH']}")
    print(f"知识库：{index.name}（编号 {index.id}）")
    print(f"所属用户：{username}")
    print(f"文件：{file_path}")

    indexing_pipeline = index.get_indexing_pipeline(settings, user_id)
    source_model = index._resources["Source"]
    worker = indexing_pipeline.route(file_path)
    existing_id = worker.get_id_if_exists(file_path)
    index_model = index._resources["Index"]
    file_id = None
    should_reindex = args.reindex
    if existing_id:
        with Session(engine) as session:
            existing = session.get(source_model, existing_id)
            if existing is not None and existing.user != user_id:
                raise RuntimeError("同名文档属于其他用户，无法重建该文档的索引。")
            document_count = session.query(index_model).filter_by(
                source_id=existing_id, relation_type="document"
            ).count()
            vector_count = session.query(index_model).filter_by(
                source_id=existing_id, relation_type="vector"
            ).count()

        if not args.reindex and document_count and document_count == vector_count:
            file_id = existing_id
            print("同名文档已有完整索引。若要替换文件内容，请添加 --reindex。")
        elif not args.reindex:
            print("发现此前未完成的索引，正在清理后重新建立。")
            should_reindex = True

    if file_id is None:
        file_ids, errors, _ = drain_index_events(
            indexing_pipeline, file_path, should_reindex
        )
        file_id = next((item for item in file_ids if item), None)
        if not file_id:
            detail = next((item for item in errors if item), "未知错误")
            partial_id = worker.get_id_if_exists(file_path)
            if partial_id and partial_id != existing_id:
                with Session(engine) as session:
                    partial = session.get(source_model, partial_id)
                    owned = partial is not None and partial.user == user_id
                if owned:
                    print("索引失败，正在清理未完成的文件记录和索引数据。")
                    worker.delete_file(partial_id)
            raise RuntimeError(f"知识库没有建立完整索引：{detail}")

    with Session(engine) as session:
        source = session.get(source_model, file_id)
        chunk_count = session.query(index_model).filter_by(
            source_id=file_id, relation_type="document"
        ).count()
        vector_count = session.query(index_model).filter_by(
            source_id=file_id, relation_type="vector"
        ).count()
        if source is None or source.user != user_id or not chunk_count:
            raise RuntimeError("索引流程结束，但数据库中没有对应用户的文件记录或文本片段。")
        if chunk_count != vector_count:
            raise RuntimeError(
                f"索引不完整：文本片段 {chunk_count} 个，向量 {vector_count} 个。"
            )

        note = dict(source.note or {})
        note["visibility"] = args.visibility
        source.note = note
        session.add(source)
        session.commit()
        visibility = (source.note or {}).get("visibility", "private")

    print(f"知识库校验通过：文件记录存在，文本片段 {chunk_count} 个，向量 {vector_count} 个。")
    print(f"文件可见范围：{'公开' if visibility == 'public' else '私有'}")
    print("请刷新网页并使用相同账号登录，在右侧“检索范围”选择此文件后提问。")
    if not args.query:
        print("如需验证检索，请追加一个或多个 --query 参数。")
        return

    retrievers = index.get_retriever_pipelines(
        settings, user_id, {"file_ids": [file_id]}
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
