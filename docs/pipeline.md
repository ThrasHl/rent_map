# 离线数据版本与质量验收

使用 Python 3.12 标准库。在项目根目录运行以下命令。构建、报告和版本切换均在本机进行。这里的「发布」只替换本机的 `web/data/rent.js`，不会推送 Git 或上传任何数据。

## 首次建库

从 GitHub 下载后请先按 [README](../README.md) 生成地图文件，并使用下文自有 JSON 批次的 `--inbox-only` 模式。

有完整研究归档的本地项目可以直接运行以下命令。它复用原地图构建器，按 `data/scope.json` 的时间、地区和厅面积系数校验原始资料。构建完成后会输出版本号、样本数、报告位置和相对上一次所选版本的增删改。

```powershell
python -B scripts/pipeline.py build
python -B scripts/pipeline.py history
python -B scripts/pipeline.py report
```

公开代码包不含私有租金数据。可用自己的 JSON 数组构建地图。在项目内创建 `work/inbox/`，保存至少一份 UTF-8 编码的 `.json` 文件。以下仅为格式示例，价格和项目名是模拟值。使用前替换为有权使用的观测和真实出处。

```json
[
  {
    "name": "测试公寓",
    "month": "2026-11",
    "date": "2026-11-05",
    "kind": "市场挂牌",
    "source": "模拟渠道",
    "url": "https://example.org/listing/1",
    "note": "模拟记录，仅用于测试。",
    "leaseMode": "整租",
    "areaBasis": "整套面积",
    "evidence": "模拟整租报价。",
    "station": "徐家汇",
    "rent": 4900,
    "area": 49,
    "price": 100,
    "count": 1
  }
]
```

```powershell
python -B scripts/pipeline.py build --inbox-only --inbox work/inbox
python -B scripts/pipeline.py report
python -B scripts/pipeline.py publish
```

`--inbox-only` 跳过历史归档、历史纠错表及私有缓存。地理边界、轨交和站点资料仍从项目读取。后续沿用当前版本的来源模式，重新使用完整研究归档时显式指定 `--with-archives`。只需一次性使用原构建器时，`python scripts/build.py --inbox-only --add ../work/inbox/样本.json` 也可直接生成网页数据，但此方式不写版本库。

## 导入增量和调整范围

```powershell
python -B scripts/pipeline.py build --inbox work/collect/inbox --start 2025-12-18 --end 2026-12-18
python -B scripts/pipeline.py build --include 嘉定区 --include 临港
python -B scripts/pipeline.py build --reset-scope
```

- `--inbox` 只读指定目录第一层的 `*.json`，目录相对项目根目录。每个文件应为非空数组，不能含重复键。抓取器交付目录为 `work/collect/inbox`。日期用 YYYY-MM-DD，月份用 YYYY-MM。时间范围包括首尾日。单条观测可选 `date` 或 `observedWithin`，不同时填写。没有具体日期与区间的月资料仅在整月落入统计范围时计入。
- 坐标使用 WGS84，填写 `lng` 和 `lat`，或用精确的 `station` 名称。单套价格按月租除以计价面积核对。合租优先填 `roomArea`，需折算时填 `totalArea`、`bedrooms` 和 `halls`。整租与合租均应填写 `leaseMode` 和 `evidence`。可选楼层字段 `floor` 只在资料明确时填写。
- 每批按规范化 JSON 内容归档，文件名、行序及键序变化不会重复建批。再次执行同一构建会复用已有版本。即使收件箱文件已经移走，当前版本的增量仍会重放。保留归档中的跨期记录，以便扩展日期后重新纳入。
- 更正同一批数据时，先在单独目录备好所有应保留的增量文件，再运行 `build --inbox 目录 --replace-inbox`。若仅撤销一个批次，运行 `build --forget 完整批次摘要`，摘要见报告的 `batches`。这两个操作仅影响新版本的增量集合。不要将修订文件简单追加到旧报价后，系统不会根据页面地址猜测两份报价属于同一套房。
- 以当前版本配置为起点，可用 `--start`、`--end`、`--include` 和 `--exclude` 改变范围。行政区用完整名称，例如「嘉定区」。「临港」可独立设置。使用 `--reset-scope` 重新读取项目默认范围，保留增量集合。没有有效记录或验证失败时，不会提交新版本。

