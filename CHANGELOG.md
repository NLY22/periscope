# 变更记录

本仓库**还没有发布过任何版本**：`pyproject.toml` 仍是 `0.1.0`，`git tag` 为空，roadmap 里"在 AtomGit 上发布 Release / 发到 PyPI"仍未做。所以这份记录不按语义化版本分节，只按**已合入 `main`** 与**尚未合入的分支**分节；版本号与打 tag 由维护者决定，不是文档能替它宣布的。

每条都能自己核对：

```bash
git log --oneline 8be37ed..main                        # 本轮合并进入 main 的全部提交
uv run pytest                                           # 全量
uv run python scripts/eval_retrieval.py --tiering marker # 分层判据换回 P0 前的标记反解（消融 A 档判据）
uv run python scripts/eval_multiturn.py                 # 调用数比值 / 轮次 / 灌水曲线
```

**效果主张的边界**：本项目唯一"能力已实现、效果未主张"的一块是声明核查层的**评级准确率** —— 它需要 50–100 条人工标注（`scripts/eval_claims.py --export/--score`），数据目前为零。因此下面所有关于 trust / 阈值的条目都注明"阈值是手工先验、分诊门默认关闭"，不得被读成已验证的准确率提升。

---

## 工作区改动（分支与 `main` 同头，改动尚未提交）

这一节的每条改动都只在工作区里，没有提交。凡是"修好了"的说法都以本机实测为准，命令写在每条后面。

### 启动崩溃：`NO_PROXY` 里的裸 `::1`

**症状**：装了代理管理器的机器上，任何 `httpx.AsyncClient()` 构造都抛 `InvalidURL: Invalid port: ':1]'`，全量测试 73 项红，报错信息里没有一个字提到 `NO_PROXY`。

**根因**：httpx 0.28 在**构造 client 时**就把 `NO_PROXY` 每一项转成 URL pattern。它的 IPv6 分支（`is_ipv6_hostname`）认裸写法并自己补方括号；而 `[::1]` 这种带方括号的写法不匹配该分支，落到通用分支拼成 `all://*[::1]`，URL 解析随即失败。Windows 上的代理管理器常写 `NO_PROXY=...,localhost,::1,[::1]`，两种写法并存。

**修法**：`src/_envproxy.py` 在导入 `src` / `periscope` 时把 `[::1]` 还原成 `::1`（保留旁路语义，不是丢弃这一项），只丢弃改写后仍无法解析的条目。两个大小写拼写会被合并重写，否则残留的旧副本会把坏条目带回来。

```bash
python -m pytest tests/test_envproxy.py -q          # 7 项，含"构造一个 client 不抛异常"
python -m pytest -q                                 # 带着 ::1,[::1] 的环境变量也应全绿
```

### 测试垃圾：`.periscope-scratch` 涨到 3.87 GB

**根因不是"删不掉就算了"这个设计，而是拆除顺序**：pytest 先拆内层 fixture，`scratch_path` 的 `finally` 执行时依赖它的 `corpus` fixture 仍持有 SQLite 连接；Windows 上打开的连接会锁住文件，`rmtree(ignore_errors=True)` 于是静默失败。累积结果：12,629 个 `test-*` 目录、1.7 GB。

**修法**：`tests/conftest.py` 加 `pytest_sessionfinish`，等所有 fixture 值释放后统一回收一次。实测 `13171 → 0`。

```bash
python -m pytest -q && ls .periscope-scratch/test-* | wc -l   # 期望 0
```

### 文档目录树漂移

README 的能力表与目录树同时画着 `periscope/investigation/` 与 `periscope/collection/journal/`；真实路径是 `investigations/` 与 `evidence/`，`journal/` 从来不存在。原有的 46 条文档护栏检查符号、命令、flag、环境变量与配置默认值 —— 唯独不检查"目录是否存在"，而这正是新人第一个读的东西。

新增三条守卫（`tests/test_docs_match_code.py`）：目录树里的路径必须存在；README 反引号里的路径必须存在；磁盘上的包目录不能漏画。每条都带一条"喂给它一个错路径"的自证，防止空转。

### 死代码与测试专用转发

- 根目录 4 个调试残留已删除：三个不在测试目录内、却用测试文件名前缀的抓取试验脚本（前缀会让人以为它们被 pytest 收集），加一张验证码截图。它们硬编码了本机绝对路径，既不被收集也没被 gitignore，纯噪声。
- `src/orchestrator.py` 里 3 个仅供 `tests/test_locator_dedup.py` 使用的转发导入已移除，测试改为从真实定义处 `src.orchestrator_filtering` 导入。
- `src/analysis/claims.py` 从 `corpus/terms.py` 导入的 7 个名字里有 6 个从未在本文件使用，只是转发，已删。

### 新增测试

`tests/test_envproxy.py`（7）、`tests/test_orchestrator_filtering.py`（12）、`tests/test_corpus_terms.py`（6）、`tests/test_docs_match_code.py` 新增 3。

```bash
python -m pytest tests/test_envproxy.py tests/test_orchestrator_filtering.py tests/test_corpus_terms.py -q
```

### 7 个命令行入口：从"名字对得上"到"真的能跑"

README 说这 7 个命令「全部开箱即用」，但没有任何测试执行过其中任何一个。原有的 `tests/test_cli_entry_points.py` 只检查**散文里提到的命令名**是否出现在 `pyproject.toml` 的 scripts 表里 —— 表和自己对得上，与命令能不能启动无关。

新增 `tests/test_console_scripts_run.py`：对 scripts 表里每一条，按 `module:callable` 在子进程里真的调一次 `--help`，断言 exit 0 且输出含 usage。走 `importlib` + 声明目标而不是 `.exe` 包装器，所以没过 `uv sync` 的检出也能跑。实测 7/7 通过 —— 那句承诺是真的，现在有东西守着它。

### MCP 工具数护栏改成运行时实测

原护栏用正则数 `server.py` 里的 `def ps_*` **函数定义**，然后当作"已注册的工具集"和 README 比较。这只有在每个工具都定义在 `server.py`、且都叫 `ps_*` 时才成立：把工具挪进辅助模块，或换个命名，护栏就会拿错数字去比，而且不会报错。

改为 `asyncio.run(mcp.list_tools())`，读真正注册的名字。当前两者一致（36/36），所以这是把一个"现在恰好对"的检查换成"以后也不会错"的检查。

### 平台验收矩阵：13 条证据引用开始有人守

`docs/platform-deep-collection-matrix.md` 是全仓信息密度最高的文档：逐平台标注代码路径 / 历史样本 / 本轮探测三种证据等级、partial 原因、实测耗时与节点上限，别处没有第二份。但它没有被任何测试守住 —— 重命名 `platforms/xhs.py` 会让 13 行的"证据"列全部指向不存在的文件，而表格是散文，没人会发现。

新增两条：矩阵引用的每个模块路径必须存在；磁盘上每个平台适配器必须有对应行（`browser` 是共享会话助手、`youtube` 只提供 HTML 解析，二者豁免）。各带一条自证。

补的过程中它当场抓到一个真缺口：Hacker News 那一行写的是全路径 `periscope/collection/platforms/hackernews.py`，其余行写相对路径 `platforms/xhs.py`。两种都是合法引用，校验函数已统一处理，而不是去改那一行。

### `extractors` 配置块：从"只有代码知道"到有文档

`Config.extractors` 存在、`RSSScraper` 会读、示例配置里甚至已经在用它的下游字段 `content_extractor: "trafilatura"` —— 而 `docs/configuration.md` 从头到尾没提过这个块。

查证后确认示例配置**没有**缺块：`ExtractorRegistry` 的 `_DEFAULTS` 已预载 `trafilatura`，所以 JSON 里不写 `extractors` 也照常生效（我一开始误判成"缺块导致静默失效"，实测推翻了自己）。真正缺的是文档：用户无从知道 `favor_precision` / `favor_recall` 可以调。

补齐 `## Article Extractors` 一节，写明两个 flag、默认值，以及"该块可以整个省略，示例配置因此不带它"。新增两条护栏：Config 的每个顶层块必须在指南里被提到；该节必须写明块可省略。

护栏做了变异测试：删掉整节后准确报出 `['extractors']`，恢复后转绿。

```bash
python -m pytest tests/test_console_scripts_run.py -q        # 9 项
python -m pytest tests/test_docs_match_code.py -q            # 57 项，含全部新守卫
```

### 删除 `python-dateutil` 依赖

全仓只有一处用它：`src/scrapers/twitter.py` 里 `isoparse(created_at_str)`，作为 Twitter 旧格式 `strptime` 失败后的兜底。Python 3.11+ 的 `datetime.fromisoformat` 接受同样的形状（含尾部 `Z` 与小数秒），实测两者对 `Jan 15 2024` 这类非 ISO 输入都抛 `ValueError` —— 是等价替换，不是收窄。

没有测试覆盖这个兜底分支的边界，所以先补了 `tests/test_twitter.py` 的四组参数化用例（`Z`、`.000Z`、`.123456Z`、`+00:00`），再动代码。断言比较到秒：毫秒被保留是正确行为，不是本测试的主题。

`pyproject.toml` 少一行，`uv.lock` 里 `periscope` 的两处直接声明同步删除；`python-dateutil` 仍留在锁文件中作为 `trafilatura` 等包的传递依赖，这是对的。

```bash
python -m pytest tests/test_twitter.py -q      # 31 项
uv lock --check                                # 锁文件与 pyproject 一致
```

验证方式是把 `sys.modules['dateutil']` 置为 `None` 后再导入 `src.scrapers.twitter`，模块仍可加载 —— 依赖真的没了，不是"还装着所以看不出问题"。

### README 的快手承诺校准

README 在「深度采集平台与专项适配（12+）」的小节里列了快手，读起来像它和其它 11 个平台一样能取讨论。而矩阵文档对快手写的是：作者正文「部分：历史搜索响应文案，非详情正文」、评论「未知：未实现」、楼中楼「未知：未实现」、分页「部分：接口返回业务码 400002 时报告验证码要求，在验证码页停止」。

小节标题补上「其中快手仅到检索探测」，并在列举前加一句显式说明，快手那一条也改为「仅检索探测与验证码状态识别感知，详情与评论未实现」。能力没变，只是不再让人误读。

新增一条护栏：矩阵里任何**内容层**（作者正文／评论／楼中楼／分页四列）标为未实现的平台，若 README 的深采列表也提到它，那一条必须带限制词。

这条护栏一开始判得太粗 —— 把「增量补采与历史版本未实现」也算进去，结果十二个平台全中，因为它是一个全项目都不具备的能力，写在每一行里。收窄到内容层四列后，命中的只剩快手，与实际情况一致。

### 端到端实测：导入 → 检索 → Web 面板

用隔离数据目录跑了一遍真实主路径，而不是只信测试：

```bash
export PERISCOPE_DATA_DIR=.periscope-scratch/smoke
periscope-topic --topic "固态电池" --cached-only
python scripts/import_corpus.py --file data/export.example.json --data-dir .periscope-scratch/smoke
periscope-topic --topic "定价" --cached-only
periscope-web --data-dir .periscope-scratch/smoke --port 8899
```
（依次为：空库 0 条退出 0 且留分片；导入 4 条；检索到 1 条并带来源/日期/节选；面板启动。）

Web 面板 `/api/stats` 返回 4 条、来源分布正确；`/api/search?q=定价` 返回 `count=1` 且 `items` 长度一致；`/api/investigations`、`/api/claims` 都能正常响应。

顺手记下两件与代码无关、但会拦住新用户的事：

1. `import_corpus.py` 在数据目录没有 `config.json` 时会报错，并**在错误信息里给出可直接执行的修复命令**（`cp data/config.example.json <dir>/config.json`）。照做即通，这条路径不需要改。
2. `Start-Process` 在本机失败，因为环境里同时有 `NO_PROXY` 和 `no_proxy` 两个键，PowerShell 的字典不接受同键不同大小写。这是 Windows 小写环境变量的老问题；`src/_envproxy.py` 已把两者合并成同一份值，所以项目自己的进程不受影响。

### 修掉一个自相矛盾的统计行

空库实测时发现 CLI 会同时打印「共 1 条」和「本地 0 条」。

根因是两处词项集合不一致：`layers.local_lookup` 用 `terms_of(topic)` 中长度 ≥ 3 的长词构造 FTS match 来计数，而 `search()` 还会把短词（`定价`、`V4`、`芯片`）走 LIKE 兜底 —— 短词命中时 match 表达式为空，计数恒为 0，行却照常返回。中文两字词极多，这不是边角情况。

修法：没有长词 match 时，用实际返回的行数作为下界，而不是报一个错的零。有长词时仍走索引计数，因为那是全库总数而非当页条数。

新增 `tests/test_topic_local_count.py`（3 项），并做了变异测试：撤掉修复后报 `reported 0 hits but returned 1 rows`，恢复后转绿。

### 一次自造事故与它换来的护栏

做上面那个变异测试时用 `Set-Content -Encoding utf8` 还原文件，PowerShell 写入了 UTF-8 BOM。下一次全量跑出现三条 `SyntaxError: invalid non-printable character U+FEFF`，报错指向 `tests/test_b_import_boundary.py`，而实际被改的是 `periscope/topics/layers.py` —— 错误信息完全没有指向真正的问题文件。

按字节剥掉 BOM 后恢复。随后加了一条护栏：`src/`、`periscope/`、`tests/`、`scripts/`、`tools/`、`core/`、`collectors/`、`probes/` 下的 `.py` 不得以 BOM 开头。同样做了变异测试（按字节注入 → 报错，剥离 → 转绿）。

BOM 在任何编辑器里都不可见，却会让 `import` 直接失败，而且报错位置会误导。值得一条常驻检查。

### MCP：从「注册成功」到「协议层能调用」

README 承诺「通过标准 stdio 协议提供 36 个原生工具，供外部智能体驱动」。此前只有三条测试，全是测 `--log-level` 参数转发，没有一条真的跑过协议。

新增 `tests/test_mcp_protocol.py`（3 项），起一个真实子进程，走完 `initialize` → `notifications/initialized` → `tools/list` → `tools/call`：断言 36 个工具都带 description 与 inputSchema（agent 无法描述的工具体等于无法调用）、只读工具经协议返回 MCP 形状的文本而非 traceback、猜错工具名得到可解析的错误而非崩溃。

实测结果：握手返回 `periscope-mcp 1.26.0`，36 个工具齐全，`ps_get_metrics` / `ps_corpus_stats` / `ps_list_claims` / `ps_list_runs` 都能正常响应。

### 发现并补上 5 个未文档化环境变量

探针暴露出一个更值得修的东西：`ps_corpus_stats` 报 67 条，而隔离目录里只有 4 条。查下去不是 bug —— MCP 从 `<periscope>/data/config.json` 旁边解析数据目录，`PERISCOPE_DATA_DIR` 只对 CLI 与话题检索生效。这是两个入口的不同约定，文档里一个字都没说。

继续追，发现根因在护栏本身：检查「代码读取的环境变量是否都有文档」的那条测试只扫 `src/` 和 `scripts/`，**从不扫 `periscope/`** —— 而数据目录开关就住在 `periscope/runtime/paths.py`。

扩到 `periscope/` 后一次报出 5 个未文档化变量：`PERISCOPE_DATA_DIR`、`PERISCOPE_COOKIE_DIR`、`PERISCOPE_BROWSER_PROFILE_DIR`、`PERISCOPE_COLLECT_DIR`、`PERISCOPE_REPORT_DIR`。它们恰好就是「想把数据搬出仓库」时需要的全部开关。

