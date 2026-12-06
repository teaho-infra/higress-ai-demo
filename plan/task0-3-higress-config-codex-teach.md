# Task0-3：Higress 配置模型与 CRD 手把手学习

本教程对应 `higress-learning-doubao.md` 的 Task0-3。目标不是背诵所有 CRD 字段，而是把一次 Console 修改、Kubernetes 保存的资源、Envoy 接受的配置和实际请求结果对应起来。

本文由你手动执行。编写时只阅读了本地文档、源码和官方文档，没有连接集群、部署资源或运行下面的实验；所有响应均为预期结果，不是实测记录。

## 1. 学习安排与实验范围

建议分三次，每次 1～2 小时，遇到问题先停下来定位，不按时间强行推进。

| 次数 | 动手任务 | 验收 |
| --- | --- | --- |
| 第一次 | 准备后端，Console 创建路由，读取 Ingress/McpBridge | 能解释一个请求的 Host、path、目标服务从哪里来 |
| 第二次 | 修改匹配路径、添加重写，检查 RDS/CDS/Listener | 能证明 Kubernetes 已保存和 Envoy 已接受是不同阶段 |
| 第三次 | 读取 WasmPlugin、对照 Secret/ConfigMap，跟踪一个源码字段 | 能区分路由配置、插件配置、凭据和全局配置 |

本篇是 Task0-3 的基础实验，不把完成它等同于生产接管合格。灰度、HTTPS、超时和限流安排在第 10 节继续学习。

固定使用本地 `higress-dev`、命名空间 `higress-system`。沿用 [已有路由教程](minikube-route-codex-teach.md) 的实验对象：

- 后端：`leon-route-backend`。
- DNS 来源：`leon-route-upstream`。
- 路由：`leon-route-teach`。
- 域名：`route-teach.local`。

先不要启用 AI Proxy、AI Agent、Token 限流，也不调用真实模型。若上述实验路由已有插件，先记录配置，再在 Console 关闭该路由的插件实例；不要删除其他路由共享的插件对象。

## 2. 先记住六种资源的分工

| 资源 | 回答的问题 | 本实验 |
| --- | --- | --- |
| Ingress（内置） | 哪个域名、路径转到哪个目标？ | `leon-route-teach` |
| Service（内置） | 如何用稳定名称找到后端 Pod？ | `leon-route-backend` |
| McpBridge（CR） | Higress 从哪里发现服务？ | `default` 中的一个 DNS 来源 |
| WasmPlugin（CR） | 加载什么插件、配置是什么、对谁生效？ | 第 8 节读取现有对象 |
| Secret（内置） | 证书或拉取凭据放在哪里？ | TLS Secret、Registry Secret |
| ConfigMap（内置） | 非敏感配置放在哪里？ | `higress-config` 的全局配置 |

CRD 定义资源类型；CR 是按该类型创建的具体对象。Ingress 不是 CR。HTTPRoute 属于 Kubernetes Gateway API 的自定义资源，本篇暂时不切换到另一套路由 API。

`McpBridge` 的服务发现概念，不要与大模型工具调用的 MCP 协议混淆。

配置链路：Console → Kubernetes API → Higress Core → Pilot/discovery → Gateway/Envoy。

业务链路：客户端 → Gateway/Envoy → 后端。普通业务请求不经过 Console 或 Controller。

## 3. 准备实验环境

先按 [已有路由教程](minikube-route-codex-teach.md) 的第 2～4 节执行：

1. 确认已有 Higress 组件运行。
2. 使用第 3 节的完整 ConfigMap、Deployment、Service YAML 部署模拟后端。
3. 使用第 4.1 节在 Console 创建 DNS 来源与路由。已经存在就检查，不重复创建。
4. 完成第 4.3 节请求验证，然后回到这里；暂时不要进入该教程的 Redis 和 AI Token 章节。

镜像 `python:3.12-alpine` 若无法拉取，先将其导入可访问的私有仓库并替换后端 YAML 的镜像地址。不要把镜像拉取失败当作路由失败。

