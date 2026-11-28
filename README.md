# 剧团服装工坊裁剪交接服务

版师用来料量测和量体校样发出固定刀位的单片裁单。场边裁台点收原件，可以在版房停服期间照单落刀。交接员收回首执并结料，缝制员按件号查领衣片。破边、污损等废刀也保留实际占料和现场出处。

## 运行

需要 Python 3.11 标准库和可写的作业目录。两个服务分别监听 `127.0.0.1`，各自使用一个 SQLite 文件。启动时输出包含实际监听端口的单行 JSON。`--port 0` 由系统分配端口。

```sh
python3.11 -B -m cut.station --db station.sqlite --port 8032
python3.11 -B -m issue.desk --db desk.sqlite --station-db station.sqlite --shift Saturday-AM --port 8031
```

可分别停止和重开两端。重开时使用原文件路径，登记、有效锁、原执和历史会继续保留。版房核收可在裁台 HTTP 服务停服时读取同机上的裁台库。两份文件需要允许 SQLite 建立回滚日志，版房对裁台原档须有读写权限，以便原子标记回库。环回演练使用由作业人员转递的冻结件和两份本地原档。

```sh
python3.11 -B check_project.py
python3.11 -B -m examples.workday
```

`check_project.py` 由平台在物化时提供，运行 `tests` 包的完整回归。也可直接执行 `python3.11 -B -m unittest discover -s tests -t . -v`。演示与回归都在各自的临时目录运行。`examples/workday.json` 是演示使用的原始来料、校样及裁单输入。

## 一班的工作顺序

1. 版师以量测登记布卷。宽长、经向、条纹周期和疵点随卷号保存。
2. 以量体结果登记尺码和纸样。新版校样用新 `pattern_id`，已发裁单仍指向原校样。
3. 用一个矩形申请裁单。版房按经向、尺寸、两轴边界和条纹相位核准，再核对疵点与占料。有效锁和冻结件一次提交。
4. 裁工向裁台转递版房返回的完整冻结件。实收确认后，裁台独立作业。
5. 裁工提交所用刀位，裁台只接受原件中的完整矩形。原参重投拿回首执。
6. 若裁件破边或污损，裁工按 `cut_id` 另记废刀并取原废刀执。
7. 交接员提交裁单号、现场首执与处置。废刀须一并提交原废刀执。
8. 版房核对现场原档，写回库标记，记实耗并解除该单有效锁，签存交接件。
9. 缝制员按件号查回。`piece_id` 有值的为可领衣片。交接员可在版房内部以 `accept.history.list_shift_handovers` 按固定班次查回。

## 公开 JSON 接口

POST 使用 `Content-Type: application/json`，正文为对象。下表中的原件与原执均直接使用对应 API 的完整返回对象。

| 端点 | 请求字段 | 成功结果 |
| --- | --- | --- |
| 版房 `POST /rolls` | `roll_id`, `width`, `length`, `grain`, `stripe_period`, `flaws` | 冻结卷档 |
| 版房 `POST /patterns` | `pattern_id`, `piece`, `size`, `width`, `length`, `grain`, `stripe_offset` | 冻结校样 |
| 版房 `POST /cut-tickets` | `ticket_id`, `roll_id`, `pattern_id`, `placement` | 冻结裁单，含 `pattern`, `phase`, `span`, `hold_id` |
| 版房 `GET /cut-tickets/{id}` | 裁单号 | 原冻结裁单 |
| 裁台 `POST /intake/cut-tickets` | 完整冻结裁单 | `intake_id` 和 `ticket_id` |
| 裁台 `POST /cuts` | `operation_id`, `ticket_id`, `placement` | 实刀原执，含 `cut_id`, `intake_id`, `placement`, `span` |
| 裁台 `POST /spoilages` | `operation_id`, `cut_id`, `reason` | 绑定原实刀的废刀原执 |
| 版房 `POST /settlements` | `ticket_id`, `cut_receipt`, `disposition`，废刀时附 `spoilage_receipt` | 冻结交接件，含来源、班次、实耗和释放区间 |
| 版房 `GET /handovers/{id}` | 交接件号 | 原交接件 |

`grain` 为 `along` 或 `across`。校样的 `width` 和 `length` 是模板尺寸，`across` 将两者交换后映射到幅宽和沿卷方向。刀位 `placement` 的字段为 `x`, `y`, `width`, `length`, `grain`，其中宽和长已按布面方向表示。刀位经向与布卷、校样须一致。x 从布边起沿幅宽，y 从卷首零线起沿卷。坐标和尺寸用整数格，两轴检查半开边界。布幅锁料按整个沿卷带 `[y, y + length)` 计算。`flaws` 由 `[start, stop]` 数组组成，每项仍表示半开区间，`[]` 表示无疵点。登记时将疵点按起止排序去重。相位是 `y % stripe_period`，须等于校样偏移。锁料、疵点和结转实耗都允许端点相接。