补进 `docs/configuration.md` 的环境变量表，并写明 MCP 与 CLI 在数据目录上的差异（否则用户设了 `PERISCOPE_DATA_DIR` 却发现 `ps_corpus_stats` 没动，只能猜）。

同一条盲点还影响符号守卫：它构造词表时同样漏掉 `periscope/`，于是三个真实存在的变量名被判定为「仓库里不存在的标识符」。一并修好，并各加一条自证 —— 假变量仍然会被抓、真变量通过。

### 真实网络全链路实测

前五轮都用 `--cached-only` 绕开网络，这次真的跑了一遍：

```bash
periscope-topic --topic "固态电池量产" --speed fast
```

19.6 秒返回 **8 条带正文、6 条多家独立报道**的结果，来源去重正确（同一篇被 36氪 / QQ News / 新浪财经 转载时正确标注为「多家独立报道」），正文出处与原始链接分开记录。109 个来源纳入计划、11 个返回资料、33 个未赶上预算，失败与超时的源逐个点名。

退出码 0，尾部提示 `python topic.py --ingest-last`；照做，839 行中入库 830 条。

### 修掉一句与实现相反的注释

上面那次增量入库打印 `clustered: 0` / `duplicate rate: 0.0%`。查库发现 830 行 `cluster_id` **全为 NULL**，而 `ingest.py` 的注释写着「新行自己会被 `add_items` 分配初始 cluster_id」。

核对 `src/corpus/store.py`：`cluster_id` 只在 `recompute_clusters` 里被写，`add_items` 从不碰它。注释与实现相反，而这句注释正是增量路径敢跳过聚簇的理由。

后果不是灾难（下次全量会修好），但确实有影响：未聚簇期间，每一条重复行都会被算成一家「独立来源」，把「多少家支持这个说法」的计数抬高。已按实测改写注释，并新增 `tests/test_corpus.py::test_add_items_leaves_cluster_id_null_until_a_recompute_runs` 钉住真实行为——包括「`recompute_clusters` 之后没有 NULL」这半边。

随后跑了一次全量 `python -m periscope.operations.ingest` 验证承诺不假：**191,411 行更新、181,683 个簇、零 NULL**。注释里那句「下一次全量会修好」是真的。

### 全量入库的范围写进 `--help`

同一次全量跑出 19 万行，因为它读 `collect/`、`shards/` **和仓库根目录**下所有已知分片，而不是只处理本次会话。这个行为合理（重建语料本就该全量），但 `--help` 一个字都没说，用户随手跑一次会拿到意外的数据量。

`--help` 末尾补上范围说明与两条出路（`--only <分片>` 只导一份、`--dry-run` 先看范围），并附实测数字（19 万行 / 约 2 分钟）。

### 记一条关于环境的边界

本轮开头裸跑 `httpx.Client()` 又崩溃了，提示 `Invalid port: ':1]'`——正是第一轮修的那个问题。这不是回归：修复挂在 `src/__init__.py` 与 `periscope/__init__.py` 上，只有导入本项目才生效。裸 httpx 脚本、第三方代码不受保护。

逐入口验证过：主流水线、MCP 服务、Web 面板、话题检索、微信与 Webhook CLI 六个真实入口导入后 httpx 都可用；`probes/` 与 `scripts/` 里没有绕过本项目直接裸用 httpx 的脚本。Python 保证包 `__init__` 先于任何子模块执行，所以从本项目包下起的任何导入都在保护范围内。

### `duplicate rate` 这个标签是错的

上一轮真实运行打印 `duplicate rate: 0.0%`，我当时没深想。这轮用一个受控实验量了一下：构造**五条完全相同的稿件**（同标题、同正文，只有发布者和 URL 不同，即真实的「多家转载」形态），走真实入库路径 —— 结果报告 `duplicate rate: 0.0%`。

因为公式是 `(offered - new) / offered`，它衡量的是「有多少行已经在库里逐字存在」，而不是「有多大比例的内容是重复报道」。每份转载都有独立的 id 和 URL，所以它永远是 0。真正的重复折叠发生在聚类里，那条线一个字都没提。

标签改为 `already stored: N%  (… exact repeats; syndicated copies are counted by clusters, not here)`。加了 `tests/test_ingest_summary.py` 钉住两件事：五份转载入库时这个数字必须是 0%（证明它测的不是转载），以及 `recompute_clusters` 之后必须塌缩成 1 个簇（证明真机制有效）。都做了变异测试。

### 来源统计少报了 65 个源

真实运行打印：

```
来源：109 个纳入计划，11 个返回资料，33 个未赶上预算
```

109 − 11 − 33 = 65 个源去向不明。它们既不是「返回了」也不是「超预算」，而用户面对这句话无法判断是坏了还是本来就空。

状态集合本来是完整的（`ok` / `empty` / `partial` / `failed` / `timeout` / `over_budget` / `skipped`），只是渲染层只显示了其中三项。补齐后同一次查询打印：

```
来源：109 个纳入计划，10 个返回资料，61 个结果为空，5 个失败/超时，33 个未赶上预算
  失败/超时的源：arxiv_ai, openalex, crossref_works, langchain_blog, langchain_changelog
```

**109 = 10 + 61 + 5 + 33**，并且把失败的源点了名——「有源坏了」变成了一条可以追的线索。新增 `tests/test_topic_source_report.py`（4 项）：四个桶必须加回计划总数、失败的源必须被点名、`skipped` 不参与预算算术、三数版本不许回来。

### 记一条 Windows 输出陷阱

用 PowerShell 的 `>` 重定向抓 CLI 输出得到的是 UTF-16LE，看上去像乱码。这不是程序的缺陷：`force_utf8_output()` 调 `sys.stdout.reconfigure(encoding="utf-8")`，本身正确；是 PowerShell 的 `Out-File` 默认用 UTF-16 写文件。用管道或 `cmd /c` 就能拿到 UTF-8。记在这里，免下一次把它误判成编码 bug。

### 缺一个环境变量，agent 被告知「服务器内部错误」

MCP 的 `_err()` 把一切非 `McpError` 的异常压成 `PS_INTERNAL_ERROR`，`details` 留空。而缺 API key 在 `create_ai_client` 里抛的是普通 `ValueError` —— 于是「设一个环境变量」这个一次性配置步骤，被报告成「服务器坏了」。

这对 agent 尤其致命：它没有 traceback 可读，只有这个 JSON。它看到 `PS_INTERNAL_ERROR` 的合理反应是重试或放弃，而正确反应是去设变量。

端到端实测确认了整条链路：`ps_run_pipeline` 抓取成功（4 条 RSS），评分阶段抛 `ValueError`，修复前 agent 看到 `PS_INTERNAL_ERROR` + `details: null`；修复后看到 `PS_MISSING_API_KEY` + `{"hint": "Export the environment variable named by ai.api_key_env…", "fixable_by": "configuration"}`。

分类按**消息**而不是类型判定，并且故意收窄：AI client 里 `ValueError` 有十几种用途（`azure_endpoint_env is required`、`Unsupported AI provider`），一律当配置问题会把真 bug 说成「去设个变量」。测试逐条钉住了这个边界。

过程中还查明一件不是 bug 的事：`ps_score_items` 在构建 AI client 之前先检查 `raw` 阶段产物，所以假 `run_id` 会先命 `PS_STAGE_NOT_FOUND`——它自己走不到缺 key 的路径，`ps_run_pipeline` 才能。

### MCP 错误码：从 7 个有文档到 20 个全覆盖

上一条需要 `PS_MISSING_API_KEY` 这个码存在于文档里，否则 agent 拿到了也查不到含义。补的时候顺手对了一次账：**服务端能产生 20 个 `PS_*` 码，指南里只列了 7 个**。`PS_REPO_NOT_FOUND`、`PS_SECRETS_NOT_FOUND`、`PS_BACKEND_UNAVAILABLE` 这些正是 agent 最可能撞上、也最需要知道怎么办的。

补齐成一张 20 行的表，每行写「含义 + 该怎么办」。加两条护栏：文档里的码必须真实存在；服务端发出的码必须有文档。两个方向都堵上。

### AI 全线失败被报告成「运行成功」

这一轮第一次真正跑通了带 AI 的完整日报流水线（`data/.deepseek_api_key` 会被 `create_ai_client` 回退读取，所以有 key 可用）。用错误的 provider 配置跑，得到的是：

```
Analyzed 41 items with AI
Selected 0 items with profile filters
Periscope completed successfully!     <- 退出码 0
```

而日志里 `AuthenticationError` 出现了 **41 次**，每一条都失败了。这句话对运维是灾难性的：一个看到「completed successfully」的人不会再去翻日志。

根因在**两层各自吞掉异常**：`ContentClassifier.resolve` 捕获认证失败后降级成「用默认 profile，confidence 0」，上一层的分析器根本不知道下游已经挂了；`ContentAnalyzer.analyze_batch` 又对每条 `except Exception` 记一条日志继续，于是「41 条全挂」和「1 条挂了」在结果上完全一样。

修法定义了一个跨两层共用的判定 `_is_fatal_ai_error`：认证 / 权限 / 连接类错误是**服务问题**，不是**条目问题**，两层都要放行。逐条容忍保留给「响应无法解析」这类真正的单条噪声（实测该路径会降级到默认分数并继续，不该中止）。

判定要穿透 tenacity 的包装：`RetryError` 的消息只有一个 future repr，真正的原因在 `__cause__` 里，所以沿 cause 链走。

修完用同一份坏配置重跑：

```
Error: AI analysis aborted at hackernews:story:51012156:
   Client error '401 Unauthorized' for url 'https://apihub.agnes-ai.com/v1/chat/completions'
警告: 本轮已采集并入库的条目不会丢（看 ...corpus.db）；AI 调用全部失败，
   通常是 key 无效、余额不足或模型名不对；检查 ...config.json 里的
   ai.provider / ai.model / ai.api_key_env。
```

退出码 **1**，原因具体到 HTTP 401，且明确告诉用户已采集的数据不会丢。顺带暴露了真实配置问题：配置指向的是 agnes 而手上是 deepseek 的 key。

`tests/test_ai_outage_reporting.py`（11 项）钉住四件事：分类器不得吞认证失败、全挂必须中止、坏响应不中止整批、`RetryError` 的 cause 要被穿透。用假 client 时踩了两次坑——先按 prompt 文案区分分类/分析调用（文案随 profile 变，判错），后改为按调用顺序，都记在测试注释里。

### 照文档复制的 `.env` 看起来「已配置」，其实是占位符

文档第一步就是 `cp .env.example .env`。那份文件里十个 key 全都是**非空**模板值（`xxx`、`sk-xxx`、`sk-ant-xxx`、`re_xxx`、`ghp_xxx`）。任何只判断「字符串非空」的代码都会认为项目已配置完毕，于是让用户一路跑到网络层，拿到 401。

对用户的观感是「我的 key 好像不对」，而事实是「你还没设过 key」。上一轮真实跑出的 401 就是这么来的——不是 key 坏了，是配置指向 agnes 而手上只有 deepseek 的。

修法是在 `_resolve_api_key` 里识别模板值（以 `xxx` / `your_api_key` / `changeme` 等结尾，或 `none` / `todo`），当作「未配置」处理，走既有的可读提示分支。判定不能误伤真 key，所以另有一组真实形态（`sk-proj-…`、`dsk_…`、`ghp_<40 hex>`）断言必须通过。

实测同一份坏配置：

| | 修复前 | 修复后 |
|---|---|---|
| 耗时 | ~2 分钟（40 次 401 重试） | **9 秒** |
| 退出码 | 0（假成功） | **1** |
| 提示 | `401 Unauthorized` | `Missing API key … Set AGNES_API_KEY=your_api_key in .env` |

`tests/test_api_key_placeholders.py`（20 项）里有一条直接拿 `.env.example` 当 fixture：以后那个文件新增任何 `*_API_KEY=zzz` 形态的占位，测试会自动发现它没被识别。变异测试确认：把判定改回 `if api_key:`，端到端那条立刻红。

`.env.example` 顶部也补了两行说明，免得读者以为那些值是能用的。

### Web 面板：第一次用真实浏览器验证渲染

面板的 43 KB `index.html` 此前只有两类检查——API 返回什么、脚本能否通过 `node --check`。**没有一条测试打开过页面**。所以模板丢字段、选择器对不上 id、脚本在首个 `fetch` 之前抛错，全都能通过。

用 Playwright + Chromium 真的跑了一遍，立刻遇到一个「看着像 bug、其实不是」的岔路：着陆页是调查视图，`loadItems()` 已经把 3 条数据渲进 DOM，但 `#items` 与 `.item` 都是 `visible=False`、`box=None`，`body.inner_text()` 只有 307 字符、不含任何条目文字。

差别在于**「在 DOM 里」不等于「用户看得见」**。真正的问题是：点「资料库」之后它显示吗？实测点击后 `#items` 可见、`.item` 可见、正文含「固态电池」、无 console 错误——面板是好的。

这个岔路本身值得固化成测试：`tests/test_web_panel_render.py`（2 项）断言的是**可见性而非存在性**：

- 着陆页 `#items` 必须不可见（否则说明默认视图逻辑变了），导航到 library 后必须可见且正文含种子数据、console 无错误；
- 在搜索框输入并回车后，页面文字与 `/api/search` 的 `count` 一致。

用 `pytest.importorskip` 与 `pytest.skip` 处理浏览器缺失：这是回归守卫，不是面板唯一的保障。

变异测试确认有牙：把 `setView` 里 `$('#workGrid').hidden=!['research','library'].includes(name)` 改成恒 `true`，测试准确报 `the library view is selected but the item list is still hidden`。

过程中还复现了本机的一个环境坑并绕开：Playwright 默认往系统 `%TEMP%` 写 `playwright-artifacts-*`，这台机器上被沙箱拒绝（`EPERM: mkdtemp`）。项目里已有 `periscope/collection/platforms/browser.py::ensure_env`，但它用 `setdefault`，而继承来的 `TEMP` 已经存在、优先级更高——所以要先 `ensure_env()` 再强制覆盖三个变量。

### 调查流程第一次端到端真跑：被 SSRF 拦了，却没人知道

`tests/test_investigation_api.py` 用 `monkeypatch.setattr(web, "stream_crawl", collect)` 替换掉真实采集器，`tests/test_investigation_panel.py` 在浏览器层拦截 API 返回假数据。**真实的「路由 → runner → 采集器 → 存储 → 证据接口」这条链从未完整跑过。**

启动真实服务、经 HTTP 提交一轮调查后，得到的是：

```
[0s] status=partial events=0
...55 秒过去，一动不动...
rounds: 0     语料: 0 条
```

状态在 **0 秒**就变成 `partial`，说明采集器立刻结束了。下钻三层才拿到真相：

| 层 | 看到的东西 |
|---|---|
| `stream_crawl` | `CollectionIncomplete: crawl incomplete` |
| `crawl_async` 的 per-URL report | `blocked` / `Destination resolves to a non-public address: 127.0.0.1` |
| 结论 | SSRF 防护**正确拒绝**了回环地址（我用本地 fixture 当种子，本身不合法） |

所以防护没问题，**问题在报告**：`periscope/investigations/crawl.py` 把引擎算好的 `blocked` 与具体原因，压成了一句话 `"crawl incomplete"`。用户看到 `partial + events=0 + 0 条`，无从知道是被安全策略挡下的、还是源坏了、还是网络不通。

修法是让那句异常带上引擎已经记下的 status 与 error，最多四条并截断。修完同一个用例报：

```
CollectionIncomplete: crawl incomplete: blocked:Destination resolves to a non-public address: 127.0.0.1
```

`tests/test_crawl_failure_reason.py`（2 项）钉住「必须带阶段与原因」和「消息长度有上限」（多 seed 时可能同时被拦，不能无限拼）。变异测试确认：把那句改回笼统版本，测试立刻报 `the reason was discarded again: 'crawl incomplete'`。

