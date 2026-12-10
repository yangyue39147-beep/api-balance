# API 余额 · api-balance

在 MiniMax Code 的输入框上方显示**当前模型所属供应商的 API 余额**，切换模型即时跟随，默认每 10 秒自动刷新一次。

- **开箱支持 6 家厂商**：DeepSeek、MiniMax（含订阅 Key）、智谱 BigModel、Moonshot / Kimi、SiliconFlow、OpenRouter
- **3 家已用真实账户实测**：DeepSeek、MiniMax、智谱 BigModel；其余按官方文档实现，接口对不上时优雅降级，绝不乱猜数字
- **零代码扩展**：任何新厂商只需在 `balance-providers.json` 里写一条 JSON（域名 + 路径 + 取值路径），不用改代码
- **隐私**：只向 `config.yaml` 里该供应商自己的域名发请求，密钥只在本机进程内存里用一次，无遥测、无日志


## 它解决什么

对话时看不到钱。这个插件读当前会话真正在用的模型，反查它在 `~/.minimax/config.yaml` 里对应的 provider，
再调用**该供应商自己的余额接口**，把结果画成一行：

```
DeepSeek · ¥26.92      [刷新余额]
MiniMax · ¥18.80       [刷新余额]
智谱 · ¥9.77           [刷新余额]
```

换模型 → 这一行自动换成新供应商的余额，不用手动改配置。

## 支持的供应商

| 供应商 | 接口 | 状态 |
|---|---|---|
| DeepSeek | `GET /user/balance` | ✅ 已实测 |
| MiniMax | `GET /account/query_balance`（注意不在 `/v1` 下） | ✅ 已实测 |
| MiniMax 订阅 Key (`sk-cp-`) | `GET /v1/token_plan/remains` → 剩余百分比 | ✅ 已实测 |
| Moonshot / Kimi | `GET /v1/users/me/balance` | ⚠️ 按官方文档实现，未实测 |
| 智谱 BigModel（bigmodel.cn） | `GET /api/biz/account/query-customer-account-report` | ✅ 已实测（控制台内部接口，非官方公开 API） |
| 智谱 z.ai 国际站 | 同上端点，best-effort 尝试 | ⚠️ 未实测 |
| SiliconFlow | `GET /v1/user/info` | ⚠️ 按官方文档实现，未实测 |
| OpenRouter | `GET /api/v1/credits`（credits − usage） | ⚠️ 按官方文档实现，未实测 |
| 其它 | 见下文自定义 | ➕ 可自行添加 |

标 ⚠️ 的适配器没有可用账号验证，接口按各家文档实现；如果对不上，欢迎提 issue 附返回体。

**OpenAI / Anthropic / Gemini 等没有公开的余额接口**，插件会显示「不支持」而不是乱猜一个数字。智谱的余额走的是控制台内部接口，官方未发布文档，平台改版可能导致失效，届时会优雅降级回「不支持」。

## 安装

1. 把这个目录复制到 MiniMax Code 的本地插件目录：

```
Windows   %USERPROFILE%\.minimax\plugins\api-balance\
macOS     ~/.minimax/plugins/api-balance/
```

2. 重启 MiniMax Code，在插件列表里确认 **API 余额** 已启用。

依赖：Python 3.9+。`PyYAML` 可选——没装时插件用内置的极简解析器读 `config.yaml`，功能不减。

> `balance.mcp.json` 里启动命令是 Windows 的 `py -3`。macOS / Linux 请改成 `python3`。
>
> 仓库里不含二进制文件：`icon.png` 由 `py -3 tools/make_icon.py` 生成（没有图标也能正常运行）。

## 自定义供应商（无需改代码）

把 `balance-providers.example.json` 复制为 `balance-providers.json`（已在 .gitignore 里），按需填写：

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
| `amount_paths` | 返回值里的取值路径，按顺序取第一个非空值，支持 `data.items.0.amount` |
| `cash_paths` / `voucher_paths` | 可选，现金与代金券分项 |
| `currency` | `CNY` / `USD` / `EUR`，决定显示的货币符号 |

也可以用环境变量 `BALANCE_PROVIDERS_FILE` 指向别的配置文件。

## 刷新频率与请求预算

| 项目 | 值 |
|---|---|
| 定时轮询 | 每个对话每 10 秒 |
| 全局预算 | 每分钟最多 18 次（宿主硬上限 60 次/分钟，留足余量） |
| 事件触发 | 会话开始 / 每轮结束 / 切换模型后 |
| 去抖 | 同一对话 3 秒内不重复；同一对话不并发 |
| 供应商缓存 | 同一 provider 20 秒内复用，多对话不会重复打外网 |
| 手动 | 点「刷新余额」立刻查，不排队 |

## 为什么模型切换能立刻生效

宿主给的 `ctx.session.model` 是**Invocation 开始时的快照**，切换后一段时间内仍指向旧模型。
插件改为读运行时的实时状态（`~/.minimax/v2/sqlite/runtime-state.sqlite` 里 `effectiveModel`），
所以切完模型下一次轮询就是新供应商的数据。

读不到时（非 MiniMax Code 环境、数据库被锁）自动回退到传入的模型参数，不会报错。

## 隐私

- 只向 `config.yaml` 里那个 provider 自己的域名发请求，不带任何第三方。
- 不发遥测、不写日志文件；密钥只在本机进程内存里用于这一次请求。
- 读取本地文件仅有两处：`~/.minimax/config.yaml`（取 baseURL / apiKey）和 runtime 数据库（取当前模型）。

## 开发

```bash
py -3 tests/test_providers.py     # 适配器离线测试（11 项，不联网）
```

扩展新供应商：在 `providers.py` 的 `BUILTIN_ADAPTERS` 里加一条 `{id, label, match, fetch}`。
`fetch(base_url, api_key, name, spec)` 返回 `{ok, currency, total, cash?, voucher?, owed?, source, via}`。

## 许可

MIT
