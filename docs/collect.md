# 增量采集与每日调度

先在项目根目录用 Python 3.12 或更高版本运行 README 中的地图准备步骤。按[准备步骤](../README.md)安装 `requirements.txt`，后续命令使用同一 Python 环境。打开离线地图不需要安装这些依赖。采集工具不安装服务，也不会自行注册计划任务。

运行 `python -X utf8 scripts/collect.py sources` 查看登记表。`active` 是默认执行的 17 个任务，涉及 16 个站点，市租赁平台整租和按间分开。`online` 包括另外 11 个按需入口，其中部分只能复核指定公告或详情页。`local` 是 22 个可回放摘录的入口，与联网任务有重叠。地图按实际入库记录的来源字段分组，任务数与来源分组数不同。

## 先做离线验收

```powershell
python -X utf8 scripts/collect.py demo
python -X utf8 scripts/collect.py demo
python -X utf8 scripts/collect.py schedule --at 08:30 --preview
python -X utf8 -m unittest discover -s tests -p test_collect.py -v
```

首次演练用两页公共服务平台格式和两条商业地图格式的模拟记录生成 5 个报价。第二次复用 3 份缓存，新增 0 个报价。两次均应显示 0 次网络请求。检查 `work/collect/demo/preview.json` 中的模拟标记和单价。演练使用底图锚点及虚构房源、报价、日期，链接指向保留域名 example.invalid。它与正式收件箱、历史版本和地图隔离。调度预览只打印上海时间的下次运行时刻。

## 手动采集和构建

```powershell
python -X utf8 scripts/collect.py run
python -X utf8 scripts/collect.py status
python -X utf8 scripts/collect.py run --source gov --pages 5
```

首条命令按 [config/collect.json](../config/collect.json) 的顺序执行。默认页数是采样预算，不保证全站覆盖。最后一条命令将市租赁平台当天的整租检查扩到前 5 页，复用已校验页。`--source` 可重复指定，`--pages` 覆盖有分页的适配器的页数配置。运行前请核对来源当下的访问规则与使用许可。禁止将本地收件箱、快照、原始挂牌或历史数据库加入公开仓库。

首次从 GitHub 下载后使用下方含 `--inbox-only` 的命令。已有单独历史归档时才运行以下命令。

```powershell
python -X utf8 scripts/collect.py run --build
python -X utf8 scripts/pipeline.py history
```

未安装历史归档的公开版请用 `python -X utf8 scripts/collect.py run --build --inbox-only`。此参数会排除历史归档，只统计已导入的增量批次。构建后的版本保留在 SQLite 版本库。检查质量报告后可用 `python -X utf8 scripts/pipeline.py publish` 发布当前版本。采集命令加上 `--build --publish` 会在成功验收后直接更新本地地图。详见[版本管理](pipeline.md)。

默认构建时间从一年前的今天到昨天，含首尾两日，以北京时间为准。单次运行可用 `--start YYYY-MM-DD --end YYYY-MM-DD` 调整。今日采集的公共平台快照即使已在收件箱，也要到明天的默认构建才会纳入。若只需对已有批次改时间范围，可直接执行以下命令，按需增加 `--inbox-only`。收件箱以 UTF-8 JSON 数组存储。版本库按批次持久保存和去重，移走原文件不会自动撤销已导入的记录。

```powershell
python -X utf8 scripts/pipeline.py build --start 2025-12-20 --end 2026-12-19 --inbox work/collect/inbox
```

## 采集范围与计价

