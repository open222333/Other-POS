# 專案優化分析報告

> **Other-POS 注意**：本檔沿用自 Python-ERP_WMS，提到產品、倉庫、庫存、出入庫的條目是 WMS 版的歷史紀錄，那些模組在本專案已移除。

> 產出日期：2026-07-04。涵蓋後端效能、安全性、程式碼品質、前端效能四個面向。
> CLAUDE.md「Bug 修復記錄」中已修復的問題不在此列。

## 修復狀態（2026-07-05 更新）

**定點修復（2026-07-04）**：本報告所有定點問題已修復，修改處以 `# [OPT]` / `// [OPT]` 標記，詳見 `docs/FIXES.md`。

**大型重構已完成（2026-07-05，修改處以 `# [REFACTOR]` / `// [REFACTOR]` 標記）**：

| 項目 | 成果 |
|---|---|
| 單元測試套件 | `tests/unit/` 共 14 檔、139 tests（137 passed + 2 skip）。執行：`python3 -m pytest tests/unit -q`。mongomock 取代 MongoDB、fakeredis 取代 Redis。2 個 skip 係 mongomock 不支援 `$dateToString onNull` |
| 狀態常數化 | `src/constants.py`：OrderStatus / CustomerOrderStatus / PosOrderStatus / DeliveryOrderStatus / InvoiceStatus + 合法轉移表。app/、src/ 共 84 處替換；delivery adapters 傳給外部平台的字串刻意不動 |
| inbound/outbound 合併 | `src/models/order_base.py`（共用基類）+ `app/common/order_views.py`（共用 handler）+ `src/services/order_service.py`。url_map 與 swagger docstring 前後 byte-identical。附帶強化：OutboundOrder.complete 改原子轉移（原有並發雙重完成競態） |
| POS Service 層 | `src/services/pos_service.py`（checkout/refund）。view 646 行（-163）。注意：service 依賴 request context（get_jwt），非 HTTP 情境呼叫需先注入 claims |
| SSE 一次性 ticket | `POST /customer-order/stream-ticket`（TTL 30s，Redis GETDEL 一次性）+ `src/models/sse_ticket.py`；KitchenView 改自管重連（3s，取新 ticket 重建）。舊 `?token=` JWT 路徑保留為 deprecated 過渡 |
| PosView 拆分 | 1649 → 328 行。`frontend/src/components/pos/` 9 檔（含 usePosPayment composable）。vue-tsc 0 錯、build 成功 |

## 未完成項目與未來調整細項

### 1. ~~pydantic 驗證層~~（✅ 2026-07-08 完成）

- `src/schemas/base.py`：`ObjectIdStr` / `LooseObjectIdStr`（空值放行給手寫必填檢查）、`validate_payload()`（錯誤回 `{'success': False, 'message', 'errors': [{'field','message'}]}` 400）、`apply_coerced()`（轉型寫回原 dict）
- `src/schemas/domain.py`：InOutOrder / CustomerOrder / Product / Inventory / PosCheckout schemas。原則：**只驗型別與結構、欄位全 Optional**，必填與業務規則留給既有手寫檢查（原錯誤訊息不變）
- 已接入：customer_order 顧客建單（插在兩段手寫檢查之間，封掉 `float(price)` 500 crash）、order_views create/add_item/update_item（封掉非法 ObjectId 500 與字串數字比較 TypeError）、product create/update、inventory adjust/batch、pos checkout
- 測試：`tests/unit/test_schemas.py` 9 tests；全套 148 tests 綠。pydantic==2.13.4 已入 requirements.txt
- **後續可收緊**（目前為不破壞相容的最鬆驗證）：欄位改必填並統一移除手寫檢查（需同步前端錯誤處理）、qty/price 加範圍上限、status 欄位以 constants 枚舉驗證

### 1b. 同批完成的小收尾（2026-07-08）
- `app/settings/view.py:35` flasgger YAML bug 已修（`/apispec_1.json` 恢復可用，建議部署後開 `/apidocs` 確認）
- `docs/API.md` 已補 `POST /customer-order/stream-ticket` 與 `/stream` 認證方式變更

### 2. SSE 改 MongoDB Change Streams（被基礎架構阻擋）
- 前置條件：MongoDB 需 replica set。現行 docker-compose 為 standalone（已查證無 replSet 設定）
- 若要做：mongo 服務加 `--replSet rs0` + 初始化 `rs.initiate()` + 連線字串加 `?replicaSet=rs0`，再把 `app/customer_order/view.py` 兩個 stream 的 2 秒輪詢改 `collection.watch()`
- 現況可接受：輪詢已有 hash 去重與 find_active limit=500，低優先

### 3. 大列表虛擬滾動（依原判準延後）
- 觸發條件：單列表資料 >1000 筆才做。標的：ProductsView、MovementsView、LogsView。建議 `vue-virtual-scroller`。目前有分頁，非急迫