顺带纠正一处我自己的误判：先前用 `src.url_security.validate_http_url` 测回环地址，它放行了，我一度以为 SSRF 防护没生效。实际防护在爬取引擎里调的是 `validate_public_http_url`，更严格。两个函数职责不同，不是漏洞。

### 真实多源调查跑通了，但重开调查是空的

上一轮用本地 fixture 种子跑调查，被 SSRF 正确拦下。这一轮不带种子，走真实的 `stream_auto_search`：V2EX + HN + 目录源 + 公网搜索 + 搜索 API 全并发。

结果健康：**50.9 秒内产出 100 个事件、320 条入库**，来源分布合理（google_news 120 / v2ex 57 / twitter 47 / github 32 / hackernews 26 / bilibili 21 / rss 17），`status=partial` 且 error 里逐条写明哪些源为什么没凑齐（`zhihu_search:unsupported_target`、`bili_search:discussion_http_412` 等）。这条链路是好的，上一轮修的原因上报也在生效。

但顺着查下去发现一个真问题：**重开一个已完成的调查，历史是空的**。

面板加载历史只调 `GET /api/investigations/{id}`，而这条路由把轮次直接从 `get_round()` 返回——它只读 `investigation_rounds` 表。实测同一轮：数据库里有 **209 个事件和 175 条证据引用**，而详情载荷里每个轮次既没有 `references` 也没有任何证据。用户点开历史，时间线一片空白。

`references` 是面板接着去 `/api/evidence/{object_id}?version=…` 取快照的唯一线索，没有它连"有没有证据"都无从判断。

修法：`investigation()` 给每个轮次附上 `references`（指向证据版本）和 `event_count`（事件数量摘要）。**不内嵌全部事件**——那会让载荷随采集量增长，而且实时端点 `/api/investigation-rounds/{id}` 已经在分页返回事件。修完同一次请求返回 `references: 175`。

`tests/test_investigation_history_payload.py`（4 项）钉住：引用必须带上、事件只做摘要不内嵌、没有证据时是空列表而非缺失、载荷必须可 JSON 序列化（sqlite Row 漏出去会让路由 500）。变异测试确认：把 `record["references"] = ...` 那行抹掉，测试立刻报 `the round carried no evidence references, so history would be empty`。

写测试时踩了两次小坑，都是项目真实的约定：`finish_round` 的终态词是 `completed` 不是 `complete`；证据版本要经 `EvidenceVersions` 建表，`Corpus` 上并没有现成的版本查询方法。

### 上一轮的判断是错的：前端根本不读 round 上的 references

上一轮给 `investigation()` 的每个轮次加了 `references`，理由是"面板靠它去取证据"。用真实浏览器跑完才发现**这个理由不成立**：前端 `loadInvestigation()` 把每个轮次映射成 `{...round, evidence: new Map()}`，然后 `readRound()` 自己去分页拉 `/api/investigation-rounds/{id}?after=N`，从**事件的** references 构建 `round.evidence`。轮次上那个字段从头到尾没被读过。

于是重点变成真问题：历史加载在浏览器里到底能不能显示证据。答案是可以 —— 3 条资料的标题全部出现，轮次渲染为「本轮已完成 · 3 条资料」，无 console 错误。

上轮那个字段留着不再是无用：它让"这一轮有什么"在没有事件流的情况下也能读，且 `event_count` 给了不拉事件就能知道的规模。但它**不是**历史可见性的关节点，这份说明纠正了当时的归因。

### 一条坏快照曾让整列证据变成 500

第一次浏览器验证时出现 3 个 `500 (Internal Server Error)`，证据标题一条都没渲染出来。追下去是 `get_version()` 里 `json.loads(row[0])` 没有保护：我构造的 fixture 把时间戳写进了 `snapshot_json` 列，解析抛 `JSONDecodeError`，直接穿过路由的 `None` 分支变成 500。

**测试数据写错是我的问题**，但它暴露的健壮性缺口是真的：只要库里有一条快照读不出来（磁盘损坏、旧版本迁移、手工导入），`/api/evidence/{object_id}` 就对**每一条**引用返回 500 —— 面板一次请求整轮的所有引用，于是一条坏数据让整列空白。

修法：解析失败返回 `None` 并记一条 warning，走路由已有的 404 分支。语义也对：这个版本显示不出来，不是服务器坏了。

`tests/test_evidence_snapshot_robustness.py`（7 项）覆盖正常读取、四种损坏形态（时间戳串、半截 JSON、空串、尾部多余字符）、缺失版本、以及「三条引用里坏一条，另外两条照常返回」。变异测试确认：把 `except (json.JSONDecodeError, TypeError)` 换成 `except (KeyError,)`，测试立刻抛 `JSONDecodeError`。

### 研究视图：加载失败时什么都不发生

研究视图此前只被 session 对象的单测覆盖，没人打开过页面。真实浏览器跑下来，正常路径是好的：会话标题、状态行、报告正文、`turns` / `draft` / `pending_requests` 全部渲染，无 console 错误。

坏的是失败路径。`showSession()` 写成 `try{...}finally{...}`，**没有 `catch`**：

```js
}finally{
  if(ticket===sessionRequest){sessionLoading=false;updateResearchControls()}
}
```

于是 `/api/research/{id}` 返回 404 时，Promise 直接 reject 出函数，界面上**什么都不会发生**——文档里还留着上一个会话的内容，而用户看不出这是"加载失败"还是"这个会话就长这样"。同一个文件里 `ask`、`stepRound`、`doImport` 都有 `catch(e){ toast(e.message) }`，只有这一处漏了。

补上 `catch` 并走同一个 `toast`。对一个失效的书签或已被删除的会话，这是唯一的反馈渠道。

`tests/test_research_view_render.py`（2 项）用真实浏览器钉住：会话能到达页面（标题 / 状态行 / 报告非空 / 无 console 错误），以及**未知会话必须弹 toast**。

写这条测试时第一版是错的，值得记下来：最初只断言"标题没被改坏"，做变异测试时把 `catch` 换成静默吞掉，**测试照样通过**——因为静默失败同样不改标题。改成断言 `#toast` 有文本且带 `show` 类之后，变异才会红：`the failed load produced no toast; the user sees nothing and cannot tell a stale bookmark from a working session`。

教训是具体的：断言"某件坏事没发生"远不如断言"该发生的反馈发生了"。

### 核对过但未改动的一处

`subquestions` 在探针里看起来是空的，实际是探针没打印，真实载荷里有 1 条（status `open`），与报告的"0/1 个子问题已回答"一致。没有模型时研究流程正确降级为"缺少模型调用预算或语料证据"，这是设计行为。

### 三端一致性：第一次比较「答案」而不只是「签名」

`tests/test_mcp_parity.py` 比对的是**签名**——每个声明参数都被转发、预览走同一个校验模块。没人比对过三个入口对同一个问题给出的**结果**。排序、limit 语义、count 定义任何一处分歧，那些测试都照样绿。

用同一份 5 条语料、同一个查询 `固态电池`、同样的 limit=3，把 MCP（`PipelineService.corpus_search`）、Web（`/api/search`）、CLI（`periscope-topic --cached-only`）都跑了一遍：

```
MCP: ['固态电池量产进展 0', '…1', '…2']  trust 一致到小数点后 13 位
Web: 完全相同
CLI: 共 3 条（3 条带正文…），[1][2][3] 顺序相同
```

再把边界也压一遍：limit=1、limit 大于语料量、零命中、六条同标题同正文的并列排序 —— **四个场景全部一致**，包括 id 与顺序。README 说的「三端工具链」是站得住的。

`tests/test_three_surface_parity.py`（6 项）把这件事钉住：MCP 与 Web 在 limit 1/3/20 下必须返回相同 id 与相同顺序；CLI 打印的条数必须与 Web 一致；零命中三端都是 0；超量 limit 不补不截不报错。变异测试确认：把 MCP 的结果列表反转，立刻报 `the two surfaces disagree on order at limit 3`。

过程中两处误判，都是调用方式而非产品问题：
- MCP 工具**直接以 Python 调用**时返回 envelope dict，只有经 MCP 协议（FastMCP 包装）才返回 `content` 数组。我先按协议形状解析，json 直接报空。
- `PipelineService.corpus_search` 是**同步方法**，套上 `asyncio.run` 会得到 `a coroutine was expected, got {...}`。

还有一处看着像分歧、查证后不是：CLI 报「0 条带正文」而 MCP/Web 有内容。原因是 CLI 的「带正文」阈值是 400 字，我给的测试文档只有 300 字。**统计口径不同，不是数据不同。**

### 日报产物第一次逐字检查：源文本注入

日报会投递到邮件、飞书、钉钉、Slack、Discord 和面板，内容来自任意公开网页。标题与正文里的 Markdown 或 HTML 在接收端会被渲染 —— 没人检查过最终产物长什么样。

用七种恶意输入跑真实渲染：

| 输入 | 输出 |
|---|---|
| `![x](javascript:alert(1))` | `\!\[x\]\(javascript:alert\(1\)\)` |
| `<img src=x onerror="alert(1)">` | `&lt;img src=x onerror=&quot;alert\"` |
| `title \| with \| pipes` | `title \| with \| pipes` |
| 正文里 `\n\n> injected` | 换行与 `>` 均被转义，不成块 |

**转义是正确的**，而且是两层：`ContentItem` 在模型层就拒绝非 http(s) URL（`javascript:` 连构造都不行），渲染层再做 HTML 实体 + Markdown 特殊字符 + 块起始字符转义。

`tests/test_summary_escaping.py`（10 项）钉住四件事：没有存活的 `javascript:` 链接目标、原始 HTML 被实体化而非丢弃、换行开不出新块（引用/标题/列表/编号四种）、特殊字符被转义。另有一条自证：渲染结果必须是 Markdown 而不是 `DailySummaryView(` 的 repr —— 见下。

写这条测试时踩了三个坑，都是「测到了假东西」：
1. 先调 `build_view()` 并扫描返回值的 `repr`，七种载荷「全部命中」——**repr 本来就显示原始文本**，这不是注入。
2. 改调 `generate_summary()` 却忘了 `await`，于是所有断言都在一个 coroutine 的 repr 上空转，**全部通过**。
3. 直到加上「结果必须是 Markdown、不含 `DailySummaryView(`」这条自证，才确认测的是真产物。

变异测试确认有牙：把 `_escape_markdown` 改成 `return str(value)`，立刻报 `a javascript: URL survived into a Markdown link target` 与 `a raw <img> tag reached the document`。

### Webhook 投递会把日报截短，然后什么都不说

文档教的模板是 `#{summary?limit=3000&split=---}`。实测一份 3,835 字符的日报：`_truncate` 按 `---` 段落边界保留 31 段、**丢掉 9 段**，而消息里没有一个字说明它不完整。

读者没有任何理由去别处找剩下的内容——一份悄悄少了四分之一条目的日报，比一份明确说「只发了这些」的短日报更糟。这和前面几轮那些「系统知道真相但不说」的问题同源。

修法是 `_truncate` 接受一个 `notice` 参数，丢弃段时追加说明（含丢弃数量），`_render` 传入默认文案。三处约束都写进了实现：

1. 提示不能把消息顶出 `limit`，否则**恰好在这条限制存在意义的长消息上**投递失败；
2. 提示不能挤掉正文；
3. 两者放不下时，正文优先。

第 2、3 条不是设计出来的，是**被既有的两条测试逼出来的**：`test_key_with_limit_and_split` 用 `limit=5` 截 `aaa---bbb`，我第一版按「先扣掉提示长度」处理，结果正文被清空、只剩一句道歉。既有测试抓住了它。

`tests/test_webhook_truncation.py`（8 项）覆盖：无丢弃时不加提示、提示写明丢弃段数、结果始终 ≤ limit、极小 limit 不崩、自定义文案、截断不切断段落、无 limit 时原样输出、缺值时保留占位符。变异测试确认：把 notice 改回空串，立刻报 `the payload was silently truncated`。

顺带纠正两处我自己的误判：
- 先以为「截断会切断 Markdown 链接」，实测 `split=---` 按段落边界切，从不切进链接内部。
- 又以为「示例配置没配 limit，所以 `_truncate` 不会被调用」，查文档才发现推荐模板就是 `limit=3000&split=---`。

### Perplexity 式问答：`periscope-ask`

目标能力落地为一条命令：

```bash
periscope-ask "2027考研"
```

实测输出（本地语料，Comate 生成）：

```
问题：2027考研

  2027年全国硕士研究生招生考试初试已于2026年12月19日至20日举行[3][7]。网上报名时间为
  2026年10月15日至10月24日，预报名为10月9日至10月12日[3][7]。统计显示报名人数为347万
  [2][4][6][8]，较2026年增加约4万人[1][5]。不过也有分析指出，2027年起网上报名由两次分段
  确认简化为一次完成，报名口径发生变化，考虑这一因素后实际增量几乎可以忽略[5]…

  来源：
  [1] 研后规划…  news.sdust.edu.cn · 2026-12-22
  [3] 2027年研考时间，定了！  jiaotiju.ahsz.gov.cn · 2026-09-25
```

具备的特征：顶部直答、行内 `[n]`、末尾来源（标题/域名/日期/链接）、**主动指出口径变化使反弹被高估**、明确说明哪些信息证据未覆盖。

### 三处保护性设计

1. **编造的引用编号会被剥除**，并在文末注明「模型引用了不存在的编号 X，已移除」；
2. **编号重排到 1..k**。模型看到的是按排名编号的证据，跳过一些就会输出 `[1][2][3][5][6][7]`，而来源清单若跟着留洞，读起来像「漏了四条」——那是反的。正文与清单一起重排，两者永远一致；
3. **没有可用正文就不作答**，返回 `evidence_insufficient` 而不是用标题拼一句话。

### 一次架构红线，被测试当场拦下

第一版把 `--answer` 加在 `periscope/cli/topic.py` 里，直接 `import src.ai.client`。三条测试立刻红：

```
topic.py imports A: [(101, 'src.ai.client'), (105, 'src.storage.manager')]
```

`periscope/` 是采集层，必须能脱离产品层使用；边界由 `tests/test_b_import_boundary.py` 守着，方向只能是 `src -> periscope`。

改为在 `src/` 侧实现：`src/ask.py` 做入口适配，`src/ai/answering.py` 放提示词与引用卫生，检索复用 `periscope.topics.service`。反向再检查一遍——`periscope/` 里没有新增任何 `src` 依赖。

`src/ask.py` 因此成为第四个被允许的入口适配器（与 web / mcp / file_utils 同类），测试注释里写明了理由。

### 顺带修掉的两处

- 一个仅限该提供方的会话环境变量被代码读取却没有文档，环境变量护栏抓到，已补进配置指南（随提供方移除，两者现已同时退场）。
- 一条脚本数量护栏把数字写死成 7。新增 `periscope-ask` 后它红了——但那是在数数量，不是在验入口。改成「表被读到且含 `periscope`」，每个脚本本就由参数化用例逐个执行 `--help`。

`tests/test_topic_answering.py`（15 项）覆盖引用剥除、编号重排、空证据、空回复、来源渲染，以及「答案引用了什么，清单就列什么」。变异测试确认：去掉重排，`test_a_gap_in_the_model_citations_is_closed_in_the_list` 立刻红。

### 模型会编造「证据存在分歧」

联网实测时，三份口径完全一致的材料（都写 10 月 15 日开始报名），答案里却出现了：

> 证据对确认环节的表述并不一致

