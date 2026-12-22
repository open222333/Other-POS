# 前端頁面功能

## 獨立頁面（無需登入 / 特殊）

| 路由 | 檔案 | 功能 |
|------|------|------|
| `/admin/login` | `LoginView.vue` | 後台登入（P15），JWT access token（8h）+ refresh token（30d）；登入後只導回 `/admin/*`，收銀員導回 POS。舊網址 `/login` 轉到此頁；`/` 與找不到的網址導向 `/pos` |
| `/pos` | `PosView.vue` | POS 收銀台（PWA，橫向；不需先登入：未登入顯示這台裝置上次的店家菜單、點品項跳出 POS 內登入 [P14]；先選訂單類型才能點餐 [P11]；快結 [P8]；銷售記錄可整筆退款與看今日統計 [P9][P10]），支援 LINE Pay / ZPay / 現金 / 刷卡。依登入帳號的店家自動帶入該店菜單：單店帳號只顯示店名；總部帳號可切換店家；同店多份菜單才出現菜單選單（預設選系統預設菜單）；頂列「開班／交班」（零用金、點鈔、差額）、「換人」，閒置自動登出 |
| `/kitchen` | `KitchenView.vue` | 備餐顯示（SSE 即時），無需登入 |
| `/order` | `OrderView.vue` | 顧客點餐頁（掃 QR 進入），session token 驗證桌號 |

## 後台頁面（`/admin/*`，需登入）

> 手機版：寬度 < 992px 側欄預設收起；< 768px 時列表表格（加了 `v-stack-table` 的）每列改為卡片、工具列欄位自動分配寬度、大型彈窗全螢幕。新增列表表格時請加上 `v-stack-table`（見 `frontend/src/directives/stackTable.ts`）。
>
> 共用 UI（2026-10-25）：確認／提示用 `appConfirm()`／`appAlert()`（`composables/useConfirm.ts`），勿再用原生 `confirm`／`alert`；自製彈窗（`.modal.d-block`）自動支援 Esc 關閉、背景鎖捲動與焦點管理（`plugins/modalEnhancer.ts`），關閉鈕請用 `.btn-close`；長列表用 `<LoadMore>` ＋ API `offset`，需要完整清單用 `fetchAllPages()`；搜尋框用 `type="search"`；純圖示按鈕必須加 `aria-label`／`title`；表單錯誤用 `useFieldErrors()`。

| 路由 | 檔案 | 功能 |
|------|------|------|
| `/admin/dashboard` | `DashboardView.vue` | 營業概況：日/週/月/年營業額、單數、客單價、退款、來源分布、熱銷品項、近期銷售、待處理掃碼/外送訂單 |
| `/admin/cust-orders` | `CustOrdersView.vue` | 顧客訂單管理：每 10 秒檢查變更版本（`/customer-order/version`），有變才重抓，分頁在背景時暫停；狀態流轉自動產生 POS 單 |
| `/admin/pos-sales` | `PosSalesView.vue` | POS 銷售紀錄，CSV 匯出/匯入，退款 |
| `/admin/pos-report` | `PosReportView.vue` | POS 銷售報表，日/週/月/年（台灣時間分日）＋每小時營業額、品項排行、訂單類型 [P10][P11] |
| `/admin/menus` | `MenusView.vue` | 菜單全功能編輯：菜單/分類/選項組/品項，JSON 匯出/匯入 |
| `/admin/delivery-orders` | `DeliveryOrdersView.vue` | 外送平台訂單（UberEats / foodpanda），狀態管理 |
| `/admin/delivery-settings` | `DeliverySettingsView.vue` | 外送平台設定（兩個 Tab）：店家設定（啟用/自動接單/平台店家代號/綁定模板）、品項對應模板 CRUD（每個平台品項對應一個菜單品項；舊版產品對應會標示為無效） |
| `/admin/qr-codes` | `QrCodesView.vue` | 桌號 QR 碼與 Token 管理、Session 狀態 |
| `/admin/stores` | `StoresView.vue` | 分店 CRUD 及分店帳號管理 |
| `/admin/users` | `UsersView.vue` | 使用者/範本/分店/店家角色，四個 tab |
| `/admin/logs` | `LogsView.vue` | 操作紀錄查詢，CSV 匯出/匯入，定期清理 |
| `/admin/settings` | `SettingsView.vue` | 系統設定：POS 預設菜單，POS 付款方式、折扣預設值，日誌保留天數 |
| `/admin/invoices` | `InvoicesView.vue` | 電子發票列表，作廢，詳情查看 |
| `/admin/invoice-settings` | `InvoiceSettingsView.vue` | ECPay 發票設定，各店家終端機管理 |
