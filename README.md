# 数据保留执行台

使用 Python 3.10 或更新版本，自带标准库即可运行。以下命令在当前目录记录合成示例。

    python3 retention.py register u1 lab form
    python3 retention.py process u1 archive 2026-10-01
    python3 retention.py show u1

运行 `python3 retention.py --help` 查看本地数据文件选项。命令把查询或更新结果输出为 JSON。

# 标签重评（relabel）

资料台把合成访客登记当时能观察到的项目记为处理事件；出版标签取决于经过查验的活动
清单。`relabel/` 实现标签重评：依据**旧版规则**与**当前仍可读的处理事件**，重算
哪些声明仍有确证、哪条只能转未知。运行：

    python3 demo.py                 # 合成案端到端叙事（输出 JSON 片段）
    python3 -m unittest discover -s tests -v

## 术语对照

| 题面说法 | 代码对象 |
| --- | --- |
| 资料台 / 处理事件 | `EventLedger` / `Event`（登记只追加，撤回只翻转状态） |
| 季期与查验对象 | `Scope(term_id, subjects)`，随每次重评结论入档 |
| 全称、存在、比较及组合声明 | `UniversalClaim`、`ExistentialClaim`、`CountAtLeastClaim`、`NumericComparisonClaim`、`AndClaim/OrClaim/NotClaim` |
| 旧版规则 | `RuleBook` 按版本发布，声明固定 `rule_version`，重评时必须可查 |
| 最小复核见证 | `Witness`：存在式留一例（example），全称式留已查全对象集（coverage） |
| 名册处 / 订阅承诺 / 页签栏 / 可重印纸版 | `RosterOffice` / `Subscription` / `Press`+`Slot` / 当班闸门 |
| 只能看历史最小证明的订阅 | `Subscription(history_only=True)` + `RosterOffice.history_view` |

## 判定规则（三值）

- `proven`：当前可读事件足以支持，最小见证随结论入档；
- `falsified`：当前可读事件中存在反例（全称式见到反例；存在式须全部对象都有
  显式负检验 `negative_checks`）；
- `unknown`：可访问事件未查全。**没看见否定例子不足以重发“本季无负例”的保证**，
  观察集合里“没出现”的项目一律不构成否证。

## 关键约束如何落地

1. **撤回不删档、不点名**：`withdraw/restore/revoke_batch_access` 只翻转事件状态，
   actor 与说明只进 `internal_audit()`；对外 `Verdict.public_reason` 统一表述为
   “当前可访问的处理事件未查全”，不含事件号、撤回者或“隐去”字样（有测试断言）。
2. **整批失权**：旧记录不再授权读取时，依赖它的声明整批转 `unknown`，哪怕前日已用
   最小见证保证过；历史见证仍可由 history_only 订阅查阅。
3. **当班闸门**：初证当班未取得确证的声明（`proven_at_registration=False`），即使
   现在能补到材料，也永远不得当班再印。
4. **只从本次重评组装名册**：`RosterOffice.assemble` 只接受本次 run 中 `proven` 的
   声明；保证重新获准但印机暂无对应页签时，按退件处理，不得把先前保证照作已印交付。
5. **退件后继续授课**：一笔订单内逐项核定，缺陷项隔离退件，合格项照常交付
   （见 demo 订单一）。

## 合成案脉络（demo.py）

本季 2026Q4，对象 {外班A, 内班B}：event-A 与 event-B 合起来覆盖全季来访。

1. 初证：`G1 本季无人领珍本` 凭两条记录的完整覆盖见证确立；
2. 撤回 B：A 未领珍本、有外班活动仍可公示，整季保证转 `unknown`（不改正单，
   合格项照交、缺陷项退件）；
3. 恢复 B：保证重新获准，但拆掉保证页签后该版不得交付；同时演示初证无据的旧声明
   即使补到新材料仍被当班闸门拒绝；
4. 整批撤销读取授权：所有声明转 `unknown`；history_only 订阅只能查看历史最小见证。

