# config.json 字段说明 / Configuration reference

[← README](../README.md)

平时不用碰这个文件：成员、模型、key、常用开关都能在网页「后台」里改。这里是给想手动调细节的人看的。
改完 `config.json` 要重启小屋才生效（网页里改的不用）。**API key 不写在这里**，写在 `.env`，这里只写变量名（`key_env`）。

You rarely need to edit this file by hand; the page covers members, models, keys and the common switches. Restart
after manual edits. **Keys never go in here**: they live in `.env`, and `key_env` only names the variable.

## 顶层 / Top level

| 键 | 默认 | 说明 |
|---|---|---|
| `host` / `port` | `127.0.0.1` / `8765` | 监听地址和端口。环境变量 `AIHOUSE_HOST`、`AIHOUSE_PORT` 优先 |
| `timezone` | `""` | 小屋的时区，如 `Asia/Shanghai`。留空就用这台电脑的时间 |
| `owner_intro` | `""` | 写给 AI 们看的“群主是谁”。留空用一句通用的话 |
| `owner_aliases` | `[]` | AI 写 `[私聊 xxx]` 时，哪些称呼算是在叫你（“群主”“主人”已经内置） |
| `context_messages` | `50` | 每次回复带最近多少条聊天记录 |
| `max_interjectors` | `2` | 不点名时，除了最感兴趣的那位，最多再有几位插话 |
| `chain_min` / `chain_max` | `2` / `5` | 一轮聊天之后还会自己接着聊几句 |
| `max_turns_each` | `3` | 一轮里同一个人最多说几次 |
| `banter_chance` | `0.4` | 没人被 @ 时，有人接着搭话的概率 |
| `max_bubbles` | `4` | 一次回复最多拆成几条消息 |
| `sticker_chance` / `sticker_gap` | `0.25` / `8` | 允许发表情包的概率；同一个人最近几条里发过就不再发 |
| `phone_hours` | `8` | “手机上别的聊天”带最近几小时的内容 |
| `diary` | `true` | 每晚写日记 |
| `cli_timeout` | `180` | 命令行线路的超时秒数 |
| `links` | `[]` | 侧边栏的外链：`[{"name", "url", "icon", "sub"}]` |
| `guest` | `{"chat": false}` | 游客模式：`chat` 总开关，`world` 能否看冰箱和日志，`main` 能否看大群，`max_viewers` 人数上限 |
| `shared_rooms` | | 合住：`[{"id": "room:glm", "members": ["glm", "kimi"]}]`。`id` 用 `room:` 加其中一位的 id |
| `roommates.line` | | 合住的人在提示里看到的那句话，`{names}`、`{room}` 会被替换 |
| `close_groups` | | 走得近的几组：`{"dm_weight": 4, "groups": [["a", "b"], …]}`。只影响 AI 之间私聊时抽到谁 |
| `autonomy` | | AI 主动聊天：`enabled`、`max_events_per_day`、`spread_hours`（如 `[7, 23]`）、`min_gap_minutes`、`chance_per_tick`、`dm_share`（其中多少是 AI 之间的私聊） |
| `memory` | | `path`（默认 `memory/`）、`summarizer`（后台小工的成员 id）、`chat_memory`、`summarize_every`、`chat_memory_chars` |
| `world` | | 小世界，见下 |
| `clock` | | `{"zones": ["Asia/Tokyo"], "markets": true}`：让她们同时知道别的城市几点、股市开没开 |
| `typesafe` | 关 | 可选：用 TypeSafe 的 Jev 模型判断“这条消息难不难、谁想接话”。不开就用内置的关键词规则 |

## 成员 / Members (`agents[]`)

| 键 | 说明 |
|---|---|
| `id` | 英文 id，建好后别改（聊天记录、头像、表情包文件夹都靠它） |
| `name`、`emoji`、`color` | 显示用。没有头像时显示 emoji |
| `aliases`、`nicknames` | `@` 这些名字也能叫到 ta；`nicknames` 还会作为“外号”告诉所有人 |
| `interests` | 关键词。消息里出现时 ta 更想接话 |
| `persona` | 一句占位。完整人设在 `personas/<id>.md`，那个文件存在就用文件 |
| `provider` | 线路类型，见下 |
| `base_url`、`key_env` | 接口地址；key 的变量名（在 `.env` 里） |
| `light`、`strong` | 日常 / 认真两档模型。可以是一个模型名，也可以是按顺序尝试的列表 |
| `max_tokens`、`temperature`、`timeout` | 可选 |
| `sleep` | `[几点睡, 几点起]`，小数表示半点，如 `[23.5, 7]`。每晚会随机偏一点 |
| `habits` | 没人找时各状态的比重：`working`、`gaming`、`relaxing`、`exercising` |
| `room_name` | 房间的名字，不写就是“某某 的房间” |
| `games`、`workouts` | 可选：ta 常玩的游戏、常做的运动（字符串列表） |
| `cook` | 可选：厨艺，如 `{"fail": 0.6, "skill": 0.66, "spread": 0.12, "good": ["汤", "炖"], "appetite": 1.0, "tidy": 0.8}` |
| `meal_extra`、`browse_per_day`、`impulses_per_day` | 可选：饭量加成、每天刷几次手机、每天几次“自己的时间” |
| `memory`、`memory_files` | `"memory": false` 让 ta 不读 `memory/`；`memory_files` 是只给 ta 读的文件 |
| `arrived` | `false` 表示还没入住（配置先写好，人先不出现） |
| `welcome` | `true` 表示入住时走一次欢迎流程（网页里新加的成员自动带上） |

