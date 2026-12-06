**建议你以 [minikube-route-codex-teach.md](/home/teaho/IdeaProjects/teaho-infra/higress-ai-demo/plan/minikube-route-codex-teach.md) 为学习主线，然后进入本地源码调试。** 你已经启动 Console，现在最需要的是亲手串通“页面配置如何变成网关行为”。

三份文档的用途不同：

| 文档 | 定位 | 建议 |
|---|---|---|
| [higress-learning-doubao.md](/home/teaho/IdeaProjects/teaho-infra/higress-ai-demo/plan/higress-learning-doubao.md) | 上线接管的学习目录 | 快速浏览，作为查漏补缺清单 |
| [minikube-route-codex-teach.md](/home/teaho/IdeaProjects/teaho-infra/higress-ai-demo/plan/minikube-route-codex-teach.md) | 路由、插件、排障实操 | **现在优先学** |
| [local-development-debugging.md](/home/teaho/IdeaProjects/teaho-infra/higress/docs/walmart/local-development-debugging.md) | 本地 Core/Pilot 接管与断点调试 | 基础实操完成后逐层深入 |

**注意：豆包那份文档有一处关键架构表述不准确。** 它写“自研控制面替代 Istio Pilot”，但你当前部署实际包含 Higress Core 和 Pilot/discovery。应按下面理解：

```text
配置链路：
Console → Kubernetes → Core → Pilot → Gateway

业务链路：
客户端 → Gateway → 后端服务
```

所以它适合当学习目录，不宜直接当作源码和架构依据。

**结合你的进度，按这个顺序学：**

1. **先完成路由教程第 1～4 节。**  
   理解 Pod、Service、Ingress，部署模拟后端，通过本地 Console 创建路由，用 curl 得到后端响应。  
   验收：你能解释 Host、Path、Service 端口各自影响什么。

2. **接着学第 8 节的路由部分，以及第 10 节。**  
   查看 Envoy 实际配置，区分路由未命中、上游 404、连接失败。插件和 Redis 的检查先跳过。  
   验收：遇到一次 404，能拿出日志证据说明错误来自哪里。

3. **再学第 11.2 节，配合调试教程第 3 节“只调 Console”。**  
   在 Java 的路由保存接口、SDK 转换和 Kubernetes 写入处打断点。  
   验收：亲眼看到页面输入如何转换成 Ingress。你现在已有本地 Console，很适合做这一步。

4. **然后完成第 5～9 节的插件实验，再读第 12 节。**  
   学习私有 Registry、WasmPlugin、Redis、Token 限流和插件加载验证。  
   验收：不仅请求成功，还能主动触发限流，并确认使用的是私有仓库里的插件。

5. **最后进入调试教程第 4、5 节。**  
   先本地调 Core，再本地调 Pilot，每次只接管一层。  
   验收：修改一条路由，看到对应断点命中、新配置下发，以及 Gateway 行为改变。

**你下一次学习就做一个小目标：在本地 Console 创建一条测试 HTTP 路由，找到它对应的 Ingress，并通过 Gateway 请求成功。** 先完成这个过程，再追 Java 断点，会比同时启动和调试所有组件更容易理解。