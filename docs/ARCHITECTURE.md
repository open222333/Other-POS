# ARCHITECTURE — 模組、資料庫關聯與實作備忘

> 本檔為 `CLAUDE.md` 外部化的架構原文（依制度文件 L：CLAUDE.md 只留指標，原文進 docs/）。
> 架構有變動時直接修改本檔，不建副本。
>
> 本專案自 Python-ERP_WMS 分出（見 `POS_STANDALONE_PLAN.md`），已移除產品、倉庫、庫存、出入庫模組。

## 模組一覽

後端 Blueprint（各端點詳見 `docs/API.md`）：`/auth` 認證、`/store` 分店、`/user` 使用者/範本、`/menu` 菜單、`/analytics` 營業概況、`/pos` 收銀、`/customer-order` 顧客點單（廚房 SSE、顧客頁輪詢）、`/delivery` 外送平台（UberEats/foodpanda webhook）、`/invoice` 電子發票（ECPay）、`/log` 操作紀錄、`/settings` 系統設定。`/docs/` 為使用手冊（`app/templates/docs/index.html`，POS 版）。

前端全部是 `frontend/` 的 Vue SPA：`/login`、`/admin/*`、`/pos`、`/order`、`/kitchen`（Flask 不再渲染頁面模板）。

角色權限：`admin` > `operator` > `cashier` > `viewer`。

## 資料庫關聯圖

```
stores ── store_role_id → store_roles
users ── store_ids[] → stores；template_id → user_templates
menus ── store_id → stores（未設 store_id = 共用菜單）
customer_orders ── store_id；items[].item_id → menus.items
pos_orders ── store_id / cust_order_id / delivery_order_id（皆 optional）；items[].menu_item_id
delivery_orders（webhook 來源）── store_ref（依平台店家代號自動歸屬）
delivery_mappings ── menu_id + menu_item_id
delivery_settings ── store_ref / mapping_template_id / store_id / vendor_code
delivery_mapping_templates（品項對應模板，可跨分店共用）
invoices ── order_id → pos_orders
pos_shifts ── store_id（收銀交班：一家店同時只有一個 status=open 的班，partial 唯一索引）
logs（操作紀錄）；system_settings（key-value）；counters（流水號）

Redis:
  table_session:{table_no}        → {token, table_no, expires_at}  TTL 6h
  table_session_tok:{token}       → table_no
  table_session_closed:{table_no} → '1'  TTL 300s
```

已建索引見 `app/__init__.py`（`pos_orders(cashier, created_at)`、`customer_orders(status, created_at)`、`pos_orders.delivery_order_id` partial 唯一索引 `pos_delivery_order` 等）。

舊 WMS 資料搬過來時：`menus.items[]` 的 `linked_products`／`consume_inventory` 會被 `Menu._fmt_menu` 忽略；`pos_orders.warehouse_id` 仍會被字串化輸出，但不再使用。

## 外送訂單對應解析順序（PosOrder.create_from_delivery）

對應只用來把平台品名換成菜單品名、帶上 `menu_item_id`，不影響金額：

1. **external_id 對應**（`delivery_mappings`，必須有 `menu_item_id`）
2. **名稱式對應**：店家設定 `item_mappings`（依 `platform_item_name` 不分大小寫比對）；為空且有綁 `mapping_template_id` → 用模板內容。只採用 `type: 'menu_item'` 的 `system_items`（舊版產品型對應忽略）
3. **無對應**或菜單品項已刪除 → 用平台品名記錄（`skipped_items` 回報）

設定取用 `DeliverySettings.effective(platform, store_ref)`：店家設定優先、空值欄位回退全域。訂單歸屬店家依 webhook payload 的平台店家代號（UberEats store id / foodpanda vendor code）比對店家設定的 `store_id` / `vendor_code`。

## 銷售管道（[D1][D2]）

| 管道 | 建立銷售紀錄 | 反向動作 | `source` |
|---|---|---|---|
| POS 現場結帳 | 結帳 | 退款（狀態改 refunded） | `pos` |
| 外送平台 | 由未接單進入已接單狀態（confirmed／preparing／ready／picked_up／delivered） | 已接單後轉 cancelled → 作廢銷售 | `delivery` |
| 掃碼點餐 | 點單完成 | 銷售單退款 | `cust_order` |

- 不扣庫存，也不會因庫存擋下結帳
- 外送狀態變更的所有入口（後台、webhook、拉單、自動接單）都經 `src/services/delivery_service.py`；平台狀態由各 adapter 的 `STATUS_MAP` 轉換，合法轉移見 `DeliveryOrderStatus.is_valid_transition`
- 同一外送單 / 點單只會建立一筆銷售（唯一索引 + DuplicateKeyError 回傳既有銷售）

## 實作備忘（常見坑）

- **IME 輸入法**：Enter 觸發表單用 `@keydown.enter="e => !e.isComposing && fn()"`
- **Vue Set 響應性**：`Set` 需重新賦值才觸發更新：`selectedIds.value = new Set(selectedIds.value)`
- **`<script setup>` 宣告順序**：被 `ref(fn())` 初始值呼叫的函式要宣告在前面，否則 TDZ 錯誤會讓整個頁面空白（MenuItemModal 曾踩過）
- **Docker Volume**：`docker-compose up -d --force-recreate <service>` 才會套用新掛載
- **Vite Build Cache**：build 不更新時執行 `rm -rf node_modules/.vite` 後重 build
- **Docker Dev 模式**：`docker-compose.dev.yml` 覆寫 nginx 為 volume mount，本機 `npm run build` + `restart nginx` 即生效

## 前端寫法約定

- **API 呼叫**：頁面直接用 `@/api`（axios 實例 `http`）寫路徑，路徑對照 `docs/API.md`；同一組端點被兩個以上頁面使用時才抽成 `src/api/*.ts`（現有：`store`、`custOrder`、`delivery`）。不要再建沒人引用的 API 模組
- **型別**：後端回傳的資料型別放 `src/types/index.ts`（對齊 `src/models/*.py` 的輸出），頁面 import，不要各自宣告
- **時間與金額**：一律用 `utils/format.ts`（`parseServerDate`、`fmtDate`、`fmtDateTime`、`fmtTime`、`fmtShortDateTime`、`localDateStr`、`fmtMoney`、`payLabel`）
- **彈窗**：POS 自製彈窗用全域 `.modal-backdrop-custom`（疊在其他彈窗上加 `.modal-top`），Esc／鎖捲動／焦點由 `plugins/modalEnhancer.ts` 處理
- **權限判斷**：用 `auth.can('pos.refund')`（`config/permissions.ts`），不要在元件寫死角色清單；代碼表與角色等級和後端的一致性由 `tests/unit/test_frontend_codes.py` 把關

## 測試工具

```bash
# Seed：精誠店、健行店，各一份菜單（分類、辣度/蒜頭選項組、11 品項）
python scripts/seed.py --base http://localhost:5000 --admin-pass <密碼> [--orders 30]

# k6
k6 run --env ADMIN_PASS=<密碼> tests/k6/smoke.js   # 登入 → 菜單 → 結帳 → 查詢 → 報表
k6 run --env ADMIN_PASS=<密碼> tests/k6/load.js    # 讀取端點負載測試（預設 10 VU）
```

k6 環境變數：`BASE_URL`（預設 `http://localhost`）、`VUS`、`DURATION`、`ADMIN_USER`、`ADMIN_PASS`。
