# API 密钥凭证范围

此补丁基于 CLIProxyAPI `v8.1.8`（`dbe641f286a489ecb39e3c041c554371e6add864`），可与 [Codex 传输诊断补丁](../codex-transport-trace/README.md) 一起应用。CPA Personal 管理面板在「配置面板 → 可视化 → 客户端 API 密钥」中编辑范围。界面能识别未安装补丁的后端。

## 路由规则

- 已有客户端密钥默认沿用原有路由。管理员可给任一密钥选择多份凭证，再确认保存配置。
- 已限定的密钥仅从绑定凭证中选路和重试。模型列表按绑定凭证过滤。凭证全部停用、缺失或不可用时，请求返回错误。
- 本版本可选带有账户 ID 的 Codex OAuth 凭证，以及由本地配置生成、带有效上游 Key 的凭证。轮换 OAuth Token 会保留同一账号的绑定。同名文件换账号或轮换上游 Key 后，管理员应重新核对绑定。
- 受限密钥支持 HTTP `GET /v1/models`、`POST /v1/responses`、`POST /v1/responses/compact` 和 `POST /v1/chat/completions`。公网网关仍按各部署的路由配置开放端点。Home、WebSocket、独立插件执行器和隧道不属于本地凭证池。
- 模型前缀和凭证范围分别生效。调整 Trae 的前缀之前，应先保存每个密钥的范围，再用两个密钥核对模型列表和实际请求。

绑定保存在 `access.api-key-credential-scopes`。映射键是客户端 API Key 去掉两端空白后的 SHA-256，小写十六进制。值是由管理员接口 `GET /v8/management/access/credential-scope-options` 返回的凭证引用数组。省略某个映射键保留原策略，显式空数组禁止该 Key 使用任何凭证。清单接口只返回凭证标签、类型、状态和引用。

## 构建和验证

在独立的上游检出目录中应用补丁。生产运行 Linux/amd64 时，构建机的 CGO 与 glibc 需兼容运行镜像。

```sh
git clone --branch v8.1.8 --depth 1 https://github.com/router-for-me/CLIProxyAPI.git cpa-scope-build
cd cpa-scope-build
test "$(git rev-parse HEAD)" = "dbe641f286a489ecb39e3c041c554371e6add864"
git apply --check /absolute/path/to/0001-api-key-credential-scopes.patch
git apply /absolute/path/to/0001-api-key-credential-scopes.patch
go test ./internal/api -run TestCredentialScope -count=1
CGO_ENABLED=1 go build -trimpath -o cli-proxy-api ./cmd/server
```

隔离验收需用模拟凭证覆盖普通响应、流式重试、被绑定凭证失效、专属模型可见性和旧密钥。面板保存绑定使用配置 ETag 一次性提交密钥和范围。更换面板文件后，已打开的页面需刷新以载入新界面。

默认构建继续使用经校验的官方后端包。上线凭证范围需要一并更换后端和管理面板。部署前保存原镜像及配置。若已启用绑定，回滚到缺少补丁的后端前应先撤下受限密钥，确保这些密钥的权限不会扩大。
