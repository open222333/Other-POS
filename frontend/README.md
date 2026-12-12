# WMS Frontend — Vue 3 + Vite + TypeScript

## 技術棧

| 項目 | 版本 |
|------|------|
| Vue  | 3.x  |
| Vite | 5.x  |
| TypeScript | 5.x |
| Vue Router | 4.x |
| Pinia | 2.x |
| Bootstrap | 5.3 |
| Axios | 1.x |

## 目錄結構

```
src/
├── api/          # Axios HTTP 客戶端（JWT 自動帶入 + refresh 攔截）
├── stores/       # Pinia：auth（登入狀態）、toast（通知）
├── router/       # Vue Router（history mode + 路由守衛）
├── types/        # TypeScript 介面定義
├── utils/        # 格式化工具（fmtDate, fmtMoney 等）
├── components/   # 共用元件（AppToast）
├── layouts/      # AdminLayout（側邊欄 + topbar）
└── views/
    ├── LoginView.vue
    ├── PosView.vue         # POS 收銀台
    ├── KitchenView.vue     # 廚房看板（免登入）
    ├── OrderView.vue       # 顧客點餐（QR 掃碼 / ?t=TOKEN）
    ├── QuickIoView.vue     # 快速出入庫
    └── admin/              # 後台管理頁面
        ├── DashboardView.vue
        ├── UsersView.vue
        ├── QrCodesView.vue # QR 碼桌號管理
        └── ...
```

## 本機開發

```bash
cd frontend
npm install
npm run dev      # http://localhost:5173
                 # /auth/* /pos/* 等 API 路徑自動代理到 http://localhost:5000（Flask）
```

Flask 同時啟動：
```bash
python run.py    # http://localhost:5000
```

> Vite 開發伺服器的 proxy 設定（`vite.config.ts`）負責將 API 請求轉發到 Flask，避免 CORS 問題。

## 部署（生產）

前端由 `docker/Dockerfile.nginx` 在 Docker 內部自動編譯，**不需在本機安裝 Node.js**：

```bash
# 首次或前端原始碼有變動時
docker compose build nginx
docker compose up -d nginx
```

> `docker/Dockerfile.nginx` 使用 Node 20 multi-stage build：Stage 1 執行 `npm ci && npm run build`，Stage 2 將產物複製至 `nginx:1.26-alpine`。
> 只修改 Python / 設定檔時無需 rebuild nginx。

## 路由結構

| 路徑 | 元件 | 需要登入 | 瀏覽器標題 | 說明 |
|------|------|---------|-----------|------|
| `/login` | LoginView | ✗ | 登入 — WMS | 後台登入 |
| `/admin/*` | AdminLayout + 子頁面 | ✓ | 功能名稱 — WMS | 後台管理 |
| `/admin/inbound` | InOutboundView | ✓ | 出入庫管理 — WMS | 入庫／出庫 tab 切換（`/admin/outbound` 自動導向此頁） |
| `/pos` | PosView | ✓ | POS 收銀台 — WMS | POS 收銀台 |
| `/quick-io` | QuickIoView | ✓ | 快速出入庫 — WMS | 快速出入庫 |
| `/kitchen` | KitchenView | ✗ | 備餐顯示 — WMS | 廚房看板（免登入） |
| `/order` | OrderView | ✗ | 顧客點餐 — WMS | 顧客點餐（QR 掃碼） |

瀏覽器標題由 router 的 `afterEach` hook 統一設定（`meta.title — WMS`），各頁面元件不需自行操作 `document.title`。

## 顧客點餐（OrderView）說明

| 進入方式 | 行為 |
|---------|------|
| `/order?t=TOKEN` | 驗證 QR Token → 後端建立 / 取回桌號 TableSession → 回傳 `session_token` → 自動載入菜單並開始每 5 秒查詢本桌訂單 |
| `/order?table=桌號` | 舊式 URL 相容，直接顯示點餐頁 |
| `/order`（無參數） | 顯示空白頁，不載入任何內容 |

