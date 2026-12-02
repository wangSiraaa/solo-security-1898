#!/usr/bin/env python3
"""保密岗受控披露核算 CLI（馆方承办机，仅标准库）。

子命令：

  run-spec   从一份表规格 JSON 办一个按案披露
  run        按内置编号办理（A..I）
  requote    对内卷对应的表换报价重办（复用全量合法填写）
  witness    从内卷调出某许可组合的一对反例
  pairsearch 不留全量时的回溯式冲突对搜索
  verify     离线复核（另一台离线机器同样运行本命令）
  selftest   端到端自测：全部正/负面案、决胜、篡改侦测、隐私白名单
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

from disc_lib import casefile as cf  # noqa: E402
from disc_lib import specs as spec_lib  # noqa: E402
from disc_lib.casefile import (  # noqa: E402
    ANSWER_KEYS,
    RECEIPT_KEYS,
    SEALED_KEYS,
    build_casefile,
    build_receipt,
    build_sealed,
    canonical_json,
    dump_json,
    find_conflict,
    load_json,
    sha256_bytes,
    write_casefile,
    write_receipt,
    write_sealed,
)
from disc_lib.pairsearch import find_conflict_pair  # noqa: E402
from disc_lib.select import analyze  # noqa: E402
from disc_lib.table import REASON_TEXT, TableError, build_table  # noqa: E402
from disc_lib.verify import (  # noqa: E402
    VerificationError,
    verify_file,
    verify_receipt,
    verify_sealed,
)

DEFAULT_CABINET = Path(__file__).resolve().parent / "cabinet"
DEFAULT_OUTBOX = Path(__file__).resolve().parent / "outbox"


def _finalize_casefile(casefile: dict[str, Any]) -> dict[str, Any]:
    """落盘前把内卷自身哈希写入（回执/封存条据此绑定）。"""
    envelope = dict(casefile)
    envelope.pop("_sha256", None)
    casefile["_sha256"] = sha256_bytes(canonical_json(envelope))
    return casefile


def process_spec(spec: dict[str, Any], cabinet: Path,
                 outbox: Path) -> dict[str, Any]:
    """办理一份规格：退件或办成，分别落内卷与封存条/回执。"""
    try:
        table = build_table(spec)
    except TableError as exc:
        # 表本身见证不完备：退档案席，封存条只露原因码
        fallback_id = str(spec.get("case_id", "unknown"))
        casefile = {
            "schema": "disclosure-case/v1",
            "method": "rejected-at-intake",
            "case_id": fallback_id,
            "title": str(spec.get("title", "")),
            "spec": spec,
            "status": "sealed",
            "reject_reason_code": exc.reason,
            "reject_reason": REASON_TEXT.get(exc.reason, exc.reason),
            "reject_detail": exc.detail,
        }
        _finalize_casefile(casefile)
        case_path = write_casefile(casefile, cabinet)
        slip = build_sealed(None, exc.reason, exc.detail, casefile)
        slip_path = write_sealed(slip, outbox)
        return {"verdict": "rejected", "reason": exc.reason,
                "case": str(case_path), "sealed": str(slip_path)}

    analysis = analyze(table)
    casefile = build_casefile(table, analysis)
    _finalize_casefile(casefile)
    case_path = write_casefile(casefile, cabinet)

    if casefile["status"] == "sealed":
        # 表合法但全套许可也分不开请求：封存，退件不夹带反例隐私格
        from disc_lib.casefile import ALL_PERMITS_INSUFFICIENT
        reason = ALL_PERMITS_INSUFFICIENT
        detail = ("全部许可合起来仍存在摘要一致而请求答数不同的合法填写，"
                  "冲突对仅存内卷，封存条不附带。")
        slip = build_sealed(table, reason, detail, casefile)
        slip_path = write_sealed(slip, outbox)
        return {"verdict": "sealed", "reason": reason,
                "case": str(case_path), "sealed": str(slip_path)}

    receipt = build_receipt(table, casefile)
    receipt_path = write_receipt(receipt, outbox)
    return {"verdict": "granted",
            "case": str(case_path), "receipt": str(receipt_path),
            "basis": receipt["basis_summary_names"],
            "cost": receipt["total_disclosure_cost"],
            "answers": receipt["answers"]}


# ---------------- 子命令实现 ----------------

def cmd_run_spec(args: argparse.Namespace) -> int:
    spec = load_json(Path(args.spec))
    result = process_spec(spec, Path(args.cabinet), Path(args.outbox))
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


def cmd_run(args: argparse.Namespace) -> int:
    if args.case_id not in spec_lib.ALL_SPECS:
        print(f"未知案号 {args.case_id}；可选：{', '.join(spec_lib.ALL_SPECS)}",
              file=sys.stderr)
        return 2
    spec = spec_lib.ALL_SPECS[args.case_id]()
    result = process_spec(spec, Path(args.cabinet), Path(args.outbox))
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


def cmd_requote(args: argparse.Namespace) -> int:
    old = load_json(Path(args.case))
    costs = {}
    for token in args.cost:
        cid, _, raw = token.partition("=")
        if not _:
            print(f"报价格式应为 栏号=代价，得到 {token}", file=sys.stderr)
            return 2
        costs[cid] = int(raw)
    spec = spec_lib.requote(old["spec"], costs)
    if args.new_id:
        spec["case_id"] = args.new_id
    result = process_spec(spec, Path(args.cabinet), Path(args.outbox))
    result["requote_of"] = old["case_id"]
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


def cmd_witness(args: argparse.Namespace) -> int:
    casefile = load_json(Path(args.case))
    ids = args.summaries
    try:
        record = find_conflict(casefile, ids)
    except (KeyError, ValueError) as exc:
        print(f"调证失败：{exc}", file=sys.stderr)
        return 2
    print(json.dumps(record, ensure_ascii=False, indent=2))
    return 0


def cmd_pairsearch(args: argparse.Namespace) -> int:
    spec = load_json(Path(args.spec))
    table = build_table(spec)
    result = find_conflict_pair(table, args.summaries)
    if result is None:
        print(json.dumps({"sufficient": True, "summary_ids": args.summaries},
                         ensure_ascii=False, indent=2))
    else:
        result["sufficient"] = False
        print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


def cmd_verify(args: argparse.Namespace) -> int:
    try:
        result = verify_file(
            Path(args.case),
            Path(args.receipt) if args.receipt else None,
            Path(args.sealed) if args.sealed else None,
        )
    except (VerificationError, TableError) as exc:
        print(json.dumps({"verified": False, "error": str(exc)},
                         ensure_ascii=False, indent=2))
        return 1
    result["verified"] = True
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


# ---------------- 自测 ----------------

def _selftest(tmp: Path) -> list[tuple[str, bool, str]]:
    results: list[tuple[str, bool, str]] = []

    def record(name: str, cond: bool, detail: str = "") -> None:
        results.append((name, cond, detail))

    cabinet = tmp / "cabinet"
    outbox = tmp / "outbox"

    # A：底单，选甲乙（两分），应答否；丙五分不选；更便宜单栏均有反例
    r = process_spec(spec_lib.case_a_baseline(), cabinet, outbox)
    record("A 办成", r["verdict"] == "granted")
    record("A 依据为甲乙", r.get("basis") == ["第一笔是否为零", "第二笔是否为零"])
    record("A 总价两分", r.get("cost") == 2)
    ans = r["answers"][0]
    record("A 归档答数为否", ans["answer"] == "否" and ans["answer_value"] == 0)
    case_a = load_json(Path(r["case"]))
    record("A 合法填写九份", case_a["legal_filling_count"] == 9)
    record("A 单栏甲不够且有反例",
           any(s["summary_ids"] == ["A"] and not s["sufficient"]
               and s["conflict_pairs"] for s in case_a["subset_analysis"]))
    record("A 单栏乙不够",
           any(s["summary_ids"] == ["B"] and not s["sufficient"]
               for s in case_a["subset_analysis"]))
    record("A 丙单栏够但五分不入选",
           any(s["summary_ids"] == ["C"] and s["sufficient"]
               and s["total_cost"] == 5 for s in case_a["subset_analysis"]))
    # 调证：甲单栏的反例必须真的合法、甲值一致、答数不同
    w = find_conflict(case_a, ["A"])
    rows = {x["index"]: x for x in case_a["legal_fillings"]}
    fa, fb = rows[w["witness"]["filling_a_index"]], rows[w["witness"]["filling_b_index"]]
    record("A 反例甲栏一致",
           fa["summary_values"]["A"] == fb["summary_values"]["A"])
    record("A 反例请求答数不同",
           fa["request_values"]["Q1"] != fb["request_values"]["Q1"])

    # B：相等请求，三栏全同仍答数不同 → 封存
    r = process_spec(spec_lib.case_b_equality_request(), cabinet, outbox)
    record("B 封存", r["verdict"] == "sealed")
    slip_b = load_json(Path(r["sealed"]))
    record("B 封存条无隐私字段", set(slip_b.keys()) <= SEALED_KEYS)
    record("B 封存条不含格名",
           all(name not in json.dumps(slip_b, ensure_ascii=False)
               for name in ("fee1", "fee2")))
    case_b = load_json(Path(r["case"]))
    # (1,1) 与 (1,2) 在 A/B/C 三栏全同而答数不同
    pair = case_b["full_set_conflict"][0]
    rows_b = {x["index"]: x for x in case_b["legal_fillings"]}
    ba, bb = rows_b[pair["filling_a_index"]], rows_b[pair["filling_b_index"]]
    record("B 全套反例摘要全同", ba["summary_values"] == bb["summary_values"])
    record("B 全套反例答数不同", ba["request_values"] != bb["request_values"])
    # 回溯搜索办法与全量办法在 B 上结论一致
    ps = find_conflict_pair(build_table(spec_lib.case_b_equality_request()),
                            ["A", "B", "C"])
    record("B 回溯搜索同样找到冲突对", ps is not None)
    # 在 A 表上对甲乙回溯搜索应判定足够
    ps_a = find_conflict_pair(build_table(spec_lib.case_a_baseline()), ["A", "B"])
    record("A 回溯搜索判定甲乙足够", ps_a is None)

    # 两种办法交叉校验：A/D/H 全部子集上，回溯结论必须与全量分组一致
    for maker in (spec_lib.case_a_baseline, spec_lib.case_d_three_fee_redo,
                  spec_lib.case_h_lexicographic_tiebreak):
        spec = maker()
        tbl = build_table(spec)
        full = {tuple(sorted(s["summary_ids"])): s["sufficient"]
                for s in analyze(tbl)["subsets"]}
        agree = True
        for key, sufficient in full.items():
            got = find_conflict_pair(tbl, list(key))
            if (got is None) != sufficient:
                agree = False
                break
        record(f"回溯/全量结论一致 {spec['case_id']}", agree)

    # C：丙降一分 → 选丙，回执改列丙
    r = process_spec(spec_lib.case_c_requote(), cabinet, outbox)
    record("C 办成且改列丙",
           r["verdict"] == "granted" and r["basis"] == ["为零笔数合计"]
           and r["cost"] == 1)

    # requote 子命令路径：直接对 A 的内卷换价
    r2 = process_spec(spec_lib.requote(spec_lib.case_a_baseline(), {"C": 1}),
                      cabinet, outbox)
    record("换报价复用同表填写", r2["verdict"] == "granted"
           and r2["basis"] == ["为零笔数合计"])

    # D：相互制约复办案，三个零值指示栏联立（三分，栏号 1,2,3），归档应答是
    r = process_spec(spec_lib.case_d_three_fee_redo(), cabinet, outbox)
    record("D 办成", r["verdict"] == "granted")
    record("D 依据为丁戊己三栏", r.get("basis") == [
        "第一笔是否为零", "第二笔是否为零", "第三笔是否为零"])
    record("D 栏号 1,2,3", r.get("answers") is not None
           and load_json(Path(r["case"]))["selected"]["column_numbers"] == [1, 2, 3])
    record("D 总价三分", r.get("cost") == 3)
    record("D 归档答数为是", r["answers"][0]["answer"] == "是")
    case_d = load_json(Path(r["case"]))
    record("D 合法填写六份", case_d["legal_filling_count"] == 6)
    record("D 单栏丁不够",
           any(s["summary_ids"] == ["Ding"] and not s["sufficient"]
               for s in case_d["subset_analysis"]))
    record("D 两栏丁戊仍不够（零值指示漏总量信息）",
           any(s["summary_ids"] == ["Ding", "Wu"] and not s["sufficient"]
               for s in case_d["subset_analysis"]))
    record("D 三指示栏够且三分",
           any(s["summary_ids"] == ["Ding", "Wu", "Ji"] and s["sufficient"]
               and s["total_cost"] == 3 for s in case_d["subset_analysis"]))
    record("D 庚单栏够但四分更贵",
           any(s["summary_ids"] == ["Geng"] and s["sufficient"]
               and s["total_cost"] == 4 for s in case_d["subset_analysis"]))

    # H：同价同栏数按栏号决胜 → 甲乙 (1,2)
    r = process_spec(spec_lib.case_h_lexicographic_tiebreak(), cabinet, outbox)
    record("H 办成", r["verdict"] == "granted")
    sel_h = load_json(Path(r["case"]))["selected"]
    record("H 选甲乙且栏号 1,2",
           sel_h["summary_ids"] == ["Jia", "Yi"]
           and sel_h["column_numbers"] == [1, 2])
    record("H 选中方案两分", sel_h["total_cost"] == 2)
    case_h = load_json(Path(r["case"]))
    record("H 三个单栏都不够",
           all(any(s["summary_ids"] == [cid] and not s["sufficient"]
                   for s in case_h["subset_analysis"])
               for cid in ("Jia", "Yi", "Bing")))
    record("H 丁单栏四分更贵",
           any(s["summary_ids"] == ["Ding"] and s["sufficient"]
               and s["total_cost"] == 4 for s in case_h["subset_analysis"]))

    # E/F/G/I：四类退件
    for key, reason in (("E", "CYCLE"), ("F", "SEASON_MISPLACED"),
                        ("G", "ARCHIVE_CONFLICT"), ("I", "EMPTY_LEGAL_SET")):
        r = process_spec(spec_lib.ALL_SPECS[key](), cabinet, outbox)
        record(f"{key} 退件 {reason}", r["verdict"] == "rejected"
               and r["reason"] == reason)

    # 离线复核：全部内卷 + 对应回执/封存条
    for case_path in sorted(cabinet.glob("case_*.json")):
        cid = case_path.stem.replace("case_", "")
        receipt_path = outbox / f"receipt_{cid}.json"
        sealed_path = outbox / f"sealed_{cid}.json"
        try:
            verify_file(case_path,
                        receipt_path if receipt_path.exists() else None,
                        sealed_path if sealed_path.exists() else None)
            ok, detail = True, ""
        except (VerificationError, TableError) as exc:
            ok, detail = False, str(exc)
        record(f"离线复核通过 {cid}", ok, detail)

    # 回执隐私白名单与内容核对
    cell_names_by_case = {
        load_json(p)["case_id"]:
            {c["name"] for c in load_json(p)["spec"]["cells"]}
        for p in cabinet.glob("case_*.json")
    }
    for receipt_path in sorted(outbox.glob("receipt_*.json")):
        receipt = load_json(receipt_path)
        record(f"回执白名单 {receipt_path.name}",
               set(receipt.keys()) <= RECEIPT_KEYS)
        for entry in receipt["answers"]:
            record(f"答数字段白名单 {receipt_path.name}",
                   set(entry.keys()) <= ANSWER_KEYS)
        blob = json.dumps(receipt, ensure_ascii=False)
        leak = [w for w in ("反例", "conflict", "filling", "legal") if w in blob]
        record(f"回执无内部痕迹 {receipt_path.name}", not leak, str(leak))
        public_names = set(receipt["basis_summary_names"]) | {
            e["request_name"] for e in receipt["answers"]}
        record(f"回执公开名不重合私格名 {receipt_path.name}",
               not (public_names & cell_names_by_case[receipt["case_id"]]))

    # 篡改侦测：改内卷一个填写值，复核必须失败
    tampered = json.loads(json.dumps(case_a))
    tampered["legal_fillings"][0]["cells"]["fee1"] = 99
    tp = tmp / "tampered_case.json"
    tp.write_bytes(dump_json(tampered))
    try:
        verify_file(tp)
        record("篡改内卷被识破", False, "复核竟然通过")
    except (VerificationError, TableError):
        record("篡改内卷被识破", True)

    # 回执哈希绑定被破坏也要识破
    fake_receipt = load_json(outbox / f"receipt_{case_a['case_id']}.json")
    fake_receipt["total_disclosure_cost"] = 999
    fp = tmp / "fake_receipt.json"
    fp.write_bytes(dump_json(fake_receipt))
    try:
        verify_receipt(case_a, fp.read_bytes(), fake_receipt)
        record("伪造回执被识破", False, "复核竟然通过")
    except VerificationError:
        record("伪造回执被识破", True)

    return results


def cmd_selftest(args: argparse.Namespace) -> int:
    import tempfile
    with tempfile.TemporaryDirectory(prefix="disclosure-selftest-") as tmp:
        results = _selftest(Path(tmp))
    width = max(len(name) for name, _, _ in results)
    passed = 0
    for name, ok, detail in results:
        print(f"[{'PASS' if ok else 'FAIL'}] {name.ljust(width)}  {detail}")
        passed += ok
    print(f"\n{passed}/{len(results)} 通过")
    return 0 if passed == len(results) else 1


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="保密岗受控披露核算 CLI")
    parser.add_argument("--cabinet", default=str(DEFAULT_CABINET),
                        help="内卷（馆内底单）目录，申办者不可读")
    parser.add_argument("--outbox", default=str(DEFAULT_OUTBOX),
                        help="寄出回执/封存条目录")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("run-spec", help="从规格 JSON 办理")
    p.add_argument("spec")
    p.set_defaults(func=cmd_run_spec)

    p = sub.add_parser("run", help="按内置编号 A..I 办理")
    p.add_argument("case_id", choices=sorted(spec_lib.ALL_SPECS))
    p.set_defaults(func=cmd_run)

    p = sub.add_parser("requote", help="对内卷对应的表换报价重办")
    p.add_argument("case", help="既有内卷 case_*.json")
    p.add_argument("--cost", action="append", required=True,
                   help="栏号=新代价，可重复，例如 C=1")
    p.add_argument("--new-id")
    p.set_defaults(func=cmd_requote)

    p = sub.add_parser("witness", help="从内卷调出某组合的反例对")
    p.add_argument("case")
    p.add_argument("summaries", nargs="+")
    p.set_defaults(func=cmd_witness)

    p = sub.add_parser("pairsearch", help="回溯式冲突对搜索（不留全量）")
    p.add_argument("spec")
    p.add_argument("summaries", nargs="+")
    p.set_defaults(func=cmd_pairsearch)

    p = sub.add_parser("verify", help="离线复核内卷与回执/封存条")
    p.add_argument("case")
    p.add_argument("--receipt")
    p.add_argument("--sealed")
    p.set_defaults(func=cmd_verify)

    p = sub.add_parser("selftest", help="端到端自测")
    p.set_defaults(func=cmd_selftest)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