### 4. 收尾與部署注意（下次調整時處理）
- `docs/API.md` 待補：`POST /customer-order/stream-ticket`；`GET /customer-order/stream` 認證改 ticket、`?token=` 標 deprecated；前端全面換版後可移除舊路徑（搜 `# [REFACTOR]` deprecated 標記）
- **既有 bug（非本次造成，未修）**：`app/settings/view.py:35` swagger docstring 的 `{key: value}` 未加引號 → `/apispec_1.json` 整體 500。修法：該行加引號即可
- requirements.txt 尚未加 pydantic（驗證層未做）；新鎖版本（cryptography==44.0.1 等）建議乾淨環境 `pip install -r` 驗證
- 部署前檢查：`python3 -m pytest tests/unit -q` 全綠 → `k6 run tests/k6/smoke.js` → 人工點 POS 報表頁（sales_summary 已改 aggregation）與廚房頁（SSE ticket 新流程）→ 首次啟動記下隨機 admin 密碼（run.py 只印一次）
- 沙箱曾在 `frontend/node_modules/@esbuild/` 補 linux-arm64 binary 供驗證 build，未動 package.json/lockfile；本機 `npm ci` 會自動清掉，無需處理
- 監控留意：POS 結帳/退款的 log 改以 `src.services.pos_service` logger 名稱輸出（訊息文字不變）
- 行為強化點（已測試覆蓋，留意即可）：OutboundOrder.complete 原子化；`OutboundOrder.find_by_id` 對非法 ObjectId 仍拋例外（維持原行為，未順手改 404——未來可統一）
- 測試維護：新增後端功能時同步加 tests/unit 測試；aggregation 相關測試受 mongomock 限制可 skip 並註明

## 新一輪優化盤點（2026-07-08）

**已完成（N1-N3，`# [OPT-N1]` / `# [OPT-N2]` / `# [OPT-N3]` 標記）**：

| # | 項目 | 成果 |
|---|---|---|
| N1 | 交易一致性 | `src/mongo.py` 新增 `supports_transactions()`（探測 replica set 能力，程序生命週期內快取一次；mongomock/standalone 自動偵測為 False）+ `get_client()`。`src/services/order_service.py` 的 `_run_complete()` 支援時把「狀態轉移→庫存調整→movement→log」四步包進 MongoDB transaction（中途例外自動 abort，退回重試非交易路徑一次）；不支援時直接走原順序寫入，行為完全一致。相關 model 方法（`OrderBase.complete`、`Inventory.adjust`、`StockMovement.create`、`Log.create`、`Warehouse.find_by_id`）加 `session=None` 可選參數，向下相容。`docker-compose.db.yml` 新增 `--replSet rs0` 與冪等的 `mongo-init` 一次性初始化容器；`conf/config.ini.default` 註記連線字串需加 `?replicaSet=rs0`。**未動使用者本機 `conf/config.ini`**（gitignored 的實際部署設定，避免在使用者未執行遷移步驟前默默改變連線行為導致連不上）。測試：`tests/unit/test_order_service_transaction.py`（探測快取、session 全路徑透傳、交易失敗自動 fallback 仍完成） |
| N2 | 可觀測性 | `src/observability.py`：request-id（沿用/產生 `X-Request-ID`，注入所有 log record）、結構化 JSON 日誌（`LOG_JSON=1`）、慢請求記錄（`SLOW_REQUEST_MS` 預設 1000ms，排除 SSE `/stream` 路徑）、Sentry 選配（`SENTRY_DSN` 有值才載入，未安裝套件不中斷啟動）。`app/__init__.py` 一行 `init_observability(app)` 掛載。測試：`tests/unit/test_observability.py` |
| N3 | 熱點快取 | `src/cache.py`（`cached_json`/`invalidate`，Redis 故障一律 fallback 直接執行，不影響點餐主流程）。`GET /customer-order/menu` 的 menu payload 快取 60 秒（QR token 驗證與 session token 發放不快取，每請求照跑）。`app/menu/view.py` 全部 15 個寫入端點（create/update/delete menu、item、category、option-group、import-all、import）成功後呼叫失效。測試：`tests/unit/test_menu_cache.py`（快取命中、更新/新增失效、Redis 故障 fallback） |

**部署前置動作（N1 需要，非自動生效）**：現有 standalone MongoDB 部署要啟用交易保護，需：① `docker compose up -d mongo mongo-init` 讓 replica set 初始化 ② 手動把 `conf/config.ini` 的 `MONGO_URI` 加上 `?replicaSet=rs0` ③ 重啟應用。未執行這些步驟不影響現狀（自動 fallback），只是沒有交易保護。

**N4 前端 JS→TS（✅ 2026-07-08 完成）**：`frontend/src` 全部 17 個 .js 檔（`stores/cache.js`、`api/client.js` 與其餘 15 個 `api/*.js`）遷移為 .ts，內容邏輯逐字不變，僅補參數型別（新增 `api/types.ts` 共用型別：`Params`/`Data`/`Id`，刻意用 `Record<string, any>` 而非為每個端點手刻精確 interface，避免與後端 shape 不同步）。`tsconfig` 未設 `allowJs`，無需改動。`npx vue-tsc --noEmit` exit 0（零錯誤）、`npm run build` 成功。至此前端已無 .js 檔，vue-tsc 型別檢查全覆蓋。

**所有 N1-N4 項目已全數完成。**

## 第三輪盤點（2026-07-10，新發現，均已驗證非重複）

