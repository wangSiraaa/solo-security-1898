"""内卷（馆内底单）、静态回执与封存条的落盘与读取。

边界：

- 内卷 ``case_<id>.json`` 含全部合法填写与逐子集冲突对，属馆内材料，
  申办者拿不到，只随离线核算包送到另一台离线机器的馆员手中；
- 回执 ``receipt_<id>.json`` 是寄出的静态文件，只列办成的依据栏名与
  本案应交答数，绝不含任何私格实值或反例；
- 封存条 ``sealed_<id>.json`` 同样只露案号、标题与退件原因码，
  退件不夹带反例的隐私格。
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from .table import REASON_TEXT, Table

# 表结构合法、但全套许可也无法决定请求时的封存原因码
ALL_PERMITS_INSUFFICIENT = "ALL_PERMITS_INSUFFICIENT"
REASON_TEXT = dict(REASON_TEXT)
REASON_TEXT[ALL_PERMITS_INSUFFICIENT] = "全部许可合起来仍不足以决定请求列"

BOOL_LABELS = {0: "否", 1: "是"}


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def dump_json(obj: Any) -> bytes:
    return (json.dumps(obj, ensure_ascii=False, indent=2, sort_keys=False) + "\n").encode("utf-8")


def canonical_json(obj: Any) -> bytes:
    """规范化序列化：哈希绑定一律走它，与缩进/键顺序无关。"""
    return (json.dumps(obj, ensure_ascii=False, sort_keys=True) + "\n").encode("utf-8")


def load_json(path: Path) -> Any:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _answer_entries(table: Table, values: dict[str, int]) -> list[dict[str, Any]]:
    out = []
    for cid in table.request_order:
        col = table.requests[cid]
        value = values[cid]
        entry: dict[str, Any] = {
            "request_id": cid,
            "request_name": col.name,
            "answer": BOOL_LABELS[value] if col.boolean else value,
        }
        if col.boolean:
            entry["answer_value"] = value
        out.append(entry)
    return out


def build_casefile(table: Table, analysis: dict[str, Any],
                   method: str = "full_enumeration") -> dict[str, Any]:
    """组装内卷：表规格 + 全量填写 + 逐子集证据 + 选栏结论。"""
    chosen = analysis["chosen"]
    casefile: dict[str, Any] = {
        "schema": "disclosure-case/v1",
        "method": method,
        "case_id": table.case_id,
        "title": table.title,
        "spec": table.raw,
        "topo_order": table.topo_order,
        "legal_filling_count": analysis["filling_count"],
        "legal_fillings": analysis["fillings"],
        "archived_filling_index": analysis["archived_filling_index"],
        "archived_summary_signature": analysis["archived_summary_signature"],
        "subset_analysis": analysis["subsets"],
        "cheaper_insufficient_evidence": analysis["cheaper_insufficient"],
        "full_set_sufficient": analysis["full_set_sufficient"],
        "full_set_conflict": analysis["full_set_conflict"],
        "selected": None,
        "answers": None,
        "status": "sealed" if chosen is None else "granted",
    }
    if chosen is not None:
        casefile["selected"] = {
            "summary_ids": chosen["summary_ids"],
            "column_numbers": chosen["column_numbers"],
            "summary_names": [table.summaries[cid].name for cid in chosen["summary_ids"]],
            "total_cost": chosen["total_cost"],
            "group_count": chosen["group_count"],
            "why_sufficient": (
                "按所选栏重新分组后，每组内所有合法填写的请求答数完全一致，"
                "故这些栏的取值唯一决定全部请求列；冲突对列表为空。"
            ),
        }
        casefile["answers"] = _answer_entries(table, analysis["archived_request_values"])
    return casefile


def write_casefile(casefile: dict[str, Any], out_dir: Path) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"case_{casefile['case_id']}.json"
    path.write_bytes(dump_json(casefile))
    return path


def build_receipt(table: Table, casefile: dict[str, Any]) -> dict[str, Any]:
    """静态回执：白名单字段，禁止出现私格名与反例。"""
    selected = casefile["selected"]
    return {
        "schema": "disclosure-receipt/v1",
        "case_id": table.case_id,
        "title": table.title,
        "status": "granted",
        "basis_summary_names": list(selected["summary_names"]),
        "basis_column_numbers": list(selected["column_numbers"]),
        "total_disclosure_cost": selected["total_cost"],
        "answers": casefile["answers"],
        "internal_case_sha256": casefile["_sha256"],
    }


def write_receipt(receipt: dict[str, Any], out_dir: Path) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"receipt_{receipt['case_id']}.json"
    path.write_bytes(dump_json(receipt))
    return path


def build_sealed(table: Table, reason: str, detail: str,
                 casefile: dict[str, Any] | None = None) -> dict[str, Any]:
    """封存条：只露案号、标题与原因码，不含任何填写或反例。"""
    slip: dict[str, Any] = {
        "schema": "disclosure-sealed/v1",
        "case_id": table.case_id if table is not None else casefile["case_id"],
        "title": table.title if table is not None else casefile.get("title", ""),
        "status": "sealed",
        "reject_reason_code": reason,
        "reject_reason": REASON_TEXT.get(reason, reason),
        "detail": detail,
    }
    if casefile is not None:
        slip["internal_case_sha256"] = casefile["_sha256"]
    return slip


def write_sealed(slip: dict[str, Any], out_dir: Path) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"sealed_{slip['case_id']}.json"
    path.write_bytes(dump_json(slip))
    return path


def find_conflict(casefile: dict[str, Any], summary_ids: list[str]) -> dict[str, Any]:
    """从内卷调回指定许可组合的一对反例（该组合必须被判定为不够）。"""
    wanted = sorted(summary_ids)
    for subset in casefile["subset_analysis"]:
        if sorted(subset["summary_ids"]) == wanted:
            if subset["sufficient"]:
                raise ValueError(
                    f"栏 {summary_ids} 已足够决定全部请求列，不存在反例")
            pair = subset["conflict_pairs"][0]
            rows = {row["index"]: row for row in casefile["legal_fillings"]}
            return {
                "case_id": casefile["case_id"],
                "summary_ids": subset["summary_ids"],
                "column_numbers": subset["column_numbers"],
                "total_cost": subset["total_cost"],
                "witness": pair,
                "filling_a": rows[pair["filling_a_index"]],
                "filling_b": rows[pair["filling_b_index"]],
            }
    raise KeyError(f"内卷中找不到许可组合 {summary_ids}")


# 回执/封存条允许出现的顶层字段（隐私白名单校验用）
RECEIPT_KEYS = {
    "schema", "case_id", "title", "status", "basis_summary_names",
    "basis_column_numbers", "total_disclosure_cost", "answers",
    "internal_case_sha256",
}
SEALED_KEYS = {
    "schema", "case_id", "title", "status", "reject_reason_code",
    "reject_reason", "detail", "internal_case_sha256",
}
ANSWER_KEYS = {"request_id", "request_name", "answer", "answer_value"}
