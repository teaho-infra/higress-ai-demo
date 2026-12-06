
# higress notes



## 组件配置速查


1. 查插件
~~~
列出插件
kubectl --context higress-dev -n higress-system get wasmplugins

# 查看某个插件完整配置
kubectl --context higress-dev -n higress-system \
get wasmplugin <插件资源名> -o yaml


重点关注：
- spec.url：插件镜像地址。
- spec.imagePullSecret：私有仓库拉取凭据名称。
- spec.pluginConfig：插件配置。
- spec.matchRules：路由等匹配范围和对应配置。
- spec.defaultConfig、spec.defaultConfigDisable：默认配置及是否禁用，具体字段以实际资源为准。
~~~

2. 路由速查
~~~
# 路由概览：名称、域名、地址、端口
kubectl --context higress-dev -n higress-system get ingress -o wide

# 查看某条路由完整配置
kubectl --context higress-dev -n higress-system \
  get ingress <Ingress资源名> -o yaml

#快速看域名和路径：
kubectl --context higress-dev -n higress-system get ingress \
-o custom-columns='NAME:.metadata.name,HOST:.spec.rules[*].host,PATH:.spec.rules[*].http.paths[*].path,TYPE:.spec.rules[*].http.paths[*].pathType'
~~~

3. 查McpBridge
~~~
kubectl --context higress-dev -n higress-system get mcpbridge default -o yaml
~~~

在 Higress 中，McpBridge 是“服务来源”的配置：它告诉控制面，一个供路由或插件使用的服务叫什么、实际地址在哪里、用什么协议和端口连接。这里的 McpBridge 不是大模型的 MCP 工具协议。

比如，`llm-minimax.internal` 对应 `api.minimax.chat:443`（HTTPS 模型上游）。
所以它不负责决定客户端的 URL 能否匹配路由；那是 Ingress 的工作。McpBridge 解决的是“路由选中目标后，目标服务在哪里”。本地源码里，Core 会监听 McpBridge 变更，并生成供后续下发使用的服务与路由配置，
入口见 [ingress_config.go (line 1417)](/home/teaho/IdeaProjects/teaho-infra/higress/pkg/ingress/config/ingress_config.go:1417)。


4. 查gateway端口
~~~
# 查svc
kubectl --context higress-dev -n higress-system get svc higress-gateway

# 本地直接端口映射容器内80端口
kubectl --context higress-dev -n higress-system \
  port-forward --address 127.0.0.1 \
  svc/higress-gateway 18082:80

~~~


## 下载转换插件

oras backup \
  --output key-auth-2.0.0.tar \
  higress-registry.cn-hangzhou.cr.aliyuncs.com/plugins/key-auth:2.0.0

oras backup \
  --output ai-proxy-2.0.1.tar \
  higress-registry.cn-hangzhou.cr.aliyuncs.com/plugins/ai-proxy:2.0.1


oras backup \
  --output ai-agent-2.0.1.tar \
  higress-registry.cn-hangzhou.cr.aliyuncs.com/plugins/ai-agent:2.0.1

oras backup \
  --output ai-statistics-2.0.1.tar \
  higress-registry.cn-hangzhou.cr.aliyuncs.com/plugins/ai-statistics:2.0.1



你改了哪些地方使得higress-gateway从私有源拉取插件？

让 Higress Gateway 从私有源拉取 Wasm 插件，涉及四处配置：

1. 部署了集群内的 [私有 OCI Registry](/home/teaho/IdeaProjects/teaho-infra/higress-ai-demo/infra/minikube/codex-private-wasm-registry.yaml:14)，使用 PVC 存储和 Basic Auth，并把官方插件镜像同步进去。
2. 在 [Gateway Helm 配置](/home/teaho/IdeaProjects/teaho-infra/higress-ai-demo/infra/minikube/higress-values.yaml:11)中，将该 Registry 加入 `WASM_INSECURE_REGISTRIES`。因为本机实验的 Registry 使用 HTTP，Gateway 需要允许访问它。
3. 在每个插件的 `WasmPlugin` 配置中，把 `spec.url` 设为私有库的 `oci://...`   地址，并设置 `spec.imagePullSecret: codex-private-wasm-pull`；[官方 key-auth 示例](/home/teaho/IdeaProjects/teaho-infra/higress-ai-demo/infra/minikube/codex-official-key-auth.yaml:43)展示了这两个字段。这个 Secret 用于 **Wasm 镜像拉取**，不是 Gateway Pod 的 `imagePullSecrets`。
4. 在 [Console Helm 配置](/home/teaho/IdeaProjects/teaho-infra/higress-ai-demo/infra/minikube/console-values.yaml:12)中设置私有 Registry、`plugins` 命名空间和拉取 Secret，让 Console **新创建的内置插件配置**自动写入上述地址和 Secret。