| # | 項目 | 說明 |
|---|---|---|
| ~~N5~~ | ~~死程式碼／未用套件~~（✅ 2026-12-12 完成，見 FIXES.md） | `src/mysql.py`（PyMySQL 連線池）全專案無任何 import；`requirements.txt` 的 `fake-useragent`、`opencv-python-headless`（~90MB）、`PyMySQL` 三個套件同樣無任何 import。專案純用 MongoDB（CLAUDE.md 從未提及 MySQL），這是留下的樣板殘留，拖慢 build 並放大 image 體積。建議：刪除 `src/mysql.py`、`conf/config.ini(.default)` 的 `[MYSQL]` 區段、三個套件 |
| ~~N6~~ | ~~無健康檢查端點與容器 healthcheck~~（✅ 2026-12-13：`/healthz`＋api／redis／nginx healthcheck） | 專案無 `/health`／`/healthz` 端點；`docker-compose.api.yml`／`docker-compose.nginx.yml` 的 api、nginx、redis 服務都沒 healthcheck（只有 N1 新增的 mongo 有），`depends_on` 也沒用 `condition: service_healthy`，服務未就緒時仍可能被路由進來（nginx → api 502） |
| ~~N7~~ | ~~nginx 安全 headers 不完整~~（✅ 2026-12-13：`conf/nginx/snippets/`，HTTPS 啟用 HSTS 1 年） | `conf/nginx/conf.d/default.conf.{cloudflare,https-letsencrypt}.template` 的 HSTS header **已寫好但被註解掉**；全站缺 X-Frame-Options / X-Content-Type-Options / Referrer-Policy。已驗證閒置的靜態資源快取、gzip 皆正確，僅安全 header 這塊缺 |
| ~~N8~~ | ~~api 容器無資源限制~~（✅ 2026-10-08 完成） | `docker-compose.api.yml` 已加 `deploy.resources`（預設 512m，`API_MEM_LIMIT` 可調），同批完成 gunicorn 少程序多執行緒與匯出串流，見 `docs/FIXES.md` |
| ~~N9~~ | ~~死的日誌檔設定~~（✅ 2026-12-13：移除 LOG_PATH／LOG_FILE_DISABLE 與 api logs 掛載，LOG_LEVEL 生效） | `src/__init__.py` 的 `LOG_PATH`（建立 `logs/` 資料夾）與對應的 docker volume mount，目前完全沒有 FileHandler 寫入——gunicorn 的 `accesslog/errorlog='-'` 輸出到 stdout（Docker 慣例，這部分正確），但 `logs/` 資料夾本身從未被使用，屬死設定，可清除或補上實際用途 |
| ~~N10~~ | 金流／webhook 模組零測試覆蓋（✅ 2026-12-13 analytics 已補 `tests/unit/test_analytics.py`；**delivery 已完成 2026-07-17；invoice 已完成 2026-10-24，`tests/unit/test_invoice.py`**） | ~~`delivery`~~ 已補 `tests/unit/test_delivery.py` 22 條（webhook 歸屬/自動接單、對應解析三層順序、linked_products 跨倉扣庫存、庫存不足、防重複、API 權限），並同批完成 view 拆分（`app/delivery/views/` 套件）與菜單品項對應功能。**尚缺**：`invoice`（598 行 view + 132 行 model，ECPay 電子發票開立/作廢）、`analytics`（240 行，儀表板統計）仍無測試，invoice 涉稅務合規，風險最高 |

**查證後排除的疑似項目**（避免誤導，記錄於此供参考）：
- ~~JWT secret（`conf/flask.json`）被提交進 git~~ — 已用 `git ls-files` 與 `git check-ignore` 驗證，該檔案有被 `conf/.gitignore` 正確排除，**不是真實問題**
- ~~OrderView SSE 事件監聽未清除造成記憶體洩漏~~ — 已讀原始碼確認：重連前已呼叫 `sseConn.close()` 並釋放參考，舊物件連同其 listener 可被 GC，**不是真實問題**
- PosView 缺 `onUnmounted` 空樁 — 純風格建議，非缺陷，未列入

**Backlog（依價值排序，未排程）**：

- **B1 CI/CD**：GitHub Actions 跑 pytest + vue-tsc + build（測試保護網自動化，最高價值）
- ~~**B2 公開端點 rate limit**~~（✅ 2026-12-12 掃碼建單已限流；webhook 未限流，靠簽章驗證）：`POST /customer-order/`、webhook 無限流，惡意灌單風險
- **B3 MongoDB 備份**：mongodump cron + 保留策略（生產必備）
- **B4 nginx 靜態資源**：gzip/brotli、frontend-dist cache headers（檔名已 hash 可長快取）
- B5 E2E 測試：Playwright 跑 POS 結帳、掃碼點餐流程
- B6 依賴弱點掃描：pip-audit / npm audit 進 CI
- B7 swagger docstring 抽 YAML：view 檔案大半行數是文件
- B8 驗證層收緊 / Change Streams / 虛擬滾動（見前述章節）

**經查證不需修**：
- CORS：Flask 預設不回 CORS header，跨來源 JS 本就無法讀取回應，且前後端同源部署，非漏洞
- menu export-all N+1：實查無逐筆查詢，僅 1 次 DB 查詢
- 日期時區混用：全專案已統一 `utcnow()`（儲存一致；但「依台灣當地時間分日」是另一個問題，見第四輪 D4）

## 第四輪盤點：系統設計（2026-10-08，均已讀程式碼確認，未修）

與前三輪不重複。D3 的 ECPay 檢核規則依規格推論，未實際呼叫 API 驗證；其餘可直接由程式碼確認。

**業務邏輯一致性（影響帳與庫存數字）**

