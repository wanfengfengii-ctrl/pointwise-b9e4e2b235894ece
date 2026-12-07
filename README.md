# 榆桥口述史馆电话导览

采访整理员登记录音原件。编辑试拨并签出固定校样。值班员办理换码并查单。访客拨数字听讲段，收线后值班员按实播顺序复查。用具名文本原件和固定摘要标识样例播放，电话拍由请求推进。

需要 Python 3.11 标准库。在项目根目录运行完整回归和样例。

```sh
python3 -B check_project.py
python3 -B -m dial.http_api demo
```

`check_project.py` 是控制台提供的回归入口，套件位于 `tests`。演示在临时数据目录启动环回 HTTP 服务，执行真实请求后输出场景结果。手动开服务时将数据目录指向独立的可写位置。

```sh
python3 -B -m dial.http_api serve --data-dir /tmp/yuqiao-tour-data --port 8765
```

服务只监听 `127.0.0.1`。初始化演练线路 `museum` 和 `samples/recordings.json` 中的固定原件。`samples/proofs.json` 中的两张表由演示通过正式接口提交。重复启动复用已有登记，保留自建录音、校样、换码、拍、用表、通话和历史。两个数据库分别保存编辑发行侧和电话侧状态，录音快照供两侧按固定版本引用。收线封存在电话库一次提交。

## JSON HTTP

以下均为 POST，正文为 JSON 对象。固定号与通话号为非空字符串。正常业务状态以 HTTP 200 返回。找不到所请求的实体时返回 404，参数、重复号冲突和其他拒绝返回 422，无法解析的 JSON 返回 400。错误正文包含 `error` 和 `message`。

| 路径 | 请求字段 | 结果 |
| --- | --- | --- |
| `/intake` | `recording_id`, `title`, `asset_id`, 可选 `content` | 固定录音版本及原件快照。省略 `content` 时从样例原件取内容。同号相同内容、标题和原件号可复领。 |
| `/recording` | `version` | 固定录音和原件快照。 |
| `/proof_table` | `proof_id`, `entries`, 可选 `previews` | 固定校样、数字到录音的映射和试拨结果。`entries` 是 `[数字串, 录音版本]` 对的数组。`previews` 将试拨名称映射为动作数组。每个动作含非递减的整数 `tick`，可带一个字符串 `digit`。 |
| `/proof_query` | `proof_id` | 固定校样及原试拨记录。 |
| `/activate` | `operation_id`, `line_id`, `proof_id` | `pending` 或固定 `active` 回执。`pending` 的 `version` 为空。生效回执含实际电话启用拍 `applied_tick`。 |
| `/status` | `operation_id` | 按原号核实实际启用结果或复领已有回执。尚无可核实证据时报 `pending`。 |
| `/open_call` | `call_id`, `line_id` | 已知线路上的通话和开线拍。同号同线路重投返回现有通话。 |
| `/digit` | `call_id`, `operation_id`, `digit`, 可选 `tick` | `waiting`、`pending`、`unselected` 或 `played`，并返回选段和实际播放，未产生的项为空。 |
| `/clock` | `tick` | 推进电话拍并返回本次结算的组选段。 |
| `/selection` | `call_id`, `selection_id` | 查询已受理的原选段及其当前结局。 |
| `/playback` | `call_id`, 可选 `selection_id` | 按实际播放序读取，可限定一个选段。 |
| `/close_call` | `call_id` | 固定收线拍和实际播放条数。 |
| `/history_query` | `call_id` | 封存前为 `not_ready`，封存后返回原回执与有序播放快照。 |

校样键码只接受 ASCII 数字串，保留前导零。同码同目标折叠，同码异目标拒绝。试拨在相对拍处理待续前缀，保存完整候选和更长候选。电话端用同样的前缀分类。在第 10 拍接受 `2`，且表中还有 `23` 时，截止拍为 12。第 11 拍补 `3` 可完成 `23`。第 12 拍先按 `2` 结算，再把 `3` 当新键。只存在 `23` 时，`2` 超时产生未选中结果。同拍到期按通话号和选段号排序，越过截止推进仍记实际截止拍。收线只封存已播条目，待续组随通话结束。

同换码号绑定线路和校样，同按键号在一个通话内绑定原数字。待核的按键可以同参重投，其拍以正式受理时为准。为尚未受理的按键提供 `tick` 可以在同一事务中推进时钟并随后送键。已受理的按键重投只读原组选段，重复请求不会再次推进电话拍。实际播放记录含通话、选段、数字串、键表、录音版本、原件标识、摘要、播放拍和通话内播放序。

## 本机演练

`serve --allow-drill` 启用可选的投递控制。`/activate` 的 `transport` 可取 `hold`、`hold_unknown` 或 `lose_reply`。`hold` 落下收件再扣留实切，已知旧表继续服务。`hold_unknown` 模拟当前用表暂不可判定，既有组选段仍能读取其固定表。`lose_reply` 提交实际启用后丢弃回报。`/status` 可带 `probe` 值 `blocked` 模拟暂时无法取证。用同号同参重新调用 `/activate` 可继续投递，用默认 `/status` 可核实已发生的启用。旧表为 `2→甲`、`23→乙`，新表为 `2→丙`、`24→丁`。演示验证旧通话补 `3` 播乙，新通话按 `24` 播丁，并按原号查回换码和收线结果。