工作终端执行：

```bash
export CTX=higress-dev
export NS=higress-system
export LESSON_DIR=$(mktemp -d /tmp/higress-task03.XXXXXX)
kubectl --context "$CTX" -n "$NS" get deploy,svc,pods
kubectl --context "$CTX" -n "$NS" get ingress leon-route-teach
kubectl --context "$CTX" -n "$NS" get mcpbridge default
kubectl --context "$CTX" -n "$NS" get endpointslice \
  -l kubernetes.io/service-name=leon-route-backend
```

变量只在当前终端有效。`LESSON_DIR` 用来保存本次学习快照，不放进 Git。

若报 `no route to host`，先恢复 Minikube/API Server 的连通性。若后端没有就绪地址，先查 Pod 和 Service selector，不继续修改路由。

Console 端口转发保持运行；已有相同转发就不重复启动：

```bash
kubectl --context higress-dev -n higress-system \
  port-forward svc/higress-console 18082:8080
```

浏览器访问 `http://127.0.0.1:18082`。

## 4. 练习一：从 Console 操作找到资源字段

在 Console 检查 `leon-route-teach`：域名 `route-teach.local`，前缀 `/`，目标 `leon-route-upstream.dns:8080`，无重写、无强制 HTTPS。

工作终端保存创建后的配置：

```bash
kubectl --context "$CTX" -n "$NS" get ingress leon-route-teach -o yaml \
  > "$LESSON_DIR/ingress.before.yaml"
kubectl --context "$CTX" -n "$NS" get ingress leon-route-teach -o json |
  jq '{name:.metadata.name, annotations:.metadata.annotations, spec}'
kubectl --context "$CTX" -n "$NS" get mcpbridge default -o json |
  jq '.spec.registries[]? | select(.name == "leon-route-upstream")'
```

逐项对照，不需要背完整 YAML：

| Console 字段 | 资源中的位置 |
| --- | --- |
| 域名 | Ingress `spec.rules[].host` |
| 路径 | Ingress `spec.rules[].http.paths[].path` |
| 匹配类型 | Ingress `pathType`，以及某些高级匹配注解 |
| 网关类别 | Ingress `spec.ingressClassName` |
| 目标服务 | 本例通常为 `higress.io/destination` 注解 |
| 后端类型 | 本例为 `backend.resource` 指向 McpBridge |
| DNS 名称、端口 | McpBridge `spec.registries[]` |

本例服务来源应指向 `leon-route-backend.higress-system.svc.cluster.local:8080`。不同版本生成形式以实际 YAML 为准。

**停下来回答：** 为什么 Ingress 的 Host 是 `route-teach.local`，而 McpBridge 的 domain 是另一个域名？

答案：前者用于匹配客户端访问的域名；后者用于解析上游服务位置。不是同一个用途。

## 5. 练习二：只改路径，观察匹配失败与后端失败

为了让请求和 admin 检查对准同一个 Gateway，先列出 Pod：

```bash
kubectl --context "$CTX" -n "$NS" get pods -o wide
```

选择一个 Ready 的 Gateway Pod。另开终端，将下面占位符换成真实名称：

```bash
kubectl --context higress-dev -n higress-system \
  port-forward pod/<Gateway-Pod名称> 18081:80 15000:15000
```

先关闭已有占用 18081/15000 的转发。若当前部署容器实际监听端口不同，先查看 Service 的 targetPort 与 Pod 配置并替换右侧端口。Pod 重建后须重新选择并转发。

基线请求：

```bash
curl --noproxy '*' -si http://127.0.0.1:18081/echo/hello \
  -H 'Host: route-teach.local'
```

预期为 200，JSON 包含 `source: leon-route-backend`、`path: /echo/hello`。

在 Console 将该路由的路径从 `/` 改成 `/learn/`，保持前缀匹配，不添加重写。保存后：

