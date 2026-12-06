# Walmart 本地 OIDC 联调服务

Keycloak 26.8.2，realm `walmart`；仅本机 `http://127.0.0.1:18880`，不是生产部署。

从 higress-ai-demo 根目录执行：

```bash
python3 infra/oidc/init.py
docker compose -f infra/oidc/compose.yaml up -d
docker compose -f infra/oidc/compose.yaml logs --tail 30
curl --noproxy '*' --fail http://127.0.0.1:18880/realms/walmart/.well-known/openid-configuration
```

等待服务启动后安装 Python 的 `cryptography`（建议使用虚拟环境），执行真实授权码 + S256 PKCE：

```bash
python3 infra/oidc/login.py --user alice --output infra/oidc/.state/alice-tokens.json
python3 infra/oidc/login.py --user bob --output infra/oidc/.state/bob-tokens.json
```

登录辅助程序自动提交这个一次性 realm 的 HTML 登录表单；不用 password grant。它校验 state、nonce、ID Token 签名和声明，只将令牌写入指定的 0600 文件。为匹配 Keycloak 的 loopback 浏览器 Cookie 行为，仅固定本地地址允许 Secure Cookie 经 HTTP 传输；其他地址不放开。

- API audience：`walmart-ai`；正常客户端：`walmart-cli`。
- API scope：`ai.invoke`；反向测试客户端：`wrong-audience-cli`。
- Mapper 显式添加 Access Token 的 `sub` 和 audience；ID Token 的 audience 仍为客户端。
- 管理用户名：`demo-admin`；本地随机密码在 `.state/secrets.json`，不要提交或打印令牌到日志。
- `.state` 为忽略目录，包含测试密码、realm 导入文件、Token。
- `init.py` 保留已有密码并重新生成导入文件，但 Keycloak 不会重新导入已存在的 realm。

停止并保留数据库：

```bash
docker compose -f infra/oidc/compose.yaml down
```

只在需要重建这个测试 realm 时使用 `down -v`，它会删除本项目的专用数据库卷，然后重新执行 init/up。不要复用到生产部署。

原生 Higress/Console 配置和自动验收命令见 [手把手指导](../../../higress/docs/walmart/手把手指导.md)。本次使用官方 jwt-auth、key-auth、ai-statistics、ai-token-ratelimit、ai-quota 等插件，验证分路由 JWT / API Key 以及同一路由 JWT + API Key；不需要定制鉴权源码。Keycloak 签发用户 JWT，API Key 配置在官方 key-auth 插件中。
