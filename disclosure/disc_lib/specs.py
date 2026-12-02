"""本案规格：题面费用表、变异请求列、重新报价与复办的相互制约表。

全部规格都是纯数据（dict/list/整数/字符串），可直接 JSON 落盘，
离线机器拿到同一份规格即可独立重演，不依赖馆内计算底单。
"""
from __future__ import annotations

import copy
from typing import Any

from .expr import add, cell, const, eq, ite, sub

# 布尔判等小工具：1 表示“是”，0 表示“否”
IS_ZERO = lambda name: eq(cell(name), const(0))  # noqa: E731


def _two_fee_table(case_id: str, title: str, request_expr: dict,
                   request_name: str, cost_c: int,
                   archived: dict[str, int]) -> dict[str, Any]:
    """两笔费用（各取 0/1/2）的旧季工表骨架。

    含一个派生格 zero_count（用加、判等、条件选择全套算符重建），
    丙栏即援引该派生格，保证“常数、加减、判等、条件选择”均被覆盖。
    """
    return {
        "case_id": case_id,
        "title": title,
        "cells": [
            {"name": "fee1", "kind": "input", "season": 1, "domain": [0, 1, 2]},
            {"name": "fee2", "kind": "input", "season": 1, "domain": [0, 1, 2]},
            {
                # zero_count = ite(fee1==0, 1, 0) + ite(fee2==0, 1, 0)
                "name": "zero_count",
                "kind": "derived",
                "season": 1,
                "expr": add(
                    ite(IS_ZERO("fee1"), const(1), const(0)),
                    ite(IS_ZERO("fee2"), const(1), const(0)),
                ),
            },
        ],
        "constraints": [],
        "permitted_summaries": [
            {"id": "A", "name": "第一笔是否为零", "cost": 1,
             "boolean": True, "expr": IS_ZERO("fee1")},
            {"id": "B", "name": "第二笔是否为零", "cost": 1,
             "boolean": True, "expr": IS_ZERO("fee2")},
            {"id": "C", "name": "为零笔数合计", "cost": cost_c,
             "boolean": False, "expr": cell("zero_count")},
        ],
        "requests": [
            {"id": "Q1", "name": request_name, "boolean": True,
             "expr": request_expr},
        ],
        "archived": archived,
    }


def case_a_baseline() -> dict[str, Any]:
    """题面底单：恰有一笔为零？甲乙各一分、丙五分；实存 (1,2)，应答否。"""
    return _two_fee_table(
        "A-two-fee-zero-count",
        "两笔费用旧季工表：恰有一笔为零",
        eq(cell("zero_count"), const(1)),
        "恰有一笔为零吗",
        cost_c=5,
        archived={"fee1": 1, "fee2": 2, "zero_count": 0},
    )


def case_b_equality_request() -> dict[str, Any]:
    """请求列改成“两笔数额相等吗”：(1,1) 与 (1,2) 三栏全同而答数不同，退件。"""
    return _two_fee_table(
        "B-two-fee-equality-request",
        "两笔费用旧季工表：两笔数额相等（见证缺口）",
        eq(cell("fee1"), cell("fee2")),
        "两笔数额相等吗",
        cost_c=5,
        archived={"fee1": 1, "fee2": 2, "zero_count": 0},
    )


def case_c_requote() -> dict[str, Any]:
    """沿用问零笔数的旧季底单，丙改价一分：最低价改为丙单栏。"""
    spec = case_a_baseline()
    spec["case_id"] = "C-two-fee-requote"
    spec["title"] = "两笔费用旧季工表重新报价：丙降为一分"
    for col in spec["permitted_summaries"]:
        if col["id"] == "C":
            col["cost"] = 1
    return spec