```bash
kubectl --context "$CTX" -n "$NS" get ingress leon-route-teach -o yaml \
  > "$LESSON_DIR/ingress.after.yaml"
diff -u "$LESSON_DIR/ingress.before.yaml" "$LESSON_DIR/ingress.after.yaml"
curl --noproxy '*' -si http://127.0.0.1:18081/echo/hello \
  -H 'Host: route-teach.local'
curl --noproxy '*' -si http://127.0.0.1:18081/learn/hello \
  -H 'Host: route-teach.local'
```

`diff` 有差异时退出码为 1，是正常行为。重点看路径变化，忽略 resourceVersion 等元数据。

预期对比：

- `/echo/hello`：不再匹配该路由；没有其他兜底路由或插件介入时，由网关返回 404。
- `/learn/hello`：匹配路由并转发，但模拟后端不识别该路径，返回带 `source: leon-route-backend` 的 404。

检查后端日志：

```bash
kubectl --context "$CTX" -n "$NS" logs deployment/leon-route-backend --since=5m
```

**停下来回答：** 为什么两个 404 的原因不同？不要只凭状态码判断，结合后端标识、后端日志和 Gateway 访问日志确认。

## 6. 练习三：添加重写，让上游收到不同的路径

在 Console 的该路由设置中，找到路径重写选项：把匹配前缀 `/learn/` 替换为 `/echo/`，保留后面的 `hello`。如果界面区分“完整路径替换”和“前缀替换”，选择前缀替换。

保存后查看 Ingress 注解，确认 Console 写入的内容。界面不提供对应选项时，可在这个实验路由使用下方命令作为替代；不要与不同语义的现有重写注解叠加：

```bash
kubectl --context "$CTX" -n "$NS" get ingress leon-route-teach -o json |
  jq '.metadata.annotations'
# 仅在未配置其他路径重写规则时执行此替代操作
kubectl --context "$CTX" -n "$NS" annotate ingress leon-route-teach \
  higress.io/rewrite-path='/echo/' --overwrite
```

本地源码 `pkg/ingress/kube/annotations/rewrite.go` 解析 `rewrite-path` 并生成内部 HTTPRewrite；匹配类型不同会影响其语义。本例固定为 `/learn/` 前缀，不混用正则匹配。

```bash
curl --noproxy '*' -si http://127.0.0.1:18081/learn/hello \
  -H 'Host: route-teach.local'
```

预期为 200，后端 JSON 的 `path` 为 `/echo/hello`。浏览器或 curl 请求的地址仍然是 `/learn/hello`；这是代理内部重写，不是让客户端跳转的 301/302。

如果仍是 404，先看后端实际收到的路径，再进入下一节检查重写配置，不反复猜测修改。

## 7. 练习四：在 Envoy 中找证据

每次 Console 修改后重新抓取，旧文件不会自动刷新：

```bash
curl --noproxy '*' -fsS http://127.0.0.1:15000/config_dump \
  -o "$LESSON_DIR/config.json"
jq '.configs[] | select(."@type" | endswith("RoutesConfigDump"))
  | .dynamic_route_configs[]?.route_config
  | {route_config_name:.name, virtual_hosts:[.virtual_hosts[]?
      | select(any(.domains[]?; contains("route-teach.local")))]}
  | select(.virtual_hosts | length > 0)' "$LESSON_DIR/config.json"
```

在输出中标记四项：域名、匹配路径、`prefix_rewrite` 或 `regex_rewrite`、`cluster` 或 `weighted_clusters`。资源会被转换，不要求 Envoy 中保持原始 Ingress 的字段名称。

将路由引用的 cluster 名称原样填入：

```bash
export CLUSTER_NAME='替换成上一步输出的实际Cluster名称'
jq --arg name "$CLUSTER_NAME" '
  .configs[] | select(."@type" | endswith("ClustersConfigDump"))
  | .dynamic_active_clusters[]?.cluster
  | select(.name == $name)
  | {name,type,connect_timeout,load_assignment,eds_cluster_config,transport_socket}
' "$LESSON_DIR/config.json"
```

