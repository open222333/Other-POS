# 待辦事項

> 架構與規範見 `CLAUDE.md`、`docs/`（ARCHITECTURE.md、API.md、PAGES.md 等）。實作時遵守多店家隔離、不加回庫存、route 順序、NAV_CONFIG 等硬規則，新增後端功能同步加 `tests/unit` 測試。

## 優化待辦（自動檢查）

最後檢查：2026-12-13 10:21（Asia/Tokyo），對應 commit：b2bedce

> 第一次執行，檢查整個專案。`docs/OPTIMIZATION_REPORT.md` 仍待處理的項目（D7、D8、A8–A13、N6、N7、N9、N10、B1、B3–B8 等）與 `docs/POS_STANDALONE_PLAN.md` 的 P3–P15、Q11–Q13 照舊在原文件追蹤，這裡不重複列。

### 優化

- [ ] **GET /settings/ 把全部系統設定（含金流與發票金鑰）回給任何登入者**：`SystemSettings.get_all()` 原樣輸出，cashier／viewer、他店帳號都拿得到 `linepay_settings.channel_secret`、`zpay_settings` 金鑰、`invoice_settings`／`invoice_settings_{store_id}` 的 `hash_key`／`hash_iv`，還有全部桌號的 QR token `table_tokens`（其他專用端點都有遮罩，這支沒有）。涉及：`app/settings/view.py:21-36`、`src/models/settings.py:18`；呼叫端 `frontend/src/stores/auth.ts:60`、`views/PosView.vue:268`、`views/admin/SettingsView.vue:41`。建議：改成只輸出白名單 key（`pos_default_menu_id`、`pos_discount_presets`、`pos_payment_methods`、`admin_theme` 等），敏感 key 一律不從這支輸出；`table_tokens` 只走 `/customer-order/tokens`（admin）；補測試確認 cashier 讀不到金鑰。優先度：高。加入：2026-12-13
- [ ] **全支付結帳一律失敗**：前端把全支付條碼放在 `payment.linepay_key` 送出（`frontend/src/components/pos/usePosPayment.ts:139-140,194`），後端卻讀 `payment.zpay_code`（`src/services/pos_service.py:143-145`），結果一律回 400「請掃描顧客全支付付款條碼」。建議：前端依付款方式送 `zpay_code`（或後端兩個欄位都接受），補一筆 zpay 結帳測試（mock provider）。優先度：高。加入：2026-12-13
- [ ] **POS 退款沒有驗證店家**：`PosService.refund` 只用 `_id` 搶佔退款（`src/services/pos_service.py:209-213`），`app/pos/view.py:310-342` 也沒帶 `get_store_filter()`。A 店 operator 拿到 B 店的銷售 ID 就能退款，還會實際呼叫 LINE Pay／全支付退款。建議：`find_one_and_update` 條件加上店家過濾，他店回 404；在 `tests/unit/test_store_isolation_*.py` 補案例。優先度：高。加入：2026-12-13
- [ ] **使用者、分店、模板管理沒有店家隔離，可以越權提權**：`app/user/view.py`、`app/store/view.py` 只檢查 `require_role('admin')`。店家 admin 可以列出、修改、刪除所有店家的帳號與分店；建立帳號時 `store_ids` 留空就等於總部權限（`src/permissions.py` `_claims_store_oids` 把沒有店家的帳號當總部）；`POST /store/<id>/users` 直接採用 body 的 `role`，沒有驗證，送 `super_admin` 也會收（`app/store/view.py:134-153`）；修改模板角色會同步到所有店家的使用者。建議：分店 CRUD、店家角色、模板 CRUD 加 `@require_hq`；使用者 CRUD 用 `store_allowed` 限定本店，店家帳號不能建立沒有店家或 super_admin 的帳號；`role` 改白名單；補隔離測試。優先度：高。加入：2026-12-13
- [ ] **全域設定的寫入沒有限總部**：`PUT /settings/`（`app/settings/view.py:39`）、`PUT /pos/payment-methods`、`/pos/linepay-settings`、`/pos/zpay-settings`（`app/pos/view.py:390,447,513`）只要求 admin，店家 admin 就能改全系統共用的付款方式、金流金鑰、QR 設定。另外 `frontend/src/stores/auth.ts:95-99` 的 `setActiveStore` 會在管理員切換店家時寫入全域的 `pos_default_store_id`，等於改掉所有人的預設店家。建議：這些端點加 `@require_hq`（CLAUDE.md 硬規則）；作業店家改存在本機（localStorage）或使用者個人設定。優先度：高。加入：2026-12-13
- [ ] **收銀員（cashier）開 POS 時有些 API 被擋，發票功能失效**：`PosView.vue` 的 `boot()` 會呼叫 `/invoice/settings`，但這支限 admin／operator（`app/invoice/view.py:132-134`），cashier 收到 403 後錯誤被吞掉，`invoiceEnabled` 永遠是 false，**收銀員帳號在 POS 無法開發票，也不會自動開立**；而且這裡只看全域設定，沒有反映店家層級的設定（A4 之後開立是依店家）。`auth.fetchMe` 呼叫的 `/store/` 限 admin，cashier 拿不到店名；`/settings/` 被 `fetchMe` 和 `boot` 各抓一次。建議：新增 POS 專用的輕量端點（例如 `GET /pos/bootstrap`），一次回傳本店名稱、可用菜單、付款方式、折扣預設、本店發票啟用／自動開立，cashier 可讀，不含任何金鑰。優先度：中。加入：2026-12-13
- [ ] **第三方支付扣款成功、記帳失敗時沒有補償**：`pos_service.checkout` 先向 LINE Pay／全支付扣款（`src/services/pos_service.py:111-159`），之後才 `create_sale`（:175）。建單失敗或程序中斷時，顧客已經被扣款，系統卻沒有銷售單。退款時，第三方已經退款成功，但 `PosOrder.refund` 失敗的話狀態會改回 completed（:233-240），帳上顯示未退款。第三方 orderId 由「秒＋帳號前 4 碼」組成（:117,148），同一秒重送會撞號。建議：扣款前先建立 pending 銷售單，orderId 用單號；扣款成功轉 completed，失敗就自動退款或標記需人工處理；第三方已退款時改標 `refund_error`，不要回到 completed。優先度：中。加入：2026-12-13
- [ ] **JWT 裡的角色、店家、停用狀態不會即時生效**：claims 在登入時寫入（`app/auth/view.py:58-62`）。access token 有效 8 小時，這段期間改角色、移除店家、停用帳號、改密碼都不影響已發出的 token，也沒有登出撤銷。建議：使用者文件加 `token_version` 放進 claims，請求時和 Redis 快取比對（停用、改密碼、改權限時遞增）；或把 access token 縮短到 15–30 分鐘，靠 refresh（refresh 已會重讀使用者）。優先度：中。加入：2026-12-13
- [ ] **報表與銷售紀錄的預設日期用 UTC**：`frontend/src/views/admin/PosReportView.vue:48-49`、`PosSalesView.vue:122` 用 `new Date().toISOString().slice(0,10)`，台灣 00:00–08:00 打開時預設日期會是前一天（後端已改台灣時間，見 D4）；匯出檔名（`PosSalesView.vue:34`、`LogsView.vue:60`）也一樣。建議：在 `utils/format.ts` 新增 `localDateStr()`（`toLocaleDateString('sv')`，`PosHistoryModal.vue:176` 已經這樣寫），全部改用它。優先度：中。加入：2026-12-13
- [ ] **報表的付款方式分析只有「日」模式有，而且是前端算的**：`PosReportView.vue:74-85` 從當日訂單在前端加總；週、月、年沒有付款方式分析；後端 `PosOrder.summary`（`src/models/pos.py`）只有 `cash_total`／`card_total`，LINE Pay、全支付沒有分項。建議：aggregation 加上 `$group` 依 `payment_type` 分組，四種期間都回傳 `by_payment`，前端直接顯示。優先度：中。加入：2026-12-13
- [ ] **儀表板每次開啟要跑 8 次 aggregation，沒有快取**：`/analytics/summary` 依日／週／月／年各做營收統計與熱銷品項（`app/analytics/view.py:112-118`），整年的部分每次都掃一年份的銷售。建議：用現有的 `src/cache.py` `cached_json` 依店家範圍快取 30–60 秒；資料量大時，年和月改用每日彙總。優先度：中。加入：2026-12-13
- [ ] **顧客訂單管理頁每 10 秒全量重抓，切到背景也不停**：`frontend/src/views/admin/CustOrdersView.vue:123-127` 每次重抓最多 500 筆加統計，分頁在背景照跑；`docs/PAGES.md` 寫「SSE 即時推送」，和實作不符。建議：比照 `OrderView` 用 `visibilitychange` 暫停；後端回傳 `version`，資料沒變時回 `unchanged`（同 `/my-orders`）；或改用 KitchenView 的 SSE；同步更新 PAGES.md。優先度：中。加入：2026-12-13
- [ ] **POS 購物車的觸控目標太小（平板）**：`frontend/src/components/pos/PosCartPanel.vue:122` 數量加減鈕 30px；:40 的刪除是 `<i>`（約 24px），不是按鈕，鍵盤和螢幕閱讀器都操作不到；:156 的折扣預設鈕 padding 只有 5px 10px。建議：觸控目標至少 44px，刪除改成 `<button aria-label="移除">`。優先度：中。加入：2026-12-13
- [ ] **POS 結帳沒有防重複送出（冪等）**：前端只有 `checkoutLoading`（`usePosPayment.ts:173`），網路逾時後重試、或兩個分頁同時送出，後端會建出兩筆銷售（`POST /pos/sale` 沒有冪等鍵）。建議：前端每次結帳產生 `client_request_id`，後端用 partial 唯一索引擋重複，重複時回傳既有銷售單。優先度：中。加入：2026-12-13
- [ ] **顧客端公開端點沒有限流**：`GET /customer-order/menu`（每次都做 token 自動刷新檢查和 `TableSession.get_or_create`）、`/my-orders`（每 5 秒一次，每次 md5 整份訂單）、`/session` 都沒有 limiter（`app/customer_order/view.py:140,553,574`）。建議：加寬鬆的 IP 限流（例如每分鐘 120 次）；`/my-orders` 的 version 可改用該桌訂單最大的 `updated_at`，不必每次序列化整份。優先度：低。加入：2026-12-13
- [ ] **QR token 懶刷新有競態，且有 500**：`_maybe_auto_refresh_tokens`（`app/customer_order/view.py:93-118`）沒有加鎖，到期時多個請求可能各自重產 token，先拿到 token 的客人會立刻失效；`refresh_qr_tokens` 的 `int(data['ttl_hours'])`（:665 附近）收到非數字會 500。建議：用 Redis `SET NX` 鎖或改成排程刷新；`ttl_hours` 先驗證再轉型。優先度：低。加入：2026-12-13
- [ ] **載入了沒用到的 Bootstrap JS**：`frontend/src/main.ts:10` 全域載入 `bootstrap.bundle.min.js`，但全專案沒有用到 `data-bs-*` 或 Bootstrap Modal（彈窗都是自製的，加上 `modalEnhancer`）；`router/index.ts:46-52` 清除 Bootstrap backdrop 的程式也可以一起拿掉。可省約 80KB（未壓縮）。優先度：低。加入：2026-12-13
- [ ] **清除死碼**：前端 `src/api/{analytics,auth,log,menu,pos,settings,user}.ts` 沒有任何地方引用，其中 `menu.ts` 指向不存在的 `/menu/items`、`/menu/categories`；外送 adapter 的 `build_menu_from_products`、`update_product_price`、`update_product_availability`（`app/delivery/adapters/{ubereats,foodpanda}.py`）沒有呼叫端；舊版 guest JWT 相容碼與 `__guest__` 帳號（`app/customer_order/view.py:295-313`、`src/models/user.py:105-116`、`app/__init__.py:257`）已經沒有簽發來源。建議：確認後刪除。優先度：低。加入：2026-12-13

