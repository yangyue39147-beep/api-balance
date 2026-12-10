# API 余额 · api-balance

一个 MiniMax Code 插件：在输入框上方常驻一行**当前模型所属供应商的 API 余额**。你在用哪家的模型，它就显示哪家的钱；切换模型，余额跟着换。

``
DeepSeek · ¥26.92      [刷新余额]
MiniMax · ¥18.80       [刷新余额]
智谱 · ¥9.77           [刷新余额]
``

## 为什么需要它

对话时看不到钱。余额躺在各家的控制台网页里，每次想确认还剩多少都得切出去登录、找页面。这个插件把这件事搬进对话窗口：

- 读取当前会话真正在用的模型，反查它在 `~/.minimax/config.yaml` 里对应的 provider（baseURL + apiKey）；
- 调用**该供应商自己的余额接口**，把结果画成一行字，点「刷新余额」可立即重查；
- 没有公开余额接口的厂商（OpenAI / Anthropic / Gemini 等）明确显示「不支持」——**宁可不说，也不乱猜一个数字**。

## 支持的供应商

| 供应商 | 接口 | 状态 |
|---|---|---|
| DeepSeek | `GET /user/balance` | ✅ 已用真实账户实测 |
| MiniMax | `GET /account/query_balance`（注意不在 `/v1` 下） | ✅ 已用真实账户实测 |
| MiniMax 订阅 Key（`sk-cp-`） | `GET /v1/token_plan/remains` → 剩余百分比 | ✅ 已用真实账户实测 |
| 智谱 BigModel（bigmodel.cn） | `GET /api/biz/account/query-customer-account-report` | ✅ 已用真实账户实测（控制台内部接口，非官方公开 API） |
| 智谱 z.ai 国际站 | 同上端点，best-effort 尝试，USD | ⚠️ 未实测 |
| Moonshot / Kimi | `GET /v1/users/me/balance` | ⚠️ 按官方文档实现，未实测 |
| SiliconFlow | `GET /v1/user/info` | ⚠️ 按官方文档实现，未实测 |
| OpenRouter | `GET /api/v1/credits`（credits − usage） | ⚠️ 按官方文档实现，未实测 |
| 其它任意厂商 | 见[自定义供应商](#自定义供应商无需改代码) | ➕ 无需改代码 |

几点说明：

- 标 ⚠️ 的适配器暂时没有可用账号做真机验证，实现以各家官方文档为准；如果对不上，欢迎提 issue 并附上返回体。
- 智谱的余额走的是控制台内部接口（社区工具 CodexBar、dsh-usage-dock 亦采用），官方未发布文档。平台改版可能导致失效，届时适配器会优雅降级回「不支持」，不会报错。
- OpenAI / Anthropic / Gemini / 通义 / 豆包等确实没有公开的余额查询接口，本插件不做假数据。

## 安装

1. 把整个目录复制到 MiniMax Code 的本地插件目录：

   ```
   Windows   %USERPROFILE%\.minimax\plugins\api-balance\
   macOS     ~/.minimax/plugins/api-balance/
   ```

2. 重启 MiniMax Code，在插件列表里确认 **API 余额** 已启用。

依赖：Python 3.9+。`PyYAML` 可选——没装时插件用内置的极简解析器读 `config.yaml`，功能不减。

> `balance.mcp.json` 里的启动命令是 Windows 的 `py -3`；macOS / Linux 请改成 `python3`。
> 仓库不含二进制文件：`icon.png` 由 `py -3 tools/make_icon.py` 生成（没有图标也能正常运行）。

## 自定义供应商（无需改代码）

任何只要有一条可用余额接口的厂商，都可以在不动代码的情况下接入：把 `balance-providers.example.json` 复制为 `balance-providers.json`（已在 .gitignore 里），写一条配置即可。

```json
{
  "providers": [
    {
      "id": "acme",
      "label": "Acme AI",
      "match": "acme.example",
      "path": "/v1/balance",
      "auth": "bearer",
      "amount_paths": ["data.balance", "balance"],
      "cash_paths": ["data.cash_balance"],
      "currency": "CNY"
    }
  ]
}
```

| 字段 | 说明 |
|---|---|
| `match` | 域名片段（大小写无关），匹配 `config.yaml` 里的 `baseURL` |
| `path` | 追加在域名后的路径 |
| `auth` | `bearer`（默认）/ `x-api-key` / `query` |
| `header` | `auth=query` 或 `x-api-key` 时的参数名，默认 `Authorization` / `api_key` |
| `amount_paths` | 返回值里的取值路径，按顺序取第一个非空值，支持 `data.items.0.amount` 这类下标写法 |
| `cash_paths` / `voucher_paths` | 可选，现金与代金券分项 |
| `currency` | `CNY` / `USD` / `EUR`，决定显示的货币符号 |

也可以用环境变量 `BALANCE_PROVIDERS_FILE` 指向别的配置文件。

## 刷新机制与请求预算

余额查询是真实的 HTTP 请求，插件做了完整的预算控制，避免多对话场景把外网接口打爆：

| 项目 | 值 |
|---|---|
| 定时轮询 | 每个对话每 10 秒 |
| 全局预算 | 每分钟最多 18 次（宿主硬上限 60 次/分钟，留足余量） |
| 事件触发 | 会话开始 / 每轮结束 / 切换模型后 |
| 去抖 | 同一对话 3 秒内不重复；同一对话不并发 |
| 供应商缓存 | 同一 provider 20 秒内复用，多对话不会重复打外网 |
| 手动刷新 | 点「刷新余额」立刻查，不排队 |

对上游只发 GET 请求，不重试会造成重复扣费的调用；瞬时错误（超时 / 429 / 5xx）按固定退避重试三次。

## 为什么模型切换能立刻生效

宿主给的 `ctx.session.model` 是 **Invocation 开始时的快照**，切换后一段时间内仍指向旧模型。插件改为读运行时的实时状态（`~/.minimax/v2/sqlite/runtime-state.sqlite` 里 `effectiveModel`），所以切完模型，下一次轮询就是新供应商的数据。读不到时（非 MiniMax Code 环境、数据库被锁）自动回退到传入的模型参数，不会报错。

## 隐私与安全

- 只向 `config.yaml` 里那个 provider 自己的域名发请求，不带任何第三方；
- 不发遥测、不写日志文件；密钥只在本机进程内存里用于这一次请求；
- 读取本地文件仅有两处：`~/.minimax/config.yaml`（取 baseURL / apiKey）和 runtime 数据库（取当前模型）；
- `balance-providers.json` 在 .gitignore 里，自定义配置不会被提交到仓库。

## 常见问题

**显示「不支持」是什么意思？**
当前供应商没有内置或自定义的余额适配器。厂商确实没有公开接口就只能去控制台看；如果它有接口，按上文自定义供应商一节加一条 JSON 即可。

**显示「需查看」是什么意思？**
有适配器但这次查询没有拿到可用数据（密钥无效、接口改版、网络失败等）。点「刷新余额」重试；持续失败时可在 issue 里附上时间点，便于排查。

**订阅类套餐（如 MiniMax Token Plan、智谱 Coding Plan）能显示余额吗？**
MiniMax 订阅 Key 显示剩余百分比（已实测）；智谱 Coding Plan 的套餐额度窗口暂不支持，目前只能显示按量付费账户的现金余额。

## 开发

```bash
py -3 tests/test_providers.py     # 适配器离线测试（13 项，不联网）
```

- 新增内置供应商：在 `providers.py` 的 `BUILTIN_ADAPTERS` 里加一条 `{id, label, match, fetch}`。`fetch(base_url, api_key, name, spec)` 返回 `{ok, currency, total, cash?, voucher?, owed?, source, via}`；
- 每个适配器至少配一条离线测试：在 `tests/test_providers.py` 里用 `fake(status, payload)` 注入固定返回，断言解析结果；
- 适配器失败一律走 `failure()` 优雅降级，绝不抛异常打断宿主。

## 许可

MIT