本例 DNS 来源可能生成 DNS 类型 Cluster，地址可能在 load_assignment 中；不要要求所有后端都出现 EDS 配置。`/clusters` 可以进一步观察发现到的上游地址和状态：

```bash
curl --noproxy '*' -fsS http://127.0.0.1:15000/clusters
```

检查生效 Listener 及其引用的 RDS 名称：

```bash
jq '.configs[] | select(."@type" | endswith("ListenersConfigDump"))
  | .dynamic_listeners[]?
  | {name, active:(.active_state != null), warming:(.warming_state != null),
     error:.error_state.details}' "$LESSON_DIR/config.json"
jq '.configs[] | select(."@type" | endswith("ListenersConfigDump"))
  | .dynamic_listeners[]?.active_state.listener
  | .. | objects | select(has("rds")) | .rds.route_config_name
' "$LESSON_DIR/config.json"
```

将 RDS 名称和第一条查询的 `route_config_name` 对应起来。若使用内联 `route_config` 或静态配置，查询位置会不同；空输出不等于绝对不存在。

验收标准：相关 Listener 已激活、引用正确路由表、路由及 Cluster 正确，实际请求返回预期。全文搜索到名字，尤其仅在 failed_configuration 中找到，不算生效。一个副本的结果也不能代表全部副本。

## 8. 练习五：先读懂 WasmPlugin，不急着再部署一套

你已经做过 key-auth、ai-proxy 和 leon-hello。先从现有对象选一个已知实验插件：

```bash
kubectl --context "$CTX" get crd wasmplugins.extensions.higress.io
kubectl --context "$CTX" -n "$NS" get wasmplugin
export PLUGIN_NAME='替换成一个实际实验插件资源名'
kubectl --context "$CTX" -n "$NS" get wasmplugin "$PLUGIN_NAME" -o json |
  jq '{name:.metadata.name,
       url:.spec.url,
       imagePullSecret:.spec.imagePullSecret,
       defaultConfigDisable:.spec.defaultConfigDisable,
       matchRules:[.spec.matchRules[]? | {ingress,domain,configDisable}]}'
```

逐项说明：

- `url`：Wasm 模块从哪里下载，插件版本不能根据 Gateway 版本猜测。
- `imagePullSecret`：私有仓库拉取凭据引用，不是模型 API Key。
- `defaultConfigDisable`：默认配置是否禁用，需要结合 matchRules 解读范围。
- `matchRules`：对哪些路由、域名应用配置或禁用插件。
- `config`：传给插件的业务配置，可能在默认层或匹配规则层；它可能包含敏感信息，本地阅读即可。

若没有任何实验插件，先跳过读取，按已有路由教程第 6～9 节完成插件实验后再回来。不要为查看字段直接启用全局鉴权。

要验证插件加载，使用已有路由教程第 8.2～8.3 节的 active Listener/ECDS 查询。启用实验路由插件后还要做正反请求验证；关闭后确认行为恢复。Console 可能修改一个共享 WasmPlugin 的 matchRules，不一定新建一个同名对象。

仅查看 Secret 类型和键名，不输出值：

```bash
kubectl --context "$CTX" -n "$NS" get secrets -o json |
  jq '.items[] | {name:.metadata.name,type,keys:((.data // {}) | keys)}'
kubectl --context "$CTX" -n "$NS" get configmap higress-config \
  -o jsonpath='{.data.higress}'
```

记住：仓库拉取凭据通常为 `kubernetes.io/dockerconfigjson`；TLS Secret 为 `kubernetes.io/tls`；`downstream.connectionBufferLimits` 在全局配置里。这三者解决不同问题。

## 9. 练习六：只跟踪“路径”这一个字段的源码

本机目录用下面的实际位置，不沿用旧教程里 `agentspace` 的历史路径：

```bash
export HIGRESS_SRC=/home/teaho/IdeaProjects/teaho-infra/higress
export CONSOLE_SRC=/home/teaho/IdeaProjects/teaho-infra/higress-console
git -C "$HIGRESS_SRC" rev-parse HEAD
git -C "$CONSOLE_SRC" rev-parse HEAD
rg -n 'route2Ingress|createIngress|replaceIngress' "$CONSOLE_SRC/backend"
rg -n 'rewritePath|RewritePath|ApplyRoute' \
  "$HIGRESS_SRC/pkg/ingress/kube/annotations/rewrite.go"
```

