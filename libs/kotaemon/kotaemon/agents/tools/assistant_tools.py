"""Deterministic utilities and optional public web tools for agents."""

import ast
import operator
import re
from datetime import datetime
from typing import AnyStr, Optional, Type
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from decouple import config
from pydantic import BaseModel, Field

from kotaemon.base import BaseComponent, RetrievedDocument
from .base import BaseTool, ToolException


class QueryArgs(BaseModel):
    query: str = Field(..., min_length=1, max_length=4000)


class CurrentTimeTool(BaseTool):
    name: str = "current_time"
    description: str = "获取当前日期、时间和星期。输入时区名称，默认 Asia/Shanghai。"
    args_schema: Optional[Type[BaseModel]] = QueryArgs

    def _run_tool(self, query: AnyStr = "Asia/Shanghai") -> str:
        timezone = str(query or "Asia/Shanghai").strip() or "Asia/Shanghai"
        try:
            now = datetime.now(ZoneInfo(timezone))
        except (ZoneInfoNotFoundError, ValueError) as error:
            raise ToolException("无法识别该时区，请使用 Asia/Shanghai 等 IANA 时区名称。") from error
        weekday = ("星期一", "星期二", "星期三", "星期四", "星期五", "星期六", "星期日")[now.weekday()]
        return f"{now:%Y-%m-%d %H:%M:%S} {timezone}，{weekday}"

    @staticmethod
    def date_answer(query: str) -> str:
        dates = re.findall(r"(?<!\d)\d{4}-\d{1,2}-\d{1,2}(?!\d)", query)
        if len(dates) >= 2 and any(word in query for word in ("相差", "间隔", "多少天", "days between")):
            from datetime import date

            first, second = (date.fromisoformat(item) for item in dates[:2])
            return f"{abs((second - first).days)} 天"
        if dates and any(word in query for word in ("星期几", "周几", "哪一天", "weekday")):
            from datetime import date

            value = date.fromisoformat(dates[0])
            return ("星期一", "星期二", "星期三", "星期四", "星期五", "星期六", "星期日")[value.weekday()]
        return ""


_BINARY_OPERATORS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.Pow: operator.pow,
    ast.Mod: operator.mod,
}
_UNARY_OPERATORS = {ast.UAdd: operator.pos, ast.USub: operator.neg}
_MATH_EXPRESSION = re.compile(
    r"(?<![\w.])[-+]?\d+(?:\.\d+)?(?:\s*[+*/×÷-]\s*[-+]?\d+(?:\.\d+)?)+(?![\w.])"
)


def _calculate_node(node):
    if isinstance(node, ast.Expression):
        return _calculate_node(node.body)
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
        return node.value
    if isinstance(node, ast.BinOp) and type(node.op) in _BINARY_OPERATORS:
        left = _calculate_node(node.left)
        right = _calculate_node(node.right)
        if isinstance(node.op, ast.Pow) and abs(right) > 10:
            raise ValueError("指数绝对值不能超过 10。")
        value = _BINARY_OPERATORS[type(node.op)](left, right)
        if abs(value) > 1e100:
            raise ValueError("计算结果超出允许范围。")
        return value
    if isinstance(node, ast.UnaryOp) and type(node.op) in _UNARY_OPERATORS:
        return _UNARY_OPERATORS[type(node.op)](_calculate_node(node.operand))
    raise ValueError("仅支持数字、括号和 + - * / % ** 运算符。")


class CalculatorTool(BaseTool):
    name: str = "calculator"
    description: str = "安全计算四则运算，或比较常见单位的数值与公差范围。"
    args_schema: Optional[Type[BaseModel]] = QueryArgs

    def _run_tool(self, query: AnyStr) -> str:
        expression = str(query).strip().replace("×", "*").replace("÷", "/").replace("−", "-")
        if "=" in expression:
            left_text, right_text = expression.split("=", 1)
            try:
                from ktem.api.services.document_review import _compare_values

                status, detail = _compare_values(
                    left_text.strip(),
                    [{"value": right_text.strip(), "source": "计算器输入", "quote": right_text.strip()}],
                )
                return f"{status}：{detail}"
            except (ImportError, ValueError):
                pass
        try:
            tree = ast.parse(expression, mode="eval")
            return f"{_calculate_node(tree):g}"
        except (SyntaxError, TypeError, ValueError, ZeroDivisionError, OverflowError) as error:
            raise ToolException(f"无法计算：{error}") from error


