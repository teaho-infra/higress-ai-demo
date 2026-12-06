# Minikube 部署 Consul Connect 与 Higress 联调计划

## 1. 本地部署架构和物料

**可以基于 minikube。** 本次只编写计划，未安装 Consul。只读检查确认已有 `higress-dev`：Docker driver、Kubernetes `v1.30.0`、4 CPU／8 GiB、默认 StorageClass `standard`；Higress 使用本地 `2.2.4` 镜像，HTTP NodePort 为 `30080`。先检查剩余资源，容量不足再调整。

```mermaid
flowchart LR
  U[本机 curl] -->|HTTP :18080| H[现有 Higress Gateway]
  H -->|HTTP / K8s 服务发现| N[mesh-entry Pod：Nginx :8080]
  N -->|HTTP 127.0.0.1:9191| E[同 Pod 的 Consul Dataplane / Envoy]
  E -->|Connect mTLS| B[mesh-backend Pod：Consul Dataplane / Envoy]
  B -->|HTTP 127.0.0.1:5678| A[http-echo]
  C[consul 命名空间：单副本 Server + Injector] -. 身份 / 证书 / 配置 .-> E
  C -. 身份 / 证书 / 配置 .-> B
```

`mesh-entry` 是本地实验用的 HTTP 转发服务，不是 Consul 官方网关组件。两个测试 Pod 放在 `consul-demo`。本阶段关闭透明代理，用显式 upstream；Higress 到 Nginx 为明文，只有两端 sidecar 之间是 mTLS。后端仅监听 loopback，防止直接访问 Pod IP 绕过网格。

**源码依据：** 检查 Higress 工作树提交 `faccaad586a3cdc9e85dc7fa39358ff31a6453b2`，它不等同于现有镜像的构建提交。

- [Consul watcher](/home/teaho/.codex/worktrees/a40f/higress/registry/consul/watcher.go:270) 订阅普通服务，并将服务地址、端口转换为 `ServiceEntry`；该路径不提供 Connect 证书签发或 sidecar 配置。
- [Consul e2e 配置](/home/teaho/.codex/worktrees/a40f/higress/test/e2e/conformance/tests/httproute-consul-httpbin.yaml:15) 验证的是 `McpBridge → Consul 服务发现`，不能据此认定支持 Connect mTLS。
- 因此本阶段用普通 Kubernetes Service 将 Higress 接到 `mesh-entry`，再由 Consul sidecar 进入网格；不修改 Higress 源码或现有 `McpBridge/default`。

| 物料 | 选择 |
| --- | --- |
| 集群与工具 | 复用 `higress-dev`；minikube、kubectl、Helm 3、curl |
| Consul Helm Chart | 固定 `1.8.0`；已读取该版本实际 chart/values |
| 配套镜像 | `hashicorp/consul:1.21.3`、`hashicorp/consul-k8s-control-plane:1.8.0`、`hashicorp/consul-dataplane:1.8.0`；Envoy 使用 Dataplane 自带版本 |
| 测试镜像 | `nginx:1.27.5-alpine`、`hashicorp/http-echo:1.0.0` |
| 持久化 | Consul Server 1 个副本、1 GiB PVC；无高可用 |
| 待生成文件 | `infra/minikube/consul-connect/{values,workloads,intentions,ingress}.yaml`，内容见第 2 节 |