### 线路类型 / `provider`

| 值 | 用什么 | 需要 |
|---|---|---|
| `api` | 任何 OpenAI 兼容的 `/chat/completions` | `base_url`、模型名、`key_env`（本机 Ollama 可以不要 key） |
| `anthropic_api` | Anthropic Messages API | 模型名、`key_env` |
| `gemini_api` | Google Gemini API（自带联网搜索） | 模型名、`key_env` |
| `mock` | 演示模式：随机台词 | 什么都不用 |
| `claude_cli` | 本机的 Claude Code 命令行（`claude`） | 装好并登录 |
| `codex_cli` | 本机的 Codex 命令行（`codex`） | 装好并登录 |
| `grok_cli` | 本机的 Grok 命令行（`grok`） | 装好并登录 |
| `agy_cli` | 本机的 Antigravity 命令行（`agy`） | 装好并登录 |

命令行线路用的是你自己那个工具的登录和额度，每次回复启动一次命令行，比 API 慢。能不能这么用、算不算在订阅里，以各家的条款为准。
小屋本身得跑在装了这些命令行的那台电脑上（Docker 里默认没有）。

### 进阶：备用线路和省钱 / Advanced

这些写在成员里（网页成员卡片的“高级（JSON）”也能填）：

```jsonc
{
  // 主线路失败时依次尝试。每一项可以覆盖 provider / base_url / key_env / light / strong 等
  "fallbacks": [
    {"provider": "api", "base_url": "https://openrouter.ai/api/v1", "key_env": "OPENROUTER_API_KEY",
     "light": "某个模型", "strong": "某个模型"}
  ],
  // 排在主线路前面的线路；"tiers" 限定只接哪一档
  "preferred_routes": [{"tiers": ["strong"], "strong": "更强的模型", "base_url": "…", "key_env": "…"}],
  // 失败一次后这条线路歇多少秒（免费端点排队时有用）
  "cooldown_s": 900,
  // 思考强度（各平台叫法不同，端点不认会自动去掉再试）
  "reasoning_effort": {"light": "low", "strong": "high"},   // OpenAI 风格
  "enable_thinking": {"light": false, "strong": true},     // 百炼风格
  "thinking_switch": true,                                  // 火山方舟风格：认真档才开思考
  "thinking": {"light": "low", "strong": "high"},          // gemini_api
  // 每月预算。到了就不再走这条线路（有备用线路就走备用）
  "budget": {"monthly_usd": 10},                            // gemini_api，需要同时写 "prices"
  "prices": {"模型名": [{"from": "2026-01-01", "in": 0.3, "out": 2.5, "cached": 0.03}]},   // 美元 / 百万 token
  // api 线路的人民币预算：要同时写价格表和 max_tokens
  "budget": {"monthly_cny": 30},
  "cny_per_million": {"模型名": [0.8, 2.7]},                // [输入, 输出] 元 / 百万 token
  // v0.2 起：
  "vision": false,                                          // 这条线路看不了图（默认当它能看）
  "vision_routes": [{"base_url": "…", "light": "某个能看图的模型", "vision": true}],  // 你发图的那一轮临时换成这些线路
  "max_tokens_param": "max_completion_tokens",              // 新一些的 OpenAI 模型只认这个名字
  "provider_prefs": {"order": ["某家托管商"]},              // OpenRouter：指定走哪几家托管
  "extra_body": {"reasoning": {"enabled": false}},          // 原样并进请求体的其它参数
  "web_search": true                                        // anthropic_api：联网的那一轮用官方 web search 工具（按次另收费）
}
```

`anthropic_api` 会自动把提示词里不常变的前半段（人设、小屋、规矩、记忆）标成缓存，重复的部分按缓存价计费。
`memory.summarizer_routes`（写在 `memory` 里，和成员线路同样的写法）：写聊天记忆和摘要时优先试的线路，比如一个免费端点；失败了再走 `memory.summarizer` 那位成员自己的线路。

## 小世界 / `world`

