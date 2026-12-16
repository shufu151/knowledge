"""Local tools for dates, arithmetic, unit conversion, and knowledge lookup."""

import ast
import operator
import re
from datetime import date, datetime, timedelta
from typing import AnyStr, Optional, Type
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, Field

from .base import BaseTool, ToolException


class QueryArgs(BaseModel):
    query: str = Field(..., min_length=1, max_length=4000)


class CurrentTimeTool(BaseTool):
    name: str = "current_time"
    description: str = "\u83b7\u53d6\u5f53\u524d\u65e5\u671f\u3001\u65f6\u95f4\u548c\u661f\u671f\u3002\u9ed8\u8ba4\u4f7f\u7528 Asia/Shanghai\u3002"
    args_schema: Optional[Type[BaseModel]] = QueryArgs

    def _run_tool(self, query: AnyStr = "Asia/Shanghai") -> str:
        timezone = str(query or "Asia/Shanghai").strip() or "Asia/Shanghai"
        try:
            now = datetime.now(ZoneInfo(timezone))
        except (ZoneInfoNotFoundError, ValueError) as error:
            raise ToolException("Unknown timezone. Use an IANA name such as Asia/Shanghai.") from error
        weekday = ("\u661f\u671f\u4e00", "\u661f\u671f\u4e8c", "\u661f\u671f\u4e09", "\u661f\u671f\u56db", "\u661f\u671f\u4e94", "\u661f\u671f\u516d", "\u661f\u671f\u65e5")[now.weekday()]
        return f"{now:%Y-%m-%d %H:%M:%S} {timezone}\uff0c{weekday}"

    @staticmethod
    def date_answer(query: str) -> str:
        dates = re.findall(r"(?<!\d)\d{4}[-/.]\d{1,2}[-/.]\d{1,2}(?!\d)", query)
        parsed = [
            date(*(int(part) for part in re.split(r"[-/.]", value)))
            for value in dates[:2]
        ]
        if len(parsed) >= 2 and any(
            term in query.lower()
            for term in ("\u76f8\u5dee", "\u95f4\u9694", "\u591a\u5c11\u5929", "days between")
        ):
            return f"{abs((parsed[1] - parsed[0]).days)} \u5929"
        if parsed and any(
            term in query.lower()
            for term in ("\u661f\u671f\u51e0", "\u5468\u51e0", "\u54ea\u4e00\u5929", "weekday")
        ):
            return (
                "\u661f\u671f\u4e00", "\u661f\u671f\u4e8c", "\u661f\u671f\u4e09",
                "\u661f\u671f\u56db", "\u661f\u671f\u4e94", "\u661f\u671f\u516d",
                "\u661f\u671f\u65e5",
            )[parsed[0].weekday()]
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
    r"(?<![\w.])[-+]?\d+(?:\.\d+)?(?:\s*[+*/\u00d7\u00f7-]\s*[-+]?\d+(?:\.\d+)?)+(?![\w.])"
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
            raise ValueError("Exponent magnitude cannot exceed 10.")
        value = _BINARY_OPERATORS[type(node.op)](left, right)
        if abs(value) > 1e100:
            raise ValueError("Calculation result is out of range.")
        return value
    if isinstance(node, ast.UnaryOp) and type(node.op) in _UNARY_OPERATORS:
        return _UNARY_OPERATORS[type(node.op)](_calculate_node(node.operand))
    raise ValueError("Only numbers, parentheses, and + - * / % ** are supported.")


class CalculatorTool(BaseTool):
    name: str = "calculator"
    description: str = "\u6267\u884c\u56db\u5219\u8fd0\u7b97\uff0c\u5e76\u6bd4\u8f83\u5e38\u7528\u7269\u7406\u5355\u4f4d\u3002"
    args_schema: Optional[Type[BaseModel]] = QueryArgs

    def _run_tool(self, query: AnyStr) -> str:
        expression = str(query).strip().replace("\u00d7", "*").replace("\u00f7", "/").replace("\u2212", "-")
        if "=" in expression:
            left_text, right_text = expression.split("=", 1)
            try:
                from ktem.api.services.document_review import _compare_values

                status, detail = _compare_values(
                    left_text.strip(),
                    [{"value": right_text.strip(), "source": "calculator", "quote": right_text.strip()}],
                )
                return f"{status}\uff1a{detail}"
            except (ImportError, ValueError):
                pass
        try:
            tree = ast.parse(expression, mode="eval")
            return f"{_calculate_node(tree):g}"
        except (SyntaxError, TypeError, ValueError, ZeroDivisionError, OverflowError) as error:
            raise ToolException(f"Cannot calculate expression: {error}") from error


