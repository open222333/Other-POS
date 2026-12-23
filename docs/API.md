# API 參考

> 所有路由均**無 `/api/` 前綴**。JWT 帶於 `Authorization: Bearer <token>` header。
>
> **多店家隔離**：綁定店家的帳號只能存取本店資料（銷售、菜單、掃碼點單、儀表板依 `store_id`；外送訂單依 `store_ref`；發票依銷售單店家；操作紀錄依使用者所屬店家），他店資料回 404 或空清單。標示「限總部」的端點影響所有店家，店家帳號呼叫回 403。總部 = 未綁定店家的帳號或 super_admin。
>
> **`/apidocs`（Swagger UI）預設僅開發/測試環境開啟**：`FLASK_ENV=production` 時
> `src.ENABLE_SWAGGER` 預設為 `False`，`/apidocs`、`/apidocs/`、`/apispec_*.json`
> 皆回 404（未註冊路由），根路由 `/` 改回傳 `{"success": true, "service": "pos-api"}`
> 而不轉址。需在正式環境暫時查閱時，於 `conf/config.ini` 明確設定
> `[SETTING] ENABLE_SWAGGER=true`（見 `docs/FIXES.md` 2026-09-18 條目）。
>
> **列表分頁**（2026-10-25）：`GET /pos/sales`、`/customer-order/`、`/invoice/`、`/delivery/orders` 支援 `?limit=&offset=`，依建立時間（同時間依 `_id`）遞減排序，頁與頁不重疊。所有列表 API 的 `limit` 一律夾在 1 ～ 各自上限之間（`limit=0` 不再代表不限筆數）；`/log/` 上限 2000。

## `/auth` — 認證

| 方法 | 路徑 | 說明 | Auth |
|------|------|------|------|
| POST | `/auth/login` | 帳密登入，回傳 access_token（8h）；`remember_me=true` 額外回傳 refresh_token（30d）。Rate limit: 10/min、50/hr（依 IP）；同一帳號 15 分鐘內連續 5 次密碼錯誤鎖定 15 分鐘（回 429，記入操作紀錄）。token 內含 `tv`（token_version），改角色／店家／密碼／模板或刪除帳號後，已發出的 access／refresh token 立即失效（回 401「登入狀態已失效」） | 無 |
| POST | `/auth/refresh` | 用 refresh token 換新 access token | JWT refresh |
| GET | `/auth/me` | 回傳目前使用者資訊（role, store_ids, pages_enabled） | JWT |

## `/store` — 分店管理

| 方法 | 路徑 | 說明 | Auth |
|------|------|------|------|
| GET | `/store/role/` | 列出所有店家角色範本 | admin |
| POST | `/store/role/` | 新增店家角色 | admin（限總部） |
| PUT | `/store/role/<rid>` | 修改店家角色（非系統預設） | admin（限總部） |
| DELETE | `/store/role/<rid>` | 刪除店家角色 | admin（限總部） |
| GET | `/store/` | 列出分店（店家 admin 只看到自己的店） | admin |
| GET | `/store/mine` | 目前帳號可作業的店家（只回 `_id`／`name`／`code`；POS 顯示店名與記住裝置店家用） | JWT（任何角色） |
| POST | `/store/` | 新增分店（自動建立預設菜單） | admin（限總部） |
| GET | `/store/<store_id>` | 取得單一分店（他店 404） | admin |
| PUT | `/store/<store_id>` | 修改分店資料 | admin（限總部） |
| DELETE | `/store/<store_id>` | 刪除分店 | admin（限總部） |
| GET | `/store/<store_id>/users` | 列出分店帳號（他店 404） | admin |
| POST | `/store/<store_id>/users` | 在分店下建立帳號（`role` 白名單且不可高於自己；他店 404） | admin |

## `/user` — 使用者管理