| 参数 | 公开入口 | 纳入条件与日期 |
| --- | --- | --- |
| `gov` | [上海市住房租赁公共服务平台](https://zfzl.fgj.sh.gov.cn/information/allHouseInfo.html) | 仅采集整租列表，按小区原名在相同行政区匹配唯一住宅点。每月保留首次成功的采集日，后续日跳过该月。同日可追加分页，按详情链接去重。 |
| `market` | [Jason Shanghai Homes](https://jasonshanghaihomes.com/map-search/) | 只解析公开地图直接引用的同站清单。按挂牌更新日统计整租或独立公寓同一房型的报价。保留小区或街巷精度及需确认出租状态的提示。按链接、更新日、月租及面积去重。 |
| `public_gov_room` | 市租赁平台按间 | 分散抽页，按房间编号取同一条记录的租金和面积。只接受明确的二至五居室，单间 10 至 30 ㎡，按采集日。 |
| `bureau` | 上海市房屋管理局 | 公租房月报按各运营机构的实际统计截止日归月，核对项目与公示单价。 |
| `taiwu`、`fang`、`zufun` | 太平洋房屋、房天下、上海租房网 | 核实整租挂牌。详情日期与当日可见快照分别记录。 |
| `meethome` | 相寓 | 区分整套和房间，与我爱我家的同月同小区同面积同价同租法挂牌去重。 |
| `cn_ke`、`cn_ziroom` | 贝壳租房、自如寓 | 仅采整租单套或独立公寓单位的实际报价。 |
| `community` | 新浪公开租房帖 | 核实发布日期、原文、租金和面积，计入其他来源。 |
| `rentals`、`reach`、`smart` | Shanghai Rentals、Reach Home、SmartShanghai | 只收整套住宅，核查月租单位、面积和定位，无法核实具体日期的只留采集日。 |
| `intl_chinahomerent`、`intl_istay`、`intl_unlock` | ChinaHomeRent、iStay、UnlockShanghai | 采集整套公寓。保留可用性说明，历史报价不代表仍可出租。 |

按需联网入口须用 `run --source` 指定。请先核实当下访问许可。个人研究用的 `community_wellcee` 读取 Wellcee 公开房源。`changning` 在访问规则异常时暂停，只用长宁保障房历史摘录。`more_yourhome`、`more_serviced`、`public_ecust` 检查已核实的具体房源、价目表或校方公示。`report_cih`、`report_cnfin`、`report_ruisi`、`report_yangpu`、`report_fund` 和 `report_jll` 复核指定报告或公告，不能自动发现下一期。`report_cnfin` 的转载页面带查询参数，仓库不保存此类完整链接。联网复核需将有权使用的该篇转载链接写到本机 `work/collect/report_cnfin_url.txt`，也可用原文摘录离线复核。`report_fund` 读取 PDF 需额外安装 `PyMuPDF==1.26.7`。`report_jll` 需有本地复核摘录 `work/add-reports/jll-rates.json`，且原件和摘录须同时通过校验。

## 受限来源的本地投递

直接访问出现跳转、限制、空白或无有效响应时停止直采。下表六项需先取得可使用的公开摘录，再自动解析、核价及去重。格式和必填项见对应模块的说明及 `read_local`。

| 目录名 | 来源 | 文件 |
| --- | --- | --- |
| [five](../src/collectors/five.py) | 我爱我家 | 列表文本或复核后的 JSONL |
| [centanet](../src/collectors/centanet.py) | 上海中原地产 | 列表文本或 JSON 数组 |
| [anjuke](../src/collectors/anjuke.py) | 安居客 | 详情或整租列表索引文本、JSON |
| [bangzu](../src/collectors/bangzu.py) | 帮租房 | 公开检索文本 |
| [cn_58](../src/collectors/cn_58.py) | 58 同城 | 含 `checked` 和 `rows` 的 JSON |
| [report_contracts](../src/collectors/report_contracts.py) | 上海农村产权交易所 | 条件与成交双表 JSON |

把完整文件放在 `work/collect/drop/<目录名>/` 下，写入过程中用 `.tmp` 后缀，写完再改名。执行 `python -X utf8 scripts/collect.py scan` 或等待前台调度。扫描仅处理新增或内容变化的文件，成功后记入 `work/collect/processed.json`，失败文件可修复后重试。单次导入可用 `python -X utf8 scripts/collect.py local --source five --file work/collect/drop/five/list.txt`，其中路径替换为项目内已有文件。多文件重复指定 `--file`。本地处理不上传文件。扫描只入收件箱，需构建后地图才会变化。

## 合租、时点与地理范围

合租优先采用明确的房间面积。仅有整套面积时须同时有可靠的室数和厅数，按整套面积 ÷（室数 + 1.2 × 厅数）折算，标为户型估算。面积冲突、整租合租矛盾、缺少依据的新增房源不计入。项目均价单独保留公示口径。

挂牌时间与成交时间分别统计。只有观测区间的记录保留 `observedWithin`，区间须完整落入统计期。只有采集日的快照不倒填历史。采集按 `data/scope.json` 过滤行政区、临港、面积和价格，调整地区时需同时核对构建范围并补采被过滤的房源。轨交图层不受该范围限制。

## 定时执行与恢复

```powershell
python -X utf8 scripts/collect.py schedule --at 08:30 --build
```

进程前台驻留，每天上海时间 08:30 先扫描本地投递目录，再执行联网采集。关闭窗口或按 Ctrl+C 停止。可去掉 `--build` 只采集。调度中只要有一个来源或构建失败，进程就停止，避免反复请求。源站只允许同站 HTTPS，请求前用 [Protego](https://pypi.org/project/Protego/) 检查 [robots.txt](https://www.rfc-editor.org/rfc/rfc9309.html)，采集头为 `ShanghaiRentResearch/1.0`。默认同站等待 3 秒，最低 2 秒，遵守更长的爬取间隔。单次网络超时默认 20 秒。重定向、限流、访问验证、结构异常、非预期的空结果或跨上海自然日均停止该来源。只有通过访问规则检查的 GET 读取超时才自动重试一次，等待至少 10 秒且不短于两倍站点间隔。访问规则检查、表单请求、HTTP 错误和结构异常均不重试。程序不登录或采集联系方式。

- `work/collect/latest.json` 及 `reports/*.json` 保存本次与历史报告。每个来源有请求数、超时重试数、页数、原始记录、合格报价、重复数、新增数和缓存命中数。一条公寓记录可含多个房型报价。
- `work/collect/failures.jsonl` 记录失败原因，来源错误还记录待续页码。检查权限或页面结构并确认问题解除后，再执行相同命令。若来源要求验证，请停止访问该来源。
- `work/collect/checkpoints/` 按上海日期和来源保存校验过的必要字段。市租赁平台整租逐页缓存。新增联网入口在整批校验成功后按日期、范围与页数缓存，失败重跑该入口。跨日重新采样。
- `work/collect/inbox/` 仅接收完整成功来源的批次。单一来源失败时，其他来源仍可保存，但此次不触发构建和发布。已有地图保持原样。