阅读次序：

1. 浏览器开发者工具 Network：Console 保存路由时，路径字段发给哪个 API？
2. Console 的 RoutesController、RouteServiceImpl：请求如何进入服务层？
3. KubernetesModelConverter 的 route2Ingress：路径如何写到 Ingress？
4. Higress 的 Ingress 监听与转换入口：参照已有教程第 11.3 节追事件。
5. `rewrite.go`：注解如何变成内部 HTTPRewrite？
6. Pilot 到 Envoy 的生成：参照已有教程第 11.4 节，用匹配的 Higress fork 源码读，最后与第 7 节输出对应。

第一次先完成第 1～5 项。不要为找一个路径字段通读整个 Istio。源码提交与运行镜像没有对应证据时，只将源码当作实现参考。

## 10. 基础实验完成后，再扩展 Task0-3

每个实验都重复“修改 → 资源差异 → 生效配置 → 正反请求 → 恢复”的流程。

| 次序 | 下一项实验 | 验收要点 |
| --- | --- | --- |
| 1 | 两个可区分响应的后端，权重 80/20 | 观察 weighted_clusters 和多次独立请求分布；10 次请求不保证恰好 8/2 |
| 2 | 域名 HTTPS 与 TLS Secret | 使用域名和 --resolve 测试 SNI；明确 TLS 在 CLB 还是 Gateway 终止 |
| 3 | 延迟后端与请求超时 | 区分连接超时、请求超时、流式空闲超时；测试配置与实际耗时 |
| 4 | 路由级 key-auth | 缺凭据、错误凭据、正确凭据分别测试；确认其他路由不受影响 |
| 5 | QPS 限流，再学 AI Token 限流 | 单副本和多副本下区分本地计数与共享计数；理解 Redis 依赖 |
| 6 | 按公司实际需求学习 WAF、Nacos | 不把未使用的功能作为当前主线的阻塞项 |

HTTPRoute 放在以上流程掌握后单独学习：先确认版本、CRD、GatewayClass 和控制器开关，再对比它与 Ingress 的表达方式。

## 11. 恢复实验配置与记录

在 Console 将 `leon-route-teach` 路径恢复为 `/`，关闭本实验添加的重写，恢复此前记录的路由级插件设置。若第 6 节通过命令添加注解，则只删除那一个注解：

```bash
kubectl --context "$CTX" -n "$NS" annotate ingress leon-route-teach \
  higress.io/rewrite-path-
curl --noproxy '*' -si http://127.0.0.1:18081/echo/hello \
  -H 'Host: route-teach.local'
```

若该注解原本就存在，应恢复原值而不是删除。备份用于比较和手动恢复目标字段，不直接覆盖其他人同期修改的整个资源。不要删除整个 McpBridge default 或共享 WasmPlugin。

完成后保存一份自己的学习记录：

```text
修改了什么 Console 字段：
对应哪个 Kubernetes 对象与字段：
对应哪个 Envoy 资源与字段：
请求预期结果与实际结果：
如何证明是网关拒绝还是后端返回：
如何恢复：
```

能不看教程填完这六项，才算掌握这一轮实验。结束时 Ctrl+C 停止各端口转发。

## 参考资料

- [原学习路径](higress-learning-doubao.md)
- [HTTP 路由与 AI Token 插件实验](minikube-route-codex-teach.md)
- [Higress Ingress 注解与重写](https://higress.ai/docs/latest/user/annotation-use-case/)
- [Envoy Admin 接口](https://www.envoyproxy.io/docs/envoy/latest/operations/admin.html)
- 本地 Higress 源码：`/home/teaho/IdeaProjects/teaho-infra/higress/pkg/ingress/kube/annotations/rewrite.go`