这句话在任何答案里都是最有价值的一行——**当来源真的冲突时**。而在来源一致时，它同样是最有害的一行：读者无法分辨自己处于哪种情况，只能去逐条核对，等于把核查成本转嫁给了读者。

原提示词只写了「证据冲突时明确说明」，没有禁止「不冲突时编造冲突」。补上第 4 条：

```
只有证据之间真的给出不同说法时才指出冲突，并且要说明具体是哪一条和哪一条不同。
证据相互一致时，不得使用"表述不一致""存在分歧""说法矛盾""口径不一"这类措辞——
编造冲突比漏掉冲突危害更大。
```

同时补第 5 条：证据没提到的内容直接说「证据未涉及」，不许用常识补全。

### 代码侧不删句子，只做标记

提示词不是保证。`answering.py` 里加了 `CONFLICT_MARKERS`（10 个措辞），命中时在 `reason` 里追加一句「答案声称证据存在矛盾（…），请对照下方来源核实」。

**没有选择自动删除那句话**：来源真冲突时它是对的，删掉就把最有价值的信息抹掉了。这个函数分不清两种情况，读者能。

修完重跑同一问题：`conflict phrases: none`，答案 247 字、5 条引用，全部可核对。

`tests/test_answer_no_invented_conflict.py`（15 项）覆盖：提示词必须含禁令、必须允许真冲突并要求具体到条、10 个措辞逐个断言被标记且不被删除、无冲突时不误报、提示词确实送达模型。变异测试确认：把检测改成 `conflicts = []`，10 条参数化用例立刻红。

### 整句中文问题查不到任何东西

`--cached-only` 连续两次失败，第一次报 `本地 0 条`，追下去是检索层的两个独立问题。

**问题一：整段中文被当成一个词。** 实测同一份 8 条语料：

```
'2027考研报名时间'  ->  terms ['2027', '考研报名时间']  ->  0 条
'2027考研'        ->  terms ['2027', '考研']          ->  8 条
'报名时间'         ->  terms ['报名时间']              ->  6 条
```

语料里没有「考研报名时间」这九个字连写的句子，所以 AND 匹配全落空。数据一直在，是查询方式把它挡在外面。

第一个尝试是**把子串加进词表**——失败，而且显然会失败：`build_match` 用 AND 连接，加词只会让条件更严，实测仍然是 0。这个改动已完整回退。

正确做法是在 `search()` 内部加**两级回退**：精确词无命中时，把最长那个词拆成 3 字与 2 字滑窗，用 **OR**（不是 AND）再查一次，命中就采用并记一条说明。原有的「多词无交集改用最长词」回退正好在它前面，两段串起来。

**问题二：计数与检索口径不一致。** `local_lookup` 的命中数走自己的 FTS COUNT，不知道 `search()` 里发生了回退，于是又出现「共 7 条 … 本地 0 条」——这个矛盾在第 4 轮为短词路径修过一次，现在长词路径以新形态复发。补一条：FTS 计数为 0 但手里有行时，以行数为下限。

修完：`2027考研报名时间` 从 0 条变 7 条，`--cached-only` 端到端返回 `本地 7 条`、4 条引用、352 字答案、退出码 0。

`tests/test_local_substring_fallback.py`（5 项）覆盖整句命中、短查询不误触回退、滑窗长度与去重、计数与行数一致。变异测试确认：把回退改成 `if False`，两条立刻红。

### 三处我自己造成的问题

1. **测试污染全局状态**：fixture 直接赋值 `corpus_search.CORPUS`，用完不恢复，导致整个 `test_retrieval_quality.py` 报「unable to open database file」。改用 `monkeypatch.setattr`，它负责还原。
2. **文档守卫抓到两次**：先在 `src/ask.py` 的 docstring 里写了另一个命令的选项名，守卫把它们算给了 `periscope-ask`；改写后又用了「双横线 token」这个字面说法，守卫同样当成真实标志。两次都改措辞，没动守卫——它是对的。
3. **`ingest --only` 与 run 记录格式不符**：`operations.ingest` 期望行数组，run 记录是带 `rows` 字段的信封，遍历时拿到的是 `'version'`、`'topic'` 这些字符串键，报 `AttributeError: 'str' object has no attribute 'get'`。改用 `periscope.topics.persistence.ingest_run`，它就是为 run 记录写的。

### Comate 流式

`stream_complete` 已实现并实测：118 chunk、`text/event-stream`、`[DONE]` 正常。但**收益很小**——首 token 2.83 秒、全文 2.98 秒，模型先花 2.8 秒推理再一次性吐出。已接入 `periscope-ask`（`--no-stream` 可关），价值在于慢调用不再像卡死。

### 额度耗尽时，网关的错误通知被当成了答案

多领域验证（固态电池、人形机器人）时，两次运行都返回 `unverified`、125 字、0 引用。打开正文一看：

> 您的额度或权益不可用，可联系管理员确认<comate-provider-notice deny_reason="PERSONAL_CREDITS_EXCEEDED">

**网关在额度耗尽时返回 HTTP 200，`content` 是一段服务通知。** 管道把它当成完整回答，剥不出引用就标 `unverified`，用户看到的是一句客服话术冒充模型输出。

修法：`_provider_error()` 检测三个标记（`comate-provider-notice`、`deny_reason=`、`额度或权益不可用`），`complete()` 在返回前检查，`stream_complete()` 在每个增量上检查——流式版本会在通知开头就中止，而不是把服务话术当成内容 yield 给已经打印出来的读者。

（当时补了 3 项测试固定这一行为；该提供方后来整体移除）：检测器命中通知、放过正常答案、容忍跨 chunk 的部分内容；`complete` 与 `stream` 收到通知都抛出统一的不可用异常（提示额度或权限不可用）并说明「本次调用未消耗在模型上」。

实测确认：月额度 33330/2000，剩余 0。Comate 本月无法再生成，等下月重置——但管道本身在额度耗尽时的行为现在是正确的：明确报「额度不可用」，而不是编造一个引用空白的假答案。

---

## 已合入 main（2026-10-01）

```
!3 文档  → 7379a77     !4 P0 → 0c35e7a
!7 P2    → ff5c8b8     !8 P1 → b9cf338   ← 当时的 main 头
```

合完后在本地 fast-forward 到 `main` 跑的全量是 **994 passed、exit=0**。

**#5 与 #6 不是被合并的，是被取代的**：两者的 base 是当初堆叠分支用的旧分支，而平台的 PR 更新接口改 base 两次调用都未生效（回读 base 分支名仍是旧分支）；照原 base 合只会把内容落到已经进过 `main` 的分支头上。所以用**完全相同的 head** 新建 base 直接写 `main` 的 !7 / !8 合入，#5 / #6 各留一条说明评论后关闭。下面各节的条目仍按 **#3 / #4 / #5 / #6** 编号 —— 它们是当初的审阅单位，内容一字未改，只是换了个合入通道。

条目里**不写提交数** —— 它每推一次就变，要数就用 `git log --oneline 8be37ed..HEAD`；下面的 collected 数字是全量 `uv run pytest` 的结果。

### #4 · P0：分层从字符串约定改为类型化字段

**新增**
- `Section`（`tier` / `provenance` / `asserted` / `confidence` / `locator`）与 `ContentItem.{locator, time_basis, sections, citation_url, rebuild_content}`。归一化在 `model_validator(mode="after")` 里做完，所以 `published_at` 构造后永不为 `None`，`items.url` / `published_at` 的 `NOT NULL` 与 `idx_items_published` 都不动。
- corpus **schema v3**：`locator` / `time_basis` / `sections_json` 三列 + 老库幂等回填，回填出的层级标 `provenance="legacy_marker"`。
- `SOURCE_SPECS`（纯元数据）派生 `SOURCE_REGISTRY`，`src/sources/registry.py` 持有 `key → 工厂`；`fetch_all_sources` 的 14 段硬编码 `if` 换成遍历注册表。加一个源的手工同步点 **5 → 2**。
- `src/scrapers/throttle.py`（per-host 令牌桶 + 抖动 + 429 重试一次，clock/sleeper/rng 可注入）、`src/scrapers/auth.py`（env token 与 cookie 文件，含"哪条 cookie 过期了"的点名与失效重读一次）。
- 6 个 emitter（HN / Reddit / Twitter / Discourse / V2EX / Bilibili）全部改为**声明**层级；`src/scrapers/` 里禁止再出现分层标记字面量，由 `tests/test_tier_guard.py` 钉住。
- `processing/content.split_item_content()`：日报链路与取证链路对同一条目切出同样的层。

**修复**
- **现役 bug，不是预防性重构**：仓库里有两套互不相交的分层词表，HN / Reddit / Twitter 的评论在 claim 链路整段被当作作者亲写 → 进 `claimable` → `claim_fts` → 声明蒸馏 → 抬高 `independent_sources`；HN 链接帖最坏（`content` 100% 是评论）。守护测试先在 `main` 上跑红，失败输出留在 commit `20d7ff2`。
- `Retry-After` 按 RFC 9110 可以是 HTTP-date，原先 `int(headers["Retry-After"])` 会抛 `ValueError`，把限速升级成抓取失败。
- `reddit.py` / `telegram.py` 两处重复的 429 处理合并为一个 throttle；三处 `httpx.AsyncClient` 的 `follow_redirects` 不一致统一为 `True`。
- 给只带 `content` 的推文追加回复时，作者本人的正文会失去可 claim 性 —— `append_discussion_sections` 现在把既有内容收编成 `legacy_marker` 的 primary 段（测试逼出来的真 bug）。

**数据**：`uv run pytest` collected **697 → 817**；`scripts/eval_retrieval.py` 重跑后消融表与 `docs/evaluation.md` 逐格一致。

### #5 · P2：调研文档成为带 revision 的草稿工件

**新增**
- 顶层动词 `AskUser | Rescope | Deepen | Finalize`（`src/research/moves.py`）与 `MoveContext` 快照。**`ask` 只在有模型时才可能被选中**：无 LLM 的回退只产出 `deepen` / `finalize`，联系不到模型的会话仍会终止而不是连环追问。
- `src/research/drafts.py`：`research_drafts`（`revision`、`origin`、每节 `locked`/`hash`/`stale`）与 `research_requests`（`open`/`answered`/`skipped`）。上游证据变了而该节被用户改过 → **只标 `stale`，不覆盖**；被删分支的章节也带 `stale` 留下。
- `ResearchSession.step()` 返回 `TurnResult`（`revision` / `changed_sections` / `new_evidence` / `verdict_changes` / `pending_request`），只重算被点名的分支；`followup()` 保留为宏，MCP / Web 调用方一字未改。
- 会话状态新增 `planning` / `awaiting_user`，turn 角色新增 `assistant_question`。
- 入口：MCP `hz_research_step` / `_draft` / `_edit` / `_answer`；Web `POST /step`、`GET /draft`、`PATCH /draft/sections/{id}`、`POST /requests/{id}`；面板从"转圈等整报告"改成轮次时间线 + 可编辑章节 + 待回答卡片。

**修复**
- 只讲 `revise` 的老 planner 会静默丢掉用户的范围改动 → `decide_move` 把它的 delta 翻译成 `Rescope`。
- 多轮循环对老 planner 必须只跑一轮（否则每轮重复拓同一批分支并多写 report turn）。

**数据**：collected **817 → 836**；局部重算 2 次调用 vs 全树 5 次（4 分支）；spec §10 的 P2 三条全绿。

### #6 · P1 + 后续（含文档与护栏）

**新增**
- `src/corpus/trust.py`：可拆解的条目信任分 `σ(bias + w·(源先验, 作者等级, 交叉支持, 可核验实体, 新鲜度, 来源方式) − w·模板度)`，**特征与分数一起落库**（`items.trust` / `items.trust_features_json`，**schema v4** 同时补 `publisher`）。
- 独立性口径重定义：先按簇折叠重复内容，再数不同 `(source_type, publisher)`；**解析不出发布者的条目不投票**。声明级聚合 `T = 1 − Π(1 − trust_i·d_i)`（noisy-OR，同族第二个发布者折半）—— 求和没有上界，够多低质源能把任何结论刷成 supported。
- 两道门：分诊门 `analysis.triage_min_trust`（**默认 0 = 关闭**，避免"一篇独立硬稿单独构成 supported"之外还没校准时就误杀）与判定门 `trust.classify`（要求跨族宽度，或同族 ≥3 个发布者且族先验 ≥0.40）。
- `claim_contradictions` 表：`contested` 记下是哪两条声明、靠哪些条目冲突，且矛盾是**判定输入**（已 graded 的声明立刻转 `contested`）。
- 报告不再藏"没走到评级"的声明：`⏳ 未评级（低于分诊门）` / `🔍 证据不足` / `🏷️ 无可核验发布者` / `❌ 可信度不足（T=…）`。
- 消融档位开关 `--tiering=sections|marker`（写入时决定 `claimable` 怎么算，档位记进 `data/eval/results.json`）。
- `scripts/eval_multiturn.py`：spec §5.5 里**不需要人评**的那组系统客观量（调用数比值、轮次到定稿、灌水曲线）。
- `src/corpus/ingest.py` + `scripts/import_corpus.py` + `hz_corpus_import` + `POST /api/import`：§6.1 的降级通路 —— 取不到的源由**用户导出、按声明层级入库**，新增来源方式 `manual_export`（折扣 0.85）。样例负载 `data/export.example.json` 由测试直接解析。
- **导入通路补上面板那一段**：`POST /api/import` 早就存在，但面板里**没有任何地方用到它** —— 而会去导出小红书 / 贴吧内容的人是用户，不是维护者，所以这个缺失正好落在最不该缺的入口上。面板新增「导入你导出的内容」一节：贴 JSON 或选文件 → **只校验** → **入库**，逐条报「第几条为什么不收」，入库后刷新证据列表与统计。同时把预览的语义修正为**与写入同一段校验**（`prepare_import` / `preview_payload`）：CLI 原先的 `--dry-run` 用严格解析器，会把「30 条里 1 个错字」报成整体失败，而真导入会收 29 条 —— 预览与结果不一致的预览比没有预览更坏。面板的 `<script>` 现在过 `node --check`，并且有一条测试把界面读取的字段与端点**实际返回**的字段对比 —— 这两处都是本轮为「UI 只能靠人点」找的替代证据；**浏览器里长什么样仍未验证**（会话浏览器没有可见 surface）。
- **三个入口又齐了一次**（`tests/test_mcp_parity.py`，3 条）：上一条提交给 CLI 与面板加了预览，**`hz_corpus_import` 被落下了** —— §6.1 那句"三个入口"再次变成半真。现在 MCP 工具与 service 都有 `dry_run`，MCP 指南的工具表与导入一节写明；并加了一条**结构性**对称检查：三个入口都能预览、都必须把校验交回 `src/corpus/ingest.py`（不许在别处再实现一遍逐条判断），而 `tiering` **只在 MCP 与 CLI 暴露、面板故意不给** —— `marker` 是复现消融档位的开关，放在用户上传证据的地方等于邀请他用更弱的分层规则入库。**这条护栏的第一版不咬人**：它拿整个函数体做字符串匹配，所以我把参数删掉之后 docstring 里的 `dry_run` 仍然让它通过 —— 是我自己写的"证明它会红"那步当场揭穿的，现在改成只读**签名**。
- **命令行标志也进了同一类检查**（`test_every_documented_command_flag_exists`）：从 README、各指南、CONTRIBUTING/SECURITY 与 CHANGELOG 的**代码片段与代码块**里抽出「我们的命令 + 它后面的 `--flag`」，逐个对回真正的 argparse。覆盖 **13 个目标**（6 个 `periscope-*` 入口、compose 服务 `periscope-collect`、以及 5 个 `scripts/*.py`）与 **23 个标志位出现**，标志层面**全对 —— 这条没抓到假命令，它是预防性的**；但它顺手暴露了一个真缺口：`scripts/spike_sources.py` 在全部文档里**只被提过一次，且没有一条可复制的命令**（README 写"一条命令即可跑"却没把命令写出来），而这个探针正是 S1 / P3 那条链的开关。已给 README 与 CONTRIBUTING 补上 `--source/--kw/--url/--online` 的真实用法，并加一条 `test_the_reachability_probe_is_documented_as_a_runnable_command`（**对着改动前的 README 量过：1 处提及、0 条可跑示例 → 它会红**）。
  过程中三次假警报比结论更值得记：① `--data-dir` / `--config` 不在 `src/main.py` 而在共享的 `src/_cli.py` —— 只 grep 入口文件就会把真文档误判成造假；② `--rm` / `--entrypoint` 属于 docker，且 `docker compose run --rm --entrypoint uv periscope-collect run periscope-wechat test --lang zh` 这种**一行两个命令**的写法会把后一个命令的标志错记到前一个头上 —— 现在按「到下一个命令为止」分段归属，docker/uv 自己的标志单列一份带理由的排除表；③ 最初连散文一起扫，于是 CHANGELOG 里讨论 `--flag` 的那句话本身就成了"文档承诺了一个不存在的标志" —— 现在只扫代码片段与代码块。正则也放宽到认 `"--flag"` 字面量，因为 argparse 常见 `"-d", "--data-dir"` 这种短选项在前的写法。