| 方法 | 路徑 | 說明 | Auth |
|------|------|------|------|
| GET | `/user/`（店家 admin 只看得到本店帳號）| 列出所有使用者 | admin  |
| POST | `/user/`（不可建立高於自己的角色；店家 admin 只能建本店帳號，防提權）| 新增使用者（role 由範本決定） | admin  |
| PUT | `/user/<user_id>` | 修改密碼/範本/分店；自動同步 role | admin |
| DELETE | `/user/<user_id>` | 刪除使用者（不可刪自己或鎖定帳號） | admin |
| GET | `/user/templates/` | 列出使用者範本 | admin |
| POST | `/user/templates/` | 新增範本 | admin（限總部） |
| PUT | `/user/templates/<tid>` | 修改範本；自動同步所有綁定使用者的 role | admin（限總部） |
| DELETE | `/user/templates/<tid>` | 刪除範本（系統預設不可刪） | admin（限總部） |

## `/menu` — 菜單管理

| 方法 | 路徑 | 說明 | Auth |
|------|------|------|------|
| GET | `/menu/` | 列出菜單（依店家過濾） | JWT |
| GET | `/menu/<mid>` | 取得菜單完整內容（含品項/分類/選項組） | JWT |
| POST | `/menu/` | 新增菜單；`store_id` 只能是自己可管理的店家（他店 404），店家帳號不帶時建在目前店家 | admin/operator |
| PUT | `/menu/<mid>` | 修改菜單基本資料 | admin/operator |
| DELETE | `/menu/<mid>` | 刪除菜單 | admin |
| GET | `/menu/export-all` | 匯出全部菜單 JSON | admin/operator |
| POST | `/menu/import-all` | 匯入全部菜單 JSON | admin/operator |
| POST | `/menu/<mid>/item` | 新增品項 | admin/operator |
| PUT | `/menu/<mid>/item/<item_id>` | 修改品項 | admin/operator |
| DELETE | `/menu/<mid>/item/<item_id>` | 刪除品項 | admin/operator |
| POST | `/menu/<mid>/category` | 新增菜單分類 | admin/operator |
| PUT | `/menu/<mid>/category/<cat_id>` | 修改分類（同步更新品項 category 字串） | admin/operator |
| DELETE | `/menu/<mid>/category/<cat_id>` | 刪除分類 | admin/operator |
| GET | `/menu/<mid>/option-group` | 列出選項組 | JWT |
| POST | `/menu/<mid>/option-group` | 新增選項組 | admin/operator |
| PUT | `/menu/<mid>/option-group-order` | [P5] 調整選項組順序（body `ids`：全部選項組 ID 依新順序；POS／點餐頁客製化視窗照此順序） | admin/operator |
| PUT | `/menu/<mid>/option-group/<gid>` | 修改選項組（可帶 `color` #RRGGBB [P6]；選項帶 `_id` 會保留原 ID） | admin/operator |
| DELETE | `/menu/<mid>/option-group/<gid>` | 刪除選項組（移除品項關聯） | admin/operator |
| GET | `/menu/<mid>/export` | 匯出單一菜單 JSON | admin/operator |
| POST | `/menu/<mid>/import` | 匯入分類/選項組/品項至指定菜單 | admin/operator |

## `/analytics` — 分析

| 方法 | 路徑 | 說明 | Auth |
|------|------|------|------|
| GET | `/analytics/summary` | 營業概況：`day`/`week`/`month`/`year` 各含 `revenue`、`orders`、`avg_ticket`、`refund_orders`、`refund_amount`、`by_source`、`top_items`；另有 `pending.cust_orders`／`pending.delivery_orders`。台北時區切日，依店家隔離；營收統計依店家範圍快取 45 秒，待處理件數即時 | JWT |

## `/pos` — POS 收銀

