# 上海租金地图

按月份、地段、租赁方式和信息来源比较上海住宅的每平方米月租。支持热力图、全市地铁、选区对比、挂牌与成交统计、通勤估算、来源权重和 CSV 导出。金额单位为人民币元/㎡/月。

**仓库只提供代码、配置、说明和测试。** 首次使用需自行获取地理资料。真实房源、历史报价、地图文件和预览图均未随仓库分发。完成准备后可以离线使用地图。

## 1. 生成底图和轨交

在项目根目录使用 Python 3.12。以下为 Windows PowerShell 示例。

```powershell
python -m venv .venv
$py = (Resolve-Path .venv\Scripts\python.exe).Path
& $py -m pip install --only-binary=:all: -r requirements-geo.txt
& $py -B scripts/prepare.py
```

在 macOS 或 Linux 上可使用 `python3.12 -m venv .venv`，将下文的 `& $py` 换成 `.venv/bin/python`。

[准备脚本](scripts/prepare.py)依次生成地名索引、行政区边界、水系、道路和轨交网络。它会从 [Geofabrik](https://download.geofabrik.de/asia/china/shanghai/index.html) 获取[指定日期的上海 OSM 提取包](https://download.geofabrik.de/asia/china/shanghai/shanghai-261217.osm.pbf)，核对 SHA-256，并从 [Overpass](https://ovp.dresel.systems/api-as/interpreter) 查询长江口岸线。下载缓存保存在 `work/basemap/`。若上游已下架该版提取包，需自行取得同一版本并保存为 `work/basemap/shanghai-latest.osm.pbf`。更换快照前需重新核验线路关系和区界。

第一次运行会从 [config/scope.json](config/scope.json) 创建本地 `data/scope.json`，再次运行会保留本地设置。地理文件写入 `data/` 和 `web/data/`。

## 2. 先试用模拟地图

```powershell
& $py -B scripts/demo.py
```

打开 `work/demo/index.html`。房源、租金、日期和走势均由程序生成，页面顶部显示「模拟数据」。演示版只用于试用交互功能。

## 3. 获取真实租金数据

### 采集允许访问的公开页面

```powershell
& $py -X utf8 scripts/collect.py sources
& $py -X utf8 scripts/collect.py run --source bureau --pages 2 --build --inbox-only
& $py -X utf8 scripts/pipeline.py report
```

示例读取上海市房屋管理局的公租房月报。省略 `--source bureau --pages 2` 可按 [config/collect.json](config/collect.json) 执行默认采集任务。成功的批次保存在 `work/collect/inbox/`。首次使用请保留 `--inbox-only`，只从自己的批次建库。确认质量报告、时间范围与来源后再运行以下命令。

```powershell
& $py -X utf8 scripts/pipeline.py publish
```

发布只更新本机的 `web/data/rent.js`。打开根目录 `index.html` 即可查看。默认统计期截至上海时间昨天，只有采集日的快照从次日开始纳入。首次采集不能还原过去一年每个月的历史报价，缺少历史依据的月份留空。

### 导入已有授权的资料

- 原始摘录按[采集说明](docs/collect.md)放到 `work/collect/drop/<来源名>/`，用 `scripts/collect.py scan` 自动解析。无法直接访问的网站需自行准备有权使用的摘录。
- 标准化的 JSON 数组按[字段说明与示例](docs/pipeline.md)放到 `work/inbox/`。使用 `scripts/pipeline.py build --inbox work/inbox --inbox-only --start YYYY-MM-DD --end YYYY-MM-DD` 指定实际日期。处理扫描结果时把目录换成 `work/collect/inbox`。核验后按上节发布。

请遵守各来源的访问规则、使用条件和限速。遇到访问验证、跳转或限制时停止该来源，检查 `work/collect/failures.jsonl`。自定义的面积复核例外可存入本地 `work/collect/area_exclusions.json`，格式为由 `[来源名, 小区名, 面积数值]` 组成的数组，使用精确匹配。

## 使用地图

在左上角搜索小区、地铁站或行政区，点击地图空白处按半径查看样本。数字标签对应单个位置，搜索到站点后可选 0.5、1.5、3 或 5 公里。键盘聚焦地图后可用方向键移动、加减键缩放、回车选择中心点。右下角的全市视野按钮显示上海全市轨交。

选择月份后，地图和右侧统计同步更新。全期汇总合并所有有效观测。趋势按自然月绘制，首尾月按实际区间截取，不填补没有数据的月份。右侧点击来源行可切换热力图，点击行旁「样本明细」会保留当前来源选择。「逐月对比」可查看并导出分月分来源均价。

| 想了解的问题 | 在哪里查看 |
| --- | --- |
| 附近价格分布如何，样本充足吗 | 地图上方切换均价、中位数、上下四分位数、截尾均价、样本密度、可信度、环比和整合租价差。侧栏「价格分布」显示分项和导出 |
| 单一平台会把价格拉高吗 | 「分析工具 → 来源权重」在按样本加权、来源等权和自定义权重间切换 |
| 两个片区或两个月有何差异 | [绘制并保存圆形、矩形、多边形](docs/areas.md)，或打开[双图对比](docs/dualmaps.md) |
| 沿线哪里租金较低，哪些房源符合预算 | [地铁分析与通勤找房](docs/transit.md)，筛选单程时长、面积、月租和换乘次数 |
| 一套房的报价处于什么区间，每月总开销多少 | [租金评估与居住成本](docs/decision.md)，比较类似样本并保存多个方案 |
| 面积或单价有误，如何复核 | [数据复核](docs/quality.md)，检查异常和近似重复，纠错、排除、恢复或导出本地修订 |

保存的选区、纠错和成本方案位于当前浏览器中。换设备、移动网页或清除站点数据前请先导出需要保留的资料。成本与选区的 CSV 用于阅读，修订 JSON 支持重新导入。

## 范围与口径

默认排除松江、嘉定、金山、青浦、奉贤、崇明及临港的租金。临港按浦东大治河以南或地名含临港近似划分。全市轨交独立显示。通勤基于线路距离和可调参数估算。

整租按整套建筑面积计算。合租优先采用单间面积，只有整套面积和可靠室厅数时，按整套面积 ÷（室数 + 厅数 × 1.2）折算一间并标注估算。挂牌、成交和项目公示的含义不同，平台和月份覆盖不均会影响结果。详见[计算口径](docs/methods.md)。

## 测试和数据保护

完成地图准备后，使用 Node.js 20 或更高版本运行以下命令。Windows 默认复用本机 Edge。其他平台请先用 `node node_modules/playwright-core/cli.js install chromium` 安装测试浏览器，设置 `PLAYWRIGHT_BROWSERS_PATH` 为项目下的 `work/pw-browsers` 绝对路径后再安装和运行。

```powershell
$env:RENT_PYTHON = $py
npm.cmd ci --ignore-scripts --no-audit --no-fund
npm.cmd run test:demo
& $py -B scripts/check_public.py
```

`data/`、`web/data/`、`work/`、本地数据库和导出文件均由 Git 忽略。提交前检查暂存文件和差异，避免在源码、文档和测试中粘贴真实报价、个人信息或认证信息。路径检查无法识别写入任意源码的资料。

## 开源许可与数据使用

本项目的原创代码、界面和文档采用 [MIT 许可证](LICENSE)。使用、修改或分发时，请在软件的副本或实质性部分中保留版权和许可声明。

- 底图和轨交资料来自 [© OpenStreetMap contributors](https://www.openstreetmap.org/copyright)，衍生地理数据库适用 [ODbL 1.0](https://opendatacommons.org/licenses/odbl/1-0/)。
- 租金记录、房源页面、报告和公告等第三方资料不在本项目的 MIT 授权范围内。请按各来源的访问和使用条件自行获取。
- 第三方软件依赖保留各自的许可证。