_UNIT_DEFINITIONS = {
    "kg": ("\u8d28\u91cf", 1000, "g"), "\u516c\u65a4": ("\u8d28\u91cf", 1000, "g"), "\u5343\u514b": ("\u8d28\u91cf", 1000, "g"),
    "g": ("\u8d28\u91cf", 1, "g"), "\u514b": ("\u8d28\u91cf", 1, "g"), "mg": ("\u8d28\u91cf", 0.001, "g"), "\u6beb\u514b": ("\u8d28\u91cf", 0.001, "g"),
    "m": ("\u957f\u5ea6", 1000, "mm"), "\u7c73": ("\u957f\u5ea6", 1000, "mm"), "cm": ("\u957f\u5ea6", 10, "mm"), "\u5398\u7c73": ("\u957f\u5ea6", 10, "mm"),
    "mm": ("\u957f\u5ea6", 1, "mm"), "\u6beb\u7c73": ("\u957f\u5ea6", 1, "mm"), "inch": ("\u957f\u5ea6", 25.4, "mm"), "inches": ("\u957f\u5ea6", 25.4, "mm"), "\u82f1\u5bf8": ("\u957f\u5ea6", 25.4, "mm"),
    "l": ("\u4f53\u79ef", 1000, "ml"), "\u5347": ("\u4f53\u79ef", 1000, "ml"), "ml": ("\u4f53\u79ef", 1, "ml"), "\u6beb\u5347": ("\u4f53\u79ef", 1, "ml"),
    "mpa": ("\u538b\u529b", 1000, "kpa"), "kpa": ("\u538b\u529b", 1, "kpa"), "pa": ("\u538b\u529b", 0.001, "kpa"), "bar": ("\u538b\u529b", 100, "kpa"),
}
_UNIT_PATTERN = "|".join(sorted(map(re.escape, _UNIT_DEFINITIONS), key=len, reverse=True))
_MEASUREMENT_PATTERN = re.compile(
    rf"(?P<value>[+-]?\d+(?:\.\d+)?)\s*(?P<unit>{_UNIT_PATTERN})",
    re.IGNORECASE,
)


def _convert_measurement(query: str) -> str | None:
    match = _MEASUREMENT_PATTERN.search(query)
    if not match:
        return None
    source_unit = match.group("unit").lower()
    dimension, source_factor, _ = _UNIT_DEFINITIONS[source_unit]
    remainder = query[match.end():].lower()
    target_unit = next(
        (
            candidate
            for candidate, definition in sorted(
                _UNIT_DEFINITIONS.items(), key=lambda item: len(item[0]), reverse=True
            )
            if definition[0] == dimension
            and re.search(rf"(?<![a-z]){re.escape(candidate)}(?![a-z])", remainder)
        ),
        None,
    )
    if target_unit is None or target_unit == source_unit:
        return None
    converted = float(match.group("value")) * source_factor / _UNIT_DEFINITIONS[target_unit][1]
    value = f"{converted:.8f}".rstrip("0").rstrip(".")
    return f"{match.group('value')} {source_unit} = {value} {target_unit}"