这是独立的本地验证基线。公司版本、ACL 策略和透明代理模式尚未提供，后续需对齐后再判断兼容性。官方依据：[minikube 部署](https://developer.hashicorp.com/consul/docs/deploy/server/k8s/platform/minikube)、[版本兼容矩阵](https://developer.hashicorp.com/consul/docs/upgrade/k8s/compatibility)、[注入和 upstream 注解](https://developer.hashicorp.com/consul/docs/reference/k8s/annotation-label)。

## 2. 要执行的步骤

1. **检查集群。** 固定 context，检查节点、剩余资源和现有 Higress；保存变更前的部署及路由清单。
2. **准备物料。** 将下列四段 YAML 分别保存到指定文件；固定镜像版本，拉取失败时先解决镜像可达性。
3. **安装 Consul。** 开启控制面 TLS、自动 ACL 和 Connect；仅匹配 `consul-demo` 命名空间，避免影响现有工作负载。
4. **部署网格链路。** 创建两个 ServiceAccount、Service、Deployment 和允许策略；确认两个 Pod 均注入 sidecar 并就绪。
5. **接入 Higress。** 新增域名 `connect.local` 的 Ingress，后端指向 `mesh-entry:8080`；原路由保持原样。
6. **验收。** 验证 `allow → deny → allow`；同时检查 sidecar 的 TLS 配置、证书和后端直连失败。策略更新后等待收敛并建立新连接，失败不能仅凭一次超时认定。
7. **记录与清理。** 记录实际镜像 digest、HTTP 结果和代理证据；按需删除本实验资源、卸载 Consul，保留 PVC，不删除现有集群。

**`values.yaml`：** TLS 是控制面设置；业务 mTLS 由 Connect sidecar 提供。单副本持久化 Server 不使用易失的 dev 模式。

```yaml
global:
  name: consul
  datacenter: dc1
  image: hashicorp/consul:1.21.3
  imageK8S: hashicorp/consul-k8s-control-plane:1.8.0
  imageConsulDataplane: hashicorp/consul-dataplane:1.8.0
  tls: {enabled: true}
  acls: {manageSystemACLs: true}
server: {replicas: 1, bootstrapExpect: 1, storage: 1Gi, storageClass: standard}
client: {enabled: false}
ui: {enabled: true}
syncCatalog: {enabled: false}
connectInject:
  enabled: true
  default: false
  transparentProxy: {defaultEnabled: false}
  k8sAllowNamespaces: [consul-demo]
  namespaceSelector: |
    matchLabels:
      kubernetes.io/metadata.name: consul-demo
```

**`workloads.yaml`：** ServiceAccount、Service 和 Connect 服务名一致；显式 upstream 的 `9191` 只在 `mesh-entry` Pod 内使用。

```yaml
apiVersion: v1
kind: ServiceAccount
metadata: {name: mesh-backend, namespace: consul-demo}
---
apiVersion: v1
kind: ServiceAccount
metadata: {name: mesh-entry, namespace: consul-demo}
---
apiVersion: v1
kind: Service
metadata: {name: mesh-backend, namespace: consul-demo}
spec:
  selector: {app: mesh-backend}
  ports: [{name: http, port: 5678, targetPort: 5678}]
---
apiVersion: v1
kind: Service
metadata: {name: mesh-entry, namespace: consul-demo}
spec:
  selector: {app: mesh-entry}
  ports: [{name: http, port: 8080, targetPort: 8080}]
---
apiVersion: apps/v1
kind: Deployment
metadata: {name: mesh-backend, namespace: consul-demo}
spec:
  replicas: 1
  selector: {matchLabels: {app: mesh-backend}}
  template:
    metadata:
      labels: {app: mesh-backend}
      annotations:
        consul.hashicorp.com/connect-inject: "true"
        consul.hashicorp.com/connect-service-port: "5678"
        consul.hashicorp.com/use-proxy-health-check: "true"
    spec:
      serviceAccountName: mesh-backend
      containers:
        - name: echo
          image: hashicorp/http-echo:1.0.0
          args: ["-listen=127.0.0.1:5678", "-text=consul-connect-ok"]
          ports: [{containerPort: 5678}]
---
apiVersion: v1
kind: ConfigMap
metadata: {name: mesh-entry-nginx, namespace: consul-demo}
data:
  default.conf: |
    server {
      listen 8080;
      location / {
        proxy_pass http://127.0.0.1:9191;
        proxy_http_version 1.0;
        proxy_set_header Connection close;
        proxy_connect_timeout 3s;
        proxy_read_timeout 5s;
      }
    }
---
apiVersion: apps/v1
kind: Deployment
metadata: {name: mesh-entry, namespace: consul-demo}
spec:
  replicas: 1
  selector: {matchLabels: {app: mesh-entry}}
  template:
    metadata:
      labels: {app: mesh-entry}
      annotations:
        consul.hashicorp.com/connect-inject: "true"
        consul.hashicorp.com/connect-service-port: "8080"
        consul.hashicorp.com/connect-service-upstreams: "mesh-backend:9191"
        consul.hashicorp.com/use-proxy-health-check: "true"
    spec:
      serviceAccountName: mesh-entry
      containers:
        - name: nginx
          image: nginx:1.27.5-alpine
          ports: [{containerPort: 8080}]
          volumeMounts: [{name: config, mountPath: /etc/nginx/conf.d}]
      volumes:
        - name: config
          configMap: {name: mesh-entry-nginx}
```

**`intentions.yaml`：** 使用默认 TCP 协议验证连接授权；拒绝时不要求返回 HTTP 403。

```yaml
apiVersion: consul.hashicorp.com/v1alpha1
kind: ServiceIntentions
metadata: {name: mesh-backend, namespace: consul-demo}
spec:
  destination: {name: mesh-backend}
  sources:
    - name: mesh-entry
      action: allow
```

**`ingress.yaml`：** 与后端 Service 同命名空间，复用现有 `higress` IngressClass。

```yaml
apiVersion: networking.k8s.io/v1
kind: Ingress
metadata: {name: consul-connect-demo, namespace: consul-demo}
spec:
  ingressClassName: higress
  rules:
    - host: connect.local
      http:
        paths:
          - path: /
            pathType: Prefix
            backend:
              service:
                name: mesh-entry
                port: {number: 8080}
```

## 3. 每一步的命令执行流程图

以下为**待执行命令**，同一 Bash 终端先设置变量；`k` 始终指向 `higress-dev`，`E` 存放本地证据。

```bash
cd /home/teaho/IdeaProjects/teaho-infra/higress-ai-demo
export D="$PWD/infra/minikube/consul-connect"
export E="$(mktemp -d /tmp/consul-connect-evidence.XXXXXX)"
mkdir -p "$D"
k() { kubectl --context higress-dev "$@"; }
```

**步骤 1：检查与备份。** 当前 profile 已运行；只有已停止时才执行 `minikube start -p higress-dev`。节点资源不足则先处理，不继续安装。

```mermaid
flowchart TD
  A["minikube status -p higress-dev"] --> B["k get nodes; k describe node higress-dev"]
  B --> C["k -n higress-system get deploy,svc,ingress -o yaml > $E/higress-before.yaml"]
  C --> D["k get ingressclass higress; k get storageclass standard"]
```

**步骤 2：创建文件并渲染。** 编辑器中保存第 2 节的四份完整 YAML；命名空间先创建，渲染不写入集群。

```mermaid
flowchart TD
  A["${EDITOR:-vi} $D/values.yaml $D/workloads.yaml $D/intentions.yaml $D/ingress.yaml"] --> B["k create namespace consul; k create namespace consul-demo（已有则跳过）"]
  B --> C["helm template consul consul --repo https://helm.releases.hashicorp.com --version 1.8.0 -n consul -f $D/values.yaml > $E/consul-rendered.yaml"]
  C --> D["k apply --dry-run=client -f $D/workloads.yaml -f $D/ingress.yaml"]
```

**步骤 3：安装控制面。** 渲染文件可能含自动生成的凭据，仅本地保存；安装失败检查事件，不反复重建集群。

```mermaid
flowchart TD
  A["helm upgrade --install consul consul --repo https://helm.releases.hashicorp.com --version 1.8.0 --kube-context higress-dev -n consul -f $D/values.yaml --wait --timeout 10m"] --> B["k -n consul get pods,pvc; k get crd serviceintentions.consul.hashicorp.com"]
  B --> C{Server / Injector 就绪且 PVC Bound?}
  C -->|否| D["k -n consul get events --sort-by=.lastTimestamp"]
  C -->|是| E[步骤 4]
```

**步骤 4：部署测试服务。** 两个 Pod 必须均包含 `consul-dataplane` 容器并 Ready。

```mermaid
flowchart TD
  A["k apply -f $D/intentions.yaml -f $D/workloads.yaml"] --> B["k -n consul-demo rollout status deployment/mesh-backend --timeout=180s"]
  B --> C["k -n consul-demo rollout status deployment/mesh-entry --timeout=180s"]
  C --> D["k -n consul-demo get pods -o wide; k -n consul-demo describe pods"]
```

**步骤 5：添加入口。** 单独终端运行端口转发，固定测试端口 `28080`，避免依赖或占用现有 `18080` 映射；命令保持运行。

```mermaid
flowchart TD
  A["k apply -f $D/ingress.yaml"] --> B["kubectl --context higress-dev -n higress-system port-forward svc/higress-gateway 28080:80 --address 127.0.0.1"]
  B --> C["原终端：curl -i --max-time 10 -H 'Host: connect.local' http://127.0.0.1:28080/"]
  C --> D[预期 HTTP 200 且正文 consul-connect-ok]
```

**步骤 6：正反向验证。** 每次策略切换后重复请求至稳定（最长 60 秒）；deny 预期 Nginx 返回 502/504，不能出现成功正文；恢复后必须再次 200。三个阶段分别保存 `curl -i` 输出到 `$E`。

```mermaid
flowchart TD
  A["curl -i --max-time 10 -H 'Host: connect.local' http://127.0.0.1:28080/ > $E/allow.txt"] --> B["sed 's/action: allow/action: deny/' $D/intentions.yaml | k apply -f -"]
  B --> C["重复同一 curl，保存 $E/deny.txt；确认服务仍 Ready"]
  C --> D["k apply -f $D/intentions.yaml"]
  D --> E["重复同一 curl，保存 $E/restore.txt；确认恢复 200"]
  E --> F["k -n consul-demo exec deploy/mesh-entry -c nginx -- wget -qO- http://127.0.0.1:19000/config_dump > $E/entry-envoy.json"]
  F --> G["k -n consul-demo exec deploy/mesh-entry -c nginx -- wget -qO- http://127.0.0.1:19000/certs > $E/entry-certs.json"]
  G --> H["k -n consul-demo exec deploy/mesh-entry -c nginx -- wget -T 3 -O- http://mesh-backend:5678/（必须失败）"]
```

核查 `entry-envoy.json` 中 `mesh-backend` upstream 的 TLS transport socket 和证书校验配置，结合 `entry-certs.json` 的有效证书及上述正反向结果判断。`19000` 为本计划所用 sidecar 的预期管理端口，执行时从注入配置确认；取不到证据不能宣称已验证 mTLS。

**步骤 7：记录和可选清理。** 保存 Pod YAML 中的 `imageID`；先删除网格资源再卸载 Consul。清理会移除本实验服务，PVC 与两个命名空间保留；独立端口转发终端按 `Ctrl-C` 结束。

```mermaid
flowchart TD
  A["k -n consul get pods -o yaml > $E/consul-pods.yaml; k -n consul-demo get pods -o yaml > $E/demo-pods.yaml"] --> B["helm get values consul --kube-context higress-dev -n consul > $E/installed-values.yaml"]
  B --> C["sha256sum $D/*.yaml $E/*.txt $E/*.json $E/*pods.yaml $E/installed-values.yaml > $E/SHA256SUMS"]
  C --> D{需要清理本实验?}
  D -->|是| F["k delete -f $D/ingress.yaml -f $D/workloads.yaml -f $D/intentions.yaml --wait=true"]
  F --> G["helm uninstall consul --kube-context higress-dev -n consul --wait"]
  G --> H["k -n higress-system get pods; k -n consul get pvc"]
  D -->|否| I[保留环境供后续联调]
```