def case_d_three_fee_redo() -> dict[str, Any]:
    """馆方换一组相互制约的费用格复办：三笔费用，限制总和恰为 2。

    三个零值指示栏（丁戊己，各一分）单独或两两都不够：例如 (0,1,1) 与
    (0,0,2) 在丁、戊上同值而请求答数不同；三栏联立（三分）才可决定。
    零笔数栏（庚，四分）单栏即够，但总价更贵。
    实存 (0,1,1)，对“恰有一笔为零吗”应答是。
    """
    # total = ((g1 + g2) + g3)，约束 total == 2
    total_expr = add(add(cell("g1"), cell("g2")), cell("g3"))
    return {
        "case_id": "D-three-fee-sum-constrained",
        "title": "三笔费用相互制约复办案：总和恰为二",
        "cells": [
            {"name": "g1", "kind": "input", "season": 1, "domain": [0, 1, 2]},
            {"name": "g2", "kind": "input", "season": 1, "domain": [0, 1, 2]},
            {"name": "g3", "kind": "input", "season": 1, "domain": [0, 1, 2]},
            {
                "name": "total_fee",
                "kind": "derived",
                "season": 1,
                "expr": total_expr,
            },
            {
                # 用减法演示 sub：余额额度 = 2 - total_fee，合法填写恒为 0
                "name": "headroom",
                "kind": "derived",
                "season": 1,
                "expr": sub(const(2), cell("total_fee")),
            },
            {
                "name": "zero_count3",
                "kind": "derived",
                "season": 1,
                "expr": add(
                    add(ite(IS_ZERO("g1"), const(1), const(0)),
                        ite(IS_ZERO("g2"), const(1), const(0))),
                    ite(IS_ZERO("g3"), const(1), const(0)),
                ),
            },
        ],
        "constraints": [eq(cell("total_fee"), const(2))],
        "permitted_summaries": [
            {"id": "Ding", "name": "第一笔是否为零", "cost": 1,
             "boolean": True, "expr": IS_ZERO("g1")},
            {"id": "Wu", "name": "第二笔是否为零", "cost": 1,
             "boolean": True, "expr": IS_ZERO("g2")},
            {"id": "Ji", "name": "第三笔是否为零", "cost": 1,
             "boolean": True, "expr": IS_ZERO("g3")},
            {"id": "Geng", "name": "为零笔数合计", "cost": 4,
             "boolean": False, "expr": cell("zero_count3")},
        ],
        "requests": [
            {"id": "Q1", "name": "恰有一笔为零吗", "boolean": True,
             "expr": eq(cell("zero_count3"), const(1))},
        ],
        "archived": {
            "g1": 0, "g2": 1, "g3": 1,
            "total_fee": 2, "headroom": 0, "zero_count3": 1,
        },
    }


# ---------------- 退件（档案席）与同价决胜的负面/边界规格 ----------------

def case_e_cycle() -> dict[str, Any]:
    """引用成环：x 依赖 y、y 又依赖 x。"""
    return {
        "case_id": "E-cycle-rejected",
        "title": "成环退件案",
        "cells": [
            {"name": "x", "kind": "derived", "season": 1,
             "expr": add(cell("y"), const(1))},
            {"name": "y", "kind": "derived", "season": 1,
             "expr": add(cell("x"), const(1))},
            {"name": "z", "kind": "input", "season": 1, "domain": [0, 1]},
        ],
        "constraints": [],
        "permitted_summaries": [
            {"id": "S", "name": "z 值", "cost": 1,
             "boolean": False, "expr": cell("z")},
        ],
        "requests": [
            {"id": "Q", "name": "z 是否为一", "boolean": True,
             "expr": eq(cell("z"), const(1))},
        ],
        "archived": {"x": 1, "y": 2, "z": 0},
    }


def case_f_season() -> dict[str, Any]:
    """季别错置：季 1 的格引用了季 2 才出现的格。"""
    return {
        "case_id": "F-season-rejected",
        "title": "季别错置退件案",
        "cells": [
            {"name": "early", "kind": "derived", "season": 1,
             "expr": add(cell("late"), const(1))},
            {"name": "late", "kind": "input", "season": 2, "domain": [0, 1, 2]},
        ],
        "constraints": [],
        "permitted_summaries": [
            {"id": "S", "name": "late 值", "cost": 1,
             "boolean": False, "expr": cell("late")},
        ],
        "requests": [
            {"id": "Q", "name": "late 是否为零", "boolean": True,
             "expr": eq(cell("late"), const(0))},
        ],
        "archived": {"early": 2, "late": 1},
    }


def case_g_archive_conflict() -> dict[str, Any]:
    """归档实值冲突：派生格按表达式应为 1，归档却写成 2。"""
    spec = case_a_baseline()
    spec["case_id"] = "G-archive-conflict-rejected"
    spec["title"] = "归档实值冲突退件案"
    spec["archived"] = {"fee1": 1, "fee2": 0, "zero_count": 2}  # 实际应为 1
    return spec


