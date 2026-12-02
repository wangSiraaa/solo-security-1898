"""表结构校验与合法填写枚举。

退件原因（reason）集中定义，供档案席与封存条引用：

- ``DUP_CELL`` / ``UNKNOWN_CELL``  格名重复或引用了不存在的格
- ``BAD_DOMAIN``                  待填私格的有限整数定义域不合法
- ``CYCLE``                       格间引用成环，无法重建 DAG
- ``SEASON_MISPLACED``            季别错置：引用了更晚季别的格
- ``ARCHIVE_CONFLICT``            归档实值与定义域/表达式/限制冲突
- ``EMPTY_LEGAL_SET``             不存在任何合法填写
- ``BAD_COLUMN``                  摘要栏/请求列自身不合法
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .expr import ExprError, evaluate, parse, partial_evaluate, refs

# 退件原因码
DUP_CELL = "DUP_CELL"
UNKNOWN_CELL = "UNKNOWN_CELL"
BAD_DOMAIN = "BAD_DOMAIN"
CYCLE = "CYCLE"
SEASON_MISPLACED = "SEASON_MISPLACED"
ARCHIVE_CONFLICT = "ARCHIVE_CONFLICT"
EMPTY_LEGAL_SET = "EMPTY_LEGAL_SET"
BAD_COLUMN = "BAD_COLUMN"

REASON_TEXT = {
    DUP_CELL: "格名重复",
    UNKNOWN_CELL: "引用了表中不存在的格",
    BAD_DOMAIN: "待填私格定义域不是非空有限整数表",
    CYCLE: "格间引用成环，无法重建有向无环图",
    SEASON_MISPLACED: "季别错置：表达式引用了更晚季别的格",
    ARCHIVE_CONFLICT: "归档实值与定义域、表达式或跨格限制冲突",
    EMPTY_LEGAL_SET: "不存在任何合法填写，归档实值无从生成",
    BAD_COLUMN: "摘要栏或请求列定义不合法",
}


class TableError(ValueError):
    def __init__(self, reason: str, detail: str):
        super().__init__(f"{REASON_TEXT.get(reason, reason)}：{detail}")
        self.reason = reason
        self.detail = detail


@dataclass(frozen=True)
class Cell:
    name: str
    kind: str  # "input" | "derived"
    season: int
    domain: tuple[int, ...]
    expr: dict | None


@dataclass(frozen=True)
class Column:
    cid: str
    name: str
    cost: int | None  # 请求列没有披露代价
    boolean: bool
    expr: dict


@dataclass
class Table:
    case_id: str
    title: str
    cells: dict[str, Cell]
    order: list[str]                      # 表中声明顺序
    topo_order: list[str]                 # 被引用格在前的拓扑序
    input_order: list[str]
    constraints: list[dict]
    summaries: dict[str, Column]
    summary_order: list[str]
    requests: dict[str, Column]
    request_order: list[str]
    archived: dict[str, int]
    raw: dict = field(repr=False, default_factory=dict)

    # ---- 单份填写上的派生计算 ----
    def complete(self, inputs: dict[str, int]) -> dict[str, int]:
        """由输入格赋值按拓扑序逐格派生，返回全格赋值。"""
        env: dict[str, int] = {}
        for name in self.input_order:
            env[name] = inputs[name]
        for name in self.topo_order:
            cell = self.cells[name]
            if cell.kind == "derived":
                env[name] = evaluate(cell.expr, env)
        return env

    def satisfies(self, env: dict[str, int]) -> bool:
        return all(evaluate(expr, env) != 0 for expr in self.constraints)

    def legal_fillings(self) -> list[dict[str, int]]:
        """枚举全部合法填写（全格赋值），按输入格取值组合的字典序。"""
        results: list[dict[str, int]] = []
        current: dict[str, int] = {}

        def dfs(i: int) -> None:
            # 限制一旦被已赋值格确定为假，立即剪枝
            for expr in self.constraints:
                val = partial_evaluate(expr, current)
                if val is not None and val == 0:
                    return
            if i == len(self.input_order):
                env = self.complete(current)
                if self.satisfies(env):
                    results.append(dict(env))
                return
            name = self.input_order[i]
            for value in self.cells[name].domain:
                current[name] = value
                dfs(i + 1)
            current.pop(name, None)

        dfs(0)
        return results

    def column_values(self, filling: dict[str, int]) -> tuple[dict[str, int], dict[str, int]]:
        summary_vals = {cid: evaluate(col.expr, filling)
                        for cid, col in self.summaries.items()}
        request_vals = {cid: evaluate(col.expr, filling)
                        for cid, col in self.requests.items()}
        return summary_vals, request_vals

    def archived_answers(self) -> dict[str, int]:
        return {cid: evaluate(col.expr, self.archived)
                for cid, col in self.requests.items()}


def _toposort(cells: dict[str, Cell], order: list[str]) -> list[str]:
    indeg = {name: 0 for name in order}
    dependents: dict[str, list[str]] = {name: [] for name in order}
    for name in order:
        cell = cells[name]
        if cell.expr is None:
            continue
        for dep in refs(cell.expr):
            indeg[name] += 1
            dependents[dep].append(name)
    ready = [name for name in order if indeg[name] == 0]
    out: list[str] = []
    while ready:
        # 取声明顺序最靠前的，保证顺序确定
        ready.sort(key=order.index)
        name = ready.pop(0)
        out.append(name)
        for nxt in dependents[name]:
            indeg[nxt] -= 1
            if indeg[nxt] == 0:
                ready.append(nxt)
    if len(out) != len(order):
        stuck = [name for name in order if name not in out]
        raise TableError(CYCLE, f"涉及格 {', '.join(stuck)}")
    return out


def build_table(spec: dict[str, Any]) -> Table:
    """从纯数据规格重建表；任何见证缺口都以 TableError 退回档案席。"""
    case_id = str(spec.get("case_id", "未编号"))
    title = str(spec.get("title", ""))
    raw_cells = spec.get("cells")
    if not isinstance(raw_cells, list) or not raw_cells:
        raise TableError(BAD_DOMAIN, "cells 必须是非空列表")

    cells: dict[str, Cell] = {}
    order: list[str] = []
    for entry in raw_cells:
        name = entry.get("name")
        if not isinstance(name, str) or not name:
            raise TableError(UNKNOWN_CELL, f"非法格名 {entry!r}")
        if name in cells:
            raise TableError(DUP_CELL, f"格 {name} 重复声明")
        kind = entry.get("kind")
        if kind not in ("input", "derived"):
            raise TableError(BAD_DOMAIN, f"格 {name} 的 kind 必须是 input/derived")
        season = entry.get("season")
        if not isinstance(season, int) or isinstance(season, bool):
            raise TableError(BAD_DOMAIN, f"格 {name} 的 season 必须是整数")
        expr = None
        domain: tuple[int, ...] = ()
        if kind == "input":
            raw_domain = entry.get("domain")
            if (not isinstance(raw_domain, list) or not raw_domain
                    or any(not isinstance(v, int) or isinstance(v, bool) for v in raw_domain)
                    or len(set(raw_domain)) != len(raw_domain)):
                raise TableError(BAD_DOMAIN, f"格 {name} 需要非空、互不重复的整数定义域")
            domain = tuple(raw_domain)
        else:
            try:
                expr = parse(entry.get("expr"), f"cells[{name}].expr")
            except ExprError as exc:
                raise TableError(BAD_COLUMN, str(exc)) from exc
        cells[name] = Cell(name, kind, season, domain, expr)
        order.append(name)

    # 引用解析 + 季别
    for name in order:
        cell = cells[name]
        if cell.expr is None:
            continue
        for dep in refs(cell.expr):
            if dep not in cells:
                raise TableError(UNKNOWN_CELL, f"格 {name} 引用了不存在的 {dep}")
            if cells[dep].season > cell.season:
                raise TableError(
                    SEASON_MISPLACED,
                    f"格 {name}（季 {cell.season}）引用更晚季的 {dep}（季 {cells[dep].season}）",
                )

    topo = _toposort(cells, order)
    input_order = [name for name in order if cells[name].kind == "input"]
    if not input_order:
        raise TableError(BAD_DOMAIN, "表中没有任何待填私格")

    constraints: list[dict] = []
    for i, raw in enumerate(spec.get("constraints", [])):
        try:
            expr = parse(raw, f"constraints[{i}]")
        except ExprError as exc:
            raise TableError(BAD_COLUMN, str(exc)) from exc
        for dep in refs(expr):
            if dep not in cells:
                raise TableError(UNKNOWN_CELL, f"限制 {i} 引用了不存在的 {dep}")
        constraints.append(expr)

    def load_columns(section: str, allow_cost: bool) -> tuple[dict[str, Column], list[str]]:
        cols: dict[str, Column] = {}
        col_order: list[str] = []
        for entry in spec.get(section, []):
            cid = entry.get("id")
            if not isinstance(cid, str) or not cid or cid in cols:
                raise TableError(BAD_COLUMN, f"{section} 存在非法或重复 id：{entry!r}")
            cname = entry.get("name")
            if not isinstance(cname, str) or not cname:
                raise TableError(BAD_COLUMN, f"{section}[{cid}] 缺少名称")
            cost = None
            if allow_cost:
                cost = entry.get("cost")
                if not isinstance(cost, int) or isinstance(cost, bool) or cost <= 0:
                    raise TableError(BAD_COLUMN, f"摘要 {cid} 的披露代价必须是正整数")
            try:
                expr = parse(entry.get("expr"), f"{section}[{cid}].expr")
            except ExprError as ExprErr:
                raise TableError(BAD_COLUMN, str(ExprErr)) from ExprErr
            for dep in refs(expr):
                if dep not in cells:
                    raise TableError(UNKNOWN_CELL, f"{section}[{cid}] 引用了不存在的 {dep}")
            cols[cid] = Column(cid, cname, cost, bool(entry.get("boolean", False)), expr)
            col_order.append(cid)
        return cols, col_order

    summaries, summary_order = load_columns("permitted_summaries", True)
    requests, request_order = load_columns("requests", False)
    if not summaries:
        raise TableError(BAD_COLUMN, "案主未列出任何可援引摘要栏")
    if not requests:
        raise TableError(BAD_COLUMN, "申请没有任何请求列")

    # 归档实值：逐格核对
    raw_archived = spec.get("archived")
    if not isinstance(raw_archived, dict):
        raise TableError(ARCHIVE_CONFLICT, "缺少归档实值映射")
    archived: dict[str, int] = {}
    for name in order:
        if name not in raw_archived:
            raise TableError(ARCHIVE_CONFLICT, f"归档实值缺格 {name}")
        value = raw_archived[name]
        if not isinstance(value, int) or isinstance(value, bool):
            raise TableError(ARCHIVE_CONFLICT, f"格 {name} 的归档实值不是整数")
        cell = cells[name]
        if cell.kind == "input" and value not in cell.domain:
            raise TableError(ARCHIVE_CONFLICT,
                             f"输入格 {name} 的归档实值 {value} 不在定义域 {list(cell.domain)} 内")
        archived[name] = value

    table = Table(case_id, title, cells, order, topo, input_order,
                  constraints, summaries, summary_order, requests,
                  request_order, archived, raw=spec)

    # 先确认定义域与限制的交集非空；空集时归档值无论如何都无从生成
    if not table.legal_fillings():
        raise TableError(EMPTY_LEGAL_SET, "定义域与限制的交集为空")

    # 再逐格核对归档实值：派生格必须能由归档输入重演，且全部限制成立
    rebuilt = table.complete({n: archived[n] for n in input_order})
    for name in order:
        if rebuilt[name] != archived[name]:
            raise TableError(
                ARCHIVE_CONFLICT,
                f"派生格 {name} 归档值 {archived[name]}，"
                f"按表达式重演应为 {rebuilt[name]}",
            )
    if not table.satisfies(archived):
        raise TableError(ARCHIVE_CONFLICT, "归档实值不满足全部跨格限制")
    return table