- **§9.13 承诺的那对"一致性守护测试"当时并不存在**：接缝自查里写的是"守护测试要覆盖两侧（claim 侧与日报侧）对同一条 Reddit 条目的一致性"，实际只有各侧自己的测试 —— 两侧各自全绿、却可以再次的互不同意（那正是 P0 起因：日报认英文标记、claim 认五个中文标记）。新增 `test_daily_path_and_forensic_path_cut_the_same_layers`（同一条目：`split_item_content(...).main == claimable_of(item, "sections")`；回帖既不进两侧、也仍作为线索留在 `comments`）与 `test_comment_only_item_is_empty_for_both_consumers`（HN 链接帖两侧都为空）。断言是等式而非"含不含某词"，所以两侧真的分叉时会立刻红。
- **§11 的"明确不做"从散文变成断言**（`tests/test_spec_exclusions.py`，7 条）：逐条实测后确认今天四条机械排除**都成立** —— 无 SSE/WebSocket/流式路由；无验证码打码与请求签名逆向（`blocked_captcha` 是**判定**不是打码，所以模式刻意写窄，不误伤检测代码）；`src/scrapers/` 与 `src/sources/` 下没有任何贴吧/小红书抓取模块；语义检索需要 `semantic` 与 `embedding_model` **两个**条件同时成立才开，而后者默认是空串。另把两处"有意不做"的变更也钉住：`items.url` / `published_at` 仍是 `NOT NULL`（排序与引用整条路都靠它），以及**严格度分裂本身** —— `Section`/`ContentItem` 是 `extra="forbid"`、四个证据块故意不是（收紧会让带杂键的现有配置直接加载失败），文档那句话也要求存在。**为什么值得钉**：这类边界最容易被"好心"的改动破掉（加个流式让面板更好看、加个打码依赖把源接进来），而每一次都会把这个项目变成另一个项目，且现有测试一个都不会红。自检也写了：把禁止项喂给模式，必须匹配得到。
- **第 7 条守的是"多账号池"这条排除里唯一能钉的部分 —— 那份指南，不是代码**。写断言前先全仓搜了一遍"池"，结果和 §11 的散文相反：**上游 `src/scrapers/twitter_playwright.py` 本身就带池实现**（`cookie_dir` 按 `cookie_file_pattern` 通配取多个 cookie 文件、每文件开一个浏览器上下文、失败账号下一轮换 cookie 重试、每个上下文的 UA 版本号按序号递增；`models.py:356-357` 的默认值就是通配模式）。所以"代码里没有池"这句**不能**断言——树里就有，本 fork 排除的是**新增**这类能力。可钉的是文档：`docs/twitter-cookies.md` 原第 4 节标题写着"多账号轮询（防封策略）……大幅提升稳定性"、第 6 节写着"建议使用**小号/备用号**"，与 `SECURITY.md` 和本仓库的采集边界正面相反（第 4 节已改成"代码会做什么 / 本 fork 允许什么"两段，本轮把第 6 节那句也改掉、第 7 节的"增加 cookie 数量"已在上一轮处理）。断言两头都钉：**卖池短语**（防封 / 多账号轮询 / 大幅提升稳定性 / 建议使用）不得回来，**边界句**（"一个账号，你自己的账号"、"本 fork 的采集边界"）必须在；并留一段旧文案证明这四个短语确实会命中。**这轮的教训记下来**：一条"我们不做 X"的散文，要先看代码里有没有 X 再决定钉什么 —— 不然断言会写成一句假话，或者更糟：把继承来的实现当成自己的 bug 删掉。
- **一次需求可追溯性回查（spec §3–§7 → 代码 → 测试）**：把设计各节里反引号点到的机制名全量扫出来比对（301 个 token，其中 **281 个真存在于代码里**），再查哪些从没在 `tests/` 出现过（36 个）。**这 36 个绝大多数不是缺陷**：`COALESCE` / `DISTINCT` / `REAL` 是 SQL 关键字，`HttpUrl` / `Literal` 是类型，`research_drafts` 这类表名是通过 store API 间接测的 —— 所以"名字没出现"不等于"行为没测"，这句必须写在结论前面，不然这条统计就是又一次扫描器过度解读。逐条查证后确认**真的没被钉住只有一处**：`analysis.triage_min_trust` 从配置到 `ClaimAnalyzer` 的那一跳（store 层的门槛行为在 `tests/test_trust_p1.py` 有测，但**如果在调用点把它写死成 0.0，所有文档仍然全对、而分诊门已经死了**）。新增 `test_triage_floor_reaches_the_analyzer_that_picks_claims` 同时钉住两件事：默认值确实是 `0.0`（= 文档里那句"门关闭"），以及它每次构造分析器时都重新读配置（顺带证实 `_get_claim_analyzer()` 不缓存）。另外两个"看起来没人测"的 `reset_budget()` 与 `invalidate_after()` 经查**都有调用点也都有行为覆盖**（前者在两处轮次入口、后者由 `test_mcp_run_store.py` 覆盖），所以没有为凑数补测试。
- **MCP 工具转发检查**（`tests/test_mcp_parity.py` 新增 2 条）：27 个 `hz_*` 工具的每一处**参数**都必须真的到达 service 调用。这是**由怀疑找出来的，不是由失败**：上一条修的就是"工具接了参数却没往下传"这种静默空转，写完后没有任何东西会阻止它再发生一次。检查区分三种情形（关键字转发、位置转发、漏传）—— `hz_get_run_meta` 用的是位置转发（`service.get_run_meta(run_id)`，也是唯一手写内联 metrics 的包装器），所以只查关键字会误报；我第一次扫描正是这样把它报成了缺陷，读代码后确认是我的检查错。**自检用例把三种写法都当fixture测过**，所以这条不会只会通过。另两条同轮的部署/资产面检查（compose 服务名、`profiles/` 名册）**结论是没有缺陷**，两次可疑命中经查证都是我的扫描器错，已记在上一条里。
- 新增一条**会咬人的路由可达性护栏**（`tests/test_web_panel.py`）：拿服务真实注册的路由表逐条问"面板里有没有代码调它"，只有两条能豁免（`/api/docs` 是 FastAPI 自带的 Swagger 页；`/api/collect/status` 与 `/api/stats` 是同一份状态，留给 API 客户端），而且豁免必须**写出理由**且"面板确实没调它"，否则免单独自变成藏东西的地方。**这条护栏是对着 git 验过的，不是嘴上说的**：拿改动前的 `index.html`（`1cd1deb`）跑，它精确报出 `/api/import` 一条；拿现在的 HEAD 跑，报 0 条。匹配故意宽松 —— 路径的每个字面片段都要在脚本里出现，因为 `${id}` 模板串让精确匹配做不到（除非去解析 JS）；它可能被巧合的字符串骗过去，这句也写在测试注释里而不是藏起来。
- `src/sources/reachability.py` + `scripts/spike_sources.py`：可达性判别做成六种判定的纯函数（`pass` / `list_only` / `blocked_captcha` / `signed_required` / `blocked_auth` / `error`），**不加 `--online` 不发任何请求**；§14.2 的手工结论现在是断言。
- **P3 的前置不变式**（不必等 S1 通过就能立）：`Section` 的校验器把 `provenance="vlm"` 的块强制 `asserted=False`，于是"VLM 画面描述只能当线索、不得进声明抽取"（spec §7）成为类型规则而不是各 scraper 要记得写的参数；`provenance="ocr"` 保留 `asserted`，只按 `confidence` 打折 —— 图上写的字往往就是作者本人的主张。
- `tests/test_docs_match_code.py`：把文档里的可检查断言钉住（配置字段与默认值、MCP 工具名与数量、README 计数、已删标记不得被教成机制）。
- `docs/architecture.md`：spec §8 图表清单里的**结构性图**（1 广源→可用证据的通路、2 研究会话状态机、3 一轮交互时序），每张图下面写清代码落点，时序图上的调用数是 `scripts/eval_multiturn.py` 的实测值而非估计。附一张 corpus.db 的表清单（12 张普通表 + 2 张 FTS5 虚表，并说明 `items_fts` 含社区层而 `claim_fts` 只含作者层 —— 分层就靠这个差别生效）。**本机没有可用的 mermaid CLI，渲染效果未被验证**，被验证的是内容与代码一致；这一点写在文档里而不是含糊过去。
- `scripts/render_eval_charts.py`：把 §8 的 6、7 号数据图画出来（`docs/assets/flood-independence.svg` 与 `docs/assets/recompute-cost.svg`，嵌在 `docs/evaluation.md` 的对应小节）。**只用标准库** —— `pyproject.toml` / `uv.lock` 里没有 matplotlib / plotly，加绘图依赖是维护者的决定，不是我写文档时能顺手做的。输出是**提交进仓库的字节**，所以 `--check` 与 `tests/test_eval_charts.py` 要求：从 `data/eval/multiturn_results.json` 重渲染必须逐字节相同，画出来的每个数字必须来自那份 JSON，几何必须落在画布与绘图框内。图上的说明句（"旧口径自 2 条转发起就够进判级门"、比值序列、"没有延迟轴"）也是从数据算出来的，不是手写在 SVG 里的。
  4、5 号**仍然没有图**：它们要 50–100 条人评声明标注，数据为零 —— 画一张空图比不画更坏。
- 贡献者侧：`CONTRIBUTING.md` 的「先读」从三份变四份（`docs/architecture.md` 排第一），并加第 9 条硬约束 —— 改动 `Session.status` / `Move` 动词 / corpus 表 / 可达性判定 / 加宽阶梯 / 源族数量就得同步那张图，且**这条规则的预期是它会红**：这些名字都还在动，红了就画图，别删断言。

**修复**
- **标注工具并不能产出阈值，这条修了**：`roc_thresholds()` 一直有（也有单元测试），但 `scripts/eval_claims.py --score` **从没调用它**，而 `--export` 生成的标注表里**根本没有 `c.trust` 这一列** —— θ 是按 `T(claim)` 定义的，也就是说即便你今天标完 100 条，跑 `--score` 只会得到一致率与 macro-F1，阈值仍然是手工先验。文档当时写的是"工具已就位，缺的是标注本身"，这句**夸大了**。现在：导出的每行带 `machine_trust`（并说明它是被测对象、别改），`--score` 会用 `roc_thresholds()` 给出 `thresholds_suggested`（附在打印与 `claims_results.json` 里），带 T 值的标注不足两个类别时**明写"跳过"而不是编一个数**。新增 `tests/test_eval_claims_calibration.py`（4 条）覆盖整条路径。顺带把三个口径写进 `docs/evaluation.md`：建议≠生效值；**macro-F1 固定按三个标签取平均**（标注里没有 `contested` 时，完美一致也只有 0.667 —— 这条有断言钉住）；这张表不是盲标，一致率因此偏乐观。
- **部署面与资产面的两项检查：结论是"没找到缺陷"，但过程值得记**（`tests/test_docs_match_code.py` 新增 2 条护栏）。① `docker-compose.yml` 只有 `periscope-web` / `periscope-collect` 两个服务，文档里 5 条 `docker compose …` 命令引用的正是这两个，端口 `8790:8790` 也与面板默认一致；② `docs/profiles.md` 的「Built-in Profiles」表 4 行，与 `profiles/` 下 4 个目录**逐一对应**，且四个都满足文档承诺的"四文件布局"。**两次我以为抓到了问题，都是我的扫描器错**：第一次把 `docker compose run --rm --entrypoint uv periscope-collect run periscope-wechat test` 里的**容器内脚本名**当成服务名（与 §15.17 标志归属同一类"一行两个命令"）；第二次表格解析越界吃到后面表的 `| \`analysis.md\` |` 行。两次都在动手"修文档"之前先查证原文，于是文档一个字没被误改。护栏留着：将来改名或漏登记会直接红。
- **四个"代码在读、文档从不提"的环境变量补齐了**：`HORIZON_PATH`（MCP 的报错信息里直接写着 "Pass horizon_path or set HORIZON_PATH"，却没有一份文档提到它）、`HORIZON_MCP_SECRETS_PATH`（指错路径会 `HZ_SECRETS_NOT_FOUND` 响亮失败，不静默回退）、`HORIZON_API_URL`（预置目录基址，**默认是上游站点 `horizon1123.top`，本 fork 不部署它** —— 所以要么指自己的实例，要么用下面的离线开关）、`HORIZON_OFFLINE`（`1/true/yes` 让向导与预置加载完全不联网）。新增 `docs/configuration.md` 的「Process Environment Variables」一节 + `.env.example` 四行 + 护栏 `test_every_env_var_the_code_reads_is_documented`（**对改动前跑过：四个全会被点名**）。这与上一条 `RESEND_API_KEY` 是同一类死路：软件让你设一个说明书里没有的东西。
- 草稿章节的 `evidence_ids` / `subquestion_id` / `verdicts` **声明了但渲染路径从未填** → 面板每节显示"0 条证据"（实际引用三条），且 `MoveContext.contested_claims` 恒为空（选下一个动词的模型从来看不到矛盾）。`5f3862c`。
- 面板在 start / 推一轮之后不重绘轮次状态（轮次时间线、可编辑章节、待回答卡片要刷新才出现），状态行硬编码 `· active` —— 浏览器实测抓到，端点级测试当时全绿。`905ab17`。
- **套件会因机器的 DNS 而红，这条修掉了**：`src/url_security.py` 的 SSRF 校验会**真去解析**主机名（这是它该有的行为 —— 防的是把通知目标配成 `169.254.169.254`）。但在这台机器上，出站解析被网络拦截并把 `example.com` 一类主机名回答成 **RFC 2544 基准段 `198.18.0.x`**，而它不是 globally routable，于是"正确工作的安全检查"把 **20 条 webhook 测试**判红（外加一条按顺序才红的抽取测试）。2026-10-01 实测：`21 failed, 951 passed` → 修完 `972 passed`，连跑两次一致。
  做法是给校验加一个**可注入的 resolver**（`_default_resolver` 这个接缝，与仓库里 clock / sleeper / rng 的既有约定同形），测试在 `tests/conftest.py` 里用 autouse fixture 把默认解析钉成固定公网地址；**没有删测试、没有放宽校验、没有改生产默认行为**。要测解析分支的测试仍然自己 patch `_resolve_hostname`（见 `tests/test_url_security.py`），所以确定性与覆盖率都保住了。生产侧要注入的话：`validate_public_http_url(url, resolver=...)`。