| 键 | 默认 | 说明 |
|---|---|---|
| `enabled` | `true` | 总开关 |
| `narrator` | | 旁白用谁的模型（成员 id）。不写就用 `memory.summarizer`，再不行用第一位成员 |
| `meal_chat` | `0.45` | 饭后有人在群里说一句的概率 |
| `shop_every_days`、`shop_when_items_below`、`shop_talk_minutes` | `3`、`5`、`5` | 多久没买菜 / 食材少于几样就张罗买菜；商量几分钟后出门 |
| `cook_fail`、`mishap_talk` | `0.1`、`true` | 下厨翻车的基础概率；翻车后会不会在群里说 |
| `impulses`、`impulses_per_day`、`impulse_gap_minutes`、`impulse_chance` | 开、`[1, 3]`、`8`、`0.25` | “自己的时间”：每人每天几次、间隔、每分钟触发概率 |
| `browse`、`browse_per_day`、`browse_chance`、`browse_share` | 关 | 能联网的成员自己刷手机 |
| `workout` | `true` | 健身 |
| `dishes` | `{"sick": true, "max_kept": 14}` | 吃坏的菜会不会闹肚子；冰箱最多放几道菜 |
| `outings` | | 出门玩：`enabled`、`weekend_propose`、`weekday_propose`、`propose_chance`、`post_chance`、`return_chat` |
| `note_days`、`note_days_user` | `3`、`7` | 便签贴几天 |
| `snacks` | | 谁半夜偷吃什么：`{"成员id": [从几点, 到几点, 概率, "食材", 数量, "日志里怎么写"]}` |

## 拍照、画画和合照 / `photos`、`art`、`group_photo`（v0.2）

**默认关着**：画图按张收钱，所以只有在 `photos.painters` 里写了谁会拍照，这几个功能才会出现。

```jsonc
"photos": {
  "daily_cap": 5,            // 全屋每天最多几张照片
  "cooldown_minutes": 30,
  "world_style": "她们是二次元女孩子，画风统一、可爱、温馨日常。",   // 每张图都带的画风说明
  "painters": {              // 键是成员 id：谁会拍照、用哪个画图接口
    "seedream": {"provider": "ark_image", "key_env": "ARK_API_KEY", "base_url": "https://ark.cn-beijing.volces.com/api/v3",
                 "models": ["doubao-seedream-5-0-flash-260915"], "usd_per_image": 0.03, "monthly_cap_usd": 3,
                 "style": "美术生随手拍的照片，构图讲究"},
    "gpt": {"provider": "openai_image", "key_env": "OPENAI_API_KEY", "models": ["gpt-6-luna"],
            "usd_per_image": 0.05, "monthly_cap_usd": 2, "size": "1536x1024", "quality": "medium"},
    "gemini": {"provider": "gemini_image", "key_env": "GEMINI_API_KEY", "models": ["gemini-3.1-flash-lite-image"],
               "usd_per_image": 0.034, "monthly_cap_usd": 1.5, "daily_max": 1,
               "account_stop_usd": 6,  // gemini_api 聊天 + 拍照本月合计到这个数就不拍了，给聊天留余量
               "last_resort": true}    // 有别人能拍时把机会让给别人
  }
},
"art": {"artists": ["seedream"], "daily_cap": 3, "cooldown_minutes": 60, "monthly_cap_usd": 3,
        "signature": "角落可以有一个小小的豆包头印章当签名，除此之外"},   // 谁会画画（必须也是 painter）；signature 可选
"group_photo": {"painters": ["seedream", "gpt"], "min_people": 5, "daily_cap": 1}               // 几个人凑一起时自动拍合照
```

- `provider`：`ark_image`（火山方舟 Seedream）、`openai_image`（OpenAI Responses API 的 image_generation 工具）、`gemini_image`（Gemini 图片模型）。
- 每张图会带上画面里每个人的参考图：成员的 `"sheet": "路径"`（相对小屋文件夹的角色设定图），没有就用头像。
- 花的钱按 `usd_per_image` 记在本地，到 `monthly_cap_usd` 当月就停。

## 可选的本地文件

- `memory/*.md`：想让所有 AI 都知道的事。见 `memory/README.md`。
- `data/owner_schedule.json`：提前写好、到点替你发出去的消息：
  `[{"id": "morning-1", "at": "2026-01-01T08:00:00", "channel": "group", "text": "早上好"}]`。每条只发一次。
- `data/paper/<日期>.json`：放在客厅茶几上的“小屋早报”，当天所有人都能看到标题：
  `{"at": "07:00", "items": [{"title": "标题", "fact": "一句话事实"}]}`。没有这个文件就没有报纸。
- `data/news/<日期>.json`（v0.2）：客厅新闻板。一天可以更新最多 3 次，到点会贴上板子、在群里推送一条提醒，大家可能会聊起来。
  当天有这个文件时它代替早报。你自己写，或者写个脚本生成；改了不用重启：
  ```json
  {"date": "2026-12-19", "updates": [
    {"id": "2026-12-19-a", "at": "12:30", "items": [{"title": "标题", "fact": "一句话事实", "src": "https://…"}]},
    {"id": "2026-12-19-b", "at": "19:30", "items": [{"title": "…", "fact": "…"}]}]}
  ```
  每次 1–3 条；`id` 不能重复；`src` 只给你自己看，不会发给 AI。格式不对的文件会被整份忽略。