| 方法 | 路徑 | 說明 | Auth |
|------|------|------|------|
| GET | `/pos/manifest.json` | PWA manifest | 無 |
| GET | `/pos/public/menu` | [P14] 未登入 POS 顯示用：`?store=<店家ID>` 的上架菜單（本店＋共用菜單，只含顯示欄位；每 IP 60 次／分；依店家快取 45 秒，菜單異動時清除） | 無 |
| GET | `/pos/bootstrap` | POS 開機資料：`?store_id=` 作業店家的上架菜單、付款方式、折扣預設、預設菜單、該店發票旗標（店家設定優先、回退全域；不含金鑰）、`idle_lock_minutes`（閒置自動登出分鐘數，系統設定 `pos_idle_lock_minutes`，預設 10，0＝關閉）；他店 404 | admin/operator/cashier |
| GET | `/pos/shift/current` | 目前營業中的班（`?store_id=`），含即時 `cash_sales`、`cash_refunds`、`expected_cash`；沒有則 `data: null` | admin/operator/cashier |
| POST | `/pos/shift/open` | 開班：`{store_id, opening_cash, note}`；一家店同時只能有一個營業中的班（409） | admin/operator/cashier |
| POST | `/pos/shift/close` | 交班：`{store_id, counted_cash, note}`，回傳應有現金（零用金＋現金收入－現金退款）與差額 `difference` | admin/operator/cashier |
| GET | `/pos/shifts` | 交班紀錄（依店家隔離，新到舊，`limit`／`offset`） | admin/operator |
| POST | `/pos/sale` | 結帳（不扣庫存）：`items[]` 需 `product_name`、`quantity`(>0)、`unit_price`(≥0)，可帶 `menu_item_id`、`customizations_selected`、`order_type`（[P11] `dine_in`/`takeout`/`phone`/`delivery`/`online`，選填）；資料不完整、折扣大於小計、現金不足回 400。`client_request_id`（選填冪等鍵）：同一個鍵重送回 200 `{duplicate: true, order}`，處理中回 409。LINE Pay／全支付：先建 `pending` 單、以單號作為第三方 orderId 扣款，成功轉 `completed`；平台拒絕回 400（單標 `payment_failed`）；連線中斷等結果不明回 502（單標 `payment_error`，需人工確認）；扣款成功但記帳失敗會自動退款 | admin/operator/cashier |
| GET | `/pos/sales` | 查詢銷售紀錄（可篩：date/cashier/status/source） | admin/operator/cashier |
| GET | `/pos/sales/export` | 匯出銷售 CSV（streaming） | admin/operator/cashier |
| POST | `/pos/sales/import` | 批次匯入歷史銷售（匯入資料沒有店家，限總部） | admin（限總部） |
| GET | `/pos/sales/<sid>` | 取得單一銷售 | admin/operator/cashier |
| POST | `/pos/sales/<sid>/refund` | 退款：改狀態 + LINE Pay / ZPay 退款 API；只能退本店的單（他店 404）。第三方已退款但記帳失敗時單標 `refund_error`（不回 `completed`），再呼叫一次只補記帳、不再向第三方退款 | admin/operator |
| GET | `/pos/payment-methods` | 取得 POS 付款方式清單 | JWT |
| PUT | `/pos/payment-methods` | 更新付款方式清單 | admin（限總部） |
| GET | `/pos/linepay-settings` | 取得 LINE Pay 設定（secret 遮罩） | admin/operator |
| PUT | `/pos/linepay-settings` | 更新 LINE Pay 設定 | admin（限總部） |
| GET | `/pos/zpay-settings` | 取得全支付設定 | JWT |
| PUT | `/pos/zpay-settings` | 更新全支付設定 | admin（限總部） |
| GET | `/pos/summary` | 銷售報表（日/週/月/年細分，以台灣時間分日）；另回 `hourly`（0–23 時營業額）、`top_items`（品項排行前 20）、`by_order_type`（訂單類型分布）、`by_payment`（付款方式分布，四種期間都有）[P10][P11] | admin/operator/cashier |

## `/customer-order` — 顧客點單