- `Corpus.add_items()` 的新鲜度读 `datetime.now()`，同一内容不同日期入库得到不同 trust，文档里第四位小数会随日历过期 → 加 `now=` 注入（默认行为不变）。
- `test_llm_cache.py::test_throttle_spaces_upstream_calls` 的"确定性"断言其实仍来自挂钟 → 给 `CachingAIClient` 注入 clock。

**变更（口径）**
- `independent_sources` 不再是簇数；`T(claim)` 用 noisy-OR；`unsupported` 拆成"没找到"与"找到了但可信度不够"；MCP 工具数 22 → **27**。
- 文档与贡献者侧：`docs/configuration.md` 补上本 fork 的四个配置块（逐字段对 `model_fields`）、`retrieval.md` 改讲类型化分层、MCP 指南补 6 个工具并删掉一个不存在的 `hz_claims`、README「六项增强」→ 八项、`CONTRIBUTING.md` / `SECURITY.md` / `CODE_OF_CONDUCT.md` 不再把本 fork 的报告路由给上游邮箱。
- **README 里那句"CI 见 workflows/tests.yml"被删**：本平台不执行 GitHub 语法的 workflow（`check_tasks_num: 0`），同一份文档另一处已经承认这点 —— 两处不能都对。**同一类矛盾的其余两处也一起修了**：README 的"自动化"一节与 `docs/configuration.md` 的 Static Site 一节原先都教读者"把 `daily-summary.yml.disabled` 重命名即可启用定时发布"，而在这里重命名不会有任何效果；现在写的是能跑 shell 的调度器（`cron` / `systemd timer` / `docker compose run`），并把 GitHub-only 的事实放在**同一个段落里**（新护栏按段落判，跨段落的免责声明不算数）。
- `docs/configuration.md` 的 MCP 一节原先只列 7 个工具名（"available tools include…"），现在列全 **27** 个并分组；Dockerfile 补 `COPY scripts`，否则文档里让读者跑的 harness 在镜像里根本不存在（该命令的形状沿用仓库已有的 `--entrypoint uv` 用法，**未在本机跑过 docker build**，`docs/evaluation.md` 里带着这句限制一起写）。
- 新增护栏：文档必须提到 `[project.scripts]` 里的全部 6 个命令；workflow 提及必须与"不生效/不执行"同段；Dockerfile 必须 `COPY scripts`；变更记必须与 `SCHEMA_VERSION`、MCP 工具数、开放 PR 列表一致且不得宣布发布。对改动前的 `HEAD` 跑过：这些都会红（HEAD 上测出 4 处未标注的 workflow 提及）。
- **清掉一处与 `SECURITY.md` 直接冲突的继承文档**：`docs/twitter-cookies.md` 第 4 节原先叫「多账号轮询（防封策略）」，教读者导出多个账号的 cookie 并让 Horizon 轮询它们 —— 而同一仓库的 `SECURITY.md` 与设计 spec §11 写明**本 fork 不做多账号池**。现在这一节分成「代码会做什么」（按匹配文件逐个开上下文、把账号切成等份、失败重试一次、每个上下文的 UA 版本号按序号递增）与**「本 fork 允许什么」**（一个账号、只取该账号已可见的内容；依赖账号池或指纹分散的改动不会被合并）。顺带修掉同文档排障表里那句「或增加 cookie 数量」，并补一条与账号数无关的真实坑：**留着过期的旧导出会被当成第二个上下文**，它预热失败后会分走一半账号导致那些用户直接抓不到。`docs/horizon-hub-design.md` 是上游**未实现提案**，原先被 README 列成「架构与生态设计」——两处现在都写明没有对应代码，架构指向 `docs/architecture.md`。两类都由新护栏钉住（`test_cookie_guide_states_the_collection_boundary`、`test_unimplemented_upstream_proposal_is_labelled_everywhere_it_is_linked`）。
- **全仓库的符号存在性网**：把只用在 `docs/architecture.md` 上的那条检查推广到 15 份面向读者与贡献者的文档 —— 反引号包起来的、形状像代码的名字，必须在 `src/` + `scripts/` + 面板 JS + `tests/` + 配置文件 + 仓库文件名里真的存在。**这次扫出两处真东西**：① `.env.example` 里**根本没有邮件那一段**，而 `docs/configuration.md` 让读者「在 `.env` 里设 `RESEND_API_KEY`」（`email.password_env` 默认是 `EMAIL_PASSWORD`，`services/email.py` 用 `os.getenv` 读）—— 已把 `EMAIL_PASSWORD` / `RESEND_API_KEY` / `LWN_KEY` 补进 `.env.example` 并写明哪个由配置指定；② 两条我原先从没核过的断言（`past_7_days`「上游坏了」、OpenBB 的 `benzinga`）查下来是**外部名字而非虚构符号**，于是它们进的是**带理由的外部词表**，不是被忽略。规则上避免了两个坑：`${VAR}` 里的名字由用户自己起（不当仓库符号）；`UC...` 这类省略号是留给读者补全的形状（不当符号）。护栏自身也有反身性处理：本文件的豁免词表要从词库里减掉，否则「auth_token 不在词库里」这句断言会被自己的允许清单喂饱；而证明它真的会红的假名字是**运行时拼出来的**，因为写死的假名字会随本文件一起进词库、当场把自检变成空转。`docs/superpowers/` 明确排除：计划文档要在实现之前点名接口，把它们一起查要么设计上就红、要么得写一份大到算撒谎的词表。
- 消融表护栏：`docs/evaluation.md` 那张 A–F 六行的表与 `data/eval/results.json` **逐格**对齐（`recall@5` / `recall@10` / `precision@5` / `nDCG@10` / `MRR`，按四舍五入到三位小数比），行首字母还要对得上配置名；另断言文档里写的复现命令含 `results.json` 记录的那个 `tiering` 档位。这张表此前只被眼睛核过，而它是全项目被引用最多的数字 —— **最后一位偏移也要红**，所以带一条 tamper 用例证明它真的会红（改两个格子 → 恰好两条定位到行列的报告）。
- 架构图护栏（`docs/architecture.md` 的三张图）：会话的 7 个状态、子问题的 3 个状态、turn 的 3 个角色、`Move` 的 4 个动词、corpus.db 的 12 张普通表 + 2 张 FTS5 虚表、6 种可达性判定、5 步加宽阶梯、源族数量**必须逐条出现在图里**，反向也必须成立（图里画不出代码没有的名字）；回读方式是 `typing.get_args(Move)` 与对 `CREATE TABLE` 的扫描，而不是把清单再抄一遍到测试里。护栏自带一条自检：用一个真不存在的名（`SOURCE_REGISTRY_V2`）验证它真的会红 —— 因为写图时我把 `SOURCE_REGISTRY` 当成臆造的旧名"修"过一次，它是真的（`src/models.py` 由 `SOURCE_SPECS` 派生）。

**数据**：collected **836 → 994**（934 之后追加的 60 条是文档、架构图、两张数据图、消融表、采集边界、符号网、导入面板、路由可达性、命令行标志、三入口对称、阈值校准、环境变量面、部署/资产面、工具转发、配置接线、两条链路一致性、§11 排除项与 cookie 指南的护栏）；灌水抵抗实测 `independent_sources` 旧口径 4 → 新口径 1（旧口径下它本可进判级），`T=0.7998` 越过 `supported=0.55` 仍判 `unsupported`（缺跨族宽度，**设计意图，但未经人评检验**）；已知软肋量化：同一作者跨两个 `source_type` → 数成 2 个发布者对。

### #3 · 文档（spec v4 + 三期实现计划 + 交付记录）

设计 spec v1→v4（§9 逻辑接缝自查、§13/§14/§15 三轮审计与交付记录、§15.6 的浏览器实测证据、§15.10 的可达性判别工具）+ 三期实现计划（P0 是实现**前**写的；P1/P2 是实现**后**补写并标注了这点）。

---

## 已合入 main（分支 `docs/merged-via-github-sync`，PR `!16`）

把上面两节标题从「尚未合入」改成「已合入 main」，并把这次暴露的两条代价写进去：**合并点落在哪一侧，那侧才有 PR 讨论**（两边各合一次会产生两条互不相干的历史）；**堆叠分支被合下去时，父分支的 PR 会一起作废**。这两条不是文风问题——它们让两个 PR 在同一分钟里变成"内容已在 main、标题还写着待合并"。

---

## 已合入 main（2026-10-07，GitHub 侧 `PR #1` 合并 → `8ff1cf9`；AtomGit `!15` 关闭）

> 合并点这次落在 GitHub：`fix/ci-shallow-guards` 在那边被合并成 `8ff1cf9`（GitHub CI 在合并结果上跑绿：`run 37600624167 / success`），随后我把它 fast-forward 回 AtomGit 的 `main`（回读确认 `8ff1cf9`）。AtomGit 上的 `!15` 因此变成"内容已在 main"，已关闭——**说明没能写成 PR 评论**（该接口两次 `-32603`，回读评论列表为空），所以理由写在 `CHANGELOG.md` 这一节与 `!16` 的正文里。**代价要记住**：PR 的讨论与合并记录留在哪一侧，取决于你在哪一侧点的合并——两边各点一次会产生两条互不相干的历史，所以约定是"PR 在 AtomGit、GitHub 只当镜子与 CI"。


**触发这件事的现场**：项目镜像到 GitHub 之后，`.github/workflows/tests.yml` **第一次真的被执行**（本平台从不执行 GitHub 语法的 workflow，这一侧以前只有"文件在那里"）。第一次运行就红了——两条 job 全红，红的全是文档护栏。

两个根因，都是"本机绿、干净环境红"：

- **`actions/checkout` 默认是 depth=1 的浅克隆**，历史提交不在本地对象库里。于是三条 git 护栏全部假红：`8dfab36`、`9eb09d6` 这些被引用的修订"不存在"，`已合入 main（…）` 的标题被判成"git 不同意"。
- **符号网的词表是走工作区目录建的**，所以一个被 gitignore 的产物名（`results.llmstub.json`，真腿跑出来的那份结果）在本机"存在"、在干净克隆里不存在：同一份 CHANGELOG 本机绿、CI 红。

修法与验证：

- workflow 两处 `fetch-depth: 0`：CI **真的去核历史**，而不是绕开这些断言。
- 词表改成 `git ls-files`（拿不到 git 时才回落到遍历工作区，并在实现里写明原因）。新增一条测试：在仓库里建一个未跟踪文件，断言它的名字**不会**进词表，检查完删掉——这条在本机与 CI 上都不是空转。
- 浅克隆里那两条历史断言改成**明说跳过**（`pytest.skip` 带原因），而不是红：在 depth=1 的检出里"所有修订都不存在"是关于克隆的事实，不是关于文档的判断。
- 给 `results.llmstub.json` 一个带理由的豁免（运行时产物名，文档引用它是为了说明真腿写到哪）。

**验证手法**：用 `git clone --depth 1` 造了一个假 CI 环境。先跑**改前**的代码——三条红原样复现（根因确认，且不必等 GitHub 那边）。改完提交后再用同一个探针跑：只剩两条 skip，其余全绿。

**数据**：全量 `uv run pytest` **collected 1067、exit=0**（新增 1 条词表测试）。

---

## 已合入 main（2026-10-07，随 `!15` 的分支一起进 `main` → `8ff1cf9`；AtomGit `!14` 关闭）

> 这一节原本是"尚未合入"。它随 `!15` 一起进了 main，原因是**分支关系**：`fix/ci-shallow-guards` 当初是从 `fix/search-tier-and-report-honesty` 上分出来的（`ed939bc` 的父提交是 `47d29e7`），所以 GitHub 上合并 `#1` 时把两者的内容一并带进了 `main`。AtomGit 的 `!14` 因此也是"内容已在 main"，已关闭——同样的原因，说明落在仓库内（本节与 `!16` 正文）而不是 PR 评论里。教训：**堆叠分支合下去时，父分支的 PR 会一起作废** —— 下次要么先合父 PR，要么在 PR 正文里写明叠在谁身上。


这轮不是新增功能，是**我自己当一次用户**：造一份能独立核对的语料（作者层 / 只有评论区的论坛帖 / 同文转载 / 一个与权威层矛盾的说法），真入库、真开研究会话、真读报告，然后逐条问"这句对吗"。跑法：`cp data/config.example.json data/config.json` → `scripts/import_corpus.py` 导入 5 条探针语料 → `POST /api/research/start` + `/step` → 读 `GET /api/research/<id>`。**全程无 key**（分类器不允许我去翻设置文件里的密钥，我也没重试第二次），所以这验的正是"处处诚实降级"那条主张。

### 跑出来的五件事，四件已修

- **`GET /api/search` 没有 `tier` 参数**（面板的"证据库"永远是全层检索）。更要紧的是 `Corpus.search` 对不认识的 tier **静默回落到全层**——打错"只要作者层"的人拿到的是评论。修法：路由收 `tier`（默认 `all`，跨层是有意的：回帖提到某词也该带你找到主帖），`claimable` 只搜作者亲写层且 snippet 也取自那一层；未知 tier 是 400 + 报出可选值，`Corpus.search` 直接 `ValueError`。实测：同一句人群发言 `tier=all` 命中 1 条、`tier=claimable` 命中 0 条；写错 tier 得 `400 {"detail":"tier must be one of ['all', 'claimable']"}`。
- **报告的"取证尝试"标签和第一个动作名粘在一起**：`_取证尝试：_baseline(+2)` —— 读者看到下划线，而且 markdown 可能把它当强调符号。标签变成一个带尾空格的常量，两个使用点共用，`removeprefix` 也共用。
- **每一轮的动作被记两遍**（`research_actions` 6 行 / 3 种动作，`baseline(+2)` 连着两条）。审计表该留全，报告不该骗眼睛，所以修在显示层：连续相同的条目折叠成 `baseline(+2) ×2`（不同结果不折叠，`+2` 与 `+0` 是两件事）。**双走本身我没改**——要先定"同一轮该不该重走阶梯"，而这决定 `new_items` 的语义（现在两次都报 +2，说明计数没记住第一次已收过，等于重复劳动被记成两次收获）。这条留成待决，写在下面。
- **没有配置时报错让你"照 README 里的模板建"**，而 README 里没有配置模板（它两处都写 `cp data/config.example.json data/config.json`）。新用户第一次跑就被支使去错的地方。改成直接给 `cp data/config.example.json <路径>`。
- **同文转载在报告的引用列表里是两条**（探针里 `rss:forensics` 与 `rss:mirror` 文本全同，簇 `c1` 折叠正确，统计上不会被数成两家），但读者数引用会数成 2 个来源。**没动**：引用要能指到具体存储条目是它的用处，改成按簇合并会动引用语义。留作待决。

### 顺带确认没问题的（这些是核对，不是断言）

`claim_fts` 确实只索引 `claimable`（那条只有评论区的论坛帖 `claimable` 长度为 0，人群原话在 `claim_fts` 里搜不到，在 `items_fts` 里能）；三条内部取证路径（`src/research/session.py`、`src/analysis/claims.py`、`src/corpus/retrieval.py`）都显式传 tier，不是靠默认；无 key 时报告写"尚未回答：缺少模型调用预算或语料证据"并列出已收集证据与取证尝试，**没有编造答案**；引用核验那句"2/2 条内联标记可解析；每条引用都指向有作者亲写文本的存储条目"经抽查属实。

### 我自己写的文档被这次测试推翻了一处