| # | 問題 | 位置 | 說明 |
|---|---|---|---|
| ~~D1~~ | ~~外送平台訂單狀態無轉換層~~（✅ 2026-10-09 完成，見 FIXES.md） | `app/delivery/adapters/ubereats.py`／`foodpanda.py` 的 `normalize_order`、`src/models/delivery.py` `create_from_normalized` | 平台狀態只轉小寫就寫入（UberEats `CREATED`/`ACCEPTED`/`CANCELED`），系統只認 `new`/`confirmed`/`cancelled`：新單狀態成為未知值 `created`；後續平台狀態更新被 `update_status` 視為非法值靜默忽略，**平台端取消永遠不會同步**。另外終態以外的轉移不設限（`confirmed` 可退回 `new`）。建議：各 adapter 加平台狀態 → 內部狀態對照表，並套用合法轉移表 |
| ~~D2~~ | ~~三種銷售管道扣庫規則不一致~~（✅ 2026-10-09 完成，見 FIXES.md） | `src/services/pos_service.py`、`app/delivery/views/orders.py`、`src/models/pos.py` `create_from_cust_order` | POS 結帳扣庫、退款回補；外送 confirm 扣庫，**取消不回補、銷售紀錄保留**；掃碼點餐**完全不扣庫**（菜單品項 `linked_products` 未被使用）。庫存會逐漸偏離實際，營收也會多算已取消外送單。建議：統一「確認扣庫／取消或退款回沖」規則，外送取消時同步作廢對應 POS 單並回補 |
| ~~D3~~ | ~~有折扣的訂單無法開立電子發票~~（✅ 2026-10-24 完成，見 FIXES.md） | `src/invoice_providers/ecpay.py` `build_ecpay_items`、`app/invoice/view.py` issue | Items 取折扣前單價，合計為小計；`SalesAmount` 為折扣後總額，依 ECPay 規格兩者須相等，會被拒。單價與總額另以 `int()` 截斷小數（例：9 折 139.5 → 139）。建議：折扣以負項或依比例分攤至品項，金額以四捨五入並確保合計相等 |
| ~~D4~~ | ~~營收報表以 UTC 分日~~（✅ 2026-12-12 完成，見 FIXES.md） | `src/models/pos.py` summary 的 `$dateToString`、`app/pos/view.py` 日期參數 | 未指定 `timezone`，查詢日期亦當 UTC：台灣 00:00–08:00 的銷售歸到前一天，08:00 前「今天」顯示昨天；單號日期亦為 UTC。建議：報表與查詢一律以 `Asia/Taipei` 換算（`$dateToString` 加 `timezone`、查詢區間轉 UTC），儲存維持 UTC 不變 |

**架構**

| # | 問題 | 位置 | 說明 |
|---|---|---|---|
| ~~D5~~ | ~~SSE 長連線佔用請求執行緒且無心跳~~（✅ 2026-10-24 心跳完成；✅ 2026-12-13 顧客點餐頁改輪詢 `/my-orders`，不再佔長連線；廚房看板仍為 SSE，台數少可接受） | `app/customer_order/view.py` `stream_orders`、`customer_stream` | 每支顧客手機、每台廚房看板固定佔一條 gthread（全站預設 2 程序 × 4 執行緒 = 8）；只在資料變動時寫出、無心跳，客人關頁後偵測不到斷線，需等該桌有變動或結帳才釋放。**數桌客人同時在線即可佔滿執行緒，後台與 POS 請求排隊卡住**。短期：每 15 秒送 `: ping` 心跳讓斷線可被偵測；長期：SSE 拆到獨立 async/gevent 服務或改 Redis pub/sub |
| D6 | 庫位（location）只做一半 | `src/models/pos.py` 結帳扣庫與回滾、`app/inventory/view.py` adjust | 僅盤點會寫入 `location_id`，入庫/出庫/POS/外送皆忽略。扣庫只找「同商品同倉、單筆數量足夠」的任一列，庫存分散於多庫位時總量足夠仍判定不足；結帳失敗回滾的 `update_one` 未指定庫位，**可能補到其他庫位列**。建議：決定庫位是否為正式功能——是則各流程補齊並以總量判斷、回滾依實際扣減列；否則移除庫位維度 |
| D7 | 銷售／外送單號隨機產生（✅ 2026-12-12 POS、2026-12-13 外送皆改當日連號） | `src/models/pos.py` `_gen_order_no`、`src/models/delivery.py` `_gen_order_no` | 「日期＋4 碼隨機」，無唯一索引、非連號，不利對帳與稽核；已有 `counters` 連號機制但僅用於出入庫與點單。建議：改用 `counters` 產生連號並加 `order_no` 唯一索引 |
| D8 | 每店設定兩套存法 | `delivery_settings`（專屬 collection）vs `system_settings`（`invoice_settings_{store_id}` 等字串拼接 key） | 驗證、遷移、店家隔離需各寫一套。建議：每店設定統一為專屬 collection（`store_id` + 類型），全域設定才留在 `system_settings` |

**建議順序**：D1、D2（庫存與營收長期失真）→ D5 心跳（改動小、營業尖峰即會發生）→ D3、D4（稅務與日結）→ D6–D8。

## 第五輪盤點：架構與資料庫（2026-10-08 盤點，2026-10-24 補登）

盤點當時只在對話中回報，此處補登。與前四輪不重複；2026-10-24 以程式重新確認，除標示完成者外皆仍存在。A1 以測試實際重現，其餘為讀程式碼確認。

**正確性與資安（P0）**

