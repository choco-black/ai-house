# AI 生活空间 v1 架构与最小改动蓝图（基于 `hhxk233/ai-house-public`）

> 基准上游仓库：`hhxk233/ai-house-public`（commit `30c0ef1`）  
> 目标定位：**前中期 3~10 名居民**，混居 **API 模型 + 持久 CLI 工作区**，具备真实私人/公共空间与外部「斗蛐蛐」副本回写能力，**低内存（2C4G 起步）、单目录 `./data/` 零痛迁移**。

---

## 一、上游源码架构实测拆解（commit `30c0ef1`）

### 1. 真实技术栈与入口
- **后端**：Python 3.12 + FastAPI + Uvicorn + WebSockets + httpx + Pillow（无前端构建步骤，`requirements.txt` 仅 6 个依赖）。
- **核心三件套**：
  - [server.py](../server.py)（4,395 行）：HTTP/WS 接口、SQLite 持久化、Prompt 拼装、API/CLI 线路调度、用量记账、群聊/私聊/日记/投票/相片墙/主循环。
  - [world.py](../world.py)（2,453 行）：冰箱、做饭、外出、社交关系（`rel`）、心情/精力、`world_log`、上网刷手机（`browse`）、小世界心跳 `tick()`。
  - [static/index.html](../static/index.html)：单文件前端（房间视图、群聊、成员管理、后台手机只读视图、相片墙、投票、用量统计）。