`docs/selftest.md` 档 3 原来让读者去核对"证据库检索是否只返回作者层（回帖里的词不该命中）"——**面板根本没这个开关**，按这句去测会把正常行为判成缺陷。改成实测的样子：默认跨层是设计，要看作者层用 `?tier=claimable`，写错会 400。这是"扫描器/文档报的错先回读原文"这条规矩又一次生效——这次回读推翻的是我自己的判据。

### 测试

`tests/test_corpus_import.py::test_the_panel_can_restrict_a_search_to_the_author_layer`（含 `ValueError` 那条）、`tests/test_research_p2.py` 新增两条（标签常量与折叠函数，含"不同结果不折叠"的反向用例）。全量 `uv run pytest` **collected 1066、exit=0**。



---

## 已合入 main（2026-10-04，`!12` → `8dfab36`）

这一轮不新增能力，做的是**把身份彻底换成 Periscope**：继承来的名字散在 98 个文件里（旧项目名 673 处、它的 MCP 工具前缀 205 处、作者署名 24 处、它托管的两个域名 8 处），而"改名改了一半"比不改更糟——剩下的那些会被读成"重要的部分没改"。

### 旧名 → 新名（对照表）

| 旧 | 新 | 破坏性 |
|---|---|---|
| MCP 工具前缀 `hz_*`（27 个） | `ps_*` | 是：任何已写好的 agent 提示词 / MCP 客户端配置要换名 |
| `HorizonOrchestrator` / `HorizonMcpError` / `HorizonPipelineService` | `Orchestrator` / `McpError` / `PipelineService` | 否（内部 API） |
| `src/mcp/horizon_adapter.py` | `src/mcp/pipeline_adapter.py` | 否 |
| 环境变量 `HORIZON_PATH` / `HORIZON_MCP_SECRETS_PATH` / `HORIZON_WEBHOOK_URL` / `HORIZON_OLLAMA_BASE_URL` | `PERISCOPE_*` | **是**：你手写的 `.env` 与 `data/config.json` 里 `url_env` 那一串要改名才生效 |
| 错误码 `HZ_*`（`HZ_INVALID_INPUT` / `HZ_SECRETS_NOT_FOUND` / `HZ_SESSION_NOT_FOUND` …） | `PS_*`；两个含旧项目名的改成 `PS_REPO_NOT_FOUND` / `PS_INVALID_REPO_PATH` | 否 |
| 资源 URI `horizon://…` | `periscope://…` | 是（客户端里写死过的） |
| 抓取器 UA、示例邮件与示例微信文本里的旧项目名与旧地址 | `Periscope/1.0` 与本仓库地址 | 否 |

### 删掉的"属于原项目"的内容

徽章（Trendshift×2、HelloGitHub 与它的 widget 脚本、"fork of" 徽章）、在线演示站点、QQ 群与二维码、三家赞助位及其 logo、投稿收集站点、作者的联系邮箱（`SECURITY.md` 与 `CODE_OF_CONDUCT.md` 的报告渠道整体改写为本仓库）、README 的「这是 fork，不是上游」对照表与整段免责句、能力表里的「（上游）/（本 fork）」出处列、`CONTRIBUTING.md` 的 fork 告示、`docs/horizon-hub-design.md`（上游那份**没有一行实现**的提案，删页而不是加标注：加了标注的虚构仍会被当事实扫）、GitHub Pages 那套站点机器（`docs/index.md`、`_config.yml`、`_includes/head-custom.html`、`feed-*.xml`、`css/horizon.css`、`js/horizon.js`、`horizon-header.svg`）、`.github/workflows/deploy-docs.yml` 与 `daily-summary.yml.disabled` 及 `data/config.github.json`、以及继承来的 `architecture.svg` 与它的 OmniGraffle 源文件（那张图画的是上游那层日报流水线，README 现在直接指向 `docs/architecture.md` 里与代码双向对齐的三张图）。

两条**边界**写清楚，避免被读成别的：

- `LICENSE` 里原作者的版权行与 MIT 正文**保留**。MIT 的义务就是保留版权声明，删它是许可违规，不是风格选择。
- 一条**本轮实测纠正**：我先前说过"平台记录的 fork 关系由仓库元数据决定，删文字做不到看起来不是 fork"。回读 `GET /repos/NLY22/periscope` 打的是 `fork: false`、`forks_count: 0`，响应里也没有 forked-from 字段——也就是说这个仓库在平台上**本来就没被标成 fork**，我那句话是没核实的归因。仓库的 `description` 字段仍写着"Periscope fork…"，那是唯一还在说这件事的地方，而 `update_repository` 两次调用都未生效（每次都回读确认字段没变），要改只能你在网页端改。

### 一条真正的行为变更（不是改名）

`src/setup/presets.py` 原先**默认**从上游托管的 `/api/presets` 拉标签预设，也就是说开箱状态下你的安装会去请求别人的服务器。这条远程通路连同 `*_API_URL`、`*_OFFLINE` 两个环境变量一起删除，配置向导现在只读本地 `data/presets.json`。少了一个"要不要联网"的隐式开关，也多了一条不会外发的保证。

### 护栏

- 新增 `tests/test_no_upstream_identity_remains.py`（5 条）：扫全部 tracked 文本文件里的四个旧标识，豁免**只有** `LICENSE` 与两份历史文件（`CHANGELOG.md`、`docs/superpowers/`），并且**每条豁免必须真命中**——否则豁免清单就是护栏悄悄失效的地方。这个文件里所有被禁的名字都是运行时拼出来的：本文件自己也是被扫对象，写死一个就等于给它发通行证。两个方向都用合成输入验过会红（普通文件里种一个旧名要报、`LICENSE` 里那行不能报）。
- 符号网加了一条"历史前缀"规则：`CHANGELOG.md` 里以 `hz_` / `horizon` 开头的标识按当年的名字放行，其他文档不放行——历史记录可以引用已经不存在的名字，指南不行。
- 适配的既有护栏：MCP 工具前缀的两处正则、README 的工具数、`docs/index.md` 删除后"每个顶层 docs 必须被 README 链接"不再需要豁免、原"上游提案必须被标注"换成"那一页必须不存在且没有任何人链接它"、CLI 幽灵命令自证改成运行时拼接（改名把它当例子的那个旧命令变成了真命令，自证当场失效）、`PERISCOPE_PATH` 那条 env 文档护栏跟着改名。

### 改名过程中被"跑一遍"抓出来的两处真缺陷

- `scripts/check_mcp.py` 里 `from src.mcp.periscope_adapter import ...` —— 改名中途留下的**坏 import**，测试没有覆盖这个脚本，只有真跑才暴露。
- `docs/configuration.md` 的进程环境变量表指向已经不存在的 `src/mcp/periscope_adapter.py`。

两处都在同一轮修掉。这是"跑一遍才算验"的第五次应用：静态扫描看到的是"文档写了个文件名"，只有执行会告诉你那个文件不在了。

- 同日收尾的 `!13`：把 `!11`、`!12` 两节标题从「尚未合入」改成「已合入 main」，并修护栏自身两处。① 它的自证原来依赖"文件里还有未合并的标题"，分支全合完之后就 `StopIteration` —— 与上一轮 docstring 那条同形（把检查钉在可变内容上），改成合成文档做双向咬合。② 新增反向断言：**合进来的 PR 必须在变更记录里留下编号**。它看的是 pull request 编号而不是 sha —— 合并提交在写记录那一刻还不存在，用 sha 形式的断言永远无法被"修好它的那次合并"满足；我第一版正是写成 sha，推演了一遍"合完 !13 之后 main 会变成什么"才发现，于是 !13 自己就带着这条修正。

**数据**：全量 `uv run pytest` **collected 1061、exit=0**（+5 身份护栏，−3 随上游页面一起删除的护栏）。真验的运行面：六个 `periscope-*` 控制台命令重建后逐个能跑；MCP 用真 stdio 客户端握手，`tools/list` 回 **27** 个全部 `ps_*` 前缀，资源 **4 固定 + 3 模板**；`docs/evaluation.md` 与 `docs/selftest.md` 的表仍与 `data/eval/results.json` 逐格一致。**尚未验的**：面板像素本轮没重看（改名只动了 `docs/` 那套 Pages 静态资源，面板自身是内联样式，`src/web/static/index.html` 只改了草稿标记那一处文案）。**本机副作用**：`.venv` 的控制台脚本本轮重建过（`uv sync` 因 C 盘满 / 杀软锁 PE 资源失败两次，第三次成功）。



---

## 已合入 main（2026-10-04，`!11` → `9eb09d6`）

这一轮没有新增能力面，做的是**把"你自己去测"这条路铺平**：文档里承诺过的真模型开关这次真的存在了、手册里每个数字都由机器对着评测产物核过、而"文档给过一条不存在的命令"这类缺陷第一次有了覆盖到脚本自己 docstring 的护栏。

- **`--expander llm` / `--embedder provider` / `--embedding-model` 从纸面承诺变成实现**。`scripts/eval_retrieval.py` 的 docstring 让读者"用真模型重跑"很多天，而 argparse 里没有这三个开关 —— 这条是上一轮"文档里的命令行必须被程序接受"的护栏**扫不到**的形状（它只扫 markdown 的代码片段），所以它活着。现在扩展腿走产品同一个 `CachingAIClient`（重跑不产生新成本），语义腿按配置的向量模型建索引。
  - **取不到腿时的行为是"降级并说出来"，不是偷偷换回 stub**：没有 `data/config.json`、没导出 key、hub 没有 embeddings 端点，都记 `off` 并打印原因，表头那行会写"请求的腿（…）实际降级为（…）"。一份把真模型换成替身的表，就是假数字的发布方式。结果 JSON 的 `provenance.legs` 记下每条腿实际用了什么；用了真腿时默认输出名带腿标识（`results.llmstub.json` 这类），**不覆盖** `docs/evaluation.md` 锚定的那份。
  - 实测的降级形状（本机无 key）：D 行 `recall@5` 从 stub 的 `0.7917` 掉回 `0.7583`，正好等于 B 行 —— "没有扩展时应该有的样子"。

- **标志位护栏覆盖到脚本自己的 docstring，并按命令归属**。docstring 是离代码最近的文档，此前完全没被查。三种形状都算承诺：行内码、围栏块、**缩进命令块**（docstring 不需要反引号）。归属规则是"行上写了命令就记给那个命令，没写才记给这个文件自己"。这条护栏先把自己两处错跑红了：`eval_multiturn.py` 的 docstring 拿 `--tiering marker` 作类比，被按文件归属错记到它头上（那是检索 harness 的开关，现已在文档里写明所属脚本）；而 `eval_retrieval.py` 真正的承诺在缩进块里，反引号规则读不到。**护栏会咬人这点验了两次**：分别把假开关放进缩进命令行与放进无命令的行内码，`test_every_documented_command_flag_exists` 都精确报出那一个名字。

- **`docs/selftest.md`：五档自助测试手册**。档 0 干净自检 → 档 1 不联网不花额度的机制与数字（每个检查点给期望值，并写明**哪两个"看着不对其实正常"**）→ 档 1b 真模型腿与降级读法 → 档 2 真实语料上分层拦住了什么（带一条 SQL 抓"整条只有人群发言"的源）→ 档 3 面板人眼检查（**明确写这是仓库自己没验过的面**）→ 档 4 只有他能做的人评（含"缺 contested 时完美一致只有 0.667"这个口径）。最后是三件引用数字前必须说清的事（档位 / 单位是 LLM 调用数不是毫秒 / 腿的成色）和两条已知软肋的实测数字。
  - 手册里那批数字由 `data/eval/results.json` **逐值**钉住（新增 2 条断言），其中包括那句跨行算术"D 行 off 后等于 B 行"——表格式检查看不到这种主张；另带一条 tamper 用例，把 `0.7917` 改成末位不同的数字必须被报出来。

- **运行产物不再脏工作区**：`data/*.db`（含扩展腿用的 `data/llm_cache.db`）与 `data/eval/results.*.json` 进 `.gitignore`。提交的 `data/eval/results.json` 仍留着，因为文档表锚它；这次重跑把它记的档位从 `marker` 改成默认的 `sections`，顺带证明一件事 —— 这份 fixture 上两个档位**逐格相同**（diff 里只有档位字段与 provenance，没有一个指标变化），所以手册里"分层开关在这张表上不改变数字不是 bug"那句有凭据。

- **无 key 那一步的提示改对了**（本轮第一个提交）：它原先说"用默认配置"，实际点名的是**这次真的读了哪两个文件**，而路径解析也修成 `storage.data_dir + corpus.path`（以前只按 cwd，换个数据目录就指错文件）。

- **"已合入 / 尚未合入" 这两个标题变成 git 断言**。标题是读者最先扫的东西，而 2026-10-01 那轮就修过一次"分支已合、标题还写尚未合入"的措辞 —— 修的是文字，没修"下次还会错"。现在：文档里反引号的 commit 哈希必须是**存在的提交**；标题写 `已合入 main（<rev>）` 的那个 rev 必须是 main 的祖先；标题写 `尚未合入（分支 X）` 的 X 若本克隆能解析，就必须**不在** main 里。这条顺带暴露了符号网的一处**假覆盖** —— 它此前抓到 `eb2a094`、放行 `7379a77`，差别只在首字母是不是字母，属于最坏的那种覆盖（偶然且不可见）。哈希现在按形状分流给 git。两个方向都验过会红（往"已合入"标题里塞一个运行时拼出的假哈希、把 `origin/main` 说成未合并分支，各报一条）。

**数据**：全量 `uv run pytest` **collected 1059、exit=0**；本批 +4 条（手册数字钉 2 条 + 提交哈希与合并状态各 1 条），另把 docstring 归属那条覆盖用例从"依赖当前 docstring 内容"改写成三条不依赖的合成用例（行内码 / 命令归属 / 散文不算承诺）。护栏自红验了四次：假开关分别放进缩进命令行与无命令的行内码、假哈希进"已合入"标题、已合并的 ref 挂"尚未合入"标题。**没有做的**：手册档 3 的像素与交互仍未被人眼验过 —— 那正是这一档交给他的原因。

---

## 已合入 main（2026-10-01，`!10` → `eb2a094`）

以下几件事都属于"规则写在纸上，但机器不知道"的同类项（最后一条不是修缺陷，是把回路真跑一遍） —— 上一轮把 §11 变成了断言，这几轮把"断言"再往前推一格：**真跑起来时会拦、会说、会自证**。第四条最重：它是一条写在已合并 PR 正文里的机制，实际从未在生产路径跑过。

- **标注管线不再能把覆盖度缺陷报成质量分**。`--score` 以前无条件打印 macro-F1，而它固定在三类标签上取平均：缺 `contested` 样本时**人机完全一致也只有 0.667**。现在缺类会**先**打印一句警告（含那个天花板数字）**再**打表，结果 JSON 里加 `class_coverage` 与 `macro_f1_interpretable`；`--export` 的说明里也写明三类都要标到样本，不等标完 100 条才发现。测试 3 条，含反向用例（三类齐全时不许出警告）。
- **§11 的"多账号池"补上代码半边**。继承来的 `twitter_playwright` 是池形状的（这条上一轮已确认不能靠断言否认），而边界此前只在文档里。现在匹配到 >1 个 cookie 文件时，`_planned_cookie_files()` 在**开跑前**警告一句本 fork 的采集边界是一个账号，并说明账号列表会被切成几份 —— 顺带覆盖那个对单账号也成立的坑（留着过期旧导出＝多了个上下文）。**没有删除继承实现、没有改默认行为、单 cookie 集时不产生任何日志噪音**（反向用例钉住）。
- **盲标从"自己动手遮列"变成一条开关**。文档原来写着"要盲标就把 `machine_verdict` / `machine_trust` 两列遮掉再读摘录" —— 而**被标注者看见的判定会锚定一致率**，这正是项目唯一缺的那块证据最容易被做废的地方。现在 `--export --blind` 把三列移出标注表、写进同名 `.machine.json` 副表（标注期间不用打开），`--score` 按 `claim_id` 自动合回来，报告与结果 JSON 都会写明这批**是不是盲标**，免责那句也跟着分支（盲标不再写"偏乐观"）。`--machine <path>` 可显式指定副表。
  - 实现时踩到并被测试抓住的一处：`machine_verdict` 缺失有两种完全不同的原因 —— 盲标表，和**还没人标**的空表。第一版按列猜，把后者变成了崩溃；现在只有"表自己声明是盲标 / 副表真的存在 / 调用方指了副表"三种情况才去合表，并加了那条反向用例（`test_an_unlabelled_sheet_is_not_mistaken_for_a_blind_one`）。

