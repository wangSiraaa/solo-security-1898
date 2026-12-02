"""表达式语言：常数、格引用、加减、判等、条件选择。

表达式以 JSON 风格的嵌套 dict 表示：

    {"op": "const", "value": 2}
    {"op": "cell", "name": "fee1"}
    {"op": "add", "a": <E>, "b": <E>}
    {"op": "sub", "a": <E>, "b": <E>}
    {"op": "eq",  "a": <E>, "b": <E>}
    {"op": "ite", "c": <E>, "t": <E>, "f": <E>}

判等返回 0/1；条件选择以条件值非零为真。所有结果均为整数。
"""
from __future__ import annotations

from typing import Any, Optional

OPS = {"const", "cell", "add", "sub", "eq", "ite"}


class ExprError(ValueError):
    """表达式结构或求值出错。"""


def parse(expr: Any, path: str = "$") -> dict:
    """校验表达式结构，返回规范化后的 dict。"""
    if not isinstance(expr, dict):
        raise ExprError(f"{path}: 表达式必须是对象，得到 {type(expr).__name__}")
    op = expr.get("op")
    if op not in OPS:
        raise ExprError(f"{path}: 未知算符 {op!r}")
    if op == "const":
        value = expr.get("value")
        if not isinstance(value, int) or isinstance(value, bool):
            raise ExprError(f"{path}.value: 常数必须是整数")
        return {"op": "const", "value": value}
    if op == "cell":
        name = expr.get("name")
        if not isinstance(name, str) or not name:
            raise ExprError(f"{path}.name: 格名必须是非空字符串")
        return {"op": "cell", "name": name}
    if op in ("add", "sub", "eq"):
        return {
            "op": op,
            "a": parse(expr.get("a"), f"{path}.a"),
            "b": parse(expr.get("b"), f"{path}.b"),
        }
    return {
        "op": "ite",
        "c": parse(expr.get("c"), f"{path}.c"),
        "t": parse(expr.get("t"), f"{path}.t"),
        "f": parse(expr.get("f"), f"{path}.f"),
    }


def refs(expr: dict) -> list[str]:
    """按首次出现顺序收集表达式引用的全部格名。"""
    op = expr["op"]
    if op == "const":
        return []
    if op == "cell":
        return [expr["name"]]
    if op in ("add", "sub", "eq"):
        out: list[str] = []
        for sub in (expr["a"], expr["b"]):
            for name in refs(sub):
                if name not in out:
                    out.append(name)
        return out
    out = []
    for sub in (expr["c"], expr["t"], expr["f"]):
        for name in refs(sub):
            if name not in out:
                out.append(name)
    return out


def evaluate(expr: dict, env: dict[str, int]) -> int:
    """在完整赋值环境下求整数结果；缺格或类型不符抛 ExprError。"""
    op = expr["op"]
    if op == "const":
        return expr["value"]
    if op == "cell":
        name = expr["name"]
        if name not in env:
            raise ExprError(f"求值时格 {name!r} 尚未赋值")
        return env[name]
    if op == "add":
        return evaluate(expr["a"], env) + evaluate(expr["b"], env)
    if op == "sub":
        return evaluate(expr["a"], env) - evaluate(expr["b"], env)
    if op == "eq":
        return 1 if evaluate(expr["a"], env) == evaluate(expr["b"], env) else 0
    cond = evaluate(expr["c"], env)
    return evaluate(expr["t"] if cond != 0 else expr["f"], env)


def partial_evaluate(expr: dict, env: dict[str, int]) -> Optional[int]:
    """部分求值：信息不足返回 None，已能判定违例则返回 0 等具体值。

    ite 在条件未知时两支都可能被取，故同样返回 None；条件已知则只追一支。
    """
    op = expr["op"]
    if op == "const":
        return expr["value"]
    if op == "cell":
        return env.get(expr["name"])
    if op in ("add", "sub", "eq"):
        a = partial_evaluate(expr["a"], env)
        b = partial_evaluate(expr["b"], env)
        if a is None or b is None:
            return None
        if op == "add":
            return a + b
        if op == "sub":
            return a - b
        return 1 if a == b else 0
    cond = partial_evaluate(expr["c"], env)
    if cond is None:
        return None
    branch = expr["t"] if cond != 0 else expr["f"]
    return partial_evaluate(branch, env)


def const(v: int) -> dict:
    return {"op": "const", "value": v}


def cell(name: str) -> dict:
    return {"op": "cell", "name": name}


def add(a: dict, b: dict) -> dict:
    return {"op": "add", "a": a, "b": b}


def sub(a: dict, b: dict) -> dict:
    return {"op": "sub", "a": a, "b": b}


def eq(a: dict, b: dict) -> dict:
    return {"op": "eq", "a": a, "b": b}


def ite(c: dict, t: dict, f: dict) -> dict:
    return {"op": "ite", "c": c, "t": t, "f": f}