class SpecificationLookupTool(BaseTool):
    name: str = "specification_lookup"
    description: str = "按产品型号和参数名检索当前用户有权访问的知识库，返回规格表依据及来源。"
    args_schema: Optional[Type[BaseModel]] = QueryArgs
    retrievers: list = []

    def _run_tool(self, query: AnyStr) -> str:
        results = []
        for retriever in self.retrievers:
            for document in retriever(text=str(query), top_k=5):
                source = document.metadata.get("file_name", "知识库文档")
                page = document.metadata.get("page_label")
                excerpt = document.metadata.get("window", document.text or "")
                results.append(f"来源：{source}" + (f"（第 {page} 页）" if page else "") + f"\n{excerpt}")
        return "\n\n".join(dict.fromkeys(results)) or "知识库中没有找到对应参数依据。"


class PublicWebSearchTool(BaseTool):
    name: str = "public_web_search"
    description: str = "仅使用用户当前问题中的公开查询词进行网页搜索，返回网页摘要和来源网址。不得发送知识库片段或上传文件内容。"
    args_schema: Optional[Type[BaseModel]] = QueryArgs

    def _run_tool(self, query: AnyStr) -> str:
        api_key = config("TAVILY_API_KEY", default="").strip()
        if not api_key:
            raise ToolException("尚未配置 TAVILY_API_KEY，联网搜索不可用。")
        try:
            import httpx

            response = httpx.post(
                "https://api.tavily.com/search",
                headers={"Authorization": f"Bearer {api_key}"},
                json={"query": str(query), "search_depth": "basic", "max_results": 5, "include_raw_content": True},
                timeout=20,
            )
            response.raise_for_status()
            results = response.json().get("results", [])
        except Exception as error:
            raise ToolException("网页搜索服务暂时不可用。") from error
        return "\n\n".join(
            f"标题：{item.get('title', '')}\n来源：{item.get('url', '')}\n"
            f"摘要：{item.get('raw_content') or item.get('content', '')}"
            for item in results
            if item.get("url")
        ) or "网页搜索没有找到结果。"


class WebPageReadTool(BaseTool):
    name: str = "webpage_read"
    description: str = "读取用户提供的公开网页 URL，返回正文和来源。只允许 HTTP 或 HTTPS 公网地址。"
    args_schema: Optional[Type[BaseModel]] = QueryArgs

    def _run_tool(self, query: AnyStr) -> str:
        import ipaddress
        from urllib.parse import urlparse

        url = str(query).strip()
        parsed = urlparse(url)
        if parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.username:
            raise ToolException("请提供有效的 HTTP 或 HTTPS 网页地址。")
        if parsed.port not in {None, 80, 443}:
            raise ToolException("网页地址只能使用标准 HTTP 或 HTTPS 端口。")
        try:
            import socket

            addresses = socket.getaddrinfo(parsed.hostname, parsed.port or (443 if parsed.scheme == "https" else 80))
            if not addresses or any(not ipaddress.ip_address(item[4][0]).is_global for item in addresses):
                raise ToolException("不允许读取本机、内网或非公网地址。")
            api_key = config("TAVILY_API_KEY", default="").strip()
            if api_key:
                import httpx

                response = httpx.post(
                    "https://api.tavily.com/extract",
                    headers={"Authorization": f"Bearer {api_key}"},
                    json={"urls": [url], "format": "markdown"},
                    timeout=25,
                )
                response.raise_for_status()
                results = response.json().get("results", [])
                content = results[0].get("raw_content", "") if results else ""
            else:
                import httpx
                from bs4 import BeautifulSoup

                response = httpx.get(url, follow_redirects=False, timeout=15)
                response.raise_for_status()
                soup = BeautifulSoup(response.text, "html.parser")
                for element in soup(["script", "style", "nav", "footer", "header"]):
                    element.decompose()
                content = soup.get_text(" ", strip=True)
        except ToolException:
            raise
        except Exception as error:
            raise ToolException("无法读取该网页。") from error
        content = content[:12000]
        return f"来源：{url}\n{content}" if content else "网页中没有读取到正文。"