## 比较、发布与回滚

下面以本地已有版本 1 和 2 为例，实际编号取自 `history`。

```powershell
python -B scripts/pipeline.py history
python -B scripts/pipeline.py diff 1 2
python -B scripts/pipeline.py report 2
python -B scripts/pipeline.py publish 2
python -B scripts/pipeline.py rollback 1 --publish
```

- `head` 是当前选中的本地快照。历史记录的 `matchesMap` 逐个比对网页内容，兼容 Windows 结尾换行。相同网页内容对应不同增量集合时，多条记录可同时匹配。保存时间是 UTC。只有 `publish` 或显式指定 `--publish` 才会覆盖地图。
- `diff` 将变更双方原始值和两版范围写到 `work/pipeline/reports/diff-1-2.json`。按来源、类型、原链接、月份、日期和项目精确分组，移除未变化记录。组内只余一进一出时记录为修改，多进多出分别列入新增和删除。严格同报价组的序号改变不会单独制造修改。历史列表中的 `changes` 始终与首次建版的父快照相比。
- 发布前检查记录数与整页校验和。网页原内容若不同，先在 `work/pipeline/backups/` 以内容摘要备份，再在同目录临时文件上完成写入并原子替换目标。首次需要保留基准版本时，先运行 `build` 并确认 `history` 中有与原地图内容相符的版本。若系统拒绝替换，原地图保持不变，已提交的本地版本仍可重试发布。发布之后重新加载浏览器。
- `rollback 1` 仅切换本地版本及其增量集合，附加 `--publish` 才切换网页。回滚直接读取不可变快照，不依赖实时网站或当日原始数据。之后再次执行 `build` 会读取当前磁盘上的基础归档、地理数据及校验代码，结果可产生新版本。
- SQLite 文件位于 `work/pipeline/rent.sqlite3`。表 `versions` 留存父版本、范围、报告和校验信息，`entries` 记录各版顺序，`records` 在版本之间共用完全一致的明细，`imports` 和 `batches` 保留增量输入。视图 `current_records` 提供当前版本的逐行统计。整个 `work/` 目录仅用于本地工作，含真实房源及归档，不随公开代码发布。

## 质量报告

每版在 `work/pipeline/reports/版本号/` 生成 `quality.md` 和 `quality.json`。报告仅供复核，异常标签不改变原始租金和统计权重。

- 来源 × 月覆盖表保留各来源记录，区域 × 月表和综合样本数合并严格同报价。没有数据的格子记 0 份，不补价格。项目观测按原始 `count` 计份数。记录行号从 1 起，按该版的 `entries.position` 复核。
- 按行政区、市场类型和出租方式分组，至少有 20 条面积观测后，以四分位距的 1.5 倍从上下四分位点向外检测单价和面积离群值。仅在四分位距大于零时执行。同组精确重复报价只保留一条参与离群值计算。样本构成变化会影响标记。
- 单独列出「方式未注明」「房间面积估算」「大面积一室」和整租标记与合租描述冲突等。大面积一室的复核条件为一室整租且面积至少 100 ㎡。关键词检测只提供复核线索，不反推实际出租面积。
- 严格同报价按主构建器规则合并。额外的跨平台近似检测仅适用于有具体日期和小区定位的单套挂牌。行政区、小区、租法和面积口径须一致，位置相距不超过 200 米，日期差不超过 7 天，面积差相对较小值不超过 1%，月租差相对较小值不超过 3%。双方均有卧室数、厅数或楼层时，对应字段必须一致。近似记录只在 `similar` 列中提示，不自动合并。

## 离线验收

```powershell
python -B -m unittest discover -s tests -p test_pipeline.py -v
```

测试在独立临时目录中运行，使用模拟数据校验幂等导入、修改比对、发布保护、备份、回滚与报告。有完整研究归档时另跑实际增量和全量快照回放测试。不会替换在用地图。