`disposition` 为 `good` 或 `spoiled`。合格请求可省略 `spoilage_receipt` 或传 `null`。合格交接含 `piece_id`，废刀交接的该字段为 `null`，两者均记录原实占。交接件包含冻结裁单、实刀、废刀凭据（如有）、`actual_use` 和 `released`。全幅带固定刀位的整刀实耗等于本单锁料，`released` 为空。操作号分别在落刀、废刀入口内唯一。实收号、锁号、交接件号及可领衣片号沿用裁单号，实刀号和废刀号沿用各自操作号，各类编号按字段区分。标识符接受 1 至 120 个英文字母、数字、点、连字符或下划线，首字符为字母或数字。

首办和同参复领返回 200。非法量测或请求结构返回 422。超出幅面、错纹、碰疵、碰锁、碰已耗、同号异参、已实办、缺失现场凭据或错绑返回 409。拒绝的签发和落刀申请可以更正后重新提交。未知查回号返回 404。错误正文包含 `error` 和 `message`。

完整回归使用固定量测、刀位、班次和操作号，覆盖边界相接、穿疵、锁料及实耗冲突、离线重开、错位、废刀、外单凭据、历史查回和失败回滚。失答案例观察已提交的首执后关闭尚未读取响应的连接，再重开裁台复领。

## 同带分幅（主裁与补裁）

一段布幅可在同一沿卷带内拆成互不相交的两块矩形，分别交给主裁和补裁；刀位仍用原卷坐标。旧裁单继续按整幅带占料，新分幅裁单只锁自己的矩形，两类锁料互相做交叉冲突检查，同一物理区域不会被算两次。

分幅裁台用 `--station-id` 区分两台（默认 `MAIN`），各自一个 SQLite 文件；版房归料时通过该台的原档库核对。裁台在版房离线时凭冻结件自带的卷幅、条纹周期和相位独立复核。

| 端点 | 请求字段 | 成功结果 |
| --- | --- | --- |
| 版房 `POST /split/cut-tickets` | `ticket_id`, `roll_id`, `pattern_id`, `region`(x/y/width/length), `grain` | 分幅冻结件（含卷幅、`stripe_period`、`phase`、`hold_id`） |
| 版房 `GET /split/cut-tickets/{id}` | 裁单号 | 原分幅冻结件 |
| 裁台 `POST /split/intake` | 完整分幅冻结件 | `intake_id`、`ticket_id` |
| 裁台 `POST /split/cuts` | `operation_id`, `ticket_id`, `placement` | 分幅实刀原执（含 `rect`、`seams`） |
| 裁台 `POST /split/transfers/offer` | `transfer_id`, `ticket_id`, `rect` | 台间移交冻结件（含原冻结件、刀缝、保留余片） |
| 裁台 `POST /split/transfers/accept` | 完整移交冻结件 | 接片回执 |
| 裁台 `POST /split/return-manifest` | 空对象 | 回库清单，分开列实际用料 `actual_use` 与在场余片 `remainders` |
| 裁台 `GET /split/cuts/{id}` | 实刀号 | 原实刀读回 |
| 版房 `POST /split/settlements` | `ticket_id`, `station_id`, `receipts`, `remainder_pieces` | 分幅交接件，含 `actual_use`、`remainders`、`hold_released` |
| 版房 `GET /split/handovers/{id}` | 交接件号 | 原分幅交接件 |
| 版房 `GET /roll-remnants/{roll_id}` | 卷号 | 该卷已登记余片 |

落刀只允许使用一个当前可用整片内的矩形，纸样尺寸、经向和条纹相位仍须一致；刀缝记录为横或竖、贯穿当前所裁矩形的整段边界。任一落刀或移交若要跨越已落刀缝、把相邻但已分断的两片当一整片，即使版房离线也会被拒绝。裁台确认一刀后，可把自己尚未切用且未被刀缝分断的整片交给另一台，同时保留其余可用区域；同参重投、顺序颠倒或重开都不会让同一区域被重复计算。

分幅归料按台分别结算：实刀必须与该台归档的原执逐一相符、不得隐藏任何一刀，报告余片必须与该台仍在场的可用整片完全一致；实耗记入 `region_use`、余片记入 `region_remnants`，整块区域结清后才解除该单的分幅锁。`python3.11 -B -m examples.split_width` 用宽 4 长 4 的条纹卷演示主裁左两列、补裁右两列的完整交接与拒单。