### 重複功能

- [ ] **LINE Pay 和全支付的扣款、退款邏輯幾乎一模一樣**：`src/services/pos_service.py:111-159`（扣款兩段）、:215-231（退款 if/else）；全支付的交易號存在 `linepay_transaction_id` 欄位，名稱容易誤導。建議：定義付款 provider 介面（`charge`／`refund`），由 `get_provider(type)` 取得，結帳和退款共用同一段；欄位改名為 `provider_txn_id`（讀取時相容舊欄位）。之後加付款方式（P7）也只要新增 provider。優先度：中。加入：2026-12-13
- [ ] **各 model 各寫一份序列化 `_fmt`**：`src/models/{pos,delivery,customer_order,invoice}.py` 各自把 ObjectId 轉字串、把時間轉 ISO；`customer_order`、`log`、`store`、`store_role` 輸出的時間沒有加 `Z`（U4 當時採前端補救，後端沒改）。建議：抽出 `src/models/_serialize.py`（`to_json(doc, oid_keys, dt_keys)`），時間一律輸出 ISO＋`Z`，各 model 改用它。優先度：中。加入：2026-12-13
- [ ] **兩個外送 webhook 的處理流程相同**：`app/delivery/views/webhooks.py:36-110` 兩支 handler 只差 header 名稱、事件名稱、adapter；兩個 adapter 的 `verify_webhook` 完全相同（`ubereats.py:141-152`、`foodpanda.py:132-143`）。建議：`verify_webhook` 移到 adapter 基類；webhook 改成共用 handler，各平台傳入設定。優先度：低。加入：2026-12-13
- [ ] **前端日期時間格式化重複寫了好幾份**：`components/pos/PosHistoryModal.vue:152-167`（自寫 `todayStr`／`fmtTime`，自行補 `Z`）、`views/admin/CustOrdersView.vue:104-110`（`fmtLogTime`）、`views/admin/QrCodesView.vue:74-90`、`components/settings/LogRetentionSettings.vue:66`。建議：在 `utils/format.ts` 補上 `fmtTime`、`fmtShortDateTime`、`localDateStr`，全部改用它們（底層都用 `parseServerDate`）。優先度：低。加入：2026-12-13