你刚开启的 `ai-agent` CR 已包含私有库 URL 和拉取 Secret；Registry 日志也确认 Gateway 成功拉取了镜像。它当前加载失败是 `apiProvider` 配置错误，与私有源连接或认证无关。



{
    "apiVersion": "v1",
    "kind": "Secret",
    "metadata": {
        "name": "harbor-wasm-pull",
        "namespace": "qa-ai-gateway"
    },
    "type": "kubernetes.io/dockerconfigjson",
    "data": {
        ".dockerconfigjson": "tset"idSwitch=ignore
HandleLidSwitchExternalPower=ignore
HandleLidSwitchDocked=ignore
    }
}

## demo request

~~~
curl --noproxy '*' -sv   http://192.168.67.2/v1/chat/completions   -H 'Content-Type: application/json'   -H 'Host: higress-gateway.qa.wal-mart.cn'   -d '{
    "model": "MiniMax-M3",
    "messages": [
      {"role": "user", "content": "你在用什么模型"}
    ]
  }'
~~~


## 排除问题


### 排查ai-proxy插件的问题

1. 拉取配置
~~~
DUMP=$(mktemp /tmp/higress-config.XXXXXX.json)

kubectl --context higress-dev -n higress-system exec \
  deployment/higress-gateway -c higress-gateway -- \
  curl -fsS http://127.0.0.1:15000/config_dump > "$DUMP"

~~~
config_dump 包含 Envoy 当前生效、等待生效以及被拒绝的配置。


2. 检查listener，看active state的listener
~~~
jq '
  .configs[]
  | .dynamic_listeners[]?
  | select(.active_state != null)
  | {
      listener: .name,
      updated: .active_state.last_updated,
      ai_proxy_filters: [
        .active_state.listener
        | ..
        | objects
        | .http_filters[]?
        | select(.name | contains("ai-proxy"))
        | .name
      ]
    }
' "$DUMP"

~~~

成功时应该看到类似：
{
  "listener": "0.0.0.0_80",
  "updated": "...",
  "ai_proxy_filters": [
    "extensions.istio.io/wasmplugin/higress-system.ai-proxy.internal",
    "extensions.istio.io/wasmplugin/higress-system.codex-ai-proxy"
  ]
}

3. 检查 ECDS 中是否存在已加载的插件配置

Listener 引用了插件，还要有对应的动态扩展配置：
jq '
  .configs[]
  | .ecds_filters[]?
  | .ecds_filter
  | select(.name | contains("ai-proxy"))
  | {
      resource: .name,
      plugin: .typed_config.config.name
    }
' "$DUMP"


4. 检查被拒绝的 Listener，以及拒绝原因
~~~
jq '
  .configs[]
  | .dynamic_listeners[]?
  | select(.error_state != null)
  | {
      listener: .name,
      failed_at: .error_state.last_update_attempt,
      reason: .error_state.details,
      rejected_ai_proxy_filters: [
        .error_state.failed_configuration
        | ..
        | objects
        | .http_filters[]?
        | select(.name | contains("ai-proxy"))
        | .name
      ]
    }
' "$DUMP"
~~~
类似的失败内容就是：
reason:
  Unable to create Wasm plugin higress-system.ai-agent-2.0.1

rejected_ai_proxy_filters:
  extensions.istio.io/wasmplugin/higress-system.ai-proxy.internal

5. 5. 用统计指标和日志交叉确认
查看 AI Proxy 的更新指标：
~~~~
kubectl --context higress-dev -n higress-system exec \
  deployment/higress-gateway -c higress-gateway -- \
  curl -fsS http://127.0.0.1:15000/stats |
grep -E 'ai-proxy\.internal.*(update_success|update_rejected|config_fail):'
~~~~
查看近期加载失败日志：
~~~~
kubectl --context higress-dev -n higress-system logs \
  deployment/higress-gateway -c higress-gateway --since=30m |
grep -E 'Unable to create Wasm plugin|failed to load|Error adding/updating listener|config.*rejected'
~~~~

以上确认的是加载状态。要确认某一次请求执行了 AI Proxy，还要核对它的域名／路由／服务匹配规则，并结合该请求的插件日志判断。


### 通过日志路由、插件、上游的问题

如何区分这三种情况，查gateway日志