| # | 問題 | 位置 | 說明 |
|---|---|---|---|
| ~~A1~~ | ~~掃碼點餐銷售從第 2 筆起漏建~~（✅ 2026-10-09 隨 D2 完成，見 FIXES.md） | `app/__init__.py` `pos_delivery_order` 索引 | unique + sparse 複合索引只要有任一欄位就收錄，`source='cust_order'`、無 `delivery_order_id` 的銷售從第 2 筆起撞重複鍵；`bulk_import` 多筆同 source 同樣失敗。已改 `partialFilterExpression` |
| ~~A2~~ | ~~多店家隔離缺漏~~（✅ 2026-10-24 完成，見 FIXES.md） | `app/inventory/view.py`、`app/common/order_views.py`（出入庫）、`app/invoice/view.py`、`app/delivery/views/*`、`app/analytics/view.py`、`app/log/view.py` | 只有 pos、menu、warehouse、customer_order 使用 `get_store_filter()`，違反 CLAUDE.md 硬規則。例：A 店 operator 可帶 B 店倉庫 ID 呼叫 `POST /inventory/adjust` 改 B 店庫存（`inventory/view.py` adjust 的 `Warehouse.find_by_id` 未帶 store_filter），可確認／完成 B 店出入庫單，可看全部店家發票。建議：依 warehouse／store 驗證所有權，補 `test_store_isolation_api.py` 對應案例 |
| ~~A3~~ | ~~同一訂單可能重複開立電子發票~~（✅ 2026-10-24 完成） | `app/invoice/view.py` issue、`src/models/invoice.py` `find_by_order` | 先查再建無鎖，且只擋 `issued`，送出中（`pending`）的不擋；`find_by_order` 無排序，訂單有多筆發票時可能取到 error／voided 那筆而放行；每次 RelateNumber 後綴不同，ECPay 端也不會擋。建議：`invoices` 加「排除 voided／error」的 `order_id` 部分唯一索引，建立改為原子寫入 |
| ~~A4~~ | ~~店家專屬 ECPay 設定從未生效~~（✅ 2026-10-24 完成） | `app/invoice/view.py` issue／void 呼叫 `_get_ecpay()` 未帶參數 | 開立與作廢永遠用全域金鑰，店家設定與機台金鑰覆寫無效；發票紀錄未存開立時的商店代號，店家換商店代號後作廢會對不上。建議：依銷售單 `store_id`（與機台）取設定，發票記錄 `merchant_id`，作廢用同一組 |
| ~~A5~~ | ~~外送訂單可能重複建立~~（✅ 2026-10-24 完成） | `delivery_orders` 無 `(platform, external_order_id)` 唯一索引；`src/services/delivery_service.py` `ingest_normalized` 先查再建 | 平台重送 webhook 與主動拉單同時發生時建出兩筆，各自建銷售、扣兩次庫存；每次 webhook 亦需掃整個 collection。建議：加唯一索引，建立改 upsert 或捕捉重複鍵 |
| ~~A6~~ | ~~操作紀錄權限過寬與正規表達式注入~~（✅ 2026-10-24 店家過濾＋關鍵字跳脫完成；`logs_username_time`／`logs_action_time` 仍用不到，待評估移除） | `src/models/log.py` `_build_query`、`app/log/view.py` `GET /log/` | `GET /log/` 任何登入角色（含 cashier）皆可看所有店家的紀錄；username／action 以未跳脫、不分大小寫的正規表達式查詢，可送出極耗資源的表達式；也因此 `logs_username_time`／`logs_action_time` 兩個索引實際用不到。建議：限 admin（或依店家過濾）、輸入 `re.escape`、改前綴比對或移除無用索引 |

**資料庫結構與索引（P1）**

| # | 問題 | 說明 |
|---|---|---|
| ~~A7~~ | ~~常用查詢缺索引~~（✅ 2026-10-24 完成） | 缺 `delivery_mappings(platform, external_product_id)`（每次接單都查）、`invoices.order_id`（見 A3）、`system_settings.key`（應 unique）、`warehouse_locations.warehouse_id`；`logs`／`stock_movements` 依 `created_at` 清除過期資料時無以它開頭的索引而整表掃描（`GET /log/` 每次開啟都會觸發） |
| A8 | 跨集合參照型別不一致 | `invoices.order_id`、`pos_orders.delivery_order_id`／`cust_order_id`、`stock_movements.reference_id`、`delivery_settings.mapping_template_id` 存字串，對應的 `_id` 為 ObjectId，無法用 `$lookup` 關聯，報表與資料修復困難 |
| A9 | 外送平台原始資料永久保存 | `delivery_orders.raw_payload` 保存完整平台 JSON 且無期限；列表已排除此欄位（2026-10-08 記憶體優化），但儲存量仍持續成長。建議：TTL 或只保留必要欄位 |

**架構（P1）**

| # | 問題 | 說明 |
|---|---|---|
| A10 | 每次啟動自動刪資料、遷移無版本 | `app/__init__.py` `_ensure_indexes` 啟動時刪除重複 inventory 文件，保留哪筆不確定，可能刪掉數量正確的那筆；其餘資料遷移每次開機都跑、無版本紀錄。建議：改為有版本紀錄、手動執行的遷移腳本，刪除前人工確認 |
| A11 | 名義上的 app factory | `app` 於模組載入時建立，Swagger／JWT／限流在 import 時初始化，`config_object` 最後才套用；`create_app` 只能呼叫一次（conftest 亦註明），測試無法切換設定（例如 `ENABLE_SWAGGER=True` 的情況測不到） |
| A12 | 外送平台金鑰只有一組全域設定 | `config.ini` 只能設一組 UberEats store ID／foodpanda vendor code；webhook 可依平台店家代號歸屬分店，但接單、拉單、菜單同步等主動呼叫平台 API 的動作只能對一家店 |
| A13 | 付款與發票金鑰明文存於資料庫 | ECPay `hash_key`／`hash_iv`、LINE Pay secret 明文存在 `system_settings`；API 回應有遮罩，但資料庫備份或 dump 外流即曝光。建議：加密儲存或改環境變數 |

