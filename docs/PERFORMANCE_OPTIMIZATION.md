# CiteLens 前端打包与全栈性能优化记录

> 记录时间：2026-12-22  
> 排查背景：在本地 `http://127.0.0.1:8000` 侧边栏切换页面时出现明显卡顿（尤其是切到「数据对账」「文档管理」或切回「知识问答」）。

---

## 一、卡顿根因诊断

实际测下来，浏览器长时间闲置清理缓存只是次要因素（此前静态资源确实缺少 `Cache-Control` 强缓存），**真正导致每次切页都卡顿的 4 个核心瓶颈**是：

1. **路由缺少 `<KeepAlive>` 保活，切页反复销毁重建**：
   - 切离再回到「知识问答 `/`」时，`PdfViewerPanel` 被卸载重建，每次都重新拉取 1.22 MB PDF 原文与 1.81 MB 分块详情并重绘 Canvas。
   - 切到「数据对账 `/consistency`」「文档管理 `/documents`」时，每次 `onMounted` 无条件重新请求后端接口。
2. **分块原文抽屉急切拉取 + `pdfjs-dist` 静态打包阻塞首屏**：
   - `PdfViewerPanel.vue` 在右侧分块抽屉默认关闭的情况下，依然在打开文档时立刻请求 `GET /api/documents/{id}`（单份 359 页 PDF 分块 JSON 高达 **1,812.5 KB**）。
   - `pdfjs-dist`（325 KB raw / 95.5 KB gzip）在组件顶部静态导入，首屏加载即强制下载解析；`lucide-vue-next` 图标被拆成 6 个 0.3~0.5 KB 碎片小文件。
3. **后端读接口无缓存，每次都在同步反序列化上百 MB 磁盘文件**：
   - `GET /api/overview` 单次耗时 **2,354.5 ms**（2.4 秒），其中 `_read_wal_stats()` 每次把累积到 **85.5 MB** 的 `data/db/ingestion.wal.jsonl` 从头反序列化成大量已提交事务对象（1,329 ms），`system_overview()` 又重复读取 `chroma/records.json`（15.7 MB）和 `bm25/index.json`（12.6 MB）两遍（724 ms）。
   - `GET /api/documents`（710.5 ms）同样重复加载两遍向量/BM25 索引；`GET /api/traces/query`（123.9 ms）每次全量解析 14.1 MB 日志。
4. **未开启 HTTP 压缩与浏览器缓存策略**：
   - 大体积 JSON（`1.81 MB`、`660 KB`、`534 KB`）和前端静态资源全部裸传，未开启 `GZip`。
   - 带内容哈希的 `/assets/*` 缺少 `Cache-Control: immutable`，而入口 `index.html` 缺少 `Cache-Control: no-cache`（甚至会触发浏览器启发式缓存旧版 HTML）。

---

## 二、已实施的优化项

### 前端工程与运行时（`frontend/`）
- **路由保活与生命周期收敛**：`App.vue` 使用 `<KeepAlive :max="6">` 缓存六大工作台视图；`WorkspaceView.vue` 通过 `onActivated` / `onDeactivated` 精准挂载与卸载全局快捷键；`QueryTraceView.vue` 在激活及 `route.query.traceId` 变化时按需刷新。
- **Pinia 状态并发去重与短时缓存**：`stores/workbench.ts` 为 `refreshOverview` 与 `refreshDocuments` 增加 in-flight Promise 并发去重和 15s 新鲜度窗口，手动刷新及写操作完成后传 `{ force: true }` 强制同步。
- **侧边栏悬停预加载（Prefetch）**：`router/index.ts` 导出 `prefetchRoute(path)`，`AppShell.vue` 在导航项 `mouseenter` / `focus` 时提前加载目标路由 chunk。
- **PDF 引擎按需加载、实例 LRU 缓存与分块抽屉懒加载**：`PdfViewerPanel.vue` 将 `pdfjs-dist` 改为动态 `import('pdfjs-dist')`；为已解析的 `PDFDocumentProxy` 建立最多 3 份的 LRU 缓存；分块列表 `GET /api/documents/{id}` 改为仅在用户点开「原文分块」抽屉（或 PDF 不可读回退）时才懒加载并缓存（最多 8 份）。
- **Vite 分包收敛**：`vite.config.ts` 将 `lucide-vue-next` 统一合并为单独的 `icons` chunk，消除 6 个零散 0.3~0.5 KB 碎片请求。

### 后端传输与读路径（`src/agent_mini/`）
- **GZip 压缩与精确缓存头**：`web_api/app.py` 启用 `GZipMiddleware(minimum_size=1024, compresslevel=6)` 并排除 `text/event-stream`（保证 SSE 流式不被缓冲）与 `application/pdf`（保留大 PDF 的 `Accept-Ranges: bytes` 分段加载）；`/assets/*` 返回 `Cache-Control: public, max-age=31536000, immutable`；`index.html` 返回 `Cache-Control: no-cache`；PDF 接口返回 `Cache-Control: private, max-age=300`。
- **基于文件 `stat` 指纹（`mtime_ns + size`）的读缓存**：
  - `dashboard/trace_reader.py` 按 `(path, trace_type, mtime_ns, size)` 缓存已解析的 JSONL trace 并改为逐行流式读取。
  - `web_api/routes.py` 为本地索引的 `/api/overview`、`/api/documents`、`/api/documents/{id}` 与 `_read_wal_stats` 增加文件指纹校验缓存，并在所有写接口执行后立刻失效，且对 `pdf_available` 保持实时检查，兼顾极速响应与零脏读。
  - `ingestion/wal.py` 改为逐行流式读取，并跳过为已提交事务构造重型 `ChunkRecord` 快照对象。