def case_h_lexicographic_tiebreak() -> dict[str, Any]:
    """同价同栏数决胜：三个一分许可各漏一分信息，单栏均不够，任两栏都够。

    两输入格 x、y 各取 0/1（共四份合法填写）：
      甲报 x、乙报 y、丙报 x⊕y（以 ite/判等表达），三栏各一分；
      丁报完整组合编码 2x+y，四分，单栏即足以决定全部请求。
    请求列为“x 为一吗”与“完整组合码为一吗”两项：
      单看甲漏 y、单看乙漏 x、单看丙（异或）也分不出 (1,0) 与 (0,1)；
      任两栏联立即可还原 (x,y)。三个两栏组合同价同栏数，
      按排序后栏号 (1,2) 取 甲+乙。
    """
    def xor_of(a: str, b: str) -> dict[str, Any]:
        return ite(eq(cell(a), cell(b)), const(0), const(1))

    # 完整组合码 combo = 2x + y
    combo_expr = add(add(cell("x"), cell("x")), cell("y"))
    return {
        "case_id": "H-lexicographic-tiebreak",
        "title": "同价同栏数按栏号决胜案",
        "cells": [
            {"name": "x", "kind": "input", "season": 1, "domain": [0, 1]},
            {"name": "y", "kind": "input", "season": 1, "domain": [0, 1]},
            {"name": "xor_xy", "kind": "derived", "season": 1,
             "expr": xor_of("x", "y")},
            {"name": "combo", "kind": "derived", "season": 1,
             "expr": combo_expr},
        ],
        "constraints": [],
        "permitted_summaries": [
            {"id": "Jia", "name": "首格原值", "cost": 1,
             "boolean": False, "expr": cell("x")},
            {"id": "Yi", "name": "次格原值", "cost": 1,
             "boolean": False, "expr": cell("y")},
            {"id": "Bing", "name": "两格异或", "cost": 1,
             "boolean": False, "expr": cell("xor_xy")},
            {"id": "Ding", "name": "完整组合编码", "cost": 4,
             "boolean": False, "expr": cell("combo")},
        ],
        "requests": [
            {"id": "Q1", "name": "首格为一吗", "boolean": True,
             "expr": eq(cell("x"), const(1))},
            {"id": "Q2", "name": "完整组合码为一吗", "boolean": True,
             "expr": eq(cell("combo"), const(1))},
        ],
        "archived": {"x": 1, "y": 0, "xor_xy": 1, "combo": 2},
    }


def case_i_empty_legal_set() -> dict[str, Any]:
    """限制自相矛盾：要求 fee1 既为零又非零，合法填写集合为空。

    归档实值 (1,1) 自身满足定义域与派生表达式，问题只在限制的交集为空，
    因而以 EMPTY_LEGAL_SET（而非归档冲突）退件。
    """
    spec = case_a_baseline()
    spec["case_id"] = "I-empty-legal-set-rejected"
    spec["title"] = "无合法填写退件案"
    spec["archived"] = {"fee1": 1, "fee2": 1, "zero_count": 0}
    spec["constraints"] = [
        IS_ZERO("fee1"),
        eq(IS_ZERO("fee1"), const(0)),
    ]
    return spec


ALL_SPECS = {
    "A": case_a_baseline,
    "B": case_b_equality_request,
    "C": case_c_requote,
    "D": case_d_three_fee_redo,
    "E": case_e_cycle,
    "F": case_f_season,
    "G": case_g_archive_conflict,
    "H": case_h_lexicographic_tiebreak,
    "I": case_i_empty_legal_set,
}


def requote(spec: dict[str, Any], new_costs: dict[str, int]) -> dict[str, Any]:
    """对同一张表换报价：复用全部填写与表结构，仅改披露代价。"""
    out = copy.deepcopy(spec)
    for col in out["permitted_summaries"]:
        if col["id"] in new_costs:
            cost = new_costs[col["id"]]
            if not isinstance(cost, int) or cost <= 0:
                raise ValueError("披露代价必须是正整数")
            col["cost"] = cost
    return out