**介面小項**

| # | 問題 | 說明 |
|---|---|---|
| U1 | 側欄「開啟收銀台」連到舊版 | `frontend/src/config/nav.ts` 連 `/pos/`（結尾斜線）→ nginx 送到舊版 Flask 模板 `app/templates/pos/index.html`；持續維護的 Vue 版 `PosView.vue` 在 `/pos`。與快速出入庫已修正的情況相同（見 FIXES.md 2026-10-23） |
| U2 | 搜尋框缺清除按鈕 | 目前只有快速出入庫有；產品、庫存、菜單、操作紀錄等頁面的搜尋框尚未加 |

**建議順序**：D5 心跳（改動最小）→ A2 多店隔離（範圍最大）→ A3、A4、D3 發票 → A5、A7 索引 → 其餘。

**2026-10-24 進度**：D5、A2、A3、A4、D3、A5、A6、A7 已完成（見 FIXES.md 同日條目）。剩餘：D4、D6–D8、A8–A13、U1、U2，以及 N5–N7、N9、N10（invoice 已補測試，analytics 仍無專屬測試）。

## 第六輪盤點：UI（2026-10-24 盤點，2026-10-25 處理，進度見本節末）

接續第五輪的 U1、U2。數字為掃描 `frontend/src` 所得；手機版面尚未在實機或瀏覽器截圖確認（沙箱無瀏覽器），列為 U13。

**資料正確性（使用者會看到錯的內容，P0）**

| # | 問題 | 位置 | 說明 |
|---|---|---|---|
| U3 | 列表靜默截斷，無分頁 | `PosSalesView.vue`、`InOutboundView.vue`、`ProductsView.vue`、`stores/cache.ts`、`CustOrdersView.vue`、`DeliveryOrdersView.vue` | 這些頁面呼叫列表 API 時沒帶 limit／offset，只拿到後端預設筆數且沒有任何提示：POS 銷售只顯示最新 50 筆、出入庫單 50 筆、顧客訂單 100 筆、外送訂單 200 筆、產品 200 筆。產品清單同時是 `stores/cache.ts` 的共用快取，**超過 200 個產品時，入庫、菜單連結商品等選單會找不到後面的產品**。只有操作紀錄頁有「已達上限」提示。建議：列表加分頁或「載入更多」，產品選單改為搜尋式下拉 |
| U4 | 部分時間顯示早 8 小時 | `src/models/{log,order_base,customer_order,store,store_role}.py` 輸出、`frontend/src/utils/format.ts` `fmtDate` | 這些 model 的時間以 `isoformat()` 輸出、**沒有加 `Z`**，前端 `new Date()` 會當成當地時間解讀，台灣使用者看到的操作紀錄、出入庫單、顧客訂單、分店建立時間都早 8 小時（POS、發票、外送、菜單有加 `Z`，顯示正確）。建議：後端統一輸出帶時區的 ISO 字串，或 `fmtDate` 對無時區字串一律當 UTC |

**互動與一致性（P1）**

| # | 問題 | 位置 | 說明 |
|---|---|---|---|
| U5 | 大量使用瀏覽器原生 confirm／alert | 10 個檔案共 28 處（UsersView、ProductsView、MenusView 各 4） | 樣式無法控制、手機上體驗差、無法說明後果。**顧客點餐頁 `OrderView.vue` 也用 `alert()`** 顯示送出失敗與必選提示，客人看到的是瀏覽器原生框。建議：做共用確認框元件＋點餐頁改頁內提示 |
| U6 | 自製彈窗缺基本行為 | 11 個檔案的 `modal d-block` 自製彈窗 | 全部不支援 ESC 關閉、開啟時背景仍可捲動、沒有焦點移入與鎖定（鍵盤與螢幕閱讀器無法正確操作）。建議：抽共用 `<AppModal>` 元件統一處理 |
| U7 | 純圖示按鈕缺可讀名稱 | 77 個純圖示按鈕中 46 個沒有 `aria-label`／`title`（MenusView 10、UsersView 8、DeliverySettingsView 4） | 螢幕閱讀器只讀出「按鈕」，滑鼠移上去也沒有提示 |
| U8 | 深色模式有破圖 | `views/admin` 共 32 處寫死淺色（`#fff`、`bg-white`、`bg-light`、`text-dark` 等），最多為 DeliverySettingsView 8、InvoiceSettingsView 6 | 開啟深色模式時這些區塊仍是白底。**2026-10-23 新增的庫存移動紀錄手機卡片（`MovementsView.vue` `.mv-card`／`.mv-remark`）也寫死白底**。建議：改用 `--card-bg` 等既有 CSS 變數或 Bootstrap `bg-body-*` |
| U9 | 表單沒有欄位層級的錯誤提示 | 後台頁面使用 `is-invalid`／`invalid-feedback` 的檔案為 0 | 驗證錯誤只靠右上角 toast，使用者看不出是哪個欄位錯；toast 3 秒後消失 |

**維護性（P2）**

