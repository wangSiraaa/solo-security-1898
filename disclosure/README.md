# 保密岗受控按案披露核算（同一费用表，该列哪几项许可作依据）

仅用 Python 标准库实现的可运行模拟。回答的问题是：

> 一张带待填私格、有限整数定义域和跨格限制的合成旧季工表，案主给出可援引的
> 摘要栏与每栏披露代价、申办者给出请求列；如何选**总价最低**的一组许可依据，
> 使任何两份合法填写只要在这些摘要栏上一致，所有请求列就逐项一致？
> 同价先取栏数少者，再比排序后的栏号；全部许可合起来也不够时封存。

## 快速运行

```bash
./run_demo.sh          # 端到端：九案办理 + 隔离目录离线复核 + 篡改侦测
python3 clerk.py selftest
```

`run_demo.sh` 的第二阶段把核算器与内卷复制到 `mktemp` 隔离目录，
以禁网环境变量和 `python3 -I`（隔离模式，忽略环境变量与用户 site 包）运行，
模拟馆员在另一台离线机器上核算。

## 题面要求与实现对应

| 题面要求 | 实现位置 |
| --- | --- |
| 重建有向无环格间引用，支持常数、加减、判等、条件选择 | `disc_lib/expr.py`、`disc_lib/table.py`（拓扑排序 `_toposort`） |
| 引用成环、季别错置、实值与限制冲突退档案席 | `table.CYCLE / SEASON_MISPLACED / ARCHIVE_CONFLICT / EMPTY_LEGAL_SET` |
| 逐格核验归档实值能由一组合法填写生成 | `build_table` 重演派生格并校验限制；`verify.py` 再独立复核一次 |
| 保密岗材料须能重演两份合法填写对请求产生不同答数 | `select.analyze` 逐组记录 `conflict_pairs`；`clerk.py witness` 调证 |
| 选总价最低依据；同价比栏数、再比排序栏号 | `select.analyze` 的 `sort_key=(总价, 栏数, 栏号)` |
| 内卷保存“选栏为何足够”的证据 | `cabinet/cases/case_*.json` 的 `subset_analysis` 与 `selected.why_sufficient` |
| 为任一更便宜但不够的组合调出反例 | `cheaper_insufficient_evidence` + `witness` 子命令 |
| 全部许可合起来也办不到则封存 | B 案；`sealed_*.json` 只含原因码，不含反例私格 |
| 静态回执只列办成的依据栏名与本案答数 | `outbox/receipt_*.json`，字段白名单 `RECEIPT_KEYS` |
| 退件不夹带反例隐私格；申办者拿不到底单 | 内卷只入 `cabinet/`；离线复核做名称重合与内部痕迹检查 |
| 办法一：全量填写一次列全，按摘要值重新分组 | `disc_lib/select.py` |
| 办法二：不留全量，回溯搜索两份冲突填写 | `disc_lib/pairsearch.py`（对称双填写回溯 + 部分求值剪枝） |
| 同表换许可/报价复用那批填写 | `clerk.py requote`、`specs.requote`（演示中 A→C） |
| 另一台离线机器核查签出依据 | `run_demo.sh` 阶段二、`clerk.py verify` |

## 九个演练案

| 案号 | 情形 | 结论 |
| --- | --- | --- |
| A | 两笔费用（0/1/2），甲乙各一分报是否为零，丙五分报零笔数；问“恰有一笔为零吗”，实存 (1,2) | 选**甲乙**（两分）；单甲、单乙均有反例；丙够但五分；答**否** |
| B | 请求列改成“两笔数额相等吗” | (1,1) 与 (1,2) 在三栏全同而答数不同，**封存** |
| C | 沿用 A 的底单，丙改价一分 | 回执改列**丙**（一分） |
| D | 三笔费用相互制约（总和恰为 2）复办 | 三个零值指示栏联立（三分，栏号 1,2,3）；庚单栏够但四分；答**是** |
| E | 派生格互相引用 | `CYCLE` 退件 |
| F | 季 1 格引用季 2 格 | `SEASON_MISPLACED` 退件 |
| G | 派生格归档值与表达式不符 | `ARCHIVE_CONFLICT` 退件 |
| H | 三个一分许可单栏均不够、任两栏都够 | 同价同栏数按栏号取**甲乙 (1,2)** |
| I | 限制自相矛盾 | `EMPTY_LEGAL_SET` 退件 |

### 题面关键反例（A 案，内卷可调回）

- 单看甲（“第一笔是否为零”）：`(fee1=1, fee2=0)` 与 `(fee1=1, fee2=1)` 的甲值都是 0，
  但“恰有一笔为零吗”分别应答**是/否**；
- 乙同理；丙单栏其实足够（零笔数直接决定请求），只是五分输给甲乙的两分。

## 表规格格式（纯 JSON，可离线拷贝）

```json
{
  "case_id": "...",
  "cells": [
    {"name": "fee1", "kind": "input", "season": 1, "domain": [0, 1, 2]},
    {"name": "zero_count", "kind": "derived", "season": 1,
     "expr": {"op": "add", "a": {"op": "ite", "...": "..."}, "b": {"op": "..."}}}
  ],
  "constraints": [{"op": "eq", "a": {"op": "cell", "name": "fee1"},
                   "b": {"op": "const", "value": 0}}],
  "permitted_summaries": [
    {"id": "A", "name": "第一笔是否为零", "cost": 1, "boolean": true,
     "expr": {"op": "eq", "a": {"op": "cell", "name": "fee1"},
              "b": {"op": "const", "value": 0}}}
  ],
  "requests": [
    {"id": "Q1", "name": "恰有一笔为零吗", "boolean": true, "expr": {"op": "..."}}
  ],
  "archived": {"fee1": 1, "fee2": 2, "zero_count": 0}
}
```

表达式算符：`const / cell / add / sub / eq / ite`，判等与条件均产出整数（0/1）。

## 常用命令

```bash
python3 clerk.py run A                     # 内置案号办理
python3 clerk.py run-spec my_table.json    # 自定义规格
python3 clerk.py requote cabinet/cases/case_A-*.json --cost C=1 --new-id C2
python3 clerk.py witness cabinet/cases/case_A-*.json A      # 调甲单栏反例
python3 clerk.py pairsearch my_table.json A B               # 不留全量的回溯搜索
python3 clerk.py verify cabinet/cases/case_A-*.json \
    --receipt outbox/receipt_A-*.json                       # 离线独立复核
```

## 目录边界

```text
disc_lib/          核算库（expr/table/select/pairsearch/casefile/verify/specs）
clerk.py           保密岗 CLI
cabinet/cases/     内卷：全量合法填写、逐子集分组与冲突对（申办者不可读；演示产物）
outbox/            寄出的静态回执与封存条（演示产物）
run_demo.sh        端到端演练 + 异机离线复核
```

内卷与回执以规范化 JSON 的 SHA-256 互相绑定；改动内卷任一份填写、
或伪造回执代价，`verify` 都会以退出码 1 拒绝（自测与演示均覆盖）。