class UtilityRetriever(BaseComponent):
    """Expose deterministic date and arithmetic results to every chat mode."""

    def run(self, text: str, *args, **kwargs) -> list[RetrievedDocument]:
        query = str(text)
        result = ""
        date_intent = any(word in query.lower() for word in (
            "现在几点", "当前时间", "现在时间", "今天几号", "今天日期",
            "星期几", "周几", "相差几天", "间隔多少天", "days between", "current time",
        ))
        if date_intent:
            result = CurrentTimeTool.date_answer(query)
            if not result:
                if not any(word in query.lower() for word in (
                    "现在", "今天", "当前", "current time", "current date",
                )):
                    return []
                timezone = "Asia/Shanghai"
                result = CurrentTimeTool().run(timezone)
        else:
            arithmetic = _MATH_EXPRESSION.search(query)
            explicit_calculation = any(
                phrase in query for phrase in ("计算", "等于多少", "calculate")
            )
            if arithmetic and (explicit_calculation or arithmetic.group() == query.strip().rstrip("？?。")):
                result = CalculatorTool().run(arithmetic.group().replace("×", "*").replace("÷", "/"))
            elif "=" in query:
                quantities = re.findall(
                    r"[-+]?\d+(?:[.,]\d+)?\s*(?:英寸|inches|inch|转/分|rpm|mpa|kpa|bar|kg|公斤|千克|mg|毫克|ml|毫升|mm|毫米|cm|厘米|pa|g|克|m|米|l|升|°c|℃|c|v|伏|w|瓦|a|%)?",
                    query,
                    re.IGNORECASE,
                )
                if len(quantities) >= 2:
                    result = CalculatorTool().run(" = ".join(quantities[:2]))
        if not result:
            return []
        return [RetrievedDocument(
            text=f"确定性计算结果：{result}",
            metadata={
                "file_name": "时间与计算工具",
                "type": "tool",
                "retrieval_evidence": {
                    "source": "时间与计算工具",
                    "excerpt": f"确定性计算结果：{result}",
                },
            },
        )]


class PublicWebRetriever(BaseComponent):
    """Search the public web using only the current user question."""

    def run(self, text: str, *args, **kwargs) -> list[RetrievedDocument]:
        api_key = config("TAVILY_API_KEY", default="").strip()
        if not api_key:
            raise ToolException("联网搜索未启用：管理员尚未配置 TAVILY_API_KEY。")
        try:
            import httpx

            response = httpx.post(
                "https://api.tavily.com/search",
                headers={"Authorization": f"Bearer {api_key}"},
                json={"query": str(text), "search_depth": "basic", "max_results": 5},
                timeout=20,
            )
            response.raise_for_status()
            results = response.json().get("results", [])
        except Exception as error:
            raise ToolException("网页搜索服务暂时不可用。") from error
        documents = []
        for item in results:
            url = item.get("url")
            if not url:
                continue
            excerpt = str(item.get("content", ""))[:6000]
            documents.append(RetrievedDocument(
                text=f"{item.get('title', '')}\n{excerpt}",
                metadata={
                    "file_name": item.get("title") or url,
                    "type": "web",
                    "retrieval_evidence": {
                        "source": item.get("title") or url,
                        "url": url,
                        "excerpt": excerpt,
                    },
                },
            ))
        return documents


class StaticResultsRetriever(BaseComponent):
    """Give pre-fetched public sources to the RAG pipeline without new queries."""

    documents: list[RetrievedDocument] = []

    def run(self, text: str, *args, **kwargs) -> list[RetrievedDocument]:
        return self.documents
