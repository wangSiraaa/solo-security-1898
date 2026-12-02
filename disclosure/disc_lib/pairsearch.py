"""不留全量填写时的回溯式冲突对搜索（题目所述第二种办法）。

馆里若不打算保存全部合法填写，可只对“某组摘要是否存在两份同时合法、
摘要一致而答数不同的填写”作答。本模块用带剪枝的对称回溯实现：

- 同时构造两份填写 A、B，按输入格逐格试值；
- 限制一旦被已赋值格确定为假，该试值立即剪枝；
- 摘要栏一旦能算出且两份取值不同，立即剪枝；
- 全部输入格定完后，两份都必须合法，且至少一个请求列答数不同；
- 找到时只须留存构成冲突的这两份，内卷不必保存全量填写。

搜索使用部分求值（``partial_evaluate``），未赋值格不阻断剪枝。
"""
from __future__ import annotations

from typing import Any, Optional

from .expr import evaluate, partial_evaluate
from .table import Table


def _constraints_alive(table: Table, env: dict[str, int]) -> bool:
    for expr in table.constraints:
        val = partial_evaluate(expr, env)
        if val is not None and val == 0:
            return False
    return True


def _summaries_may_match(table: Table, summary_ids: list[str],
                         env_a: dict[str, int], env_b: dict[str, int]) -> bool:
    for cid in summary_ids:
        expr = table.summaries[cid].expr
        va = partial_evaluate(expr, env_a)
        vb = partial_evaluate(expr, env_b)
        if va is not None and vb is not None and va != vb:
            return False
    return True


def find_conflict_pair(table: Table, summary_ids: list[str]
                       ) -> Optional[dict[str, Any]]:
    """搜索两份合法填写：摘要一致但至少一个请求列答数不同。

    成功返回两份完整赋值与各自答数；不存在这样的对则返回 None，
    即该子集足以决定全部请求列。
    """
    order = table.input_order
    env_a: dict[str, int] = {}
    env_b: dict[str, int] = {}

    def dfs(i: int) -> Optional[tuple[dict[str, int], dict[str, int]]]:
        if not _constraints_alive(table, env_a):
            return None
        if not _constraints_alive(table, env_b):
            return None
        if not _summaries_may_match(table, summary_ids, env_a, env_b):
            return None
        if i == len(order):
            full_a = table.complete(env_a)
            full_b = table.complete(env_b)
            if not table.satisfies(full_a) or not table.satisfies(full_b):
                return None
            req_a = {cid: evaluate(table.requests[cid].expr, full_a)
                     for cid in table.request_order}
            req_b = {cid: evaluate(table.requests[cid].expr, full_b)
                     for cid in table.request_order}
            if req_a == req_b:
                return None
            # 终局再确认摘要确实逐项相等
            for cid in summary_ids:
                if evaluate(table.summaries[cid].expr, full_a) != \
                        evaluate(table.summaries[cid].expr, full_b):
                    return None
            return full_a, full_b

        name = order[i]
        domain = table.cells[name].domain
        for va in domain:
            env_a[name] = va
            for vb in domain:
                env_b[name] = vb
                found = dfs(i + 1)
                if found is not None:
                    return found
            env_b.pop(name, None)
        env_a.pop(name, None)
        return None

    found = dfs(0)
    if found is None:
        return None
    full_a, full_b = found
    return {
        "summary_ids": list(summary_ids),
        "filling_a": dict(sorted(full_a.items())),
        "filling_b": dict(sorted(full_b.items())),
        "shared_summary": {
            cid: evaluate(table.summaries[cid].expr, full_a)
            for cid in summary_ids
        },
        "requests_a": {cid: evaluate(table.requests[cid].expr, full_a)
                       for cid in table.request_order},
        "requests_b": {cid: evaluate(table.requests[cid].expr, full_b)
                       for cid in table.request_order},
    }