- **现有存储**（SQLite 单文件 `data/chat.db`，见 [server.py](../server.py#L96-L115) 与 [world.py](../world.py#L97-L118)）：
  - `server.py` 建表：`users`、`sessions`、`messages`、`kv`、`gemini_cli_daily`、`usage`、`summaries`、`diary`、`groups`。
  - `world.py` 建表：`pantry`、`world_log`、`things`、`notes`、`rel`、`dishes`、`plans`、`alarms`。
- **现有模型与 CLI 线路**（[server.py](../server.py#L1658-L1673)）：
  - `PROVIDERS`: `mock`, `api` (OpenAI 兼容，含 DeepSeek), `anthropic_api`, `gemini_api`, `claude_cli`, `codex_cli`, `grok_cli`, `agy_cli`。
  - `WEB_PROVIDERS`: `claude_cli`, `codex_cli`, `grok_cli`, `agy_cli`, `gemini_api`。

### 2. 上游实测关键发现（为什么不用推倒重写）
1. **CLI 已经是现成的，但被锁死成“一次性无状态文本生成器”**  
   - [run_cli](../server.py#L1217-L1253)：每次调用都在 `tempfile.TemporaryDirectory()` 里执行，完事就销毁。
   - [gen_claude_cli](../server.py#L1264-L1308)：传了 `--no-session-persistence`、`--system-prompt CLAUDE_CHAT_SYSTEM`，并且明确 `--disallowedTools Bash Edit Write ...` 禁用了所有写文件和执行工具。
   - [gen_codex_cli](../server.py#L1315-L1335)：传了 `-s read-only` 和 `--ephemeral`。
   - [gen_agy_cli](../server.py#L1430-L1468)：支持 `stream-json` 长 Prompt，但同样只挂载临时空目录。
2. **Gemini 预算熔断与 Prompt 缓存已经做得非常扎实**  
   - [gen_gemini_api](../server.py#L1595-L1650) 和 [gemini_budget](../server.py#L1583-L1592) 已经内置月度 USD 封顶、超软上限自动降级（`strong_until_usd`）、`agy_cli` 每日调用次数上限（`gemini_cli_daily`），并把 [build_prompt](../server.py#L969-L1035) 的慢变部分（人设、世界观、样式、长期记忆、最近日记）排在时钟与对话前面，方便命中前缀缓存（Gemini 4 需 ≥4096 tokens）。
3. **“打工人腔”规避方案上游已经验证过一半**  
   - [gen_claude_cli](../server.py#L1260-L1278) 已经用 `CLAUDE_CHAT_SYSTEM` 剥离编程 CLI 的工程助手系统提示词，但如果你以后让 CLI 在工作区真正写代码/装包，必须把 **日常聊天（社交脑）** 和 **持久工作区执行（干活手）** 拆成两个调用模式，否则要么聊不出活人感，要么干不了活。
4. **单执行锁与“沉默权”已存在，但调度仍是固定心跳**  
   - [speak](../server.py#L2078-L2143) 已用 `locks.setdefault(aid, asyncio.Lock())` 防止单个 AI 并发回复；[impulse](../server.py#L2151-L2165) 也已支持 `[不说话]`。
   - 但 [life_loop](../server.py#L2462-L2474) 固定每 `tick_seconds`（默认 60s）轮询 `world.tick()`（[world.py](../world.py#L2434-L2453)），缺少“AI 自己预约下次醒来时间”与“跨天项目状态”。
5. **现有挂载方式对“零痛迁移”还差一步**  
   - 上游原始 [docker-compose.yml](../docker-compose.yml) 直接把整个代码目录 `.:/app` 挂进容器，状态分散在 `data/`、`memory/`、`personas/`、`config.json`、`.env` 五处；并且 [server.py](../server.py#L97) 默认没显式开启 SQLite `WAL` 模式。

### 3. 模块处置表

| 上游模块 / 文件 | 处置 | 说明 |
| :--- | :--- | :--- |
| `static/index.html` | **直接复用** | 聊天、房间状态、成员管理、手机只读视图、投票、相片墙、用量统计直接用 |
| `server.py`：`generate()` / `usage` / `gemini_budget()` | **直接复用** | 线路路由、fallback 冷却、Token/费用记账、Gemini 软硬上限已够用 |
| `server.py`：`write_diary()` / `maybe_diaries()` | **最小改造** | 复用睡前整理流程，增加“关系文件 + 明日未完成目标”回写 |
| `server.py`：`run_cli()` / `gen_*_cli()` | **最小改造** | 新增“持久工作区模式（`mode="work"`）”，保留原有“聊天轻量模式（`mode="chat"`）” |
| `server.py`：`life_loop()` / `impulse()` | **最小改造** | 在固定心跳里加入 `next_wakeup`、`interruptible`、`AWAY` 外出锁检查 |
| `server.py`：`memory_text()` / `build_prompt()` | **最小改造** | 统一指向 `./data/residents/<id>/`，严格区分私人目录与公共区 |
| `world.py`：`tick()` / `world_log` / `browse()` | **最小改造** | 保留小世界日常，把“客观 `world_log`”与“主观个人记忆”显式隔开 |
| `habitat.py`（Phase 1 已新增） | **新增模块** | 4 件套居民灵魂包、`commons/` 公共区、凭据剥离工作环境、每日工作配额熔断 |
| `runtime/arena.py`（Phase 3 规划） | **新增模块** | 外部「斗蛐蛐」适配器：`AWAY` 锁、灵魂投影导出、战报回写记忆与公告板 |
| `docker-compose.yml` + `.devcontainer/` | **已新增/调整** | 收口 `./data/` 单卷 + Codespaces 加速验证环境 |

---

## 二、最小改动清单（Phase 1 → Phase 3）

### Phase 1：持久化本体 + 异构驱动（API 社交脑 + CLI 干活手）

1. **精简版「4 件套」居民灵魂包**（砍掉过度设计的 6 类记忆和 15 个碎片文件）
   每个居民在 `./data/residents/<agent_id>/` 下只保留 4 样核心东西：
   ```text
   data/residents/<agent_id>/
   ├── origin.md          # 固定人格底色（房东只读维护，防长跑漂移）
   ├── state.json         # 当前状态：status(HOME|WORKING|AWAY) / interruptible / next_wakeup / current_goal / work_calls_today
   ├── memory/            # 按天日记 YYYY-MM-DD.md + 工作日志 work_YYYY-MM-DD.md
   ├── relationships/     # 对其他室友的印象：<other_id>.md（含来源标记，如 diary / observation）
   └── workspace/         # 真实持久化私人目录（草稿、脚本、小工具、半成品项目）
   ```
   公共空间统一放在 `./data/commons/`：
   ```text
   data/commons/
   ├── board/             # 公告板、斗蛐蛐战报、新闻
   ├── shared/            # 共享文件夹、成品发布区、公共工具说明
   └── projects/          # 协作项目区（可放本地 Git 仓库）
   ```

2. **解耦「居民身份 ≠ 模型 ≠ 服务账号 ≠ 运行环境」**
   - 在 `config.json` 的每个 `agent` 配置里增加可选字段（向后兼容上游字段）：
     - `resident_dir`: 默认 `./data/residents/<id>`
     - `chat_route`: 日常聊天、社交、日记使用的轻量路线（**推荐走 API**，如 DeepSeek / Gemini Flash / GPT-mini，保留人设、低成本、无打工人腔）
     - `work_route`: 居民决定动手做东西/查资料时调用的干活路线（**可走 `codex_cli` / `claude_cli` / `agy_cli` 或带工具循环的 API**）
     - `account_group`: 服务账号配额组（避免多个居民共用同一订阅账号时互相打爆额度）
     - `work_max_daily`: 每日深度工作任务硬上限（默认 `3`）

3. **改造 [run_cli](../server.py#L1217-L1253) 支持双模式**
   - `mode="chat"`（沿用上游现有逻辑）：临时目录 + 只读 + `--ephemeral` / `--no-session-persistence` + `CLAUDE_CHAT_SYSTEM`，用于快速低开销聊天。
   - `mode="work"`（新增）：
     - `cwd` 指向 `data/residents/<id>/workspace/`（不再销毁）；
     - 保留会话目录 `workspace/.sessions/`，允许在 `workspace/` 内读写与运行脚本；
     - 通过 `habitat.build_work_env()` 彻底剥离宿主机 API Key（`OPENAI_API_KEY`、`ANTHROPIC_API_KEY`、`GEMINI_API_KEY`、`AIHOUSE_*_API_KEY` 等）；
     - Linux 下使用 `start_new_session=True` + `os.killpg` 确保超时能连同子进程树一起强杀。

---

### Phase 2：自主思考 + 空间权限 + 成本熔断

1. **升级 [life_loop](../server.py#L2462-L2474) 与 [impulse](../server.py#L2151-L2165)：事件驱动 + 自主预约唤醒**
   - 在 `state.json` 里维护：`next_wakeup`、`interruptible`、`status`（`HOME` / `WORKING` / `SLEEPING` / `AWAY`）。
   - 保持 [impulse](../server.py#L2151-L2165) 的**显式沉默权**：`[不说话]` / `IDLE` 是一等公民。
   - 加一道**低成本门控**：唤醒时先用便宜模型（例如 Gemini Flash）结合 `state.json` + 未读事件 + 未完成目标，做四选一：`IDLE` / `CHAT` / `WORK` / `REFLECT`。

2. **客观世界事实 ≠ 主观个人记忆**
   - 上游 `chat.db` 里的 `world_log` 只作为**房东/世界系统的客观日志**，**禁止全量塞进所有 AI 的 Prompt**。
   - [build_prompt](../server.py#L969-L1035) 只注入该居民本人“在场看到的、别人告诉她的、或她自己刷到的”内容；在 `relationships/<other_id>.md` 中标注信息来源（`亲眼` / `听说` / `推测`）。
   - 睡前整合结束后执行一次自动 `git commit`（本地时光机，人设漂移或文件弄乱可随时回滚）。

3. **四道硬熔断（必须写在代码外层，不靠 AI 自觉）**
   - **单次工作最大轮数上限**：例如 `work_max_turns = 12`。
   - **单次执行超时强杀**：Windows `taskkill /T /F`，Linux `os.killpg`。
   - **每日预算硬封顶**：按居民/账号组的每日 Token 与费用硬上限。
   - **磁盘配额 + 网页注入边界**：共享 `uv` / `pnpm` 缓存目录；抓取外部网页正文时统一包裹 `<untrusted_web_content>...</untrusted_web_content>` 并禁止直接触发系统写操作。

---

### Phase 3：外部「斗蛐蛐」适配器（Arena Adapter）

把外部活动（辩论、编程对抗、狼人杀/推理、游戏比赛、MC）抽象成独立插件 `runtime/arena.py`，不污染主循环：

1. **三种参赛模式**
   - `self`（**本人参加**）：拉出前给 `state.json` 上锁 `status="AWAY"`，暂停该居民日常唤醒；赛后战报写回 `memory/` 与 `relationships/`。
   - `clone`（**活动分身**）：复制只读灵魂快照出去比赛，赛后仅把筛选后的战报与作品带回，适合高风险活动。
   - `eval`（**纯模型评测**）：不带记忆与人设，统一 Prompt/工具评测底层模型能力。
2. **最小接口协议**
   - `export_projection(agent_id, mode) -> dict`：导出 `origin.md` + 近期日记摘要 + 对同场对手的 `relationships/*.md` 印象。
   - `import_debrief(agent_id, match_id, summary, rel_deltas, artifacts)`：写回居民 `memory/arena_<match_id>.md`、更新对对手的印象、贴一份简短战报到 `data/commons/board/`，最后解除 `AWAY` 锁。

---

## 三、零痛迁移与低成本运行方案

### 1. 单卷 `./data/` 收口 + SQLite WAL
- 代码仓库保持纯净；所有可变状态全部挂在 `./data/` 下：
  ```text
  data/
  ├── chat.db            # 原有 SQLite（已开启 PRAGMA journal_mode=WAL;）
  ├── config.json        # 居民与线路配置（环境变量覆盖优先）
  ├── residents/         # 全部居民灵魂包与工作区
  ├── commons/           # 公共设施与作品
  ├── uploads/           # 图片与表情包上传
  └── backups/           # 自动备份归档
  ```
- **迁移三步走**：新机器 `git clone` → 拷贝 `./data/` 与 `.env` → `docker compose up -d`。

### 2. GitHub Codespaces 快速验证
仓库已内置 [.devcontainer/devcontainer.json](../.devcontainer/devcontainer.json)。直接点 **Code → Codespaces → Create codespace**，即可使用 2C 8GB（每月 60 小时免费）做开发与时间加速验证。

### 3. 每日自动冷备思路（防免费云突然关机/删号）
每天在 `maybe_diaries()` 结束后（或宿主机 cron），执行一次轻量备份：
1. 对 SQLite 做在线安全快照：`sqlite3 data/chat.db ".backup data/backups/chat.db"`。
2. 在 `data/residents/`（排除 `workspace/node_modules`、`.venv`、大缓存）和 `data/commons/` 执行 `git add -A && git commit -m "house YYYY-MM-DD" && git push` 到**你的 GitHub 私有仓库**。
3. 图片/大产物可选同步到 **Cloudflare R2**（每月 10GB 免费存储 + 免出站流量费）。

---

## 四、首批 3 居民试点方案（Gemini + GPT + DeepSeek）

| 居民 | `chat_route`（日常社交脑） | `work_route`（干活手） | 定位与互补作用 |
| :--- | :--- | :--- | :--- |
| **Gemini** | `gemini_api`（Flash / Pro 混用） | `gemini_api`（带搜索）或 `agy_cli` | 长记忆、爱查资料整理公共区；**同时兼职全屋低成本门控 & 摘要小工**（省钱） |
| **GPT** | `api`（GPT 轻量档） | `codex_cli`（`mode="work"`） | 动手实干派，负责搓小工具、改小屋内部小网页、参加编程/策略斗蛐蛐 |
| **DeepSeek** | `api`（DeepSeek Chat） | `api` + 受限工具循环（按需） | 中文语感与吐槽张力强，负责破冰、抬杠、制造观点碰撞，治好“全员礼貌复读机” |

### 起步保守预算参数（防半夜烧钱）
- **自主唤醒**：每人每天 `next_wakeup` 最小间隔 ≥ 30 分钟，主动发言/自主思考上限 `24 次/天`。
- **深度工作（`WORK`）**：同时最多 `1` 个居民执行（串行排队），单次超时 `180~300 秒`，最大 `12` 轮，每人每天最多 `3` 次。
- **睡前整合**：每晚 `1` 次，用 Gemini Flash 统一压缩日记与关系变化。

### 7 天观察验收清单
- [ ] **第 1~2 天（持久化）**：重启容器后，GPT 昨天在 `workspace/` 里写下的半成品文件是否仍在，她能否继续接着改？
- [ ] **第 3 天（信息差与活人感）**：把一件事只私聊告诉 DeepSeek，看 Gemini 和 GPT 是否保持“不知道”的状态；群聊有没有陷入无营养夸夸复读？
- [ ] **第 4~5 天（自主性与沉默权）**：连续 12 小时不发人类消息，看她们是否有人选择 `[不说话]`、有人主动去查资料或续写项目？
- [ ] **第 6 天（斗蛐蛐闭环）**：手动触发一次辩论/小比赛副本，验证 `AWAY` 锁、赛后战报回写 `memory/` 和公告板，看第二天日常聊天会不会自然提起比赛结果。
- [ ] **第 7 天（迁徙演练）**：从 `./data/` 备份在另一个目录/容器里重建一次小屋，确认记忆、聊天、作品 100% 恢复。