**Session 生命週期**：`session_token` 存於 `localStorage`，重整頁面後自動恢復輪詢。訂單狀態變為 `completed` 或 `cancelled` 時，後端關閉 Session，下次輪詢得到 `closed: true`，頁面顯示「感謝光臨」全螢幕提示。完成訂單後再次掃碼時，後端 `TableSession.get_or_create()` 建立新 Session 的同時自動清除舊的關閉旗標（`table_session_closed:{table_no}`），避免 5 分鐘旗標殘留。

**快取防護**：`loadMenu()` 每次呼叫 `GET /customer-order/menu` 時附加 `_ts=Date.now()` 時間戳，確保每次掃碼都產生不同 URL、不被瀏覽器快取。後端亦對此端點回應設定 `Cache-Control: no-store`，防止 iOS Safari 等瀏覽器快取舊 `session_token` 導致短時間重複掃碼時取得過期 Session。

**訂單狀態更新（輪詢）**：每 5 秒呼叫 `GET /customer-order/my-orders?token=<session_token>&v=<version>`（2026-12-13 起取代 SSE 長連線，避免每支手機佔住一條伺服器執行緒）：
- 回 `unchanged: true`：沒變化，不更新畫面
- 回 `orders`：刷新我的訂單列表，記下新的 `version`
- 回 `closed: true`：這個 token 曾有效 → 切換至結束畫面；從未有效（過期的舊 token）→ 只停止輪詢
- 頁面在背景（`visibilitychange` hidden）時暫停，回到前景立即查一次；送出訂單後也立即查一次

## 後台表單草稿保留

新增模式下（ProductsView、MenusView 的品項 / 分類 / 選項組），關閉 Modal 不儲存會自動保留已填寫的內容；再次點開「新增」時恢復草稿。儲存成功後自動清空，下次從空白開始。編輯模式（傳入既有資料）不受影響，永遠從現有資料載入。

## QR 碼管理（QrCodesView）

後台「QR 碼管理」頁除桌位 Token 管理外，亦整合桌況 Session 狀態：

| 欄位 / 功能 | 說明 |
|------|------|
| **桌況 Session** 欄 | 顯示各桌目前是否有活躍 Session（顧客正在使用點餐頁），以及 Session 到期時間 |
| **結束 session** 按鈕 | 管理員可手動強制關閉指定桌的 Session，顧客頁下次輪詢（5 秒內）顯示「感謝光臨」提示（用於顧客離席但未結帳時） |
| 標題列統計 | 顯示「N 桌活躍中」綠色計數，一目了然全場使用狀況 |
| **自動刷新** | Session 狀態每 30 秒自動從後端拉取（僅更新 sessionMap，不重產 QR Code） |
| **手動刷新按鈕** | 標題列「Session 狀態」按鈕，可立即刷新各桌 Session 活躍狀態 |
| **TTL 有效時數** | 預設關閉（0 = 不自動刷新、Token 永不過期）；啟用後可設定小時數，Token 到期前懶觸發自動刷新 |
| **點餐頁網址** | 可設定並儲存自訂點餐域名基礎網址（`qr_order_base_url`），QR 碼與連結以此域名產生 |

**資料來源**：頁面載入及輪詢時呼叫 `GET /customer-order/tokens`，後端同時回傳 `sessions` 欄位（各桌從 Redis 查詢的即時 TableSession 狀態）。關閉 Session 呼叫 `DELETE /customer-order/session/<table_no>`（需 operator+ 權限）。

## 備餐顯示（KitchenView）

| 功能 | 說明 |
|------|------|
| 訂單等待時間（elapsed） | 每秒即時更新，正確處理後端 UTC 時間（自動補 `Z` suffix 避免瀏覽器時區誤判） |
| 建立時間（fmtTime） | 顯示為本地時間，同樣使用 UTC 修正邏輯 |