---

## 三、优化前后实测对比

### 1. 前端打包产物对比（`frontend/dist/assets`）

| 指标 | 优化前 | 优化后 | 变化 |
|---|---:|---:|---|
| 构建产物文件数 | 29 个 | **24 个** | 合并 6 个 0.3~0.5 KB 图标碎片为单个 `icons` chunk（3.86 KB gzip） |
| 入口主脚本 `index-*.js`（raw / gzip） | 18.64 KB / 7.06 KB | **13.69 KB / 5.80 KB** | raw **-26.6%**，gzip **-17.8%** |
| 首页 `WorkspaceView-*.js`（raw） | 37.89 KB | **34.52 KB** | **-8.9%** |
| `pdfjs-dist`（326 KB / 95.8 KB gzip） | 顶部静态导入 | **按需动态加载** | 不再阻塞首页模块解析与 `index.html` 预加载 |
| `/assets/*` 传输与缓存头 | 无压缩、无 `Cache-Control` | **`gzip` + `immutable (1 年)`** | 闲置后重访无需重复拉取静态资源 |

### 2. 后端核心接口耗时与传输体积对比（本地 10 份 PDF / 3,137 分块实测）

| 接口 | 优化前耗时 | 优化后热命中耗时 | 优化前体积 | 优化后 GZip 传输体积 |
|---|---:|---:|---:|---:|
| `GET /api/overview` | 2,354.5 ms | **4.3 ms**（**-99.8%**） | 4.1 KB | **1.5 KB**（-63%） |
| `GET /api/documents` | 710.5 ms | **9.8 ms**（**-98.6%**） | 659.6 KB | **25.4 KB**（**-96.1%**） |
| `GET /api/documents/{id}` | 357.1 ms | **33.1 ms**（**-90.7%**） | 1,812.5 KB | **228.9 KB**（**-87.4%**） |
| `GET /api/traces/query?limit=80` | 123.9 ms | **11.0 ms**（**-91.1%**） | 534.3 KB | **35.7 KB**（**-93.3%**） |
| `GET /api/traces/ingestion?limit=30` | 5.6 ms | **4.8 ms** | 34.3 KB | **4.6 KB**（**-86.6%**） |
| `GET /api/evaluation/datasets` | 770.9 ms（冷）/ 15.5 ms | **285.0 ms（冷）/ 9.6 ms** | 0.9 KB | 0.9 KB |

### 3. 真实浏览器端到端体验对比（`http://127.0.0.1:8000`，1440×900）

| 操作场景 | 优化前 | 优化后 | 核心改善 |
|---|---|---|---|
| 首次打开首页 `/`（至 `已对齐` + PDF 渲染完成） | **3,873 ms** / 19 请求 / **6.18 MiB** | **410 ms**（**-89.4%**）/ 13 请求 / **1.24 MiB**（**-79.9%**） | 取消首屏急切拉取 1.81 MB 分块；API 全量 GZip + 读缓存 |
| 切到「文档管理 `/documents`」 | **977 ms**（694 KB） | **423 ms**（**-56.7%**，30 KB gzip） | 传输体积降 **95.7%** |
| 首次切到「数据对账 `/consistency`」 | **2,404 ms** | **361 ms**（**-85.0%**） | 告别 2.4 秒 WAL 阻塞 |
| 二次切到「数据对账 `/consistency`」 | **2,474 ms**（重复请求） | **0 网络请求**（`<KeepAlive>` 秒切） | 无重挂载、无重复拉取 |
| 从其他页切回「知识问答 `/`」 | **649 ms** + 重下 **1.22 MB PDF & 1.81 MB 分块** | **0 网络请求**（`<KeepAlive>` 秒切） | PDF `<canvas>`、滚动位置与高亮零丢失 |
| 点开右侧「原文分块」抽屉 | 首屏强制下载 1.81 MB | 点击时按需拉取 1 次（228.9 KB gzip），再次开关 **0 请求** | 懒加载 + 组件级缓存 |

---

## 四、自动化验证结果

- **前端校验**：`npm --prefix frontend run typecheck`（0 错误）、`npm --prefix frontend test`（**12 个测试套件 / 55 项 Vitest 全通过**，含新增 `workbenchStore.spec.ts`）、`npm --prefix frontend run build` 通过。
- **后端全量验收**：`powershell -ExecutionPolicy Bypass -File scripts/verify.ps1` 全绿（Ruff 189 文件无报错且格式一致、**598 项 pytest 全通过**、Wheel/SDist 构建成功、4 项 E2E 全通过）。
- **浏览器实测**：全流程 6 个页面切换与分块抽屉验证 **0 console errors**、**0 HTTP 4xx/5xx errors**。

> 后续状态同步（2026-12-27）：在阶段 I 新增 Agentic 多跳检索与句级引证核验后，上述全栈性能优化策略继续生效，自动化回归已扩充至 **13 个测试套件 / 59 项前端 Vitest 单测**与 **610 项后端 pytest / 4 项 E2E**。