### 模板化／規範化

- [ ] **付款方式名稱沒有共用**：只有 `components/pos/PosHistoryModal.vue:169` 有 `PAY_LABEL`；`views/admin/PosSalesView.vue:289,362`、`PosReportView.vue:245,339` 直接顯示 `cash`、`linepay` 等代碼。建議：在 `utils/format.ts` 提供 `payLabel(type)`，優先用 `pos_payment_methods` 的自訂名稱，其次用內建對照。優先度：中。加入：2026-12-13
- [ ] **金額顯示格式不一致**：`utils/format.ts:26` 已有 `fmtMoney`，但只有 8 處使用；`PosReportView.vue`、`PosSalesView.vue`、`CustOrdersView.vue` 用 `${{ Number(x).toLocaleString() }}`（`$`），POS 用 `NT$`。建議：統一用 `fmtMoney`，順便處理 null 和小數。優先度：低。加入：2026-12-13
- [ ] **店家隔離與總部限定的檢查寫法不一，沒有自動把關**：有的端點用 `get_store_filter`，有的用 `store_allowed`，有的完全沒有（見上方退款、使用者、設定三項）。建議：建立標記用 decorator（例如 `@store_scoped`／`@global_write`，後者內含 `require_hq`），並加一條測試掃描 `app.url_map`：所有寫入路由和含 `<id>` 的路由都必須有其中一種標記（公開端點列白名單），新端點忘了隔離時測試會失敗。優先度：中。加入：2026-12-13
- [ ] **前端 API 呼叫方式不一致**：26 個檔案直接寫 `http.get('/路徑')`，只有 KitchenView、DeliveryOrdersView、分店／使用者頁面用 `src/api/*.ts`。建議：選定一種寫法（建議按模組放在 `api/*.ts`，方便對照 `docs/API.md`），新頁面照著寫，舊頁面在修改時順手改。優先度：低。加入：2026-12-13
- [ ] **前端型別定義過時、沒人使用**：`frontend/src/types/index.ts` 的 `CustomerOrder`、`PosSale`、`DeliveryOrder`、`SalesSummary`、`LogEntry` 等完全沒被引用；`DeliveryOrderStatus` 還是舊值（`pending`／`accepted`），和後端（`new`／`confirmed`…）不符，卻被 `DeliveryOrdersView.vue` 引用；各頁面又自己宣告本地 interface（`CustOrdersView.vue:10-42`、`SettingsView.vue:18`）。建議：以 `types/index.ts` 為唯一來源，對齊後端欄位，頁面改為 import。優先度：低。加入：2026-12-13
- [ ] **後端小規範**：`datetime.utcnow()` 共 62 處（Python 3.12 起已棄用），建議統一用 `src/timeutil.py` 的 helper；ObjectId 轉換寫成 `except (InvalidId, Exception)`（`app/user/view.py:56,73,126`，等於吞掉所有例外）、`Menu.find_by_id` 吞掉所有例外，建議用共用的 `parse_oid()`；新增帳號時後端沒有檢查密碼長度（`app/user/view.py:23-59`、`app/store/view.py:134-153`，只有前端檢查 6 碼）。優先度：低。加入：2026-12-13
- [ ] **殘留的 WMS 命名與寫死的值**：`frontend/package.json` 的 name 還是 `wms-frontend`；`app/__init__.py:56` Swagger `host` 寫死 `127.0.0.1:5000`（開發機以外打開 Swagger 試打會打錯主機，可拿掉 host 讓它用目前網址）；`conf/logrotate/wms-nginx`。優先度：低。加入：2026-12-13

