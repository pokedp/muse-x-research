# muse-tan-search v3

Python 3.10+，仅用标准库。解压到同一目录，在该目录打开终端。Windows 可把 python 换成 py -3。用 python x_search.py --help 查看选项。

## 免登录日文关键词搜索

    python x_search.py "宇宙" --jp --limit 40 --jst
    python x_search.py "宇宙" --jp --user JAXA_jp --photos --limit 40 --json > photos.json
    python x_search.py "(宇宙 探査) -譲渡" --jp --jst

--jp（别名 --yahoo）把查询词和指定账号交给 Yahoo! JAPAN リアルタイム検索。该索引主要覆盖公开日语帖，时间、排序、收录和摘要由服务决定。每次只读取一个公开结果页，含单列的推荐帖，按帖子 ID 去重。支持服务本身的括号 OR、减号排除和 #标签。多个账号用逗号分隔，每个账号独立查询并校验作者。显式零命中和页面失效分开处理。

## 指定账号与合并

    python x_search.py --user NASA --pages 2 --json > guest.json
    python x_search.py --combine --user NASA --limit 150 --json > combined.json
    python x_search.py "宇宙" --combine --user NASA,JAXA_jp --photos --jst
    python x_search.py "蓮ノ空" --input combined.json --since 2026-12-24 --until 2026-12-29 --jst

单用 --user 只读 X 访客时间线，不发送关键词。--combine 会同时向 Yahoo 发送账号和关键词，合并两个来源后按本地字面子串匹配，建议输入普通词。空关键词允许按账号取样。--input 仅读取本地一个或多个含 posts 的 JSON，包括 x_thread.py 的输出。字面匹配做 NFKC 和大小写归一化。按主帖正文匹配，不把引用作者当发帖人。相同 ID 保留第一条满足条件的记录，合并模式优先 X。

访客时间线可能按热度返回，可能没有翻页游标。--pages 为每个账号的 X 请求页数上限（1–5），不改变 Yahoo 的单页限制。--limit 控制筛选、去重、按时间倒序后的显示总数，默认 20。JSON 仅保存展示的帖子。--since 含当天，--until 不含当天。默认 UTC，--jst 将日期边界和终端帖子时间换成日本时间，JSON 时间保留时区。非官方模式的日期只过滤已返回的记录，不能跳转历史日期。

--has-media 筛选带附件的帖子，--photos 只取带照片的帖子。不下载媒体。Yahoo 返回预览信息，可能过期；引用帖的照片不计入主帖。要查看全文或讨论串，可将结果中的 url 或 id 交给随包的原版脚本：

    python x_thread.py 2082663972772479395 --mode post --json
    python x_thread.py 2082663972772479395 --json

## 如何判断数据缺失

查看 JSON 的 reports、errors 和 matched_before_limit。oldest_seen 和 newest_seen 是过滤前样本的最早和最晚时间，不表示连续覆盖。out_of_order 反映原始返回顺序，推荐帖子也可能使其为真。pages 记录每页读到的本账号条数、新增数、重复数和游标状态。stop 包含 no_cursor、repeated_cursor、duplicate_page、page_limit、single_page 或 error。

退出码 0 表示查询正常执行，仍可能只覆盖部分结果。1 表示失败，2 表示参数有误，3 表示某个来源失败或某些条目被跳过，已有结果保留。发生网络或格式异常时请查 stderr 和 errors。不要将来源失败当成没有相关帖子。

## 可选官方搜索

    python x_search.py "宇宙 lang:ja -is:retweet" --api recent --limit 20
    python x_search.py "from:JAXA_jp 宇宙" --api all --since 2026-01-01 --until 2026-02-01 --jst

只有 --api 才会使用本机环境变量 X_BEARER_TOKEN，可能按量计费，单页请求下限 10。recent 限最近七天，all 需要相应权限。使用 X 查询语法，账号用 from:。此模式只做了模拟测试，任何模式均不会自动切到付费接口。

## 测试和来源

    python -m unittest -v

测试全程离线，不包含真实帖文。要集成到原仓库，把 x_search.py、yahoo_search.py、api_search.py 放在 workspace/custom-connectors/custom.x_thread/bin/ 中原版 x_thread.py 旁边。本包已含该脚本和上游 MIT 许可，不含可选 direct-network 模块，没有改写原连接器。公共页面和访客接口均可能变化。请按需使用，遵守服务条款，避免批量抓取、轮询或再分发。

- 上游 https://github.com/nyanshiba/muse-tan
- 访客操作 ID 参考 https://github.com/d60/twikit/blob/main/twikit/client/gql.py
- Yahoo 查询范围 https://support.yahoo-net.jp/SccRealtime/s/article/H000007996
- Yahoo 查询语法 https://support.yahoo-net.jp/SccRealtime/s/article/H000011629
- X API https://docs.x.com/x-api/posts/search/introduction