| 情况 | 主要证据 | 含义 |
|---|---|---|
| Higress 没匹配到路由 | `response_code_details=route_not_found`，常见 `response_flags=NR`，无上游地址 | 在入口路由阶段失败 |
| 插件处理失败或主动拒绝 | `response_code_details` 出现 `via_wasm::...`，或插件日志出现解析、执行错误 | 根据插件名和错误定位；插件加载失败还要查 ECDS/Listener |
| 上游返回错误 | `response_code_details=via_upstream`，有 `upstream_cluster` 和 `upstream_host` | 请求已发往上游，由上游返回状态码 |
| 连接上游失败 | `UF`、`UT` 等标志，连接失败或超时详情 | 检查网络、TLS、端口、超时 |

#### 日志字段与枚举的官方出处

日志中的 `response_flags`、`response_code_details` 分别对应 Envoy 的 `%RESPONSE_FLAGS%`、`%RESPONSE_CODE_DETAILS%`。完整定义见 [Envoy 日志格式与响应标志](https://www.envoyproxy.io/docs/envoy/latest/configuration/advanced/substitution_formatter#command-operators) 和 [Envoy Response Code Details](https://www.envoyproxy.io/docs/envoy/latest/configuration/http/http_conn_man/response_code_details)。

| 示例 | 官方含义 |
|---|---|
| `response_flags=NR` | `NoRouteFound`：请求无匹配路由，**也可能是下游连接无匹配 filter chain**；结合 `response_code_details` 区分。 |
| `response_flags=UF` / `UT` | 上游连接失败 / 上游请求超时。 |
| `response_code_details=route_not_found` | HTTP 请求没有匹配的路由。 |
| `response_code_details=filter_chain_not_found` | 下游连接没有匹配的 filter chain，尚未进入 HTTP 路由匹配。 |
| `response_code_details=via_upstream` | 响应状态码由上游设置。 |

`response_code_details` 还可能由插件等过滤器自定义；官方列表并非穷尽，详情值也不保证长期稳定。


查日志

~~~
kubectl --context higress-dev -n higress-system logs \
  deployment/higress-gateway -c higress-gateway \
  --since=1m -f
~~~

route_name: ai-route-minimax-test.internal
upstream_cluster: outbound|443||llm-minimax.internal.dns
upstream_host: 101.132.45.96:443
response_code: 404
response_code_details: via_upstream



### 查看单次请求访问日志


~~~
构造rquestid 去请求
RID=$(cat /proc/sys/kernel/random/uuid)
echo "$RID"

curl --noproxy '*' -sv \
  http://192.168.67.2/v1/chat/completions \
  -H 'Host: higress-gateway.qa.wal-mart.cn' \
  -H 'Content-Type: application/json' \
  -H "X-Request-ID: $RID" \
  -d '{"model":"minimax-m3","messages":[{"role":"user","content":"Hello!"}]}'

 
// 查日志

kubectl --context higress-dev -n higress-system logs \
  deployment/higress-gateway -c higress-gateway --since=5m |
jq -R --arg id "$RID" '
  fromjson?
  | select(.request_id == $id)
  | {
      request_id, route_name, method, authority, path,
      response_code, response_code_details, response_flags,
      upstream_cluster, upstream_host,
      upstream_service_time, upstream_transport_failure_reason
    }'


kubectl --context higress-dev -n higress-system logs \
  deployment/higress-gateway -c higress-gateway --since=5m |
jq -R  '
  fromjson?
  | select(.method == "POST")
  | {
      request_id, route_name, method, authority, path,
      response_code, response_code_details, response_flags,
      upstream_cluster, upstream_host,
      upstream_service_time, upstream_transport_failure_reason
    }
'
~~~


### 查请求是否通过ai-proxy的情况


#### 临时开关debug

本机可以临时打开 Envoy 和 Wasm 调试日志。我刚查过，本机这三个日志级别目前都是 warning：
kubectl --context higress-dev -n higress-system exec \
  deployment/higress-gateway -c higress-gateway -- \
  curl -fsS -X POST \
  'http://127.0.0.1:15000/logging?paths=http:debug,router:trace,wasm:debug'


关闭debug

kubectl --context higress-dev -n higress-system exec \
  deployment/higress-gateway -c higress-gateway -- \
  curl -fsS -X POST \
  'http://127.0.0.1:15000/logging?paths=http:warning,router:warning,wasm:warning' 


#### 查看日志

kubectl --context higress-dev -n higress-system logs \
  deployment/higress-gateway -c higress-gateway \
  --since=1m -f