### 推薦實作功能

- [ ] **收銀交班／開關帳**：收銀員開班時輸入零用金，交班時點鈔，系統依現金收入（日結已改成 `cash_amount − change_amount`）算出差額並留紀錄。涉及：`src/models/pos.py`、新的 `pos_shifts` collection、`components/pos/PosTopbar.vue`。優先度：中。加入：2026-12-13
- [ ] **帳號層級的登入保護**：目前只有依 IP 的限流（`app/auth/view.py:14`），從分散 IP 對同一帳號暴力破解擋不住。建議：同一帳號連續失敗 N 次就暫時鎖定（Redis 計數），並記入操作紀錄。優先度：中。加入：2026-12-13
- [ ] **前端路由依使用者模板擋頁面**：`pagesEnabled` 只用來隱藏側欄（`stores/auth.ts:35`），`router/index.ts` 的 `beforeEach` 只檢查有沒有登入，直接輸入網址仍可進入模板關閉的頁面（後端權限仍有效，但畫面會出現一堆 403）。建議：在 `beforeEach` 依 `nav.ts` 的 key 和 `auth.canSee()` 導回可用頁面；可和 P15 一起做。優先度：低。加入：2026-12-13
- [ ] **使用手冊改寫成 POS 版**：`/docs/`（`app/templates/docs/index.html`）仍是 WMS 版，約 54 處提到庫存、倉庫、出入庫（ARCHITECTURE.md 已註明待改寫）。建議：改寫成 POS 操作手冊（收銀、掃碼點餐、外送、發票、日結），或改由前端頁面呈現。優先度：低。加入：2026-12-13