| 方法 | 路徑 | 說明 | Auth |
|------|------|------|------|
| GET | `/customer-order/version` | 本店訂單變更版本（筆數＋最後更新時間），後台訂單頁輪詢用 | JWT |
| GET | `/customer-order/menu` | 公開：取得點餐菜單（QR token 驗證，回傳 session_token） | 無 |
| POST | `/customer-order/` | 公開：顧客建立訂單 | 無 |
| POST | `/customer-order/stream-ticket` | 取得 SSE 一次性 ticket（TTL 30s，一次性） | JWT |
| GET | `/customer-order/stream` | SSE：備餐廚房即時推送（`?ticket=` 一次性 ticket；舊 `?token=` JWT 為 deprecated 過渡） | ticket query |
| GET | `/customer-order/` | 管理：列出訂單（可篩：status/date） | JWT |
| GET | `/customer-order/active` | 管理：取得 pending+processing 訂單（廚房 FIFO） | JWT |
| GET | `/customer-order/stats` | 管理：今日訂單統計 | JWT |
| GET | `/customer-order/<oid>` | 管理：取得單一訂單 | JWT |
| PUT/PATCH | `/customer-order/<oid>/status` | 管理：更新訂單狀態（complete 自動產生 POS 單並關閉桌次） | admin/operator |
| GET | `/customer-order/session` | 公開：驗證 session token，回傳桌號資訊 | 無 |
| GET | `/customer-order/my-orders` | 顧客查本桌今日訂單（`?token=SESSION&v=上次 version`；前端每 5 秒輪詢；資料未變回 `unchanged`；桌況結束回 `closed: true`，一律 200）。2026-12-13 取代 SSE `/customer-stream` | 無（session token） |
| DELETE | `/customer-order/session/<table_no>` | 管理：手動關閉桌次（顧客頁下次輪詢顯示結束畫面） | admin/operator |
| GET | `/customer-order/tokens` | 管理：取得所有桌號 QR token + session 狀態 | admin（限總部） |
| POST | `/customer-order/tokens/refresh` | 管理：重新產生所有桌號 token | admin（限總部） |
| PUT | `/customer-order/tokens/tables` | 管理：新增/修改/刪除/停用桌號 | admin（限總部） |

## `/delivery` — 外送平台

| 方法 | 路徑 | 說明 | Auth |
|------|------|------|------|
| POST | `/delivery/webhook/ubereats` | UberEats webhook（簽名驗證；依平台店家代號歸屬分店，auto-confirm 用店家有效設定） | 無（webhook） |
| POST | `/delivery/webhook/foodpanda` | foodpanda webhook（簽名驗證；歸屬邏輯同上） | 無（webhook） |
| GET | `/delivery/orders` | 列出外送訂單（可篩：platform/status/date） | admin/operator/cashier |
| GET | `/delivery/orders/<oid>` | 取得單一外送訂單 | admin/operator/cashier |
| PUT | `/delivery/orders/<oid>/status` | 更新狀態（同步至平台）。只能往前推進，非法轉移 400、並發衝突 409、相同狀態回 `changed: false`；進入已接單狀態建 POS 單（回傳 `sale_id`、`skipped_items`），已接單後取消作廢 POS 單（回傳 `voided_sale_id`） | admin/operator |
| POST | `/delivery/sync/<platform>` | 從平台拉取最新訂單 | admin/operator（限總部） |
| POST | `/delivery/menu/sync/<platform>` | 同步平台菜單至菜單管理 | admin/operator（限總部） |
| GET | `/delivery/mappings` | 列出平台品項對照 | admin/operator |
| POST | `/delivery/mappings` | 新增/更新對照（upsert）；必填 `menu_id`+`menu_item_id`（缺少回 400） | admin/operator（限總部；刪除與對應模板寫入亦同） |
| DELETE | `/delivery/mappings/<mid>` | 刪除對照 | admin/operator |
| GET | `/delivery/settings/<platform>` | 取得平台設定 | admin |
| PUT | `/delivery/settings/<platform>` | 更新全域平台設定 | admin（限總部） |
| GET | `/delivery/store/` | 列出所有店家的外送設定 | admin |
| GET | `/delivery/store/<store_id>/settings/<platform>` | 取得指定店家平台設定 | admin |
| PUT | `/delivery/store/<store_id>/settings/<platform>` | 更新指定店家平台設定（mapping_template_id / item_mappings / store_id / vendor_code） | admin |
| GET | `/delivery/mapping-templates/` | 列出所有品項對應模板 | admin |
| POST | `/delivery/mapping-templates/` | 新增品項對應模板 | admin |
| PUT | `/delivery/mapping-templates/<tid>/` | 更新品項對應模板 | admin |
| DELETE | `/delivery/mapping-templates/<tid>/` | 刪除品項對應模板 | admin |