| # | 問題 | 說明 |
|---|---|---|
| U10 | 超大頁面元件 | MenusView 1249 行、OrderView 1025 行、SettingsView 979 行、UsersView 835 行、ProductsView 799 行；PosView 已拆分可作為範例（OPTIMIZATION_REPORT 早期項目） |
| U11 | 死檔與重複頁面 | `components/HelloWorld.vue`（Vite 樣板）、`components/AppSidebar.vue`（CLAUDE.md 註明為廢棄空殼）、`views/admin/InboundView.vue`／`OutboundView.vue`（router 已不引用）；另有 6 個 Flask 舊模板 `app/templates/{admin,docs,kitchen,order,pos,quick_io}/index.html` 與 Vue 版並存（U1 即為其造成的連結錯誤） |
| U12 | 行內樣式過多 | `views` 內 150 處 `style="..."`，多為固定寬度；手機版需靠 `style.css` 以 `!important` 覆寫（2026-10-24 手機版修正），建議逐步改為 class |
| U13 | 手機版面未經實際畫面確認 | 2026-10-23／24 的手機版修改（快速出入庫、移動紀錄、後台框架、`v-stack-table`）只做了 jsdom 行為檢查；需在 iPhone／Android 實機或瀏覽器手機模式逐頁確認，特別是有表單輸入的表格（出入庫明細、菜單品項）轉成卡片後的可用性 |

**建議順序**：U3、U4（內容錯誤，影響決策）→ U8（自己新加的卡片先修）→ U5、U6（共用元件一次解決多頁）→ U1、U2、U7、U9 → U10–U13。

**2026-10-25 進度**（詳見 FIXES.md 同日條目）

| # | 狀態 | 備註 |
|---|---|---|
| U1 | ✅ 完成 | |
| U2 | ✅ 完成 | 用原生 `type="search"`；Firefox 桌面版無「×」，但 Esc 可清除 |
| U3 | ✅ 完成 | 另修正：外送訂單頁狀態值與後端不符、產品匯出上限 1000、`limit=0` 可不限筆數 |
| U4 | ✅ 完成 | 採前端方案（無時區字串當 UTC）；後端輸出未改，新頁面請一律用 `fmtDate`／`parseServerDate` |
| U5 | ✅ 完成 | |
| U6 | ✅ 完成 | 採全域增強器而非 `<AppModal>` 元件，各頁免改；之後若拆共用元件可移除 |
| U7 | ✅ 完成 | 41 個（掃描到的純圖示 `<button>`；`<a>` 或含其他元素的不在內） |
| U8 | ✅ 完成 | |
| U9 | 🔶 部分 | 已有 `useFieldErrors`，產品表單已套用；其餘表單（使用者、分店、菜單、倉庫）待逐步套用 |
| U10 | ⏸ 延後 | 拆元件改動面大、需實機回歸，建議配合功能修改時逐頁進行 |
| U11 | 🔶 部分 | 4 個死檔已刪；6 個 Flask 舊模板仍保留（nginx 仍有路徑會送到 Flask，刪除前需確認無人使用） |
| U12 | ⏸ 延後 | 隨 U10 一起處理 |
| U13 | ⏸ 待人工 | 沙箱無瀏覽器，需在手機或瀏覽器手機模式確認；本輪新增的確認框、Esc 關閉、載入更多也一併檢查（→ 第七輪已以 Chromium 截圖完成） |

## 第七輪：UI 收尾（2026-11-07）

處理第六輪剩下的 U9、U10、U12、U13。U13 改用 Chromium（Playwright）在沙箱實際截圖，因此一併找出數個只有看畫面才會發現的問題（詳見 FIXES.md 同日條目）。

| # | 狀態 | 備註 |
|---|---|---|
| U9 | ✅ 完成 | 倉庫、分店（含分店帳號）、使用者／模板／店家／店家角色、菜單／品項／分類／選項組、產品分類全部套用 `useFieldErrors` |
| U10 | ✅ 完成 | 拆出 17 個子元件；頁面行數：Menus 1251→742、Order 1026→693、Settings 981→187、Users 836→86、Products 821→459 |
| U12 | ✅ 完成 | 行內樣式 150→22 處（剩動態綁定與單一顏色）；工具 class 在 `style.css` 末段 |
| U13 | ✅ 完成 | 21 個頁面 × 手機／桌機／深色截圖；修正深色模式文字、手機卡片排版、備餐顯示與 POS 頂列、點餐頁桌號與分類列、菜單頁手機流程；另發現並修正**產品無法新增／編輯**（schema 型別錯）與**庫存查詢 SKU 空白、搜尋報錯** |

**新發現、未處理**

| # | 問題 | 說明 |
|---|---|---|
| U14 | `views/admin/CategoriesView.vue` 為死檔 | router 的 `categories` 已改導向產品頁，全專案無任何 import；產品分類功能在 `components/products/ProductCategoriesTab.vue`。可刪除 |
| ~~U15~~ | ~~手機版銷售紀錄篩選列的「~」~~（✅ 2026-11-09 隨 U17 完成） | 改為共用 `.date-range`，銷售紀錄、操作紀錄、發票三頁一起處理 |
| U17 | ✅ 2026-11-09 完成 | 多螢幕尺寸檢查（320／360／768／844 橫向／1180／1920／2560），見 FIXES.md 同日條目 |
| U16 | 實機確認 | 截圖為 Chromium 手機模擬；iOS Safari 的日期欄位、`:has()` 選擇器（卡片勾選框、深色模式 body 底色，iOS 15.4+ 支援）仍建議實機看一次 |