def resolve_utility_query(query: str) -> str | None:
    """Answer deterministic local queries before starting knowledge retrieval."""
    normalized = query.strip().lower()
    now = datetime.now(ZoneInfo("Asia/Shanghai"))
    today_terms = ("\u4eca\u5929", "\u4eca\u65e5", "\u73b0\u5728\u51e0\u53f7", "\u5f53\u524d\u65e5\u671f", "today", "current date")
    weekday_terms = ("\u661f\u671f\u51e0", "\u5468\u51e0", "\u793c\u62dc\u51e0", "weekday")
    time_terms = ("\u73b0\u5728\u51e0\u70b9", "\u5f53\u524d\u65f6\u95f4", "\u73b0\u5728\u65f6\u95f4", "\u51e0\u70b9\u4e86", "what time", "current time")

    if any(term in normalized for term in time_terms):
        return CurrentTimeTool().run("Asia/Shanghai")

    relative_day = -1 if any(term in normalized for term in ("\u6628\u5929", "\u6628\u65e5", "yesterday")) else (
        1 if any(term in normalized for term in ("\u660e\u5929", "\u660e\u65e5", "tomorrow")) else 0
    )
    date_question = any(
        term in normalized
        for term in ("\u51e0\u53f7", "\u65e5\u671f", "today", "date")
    ) or any(term in normalized for term in weekday_terms)
    if relative_day and date_question:
        target = now.date() + timedelta(days=relative_day)
        weekday = ("\u661f\u671f\u4e00", "\u661f\u671f\u4e8c", "\u661f\u671f\u4e09", "\u661f\u671f\u56db", "\u661f\u671f\u4e94", "\u661f\u671f\u516d", "\u661f\u671f\u65e5")[target.weekday()]
        return f"{target:%Y\u5e74%m\u6708%d\u65e5}\uff0c{weekday}"

    asks_for_date = date_question
    if any(term in normalized for term in today_terms) and asks_for_date:
        weekday = ("\u661f\u671f\u4e00", "\u661f\u671f\u4e8c", "\u661f\u671f\u4e09", "\u661f\u671f\u56db", "\u661f\u671f\u4e94", "\u661f\u671f\u516d", "\u661f\u671f\u65e5")[now.weekday()]
        return f"\u4eca\u5929\u662f {now:%Y\u5e74%m\u6708%d\u65e5}\uff0c{weekday}\u3002"

    date_answer = CurrentTimeTool.date_answer(query)
    if date_answer:
        return date_answer

    converted = _convert_measurement(query)
    if converted and any(term in normalized for term in ("\u6362\u7b97", "\u7b49\u4e8e\u591a\u5c11", "\u662f\u591a\u5c11", "\u8f6c\u6362")):
        return converted

    arithmetic = _MATH_EXPRESSION.search(query)
    explicit_calculation = any(term in normalized for term in ("\u8ba1\u7b97", "\u7b97\u4e00\u4e0b", "\u7b49\u4e8e\u591a\u5c11", "calculate"))
    if arithmetic and (explicit_calculation or arithmetic.group() == query.strip().rstrip("\uff1f?\u3002")):
        expression = arithmetic.group().replace("\u00d7", "*").replace("\u00f7", "/")
        return str(CalculatorTool().run(expression))
    return None


class SpecificationLookupTool(BaseTool):
    name: str = "specification_lookup"
    description: str = "\u6309\u4ea7\u54c1\u578b\u53f7\u548c\u53c2\u6570\u540d\u68c0\u7d22\u5f53\u524d\u7528\u6237\u53ef\u8bbf\u95ee\u7684\u77e5\u8bc6\u5e93\uff0c\u8fd4\u56de\u4f9d\u636e\u53ca\u6765\u6e90\u3002"
    args_schema: Optional[Type[BaseModel]] = QueryArgs
    retrievers: list = []

    def _run_tool(self, query: AnyStr) -> str:
        results = []
        for retriever in self.retrievers:
            for document in retriever(text=str(query), top_k=5):
                source = document.metadata.get("file_name", "\u77e5\u8bc6\u5e93\u6587\u6863")
                page = document.metadata.get("page_label")
                excerpt = document.metadata.get("window", document.text or "")
                results.append(f"\u6765\u6e90\uff1a{source}" + (f"\uff08\u7b2c {page} \u9875\uff09" if page else "") + f"\n{excerpt}")
        return "\n\n".join(dict.fromkeys(results)) or "\u77e5\u8bc6\u5e93\u4e2d\u6ca1\u6709\u627e\u5230\u5bf9\u5e94\u53c2\u6570\u4f9d\u636e\u3002"