- **`supported` 的两道门接进了产品路径**（本轮最重的一条）。`trust.classify()` 与 `Thresholds(supported=0.55, same_family_publishers=3)` 一直存在、也有单测，`docs/` 与已合并的 !8 正文都把它写成"判定背后的机制" —— 但**没有任何生产代码调用它**：verdict 完全来自模型读摘录，门只在评测脚本里跑。后果不是"少了一道保险"，是**报告里那句"❌ 可信度不足（T=…）"在当时是一句假话**：它是模型的判断，却被写成聚合层的否决。现在 `grade_claim` 在模型给出 `supported` 后用同一套 `collapse_votes` + `classify` 复核，**只降不升**（摘录是否说同一件事仍归模型，有几个独立声音归算术），并在 `claims.verdict_source`（schema v5 附加列，老库 ALTER）记下判定来自谁；报告对被否决的那些改口成"🚫 未通过可信度门 · 模型原判 supported"。老行留 `NULL` —— 迁移不去假装知道 pre-gate 的 `supported` 能不能过门。
  - 同时补上**阈值无处落地**这条：`docs/evaluation.md` 让用户"把校准值写进 `trust` 配置"，而仓库里根本没有那个配置块。现在 `analysis` 下多四个可选字段（`supported_min_trust` / `triage_gate_trust` / `same_family_prior` / `same_family_publishers`，默认全 `null` = 保持手工先验），`thresholds_from(config)` 生成门限，orchestrator 把它传给分析器 —— `--score` 拟出来的 θ 从此有一个真的去处。新字段未文档化时 `test_every_evidence_config_field_is_documented` 会红，这次也是它先抓到的。

- **让这个判定走到所有读者面前**（同一轮的收尾，别只修写入侧）：`Claim` 多一个 `verdict_source` 字段并进 `to_dict()`，store 读取按列名取（本文件里有几处显式列表的 SELECT，不按名字取就会静默丢），`scripts/eval_claims.py --export` 每行带 `machine_verdict_source`（盲标时与其他 machine 列一起进副表），`--score` 在该字段存在时**按来源拆一致率**并写进 `by_verdict_source`。为什么值得做："人与模型一致、但被门否决"这一类，混起来看只是"系统 67% 对"，拆开看才是"门的阈值可能设严了"——这恰好是人评要回答的那个问题，之前它会被总平均埋掉。

- **聚合面也要分得开**：`ClaimStore.stats()` 增加 `by_verdict_source`（`hz_corpus_stats` 直接把整个 dict 交给 agent，之前它只报 `by_verdict`，门否决的 `unsupported` 与模型自己说的 `unsupported` 在总数里是一个数）。**pre-gate 的老行计入 `unset` 而不是 `llm`** —— 没人知道那些是谁判的。顺手核实了两条读取通路：`hz_list_claims` / `hz_get_claim` 都走 `Claim.to_dict()`，所以上一提交加的字段自动到达，不必再补（这是查证，不是假设）。

- **拟合阈值不再能烂在最后一步**：`hz_validate_config` / `periscope` 的配置校验现在会对着 `data/eval/claims_results.json` 回一句"标注已拟出 supported=0.71，而线上还在用 0.55"（`trust.unused_calibration`）。之前这条 loop 的失败方式是静默的：`--score` 写出建议、人读过、门继续用先验，没有任何东西会再想起来。检查放在校验里是因为**那已经是 agent 与 CLI 会调的那一下**，而不是某个没人跑的脚本。非盲标那批还会附上"偏乐观"。
  - **顺手抓出我自己三提交前造的死把手**：`analysis.triage_gate_trust` 是给 `Thresholds.triage` 开的，而**运行期没有任何东西读 `Thresholds.triage`** —— 真正决定"要不要花一次模型调用"的门槛一直是 `analysis.triage_min_trust`。字段已删，拟合的 triage 就写进 `triage_min_trust`（`--score` 那句建议与配置文档同时改了）。**注意这条不是被"没人读"的扫描抓到的**：`thresholds_from()` 里确实 `getattr` 了那个名字，所以名字出现扫描会放行；抓到它的是去查 `.triage` 的**下游读取点**。因此新增两条断言各管一半：字段必须被读，且 `Thresholds.triage` 除 `roc_thresholds()` 产出外不得出现运行期读取点（否则就得重新讨论要不要配置它）。

- **一条声明，一份证据集**（本轮最后一个接缝）。三个地方各自定了摘录上限：linker 按 `analysis.evidence_per_claim`（6）写入、`ClaimStore.evidence_for()` 默认**截到 8**、`eval_claims.py --export` **硬编码 6**；而 `evidence_votes()`（无聚类折叠、无上限）被 `scripts/eval_multiturn.py` 用来算已发布的灌水曲线 —— 也就是说**模型看到的、人标注的、和门算的，可能不是同一批摘录**。改法是把上限放到**写入处**：`add_evidence()` 插完后按分数裁到 `store.evidence_limit`，读侧一律不再自己截（`evidence_for(limit=None)`），死掉的 `evidence_votes()` 删除（它会绕过折叠规则，留着就是等着被人用错）。配置从 orchestrator 的两个构造点都传进去。
  - **这条改动会自己动测量值，所以我重跑了 harness 而不是推理**：第一次重跑时 `independent_sources_before_p1` 那一行从 **5 变成 4** —— 因为生产上限把 9 条植入链接裁到 6 条，曲线两端被压平。这是**修复的副作用而不是发现**，所以 harness 的两个 fixture 现在显式用 `evidence_limit=24`，重跑后 `5` 回来、`noisy_or_trust=0.7998` 与全部判级结论**不变**（匿名条数在两种规则下都不投票，所以 T 本来就不受影响）。
  - 顺带修掉一个"测试替工件打圆场"的老问题：`multiturn_results.json` 里存过生成的 `pending_request` id，两次跑必然不同，于是 `test_no_measurement_reads_the_wall_clock` 一直**先删掉这一列再比较**。现在记录的是"是否问了用户"（布尔），那条测试改成整份工件逐字节相等 —— 以后再有不确定的字段会直接红，而不是被一段 projection 放过。

- **标注表里根本没有摘录，`--tiering` 在这个脚本里根本没有被用过**（本轮最尴尬的一条，因为它属于"人评"那半步唯一的入口）。说明写着"读 evidence 里的原文摘录，只按这些摘录判断"，而每行只有 `item_id / cluster_id / source_type / title / url` —— 标注者只能挨个开链接，或者凭标题猜。同时 `--tiering` 在 `eval_retrieval.py` 里是真接线（`build_corpus(..., tiering=)`），在 `eval_claims.py` 里**只有 argparse 那一行**，`args.tiering` 从未被读；文档还给过 `--tiering=sections` 的具体命令。现在：每行带 `claimable_excerpt`（复用 `ClaimAnalyzer._excerpt` 的同一套空白折叠与 400 字上限，所以人看到的**就是**模型看到的），`marker` 档按标记重切、于是人群文本泄漏在表里看得见；档位写进表与结果 JSON，两档混用时 `--score` 先警告再报数（"两档不能共用同一份 ground truth"）。
  - 断言里带一个真夹具：作者正文 + `--- Top Comments ---` + `[alice]: the benchmark is rigged` —— `sections` 档的摘录**不含** "rigged"，`marker` 档**必须含**（那正是 A 档要量出来的泄漏）。另有一条"这个标志不能只是装饰"的静态断言：`args.tiering` 必须出现两次（导出与评分各一处），导出体里必须有 `claimable_excerpt` 与档位记录。

- **成功之后的打印不该让命令失败**（本轮最后一条，也是同族）：两个评测脚本用 `Path.relative_to(REPO_ROOT)` 展示输出路径 —— `--sheet C:\Users\...\labels.json` 这类**仓库外**的路径会在**导出已经完成之后**抛 `ValueError: ... is not in the subpath of ...`。本机就是最常见的形状：仓库在 `D:`，临时目录在 `C:`。改成 `_cli.display_path()`（在里面就给相对路径，在外面就原样给绝对路径），并留一条静态断言：`scripts/` 里不许再出现 `relative_to(REPO_ROOT)`。顺手补另一处：从**还没跑过声明抽取**的语料库导表，以前是 `sqlite3.OperationalError: no such table: claims` 的裸 traceback，现在明说先跑 `uv run periscope --hours 24`。

- **把整条人评回路跑通了一次**（不是修 bug，是补证据）。新增 `tests/test_labeling_loop.py`：在真语料库上建声明、连证据、评级，然后 `--export`（含盲标与两档）→ 填合成标签 → `--score` → 断言 `thresholds_suggested` 真出现、`class_coverage` 三类齐全、`by_verdict_source` 记的是 `llm`，最后**按建议配置**并断言 `unused_calibration` 从"警告"变成"闭嘴"。**结果：没有发现新缺陷** —— 但这条回路此前只有各段的单测，没有任何人从头走过一遍；2026-09-30 那次"工具已就位"翻车（§15.18）就是这个形状。所以这次把"跑通"写成断言而不是句子。

- **把面板真在浏览器里点了一遍，当场抓到一处**：导入区的 `placeholder` 建议用户写 `"source_type": "forum"` —— 而 `forum` 是 `SourceSpec.kind`，端点只认 14 个 source type，照抄示例的人第一下就会吃一个 reject。已改成 `discourse`，并新增 `tests/test_panel_placeholder.py`：占位符里的词表词必须是真 source type、两套词表必须**不相交**（这正是容易混的原因）、可运行的 `data/export.example.json` 必须仍能导入。浏览器实测记录（本地 `127.0.0.1`，真 config + 真 SQLite，无模型降级态）：只校验 → `可读 1 条 · 有作者层 1 条（未写入）` 且坏条目按序号点名；入库 → `新入库 1`、列表刷新到 1 条、toast `导入完成：新增 1 条`。
  - **同一条路径又抓出一个**：核查台（`#claims`）把被可信度门否决的声明渲染得**与模型自己判 `unsupported` 完全一样**，还带着模型的 90% 置信度 —— `/api/claims` 其实一路都带着 `verdict_source`（HTTP 层实测确认），是模板没用它。现在多一枚 `可信度门否决 · 模型原判 supported` 标记，并且**门否决的条目不再显示那个百分比**（置信度属于被推翻的那一方）。实测渲染：`无支撑 / 可信度门否决 · 模型原判 supported / 2 独立源`，`%` 不再出现；护栏 `test_the_claims_pane_says_who_made_a_vetoed_verdict`。**这次覆盖的是导入与核查台两条交互路径**；报告与草稿时间线的排版/样式仍未目测，别读成"整个面板测过了"。

- **文档让你跑的那条命令，在中文 Windows 上会自己崩**（浏览器那两轮顺手撞出来的同类问题）：`scripts/eval_claims.py --score` 打印以 `⚠` 开头的缺类警告，而中文控制台默认 cp936 编不出这个字符 —— 于是**结果文件已经写好、终端却抛 `UnicodeEncodeError`**，看起来像工具坏了。这台机器就满足触发条件（本地 `PYTHONIOENCODING=gbk` 复现， traceback 指向 `main()` 里那句 print）。修法：`_cli.force_utf8_output()`（把 stdout/stderr 重配成 UTF-8 + `errors="replace"`），七个入口脚本全部在 `main()` 第一行调用；两条新断言守着 —— 一条真的开子进程、把控制台编码钉成 gbk 跑完整 `--score`（要求 exit 0 且结果文件在），一条静态扫 `scripts/` 里任何 `print(` 却忘了这个守卫的新脚本。顺带把上一轮 `relative_to` 那条同族问题一起收在这个文件里（`tests/test_cli_paths.py`）。

配套：`docs/twitter-cookies.md` §4 补一句这个启动期警告是什么、要你做什么（删掉多余那份，不是多备几个号）；`docs/evaluation.md` 口径 ③ 改写为 `--blind` 的用法与"只有盲标出来的一致率适合被引用"，并写明 `machine_verdict_source` 与拆分读法；`docs/configuration.md` 补三个阈值字段、"设了就改判定"、拟合 triage 该放哪，以及校验会回这句；README 的 `analysis` 行补上三个阈值字段。**四处描述"两道门"的文档也一并跟上事实**（此前它们把一个未接线的函数写成判定机制）：README 能力表标出它跑在 `grade_claim` 并给出 `claims.verdict_source` 位置、`docs/architecture.md` 的 `claims` 行补上该列、`docs/retrieval.md` 写清降级规则与四个可覆盖阈值、`docs/evaluation.md` 第 3 点注明这条现在对产品路径也成立。

**数据**：collected **994 → 1047**（+4 覆盖度与池形状，+5 盲标通路，+6 门接线与迁移，+5 判定来源的读取与拆分，+3 聚合面与 MCP 直传核实，+8 拟合阈值的校验与"死把手"两条断言，+4 证据集上限统一到写入处，+3 摘录入表与档位不共用 ground truth，+4 CLI 输出路径与裸库提示，+4 人评回路端到端，+3 面板示例词表，+1 核查台把"门否决"与"模型判的无支撑"分开，+2 控制台码页与仓外路径，+1 面板读取的 stats 键必须真存在于 payload（`meta.x ?? 0` 是台静默零机器）；`uv run pytest` exit=0）。逐文件对过账：1040 + 7 = 1047。中途一次 `--collect-only` 报过 1015，与逐文件账目差 1；重跑两次稳定 1014（`test_trust_gate_wired.py` 稳定 11 条），所以采用 1014。**那一次多出的 1 我没查明原因** —— 只记现象与"以复测为准"，不给一个没验证过的解释。（同一轮我还把"新增 4 条"算错过一次：实际 3 条，账目对上才发现是加法错，不是测试丢了。）

---

## 已合入 `main`

### PR #2（2026-09-26）· 把 fork 与上游真正分开

README 首屏警示与逐渠道归属隔离、能力对照表（10 行，标（上游）/（本 fork）并给文件位置）、项目状态不再声称 GitHub Pages 可用。顺带修掉一个会报假的节流测试（挂钟断言在 Windows ~15ms 粒度下偶发红）。

### PR #1（2026-09-26）· Phase F1–F5 五个阶段

F1 证据分层（当时靠标记反解，见上文 P0 的更正）· F2 混合取证检索（查询扩展 + 向量路 + RRF）· F3 自适应取证加宽（阶梯 `baseline → widen_terms → switch_source_family → rewrite_query → collect_keywords`，动作写进 `research_actions`）· F4 标准 IR 口径的评测（`src/corpus/metrics.py`、六配置消融表）· F5 引用反解核验（`src/corpus/citations.py`）+ F6 报告骨架与声明一致率工具。另修：Windows 上 UTF-8 文件未写 encoding（10 个 ERROR）、wizard 测试写死 posix 路径（2 个 FAILED）、`.gitattributes` 行尾规范化。

**基线**：本机 `uv run pytest` **697 passed**（上游 README 声称的 642 在本机可复现为 697）。