## P0 — 高優先（建議立即修復）

### 安全性

| # | 問題 | 位置 | 說明 |
|---|------|------|------|
| S1 | **IDOR：倉庫更新/刪除無店家隔離** | `app/warehouse/view.py:47-73` | `update_warehouse` / `delete_warehouse` 未用 `get_store_filter()` 驗證所有權，知道 ID 即可改/刪別店倉庫。對比：GET 端點有正確過濾 |
| S2 | **IDOR：菜單品項/分類編輯無店家驗證** | `app/menu/view.py:390-496` | `update_item` / `delete_item` / `update_category` / `delete_category` 未先驗證 `mid` 屬於當前店家。對比：`add_item`（:375）有檢查 |

### 後端效能

| # | 問題 | 位置 | 說明 |
|---|------|------|------|
| B1 | POS 報表在 Python 端統計 | `app/pos/view.py:775-820` | `sales_summary` 以 `limit=0` 撈全部訂單再用迴圈 groupby，應改 MongoDB aggregation（`$group`/`$sum`） |
| B2 | `users.username` 無索引 | `src/models/user.py:48` | 每次登入都全表掃描，應建 unique index |
| B3 | 庫存列表 N+1 查詢 | `app/inventory/view.py:52-64` | 逐筆查 product/warehouse 名稱，應改 `$lookup` 或 `$in` 批次查詢 |

### 程式碼品質

| # | 問題 | 位置 | 說明 |
|---|------|------|------|
| Q1 | inbound/outbound 300+ 行重複 | `app/inbound/view.py`、`app/outbound/view.py`（各 471 行） | 10 個端點結構完全相同，僅文案不同。抽共用工廠函式/基類 |
| Q2 | 無 schema 驗證層 | 全 `app/` 70+ 處 | 手寫 `request.get_json().get()` 鏈，建議導入 pydantic 統一驗證 |

### 前端效能

| # | 問題 | 位置 | 說明 |
|---|------|------|------|
| F1 | KitchenView `v-for :key` 用索引 | `KitchenView.vue:187,191` | SSE 更新時 DOM 錯誤復用，廚房畫面閃爍/資料錯位。改用穩定 ID 作 key |
| F2 | 生產環境 console.debug | `frontend/src/api/index.ts:13-16` | 每個 API 呼叫都輸出 log（含 token 前綴），包 `import.meta.env.DEV` 判斷 |

## P1 — 中優先

**安全性**
- 無 CORS 設定（`app/__init__.py`），建議應用層明確設定允許來源
- SSE 端點 JWT 走 query string（`app/customer_order/view.py:264-276`），token 會進 nginx log；考慮短期一次性 token
- 啟動時建立預設帳號 `admin/admin`（`run.py:40-46`），改為隨機密碼並印出

**後端效能**
- `products.sku` / `products.barcode` 無索引（`src/models/product.py:183,194`）；sku 應為 unique
- 產品匯入逐筆 `find_by_sku`（`app/product/view.py:253`），改 `$in` 批次
- `CustomerOrder.find_active()` 無 limit（`src/models/customer_order.py:101`）
- gunicorn 預設 workers=2/threads=2，依核心數調整
- menu export-all 逐筆重查（`app/menu/view.py:241`）

**程式碼品質**
- ⚠️ **outbound 列表分頁疑似缺失/未定義變數**（`app/outbound/view.py:46-48`）— 修復前先驗證
- 狀態字串 magic string 89 處，建 `OrderStatus` 常數 + 合法轉移表
- `except Exception: pass` 無聲吞錯（`app/customer_order/view.py:174,275,294,401,414,474`、`app/pos/view.py:377,450`）
- ObjectId 驗證不一致：pos 未 import `InvalidId`（`app/pos/view.py:449`）
- View 層混入業務邏輯（inbound complete、pos checkout 400+ 行），建議抽 Service 層
- 錯誤回傳格式不一致（errors 字串拼接 vs 陣列）
- 無單元測試（tests/ 只有 k6）

**前端效能**
- MenusView 深層 watch（`MenusView.vue:127`），移除 `deep: true`
- PosView 1400+ 行，拆為 Topbar / ProductPanel / CartPanel / PaymentModal / CustomizeModal

## P2 — 低優先

- `check_password` 對格式錯誤 hash 會拋例外（`src/models/user.py:139`），包 try/except 回傳 False
- log import 無單欄位大小限制（`app/log/view.py:189-248`）
- `warehouses.code` / `stores.code` 無索引
- `Store._next_code()` 迴圈逐筆查詢（`src/models/store.py:29`）
- SSE 輪詢固定 2 秒，可考慮 MongoDB Change Streams
- `app/sample/` 死程式碼（未註冊 blueprint），可刪除
- requirements.txt 部分套件未鎖版本（cryptography、python-dotenv、flask-limiter）
- DashboardView 未使用 cache store 快取 products/warehouses
- 大列表無虛擬滾動（資料量 >1000 時再處理）

## 已驗證安全的部分

Product regex 已 `re.escape()`、webhook 用 `hmac.compare_digest()`、bcrypt 密碼雜湊、登入 rate limit、帳號鎖定檢查、設定白名單、庫存原子扣減、inbound/outbound complete race condition 修復——均確認到位。前端 router code splitting、Pinia、Vite manualChunks、SSE/timer 清理均正確。
