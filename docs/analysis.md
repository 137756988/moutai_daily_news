# i茅台内参数据和舆情工作台

## 打开方式

在生成日报的电脑上打开仓库的 `local/desk.html`，可查近期开出的报道、筛选公司或主题、按天复核原文。右上角的「股价与酒价走势」连接到同一仓库的 `daily/latest.html`。两页均可离线使用，打开来源需联网。其他电脑从 GitHub 同步代码和原稿后，可使用 Python 3.9 以上的标准库重建本机快照。

```sh
python3 -B scripts/archive.py
python3 -B scripts/desk.py
```

日常无需另起定时任务。每天的 `scripts/publish.py` 在推送和公开回读均成功后刷新本地文件。仅预览、只核验、只提交不推送均跳过刷新。若推送成功后核验曾失败，先单独核验当日成稿，通过后运行以上两条命令。分析文件失败时核对警告和日期，修复后单独重建，避免再次发稿。

## 哪些数据能恢复

| 文件 | 内容 | 管理方式 |
| --- | --- | --- |
| [data/history.json](../data/history.json) | 2026-11-23 至 2026-12-30 的 28 个交易日，5 家酒企和 1 个指数。2026-11-27 至 2027-01-01 的 36 天，每天 12 款酒。 | 初始行情、补录报价及逐日来源 |
| [daily/](../daily/) 中按日期命名的 TXT | 自 12-28 起的定稿、实际收盘日、每日酒价与原文 URL | 每日新增，按 Git 历史追溯 |
| `local/jiuxun.sqlite3` | 可重建的 SQLite 分析快照，保留来源和日期 | 只存本机，勿直接编辑或放进公开仓库 |
| `local/desk.html` | 舆情、新闻及竞对栏的选稿查询页 | 由数据库生成，仅保存在本机 |

初始报价和原稿交叠时，日期与品名、收盘日与证券名称分别构成唯一键。数值相同只入一次，出现冲突则报告错误，保留上次通过检查的数据库。同一交易日在周末被多次报道也只有一条行情。股价按收盘日，酒价按报价日，入选报道按刊发内参的日期归档。缺值保留为空，不能用涨跌幅反算缺失的同业收盘价。后续新增交易日和酒价来自逐日归档，`history.json` 不随每日发布滚动覆盖。

- 股价取搜狐历史收盘和中证指数日行情，历史收盘与腾讯未复权日线逐点交叉核对。证券顺序见 `symbols`。日涨跌幅采用数据源公布的百分数。区间变化按实际未复权收盘值计算，未计现金红利。12 月 18 日的茅台除息已标在图上，详见[权益分派公告](https://static.cninfo.com.cn/finalpage/2026-12-12/1225720858.PDF#page=1)。后续新增分红注释时，先核实公告再更新 `events`。
- 酒价取新浪财经[酒价内参](https://finance.sina.cn/app/2025_baijiu_list.shtml)终端零售均价。逐日固定链接在 `articles`，滚动明细接口在 `products`。各品种按 `dates` 顺序对齐，单位为元/瓶。
- 2027 年 1 月 1 日自动任务未完成，1 月 2 日按北京时间 1 月 1 日 09:10 前已公开的信息补齐[元旦内参](../daily/2027-01-01.txt)与[独立网页](../daily/2027-01-01.html)。12 款酒价已按[当日 08:58 报价](https://finance.sina.com.cn/chanjing/jync/2027-01-01/doc-inkhawak8562259.shtml)核对，同一日期、同一单品只计一次。补档按期号归档，最新一期看 `daily/latest.md` 或 `daily/latest.html`。
- 数据库在同一目录生成新文件，核对外键和完整性后再替换。已打开的数据库工具重连后才能看见新快照。人工标注、内部材料和将来的采集原始记录应另存有独立备份的受控数据库，避免重建时丢失。

## 查询示例

`wine_prices` 与 `stock_quotes` 保存行情，`wine_changes` 对每款酒分别查询前 1、7、30 天。以下 SQL 在 `local/jiuxun.sqlite3` 上执行。

```sql
SELECT day, product, price, change_1d, change_7d, change_30d
FROM wine_changes
WHERE day = (SELECT max(day) FROM wine_prices)
ORDER BY change_30d DESC;

SELECT day, symbol, close, pct, source
FROM stock_quotes WHERE symbol IN ('贵州茅台','中证白酒指数')
ORDER BY day DESC, symbol;

SELECT day, tag, source_count
FROM daily_topics WHERE kind = 'topic' AND tag = '渠道'
ORDER BY day;
```

`stories` 保存五个板块的选稿。`story_tags` 只对舆情、新闻和竞对三栏有原文链接的报道做关键词匹配，词表见 [archive.py](../scripts/archive.py)。在 `tagged_stories` 中可定位原文。每个统计范围按完整 URL 去重，同一件事的不同网址仍可能重复，一篇也可命中多个标签。公司被提及不代表负面事件与该公司有关。样本只代表入选内容，不能衡量全网讨论量、情绪或传播强度。缺档与零命中分开显示。

## GitHub 项目调研与接入建议

截至 2026-12-30，建议沿用本机快照，先补齐精选前的候选报道，再视多人使用需求引入共享服务。下列项目均未在本机安装或部署。

| 用途 | 候选项目 | 选择依据和需要验证的地方 |
| --- | --- | --- |
| 热榜和 RSS 监测 | [TrendRadar](https://github.com/sansan0/TrendRadar) | 优先小范围试用。利用热榜、RSS、关键词检索补充候选集，记录采集时间、来源与排名。单独检查各平台覆盖及可用性。 |
| 指定来源订阅 | [Miniflux](https://github.com/miniflux/v2) | 如果重心是酒企、媒体的稳定订阅，可通过 [REST API](https://miniflux.app/docs/api.html) 定期同步。阅读器有[清理配置](https://github.com/miniflux/v2/blob/main/docs/configuration.md)，原始报道需独立留档。 |
| 团队查询和看板 | [Metabase](https://github.com/metabase/metabase) | 适合共享过滤器、图表、订阅和提醒。自托管可[读取 SQLite](https://www.metabase.com/docs/latest/databases/connections/sqlite)，多人长期使用建议在 PostgreSQL 上提供只读分析视图。 |
| 快速自助查库 | [Datasette](https://github.com/simonw/datasette) | 适合对已有 SQLite 做[本地 SQL 和数据浏览](https://docs.datasette.io/en/stable/getting_started.html)，接入前需确定可见字段和访问范围。 |
| 多智能体舆情分析 | [BettaFish](https://github.com/666ghj/BettaFish/blob/announcement/README.md) | 当前默认分支为作者公告，处于重构阶段。待代码和维护状态稳定后再评估。 |

建议先选一组品牌和主题试收 2 至 4 周。记录全部候选 URL、报道时间、采集时间、来源渠道、正文摘要、品牌及排名，另存每次采集成功或失败的状态。合并相同 URL 后，按标题、时间与实体归并转载，人工抽查事件簇。关注独立事件数、独立来源数、连续出现天数和与前 7 天的变化。采集覆盖发生明显变化时，标注缺口并暂停跨期比较。

多人共用时，将采集任务和 PostgreSQL 放在持续在线、已授权的内部环境中，独立做备份恢复验证与访问控制。保留人工复核后才进入公开日报的步骤，采集失败不阻断日常出稿。