## `/invoice` — 電子發票

| 方法 | 路徑 | 說明 | Auth |
|------|------|------|------|
| GET | `/invoice/settings` | 取得 ECPay 設定（key 遮罩） | admin/operator |
| GET | `/invoice/pos-flags` | POS 結帳用：只回 `enabled`、`auto_issue`（不含商店代號與金鑰）；可帶 `?store_id=`，依店家設定優先、回退全域，他店 404 | admin/operator/cashier |
| PUT | `/invoice/settings` | 更新全域 ECPay 設定 | admin（限總部） |
| GET | `/invoice/store/` | 列出各店家發票設定摘要 | admin |
| GET | `/invoice/store/<store_id>/settings` | 取得店家發票設定 | admin |
| PUT | `/invoice/store/<store_id>/settings` | 更新店家發票設定 | admin |
| GET | `/invoice/device-models` | 列出支援的印表機型號 | JWT |
| GET | `/invoice/store/<store_id>/terminals/` | 列出店家終端機 | admin |
| POST | `/invoice/store/<store_id>/terminals/` | 新增終端機（自動產生 ID） | admin |
| PUT | `/invoice/store/<store_id>/terminals/<tid>` | 修改終端機 | admin |
| DELETE | `/invoice/store/<store_id>/terminals/<tid>` | 刪除終端機 | admin |
| POST | `/invoice/issue` | 對已完成 POS 單開立電子發票（ECPay）。選填 `terminal_id` 指定機台；金鑰：店家設定（啟用且有商店代號）→ 全域，機台可覆寫；品項依比例分攤折扣使合計等於發票金額。已開立回 400、開立中回 409 | admin/operator/cashier |
| POST | `/invoice/<inv_id>/void` | 作廢已開發票（ECPay） | admin/operator |
| GET | `/invoice/` | 列出發票（可篩：status/date） | admin/operator/cashier |
| GET | `/invoice/<inv_id>` | 取得單一發票 | admin/operator/cashier |

## `/log` — 操作紀錄

| 方法 | 路徑 | 說明 | Auth |
|------|------|------|------|
| GET | `/log/` | 列出紀錄（可篩：username/action/date，關鍵字為一般文字比對）；店家帳號只看本店使用者；觸發自動清理 | JWT |
| GET | `/log/stats` | 紀錄總數 + 超過 N 天的數量 | JWT |
| GET | `/log/export` | 匯出 CSV（streaming） | JWT |
| POST | `/log/import` | 批次匯入 CSV/JSON | admin（限總部） |
| POST | `/log/cleanup` | 刪除 N 天前的紀錄 | admin（限總部） |

## `/settings` — 系統設定

| 方法 | 路徑 | 說明 | Auth |
|------|------|------|------|
| GET | `/settings/` | 取得一般系統設定（白名單 key；金流／發票金鑰與 QR token 一律不輸出） | JWT |
| PUT | `/settings/` | 批次更新系統設定 | admin（限總部） |
