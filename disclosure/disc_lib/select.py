"""选栏核算：按候选摘要值重新分组，逐组比对请求答数。

办法（题目所述第一种，内卷留全量合法填写）：

1. 复核员把合法填写一次列全；
2. 对每个许可子集，按该子集的摘要值把填写重新分组；
3. 任一组内出现两份请求答数不同的填写，该子集即“不够”，
   这一对填写就是可随时调回内卷的反例；
4. 在全部“够”的子集里按 (总价, 栏数, 排序后栏号) 取最优。

内卷因此能为任一更便宜但不够的组合调出一对反例：
所有比最优便宜的子集都必然不够，其反例已逐组记录在案。
"""
from __future__ import annotations

from dataclasses import dataclass
from itertools import combinations
from typing import Any

from .table import Table


@dataclass(frozen=True)
class Filling:
    index: int
    cells: dict[str, int]
    summaries: tuple[int, ...]   # 按 table.summary_order
    requests: tuple[int, ...]    # 按 table.request_order


def enumerate_fillings(table: Table) -> list[Filling]:
    rows: list[Filling] = []
    for index, env in enumerate(table.legal_fillings()):
        sv, rv = table.column_values(env)
        rows.append(Filling(
            index=index,
            cells=dict(sorted(env.items())),
            summaries=tuple(sv[cid] for cid in table.summary_order),
            requests=tuple(rv[cid] for cid in table.request_order),
        ))
    return rows


def _column_numbers(table: Table, cids: tuple[str, ...]) -> list[int]:
    pos = {cid: i + 1 for i, cid in enumerate(table.summary_order)}
    return sorted(pos[cid] for cid in cids)


def analyze_subset(table: Table, rows: list[Filling],
                   cids: tuple[str, ...]) -> dict[str, Any]:
    """分析单个许可子集：是否足够，并在不够时记录逐组冲突对。"""
    idx = [table.summary_order.index(cid) for cid in cids]
    cost = sum(table.summaries[cid].cost for cid in cids)  # type: ignore[arg-type]

    groups: dict[tuple[int, ...], list[int]] = {}
    for row in rows:
        key = tuple(row.summaries[i] for i in idx)
        groups.setdefault(key, []).append(row.index)

    conflict_pairs: list[dict[str, Any]] = []
    for key, members in sorted(groups.items()):
        answers: dict[tuple[int, ...], int] = {}
        for fi in members:
            req = rows[fi].requests
            if req not in answers:
                answers[req] = fi
        if len(answers) > 1:
            # 取最先出现的两种不同答数，组成可重演的反例
            distinct = sorted(answers.items(), key=lambda kv: kv[1])
            i_first = distinct[0][1]
            i_second = distinct[1][1]
            conflict_pairs.append({
                "summary_signature": list(key),
                "summary_ids": list(cids),
                "filling_a_index": i_first,
                "filling_b_index": i_second,
                "requests_a": list(rows[i_first].requests),
                "requests_b": list(rows[i_second].requests),
            })

    return {
        "summary_ids": list(cids),
        "column_numbers": _column_numbers(table, cids),
        "total_cost": cost,
        "group_count": len(groups),
        "sufficient": not conflict_pairs,
        "conflict_pairs": conflict_pairs,
    }


def analyze(table: Table) -> dict[str, Any]:
    """枚举全部许可子集并选出最低价依据。"""
    rows = enumerate_fillings(table)
    n = len(table.summary_order)

    # 归档实值对应哪一份合法填写（必然存在，build_table 已保证它自身合法）
    archived_sv, archived_rv = table.column_values(table.archived)
    archived_signature = tuple(archived_sv[cid] for cid in table.summary_order)
    archived_index = next(
        (r.index for r in rows
         if r.cells == dict(sorted(table.archived.items()))),
        None,
    )

    subsets: list[dict[str, Any]] = []
    for size in range(n + 1):
        for chosen in combinations(range(n), size):
            cids = tuple(table.summary_order[i] for i in chosen)
            subsets.append(analyze_subset(table, rows, cids))

    # 选栏次序：总价 → 栏数 → 排序后的栏号（字典序）
    def sort_key(s: dict[str, Any]) -> tuple[int, int, list[int]]:
        return (s["total_cost"], len(s["summary_ids"]), s["column_numbers"])

    subsets.sort(key=sort_key)
    sufficient = [s for s in subsets if s["sufficient"]]
    chosen = sufficient[0] if sufficient else None
    full_set = next(s for s in subsets if len(s["summary_ids"]) == n)

    if chosen is not None:
        # 所有更便宜的组合都不够，逐组反例已在各自 conflict_pairs 中
        cheaper_bad = [
            {
                "summary_ids": s["summary_ids"],
                "column_numbers": s["column_numbers"],
                "total_cost": s["total_cost"],
                "first_conflict": s["conflict_pairs"][0],
            }
            for s in subsets
            if not s["sufficient"]
            and (s["total_cost"], len(s["summary_ids"]), s["column_numbers"])
            < sort_key(chosen)
        ]
    else:
        cheaper_bad = []

    return {
        "filling_count": len(rows),
        "fillings": [
            {
                "index": r.index,
                "cells": r.cells,
                "summary_values": dict(zip(table.summary_order, r.summaries)),
                "request_values": dict(zip(table.request_order, r.requests)),
            }
            for r in rows
        ],
        "archived_filling_index": archived_index,
        "archived_summary_signature": dict(zip(table.summary_order, archived_signature)),
        "archived_request_values": dict(archived_rv),
        "subsets": subsets,
        "chosen": chosen,
        "full_set_sufficient": full_set["sufficient"],
        "full_set_conflict": full_set["conflict_pairs"],
        "cheaper_insufficient": cheaper_bad,
    }
