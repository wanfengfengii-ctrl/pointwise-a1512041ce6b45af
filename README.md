# 榆荫社区共绘墙双工作台

榆荫社区服务站的修复班把画片在甲台描补，持签样交给乙台续修。展务员需要辨认同色重画、核对被顶色覆盖的底笔，并在班后取回签发时的校样。两个工作台各用独立 SQLite 库，通过 JSON 交运原件交接。需要 Python 3.11 标准库。

## 运行

在仓库根目录运行完整回归和双台演示。

```sh
python3 -B check_project.py
python3 -B -m tests.dual_bench
```

也可用 `python3 -B -m unittest discover -s tests -t . -p 'test_*.py'` 直接发现全部测试。手动启动时，先开样例，再为两台各启动一个环回服务。

```sh
python3 -B -m mural init-sample --db alpha.sqlite3
python3 -B -m mural serve --db alpha.sqlite3 --bench alpha --port 8101
python3 -B -m mural serve --db beta.sqlite3 --bench beta --port 8102
```

样例定义见 `samples/workday.json`。初始片 `elm-panel` 为 2×2，`base` 在 `finish` 下方。反复开样例按固定键补建，保留现有画片的图稿绑定、笔、版次、交运和校样。自有图稿通过 HTTP 定版后，用 `python3 -B -m mural open-piece --db alpha.sqlite3 --piece north-panel --design-revision REVISION_ID` 在甲台开片。已开的同片同版保持原状，改绑返回冲突。

## 一个工作日

1. 绘稿员冻结格宽、格高、底至顶层序和可用色号。
2. 甲台开立空白工作片，绑定该冻结版。
3. 修复员在同一格依次写底层蓝和顶层黄，按各自回执取得工作版和笔号。
4. 甲台签样。该格显示黄和顶层笔，签样记录可按号复领。
5. 交运员用当前版确认样放行。原件携带全层笔，包括还未上样的底层笔。
6. 乙台在空片位实装，接片样可对照随包保存的甲台原样。
7. 乙台清理顶层时露出原底层笔，或在另一格续修。展务员签比较样查看实际改格。
8. 后续修补或重开两台后，持原号取得相同的交运、实装或校样原件。

## JSON HTTP

站号为甲台 `alpha` 和乙台 `beta`，交运方向为甲到乙。业务号使用字母、数字、点、下划线和连字符，首字符为字母或数字，最长 64 字符。服务发出的版次、笔号及原件号按原值传入。POST 成功返回 201，GET 成功返回 200。

| 请求 | JSON 输入与结果 |
| --- | --- |
| `POST /designs` | `design_id`、正整数 `width` 和 `height`、非空且唯一的 `layers` 和 `colors` 数组。返回定义及 `revision_id`。每次成功定版有独立版号。 |
| `GET /designs/{revision_id}` | 读取已冻结定义。 |
| `GET /pieces/{piece_id}` | 读取本站工作版、绑定的图稿版、写入资格、全层有效笔和实装源版。 |
| `POST /benches/{bench}/strokes` | `request_id`、`piece_id`、`version`、整数 `x` 和 `y`、`layer`、`action`。`paint` 要求 `color`，`clear` 可省略 `color` 或传 null。返回 `stroke_id`、实际 `version`、`mark_id` 和 `changed`。清理回执的 `mark_id` 为 null。 |
| `POST /pieces/{piece_id}/proofs` | `version`，可选 `comparison_id`。返回 `proof_id`、工作版 `version`、`cells` 和 `changes`。 |
| `GET /proofs/{proof_id}` | 复领签发时的校样，含原工作版、逐格笔号、对照号和当次差异。 |
| `POST /dispatches` | `request_id`、`piece_id`、`proof_id`、`destination_bench`。返回 `dispatch_id` 及 `dispatch` 原件。 |
| `GET /dispatches/{dispatch_id}` | 在甲台读取原放行回执及其原件。 |
| `POST /benches/{bench}/installations` | `request_id`、`slot`、原封转交的 `dispatch` 对象。返回 `installation_id`、`dispatch_id`、`piece_id`、`bench`、`slot`、`source_version` 和 `initial_version`。 |
| `GET /benches/{bench}/installations/{dispatch_id}` | 按交运号查本站实装首执。 |

坐标 `(0,0)` 为左上角，x 向右，y 向下，坐标上界不含宽高本身。每层每格最多一支有效笔。同色覆写也创建新笔及新工作版，清理只移去目标层，已空的目标层办理首执并保留版次。每格自顶至底选首支笔，全空格返回 `color: null`、`mark_id: null`。改格使用颜色与笔号的成对比较，含 `before`、`after`，按 y 再 x 排序。隐藏层修改在可见结果保持时无改格。校样以确定工作版签存，同片才可对照。乙台可以按甲台原号使用随片确认样。

结构、坐标、层或色无效返回 422。不存在的资源返回 404。旧工作版、错台、错片、已放行、已安装、实占片位或同号异参返回 409。可识别的拒收请求保存 `rejection_id`，重投原参复领同一 409。修补、放行和实装的请求号分别按办理入口及本地库识别。JSON 对象键顺序不影响复领，数组顺序属于原件正文。成功复领导出第一次的回执和原版次。每个交运在乙台至多一次实装，换请求号也不产生第二条实装。包由交运员从甲台原件传递，乙台核对结构、身份、目的台、有效原笔及与确认样的对应关系。

`mural/design` 管冻结定义，`mural/retouch` 管现场和笔执，`mural/proof` 管合成与签样，`mural/dispatch` 管放行，`mural/receiving` 管实装和拒收。回归使用实际环回请求和独立临时库，覆盖层序、非法格、过期确认样、串片、错台和占位、丢答复领、同色出处差异、原样读取和重复初始化。
