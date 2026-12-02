"""离线复核：另一台离线机器上的独立重算。

复核员不信任内卷里已经写好的结论，只信任内卷携带的原始表规格，
然后把每一步独立重演一遍：

1. 重建 DAG（成环、季别错置、定义域问题在此直接暴露）；
2. 重新枚举全部合法填写，逐份复算摘要与请求值，与内卷记录比对；
3. 逐子集重新分组并验证冲突对（反例必须真的合法、摘要一致、答数不同）；
4. 重新执行 (总价, 栏数, 栏号) 选栏，确认与内卷结论一致；
5. 复算归档实值的请求答数；
6. 若有回执，核对哈希绑定、字段白名单与回执内容。
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

from .casefile import (
    ANSWER_KEYS,
    RECEIPT_KEYS,
    SEALED_KEYS,
    BOOL_LABELS,
    canonical_json,
    load_json,
    sha256_bytes,
)
from .select import analyze, enumerate_fillings
from .table import Table, TableError, build_table


class VerificationError(AssertionError):
    pass


def _check(cond: bool, message: str) -> None:
    if not cond:
        raise VerificationError(message)


def verify_casefile(casefile: dict[str, Any]) -> Table | None:
    _check(casefile.get("schema") == "disclosure-case/v1", "内卷 schema 不符")

    # 入口即退件的内卷：表规格本身见证不完备，独立重算必须撞上同一原因码
    if casefile.get("method") == "rejected-at-intake":
        _check(casefile["status"] == "sealed", "入口退件内卷状态应为封存")
        try:
            build_table(casefile["spec"])
        except TableError as exc:
            _check(exc.reason == casefile["reject_reason_code"],
                   f"退件原因码复算不符：{exc.reason} != {casefile['reject_reason_code']}")
            return None
        raise VerificationError("原表复算竟然通过，与退件记录矛盾")

    table = build_table(casefile["spec"])  # 成环/季别/归档冲突在此退件

    # 1. 全量填写独立重算
    rows = enumerate_fillings(table)
    _check(len(rows) == casefile["legal_filling_count"], "合法填写总数不符")
    _check(len(rows) == len(casefile["legal_fillings"]), "内卷填写行数不符")
    for recomputed, stored in zip(rows, [_row_from_record(r) for r in casefile["legal_fillings"]]):
        _check(recomputed == stored, f"第 {recomputed.index} 份填写复算不符")

    # 归档实值必须恰是其中一份合法填写
    archived_cells = dict(sorted(table.archived.items()))
    match = [r.index for r in rows if r.cells == archived_cells]
    _check(len(match) == 1, "归档实值无法对应到唯一合法填写")
    _check(casefile["archived_filling_index"] == match[0], "归档填写索引不符")

    # 2. 逐子集独立重算并验证记录的冲突对都是真反例
    fresh = analyze(table)
    fresh_by_ids = {
        tuple(sorted(s["summary_ids"])): s for s in fresh["subsets"]
    }
    for stored_subset in casefile["subset_analysis"]:
        key = tuple(sorted(stored_subset["summary_ids"]))
        fresh_subset = fresh_by_ids[key]
        _check(stored_subset["sufficient"] == fresh_subset["sufficient"],
               f"子集 {list(key)} 充分性复算不符")
        _check(stored_subset["total_cost"] == fresh_subset["total_cost"],
               f"子集 {list(key)} 总价复算不符")
        _check(stored_subset["group_count"] == fresh_subset["group_count"],
               f"子集 {list(key)} 分组数复算不符")
        for pair in stored_subset["conflict_pairs"]:
            a = rows[pair["filling_a_index"]]
            b = rows[pair["filling_b_index"]]
            idx = [table.summary_order.index(cid) for cid in pair["summary_ids"]]
            sig_a = tuple(a.summaries[i] for i in idx)
            sig_b = tuple(b.summaries[i] for i in idx)
            _check(sig_a == sig_b == tuple(pair["summary_signature"]),
                   f"子集 {list(key)} 反例摘要签名不一致")
            _check(a.requests != b.requests, f"子集 {list(key)} 反例答数竟然相同")
            _check(list(a.requests) == pair["requests_a"], "反例答数记录不符(a)")
            _check(list(b.requests) == pair["requests_b"], "反例答数记录不符(b)")

    # 3. 选栏结论独立复算
    if fresh["chosen"] is None:
        _check(casefile["status"] == "sealed", "复算认为应封存而内卷状态不符")
        _check(casefile["selected"] is None and casefile["answers"] is None,
               "封存内卷不应携带选栏与答数")
        _check(casefile["full_set_sufficient"] is False, "全套许可应不足以决定请求")
        # 全套不够时，内卷记录的全套冲突对本身必须是真冲突
        for pair in casefile["full_set_conflict"]:
            a = rows[pair["filling_a_index"]]
            b = rows[pair["filling_b_index"]]
            _check(a.summaries == b.summaries and a.requests != b.requests,
                   "全套许可冲突对不成立")
    else:
        _check(casefile["status"] == "granted", "复算认为可办而内卷状态不符")
        stored_sel = casefile["selected"]
        fresh_sel = fresh["chosen"]
        _check(stored_sel["summary_ids"] == fresh_sel["summary_ids"], "选中栏复算不符")
        _check(stored_sel["total_cost"] == fresh_sel["total_cost"], "选中栏总价复算不符")
        _check(stored_sel["column_numbers"] == fresh_sel["column_numbers"], "栏号复算不符")

        # 4. 更便宜组合的反例证据逐条复核，且确实比选中方案便宜
        chosen_key = (
            fresh_sel["total_cost"], len(fresh_sel["summary_ids"]),
            fresh_sel["column_numbers"],
        )
        for cheap in casefile["cheaper_insufficient_evidence"]:
            cheap_key = (
                cheap["total_cost"], len(cheap["summary_ids"]), cheap["column_numbers"],
            )
            _check(cheap_key < chosen_key, "“更便宜”证据其实不更便宜")
            pair = cheap["first_conflict"]
            a = rows[pair["filling_a_index"]]
            b = rows[pair["filling_b_index"]]
            idx = [table.summary_order.index(cid) for cid in pair["summary_ids"]]
            _check(tuple(a.summaries[i] for i in idx)
                   == tuple(b.summaries[i] for i in idx), "便宜组合反例摘要不一致")
            _check(a.requests != b.requests, "便宜组合反例答数相同")

        # 5. 答数复算（布尔栏用 是/否 标签）
        expected = fresh["archived_request_values"]
        _check(len(casefile["answers"]) == len(table.request_order), "答数条目数不符")
        for entry in casefile["answers"]:
            cid = entry["request_id"]
            col = table.requests[cid]
            _check(entry["request_name"] == col.name, f"{cid} 名称不符")
            if col.boolean:
                _check(entry["answer"] == BOOL_LABELS[expected[cid]], f"{cid} 答数不符")
                _check(entry.get("answer_value") == expected[cid], f"{cid} 原始值不符")
            else:
                _check(entry["answer"] == expected[cid], f"{cid} 答数不符")
    return table


def _row_from_record(record: dict[str, Any]):
    from .select import Filling
    return Filling(
        index=record["index"],
        cells=dict(record["cells"]),
        summaries=tuple(record["summary_values"].values()),
        requests=tuple(record["request_values"].values()),
    )


def verify_receipt(casefile: dict[str, Any], receipt_bytes: bytes,
                   receipt: dict[str, Any]) -> None:
    table = verify_casefile(casefile)
    _check(table is not None, "办成回执对应的内卷不应是入口退件卷")
    _check(receipt.get("schema") == "disclosure-receipt/v1", "回执 schema 不符")
    _check(set(receipt.keys()) <= RECEIPT_KEYS, "回执出现白名单外字段")
    _check(receipt["internal_case_sha256"] == sha256_bytes(canonical_json(
        _strip_hash(casefile))), "回执绑定的内卷哈希不符")
    _check(receipt["case_id"] == casefile["case_id"], "回执案号不符")
    _check(receipt["status"] == "granted", "办成回执状态不符")

    sel = casefile["selected"]
    _check(receipt["basis_summary_names"] == sel["summary_names"], "回执依据栏名不符")
    _check(receipt["basis_column_numbers"] == sel["column_numbers"], "回执栏号不符")
    _check(receipt["total_disclosure_cost"] == sel["total_cost"], "回执代价不符")
    _check(receipt["answers"] == casefile["answers"], "回执答数与内卷不符")

    # 隐私检查按结构而非朴素子串（短格名可能恰好是普通词的子串）：
    # 1) 公开名称集合不得与任何私格/派生格名重合；
    public_names = list(receipt["basis_summary_names"])
    public_names += [entry["request_name"] for entry in receipt["answers"]]
    cell_names = set(table.cells)
    _check(not (set(public_names) & cell_names), "回执公开名称与私格名重合")
    # 2) 内部痕迹词只允许出现在 schema 等固定键，不进入任何数据值；
    for word in ("反例", "conflict", "filling", "legal"):
        for name in public_names:
            _check(word not in name, f"回执名称出现内部痕迹 {word}")
        for entry in receipt["answers"]:
            _check(word not in str(entry["answer"]), f"回执答数出现内部痕迹 {word}")


def verify_sealed(casefile: dict[str, Any], slip: dict[str, Any]) -> None:
    table = verify_casefile(casefile)
    _check(slip.get("schema") == "disclosure-sealed/v1", "封存条 schema 不符")
    _check(set(slip.keys()) <= SEALED_KEYS, "封存条出现白名单外字段")
    _check(slip["case_id"] == casefile["case_id"], "封存条案号不符")
    _check(slip["status"] == "sealed", "封存条状态不符")
    _check(casefile["status"] == "sealed", "内卷并非封存状态")
    _check(slip["reject_reason_code"], "封存条缺少原因码")
    if "internal_case_sha256" in slip:
        _check(slip["internal_case_sha256"] == sha256_bytes(canonical_json(
            _strip_hash(casefile))), "封存条绑定的内卷哈希不符")


def _strip_hash(casefile: dict[str, Any]) -> dict[str, Any]:
    envelope = dict(casefile)
    envelope.pop("_sha256", None)
    return envelope


def _canonical(obj: Any) -> bytes:
    return canonical_json(obj)


def verify_file(case_path: Path, receipt_path: Path | None = None,
                sealed_path: Path | None = None) -> dict[str, Any]:
    casefile = load_json(case_path)
    table = verify_casefile(casefile)
    result = {
        "case_id": casefile["case_id"],
        "status": casefile["status"],
        "legal_filling_count": casefile.get("legal_filling_count"),
        "receipt_checked": False,
        "sealed_checked": False,
    }
    if receipt_path is not None:
        receipt = load_json(receipt_path)
        verify_receipt(casefile, receipt_path.read_bytes(), receipt)
        result["receipt_checked"] = True
    if sealed_path is not None:
        verify_sealed(casefile, load_json(sealed_path))
        result["sealed_checked"] = True
    result["table_cells"] = list(table.cells) if table is not None else []
    return result
