# 平板 App 待辦方案（POS 收銀平板）

> 狀態：待辦規劃（2026-12-04），尚未實作。
> 程式現況以 `main`（70fd826）為準；外部版本與商店規定查證日期 2026-12-04，動工前請再看一次文末「參考資料」。
> 姊妹文件：`docs/POS_STANDALONE_PLAN.md`（門市回饋 P3 之後的項目，例如 4×4 固定格、快速結帳鍵，平板版面會一起受益）。

## 1. 結論

| 項目 | 建議 |
|---|---|
| 技術路線 | **Capacitor 8 包現有 Vue 前端**，同一份 `frontend/` 出 Web 與 App，不重寫原生 |
| 先做哪個平台 | **Android 平板先做**（店內統一機、可用 APK／MDM 派送、出單機 SDK 支援較完整）；iPad 放第二期 |
| 前端載入方式 | 打包進 App（bundled），不用 `server.url` 指向線上網址：斷網時才不會白畫面，iOS 審核也不會以「功能過少」退件 |
| App 範圍 | 員工用：**POS 收銀**、**廚房看板（備餐平板）**、精簡後台（銷售紀錄、掃碼訂單、外送訂單）。顧客點餐不做 App（掃 QR 開網頁即可） |
| 最大新工作 | **出單機列印**：目前系統完全沒有收據或廚房單列印，門市清單有 Star／Epson／普威爾／GoDEX 五台機器 |
| 發佈方式 | 內部發佈（Android：APK 或 Managed Google Play 私有 App／MDM；iOS：TestFlight → Apple Business Manager 自訂 App） |

為什麼不只用 PWA：PWA 無法直接連 LAN／藍牙出單機，也不能鎖成單一 App（kiosk）或防止系統休眠時斷線；而且目前 POS 的 PWA 其實沒有接上（見第 2 節）。PWA 可以順手修好當備案，App 是主線。

## 2. 現況盤點（以程式碼為準）

| 項目 | 現況 | 包成 App 的影響 |
|---|---|---|
| API 位址 | `frontend/src/api/index.ts:4` `baseURL: '/'`，靠 nginx 同網域代理 | App 頁面來源是 `https://localhost`（Android）／`capacitor://localhost`（iOS），**要改成可設定的伺服器網址** |
| 繞過 axios 的請求 | `KitchenView.vue:95` 的 `EventSource`；`PosSalesView.vue:27`、`LogsView.vue:51` 的 `fetch` 匯出（`OrderView.vue:59` 是顧客頁，App 不含） | 同上，要加網址前綴 |
| CORS | 後端、nginx 都沒有 | App 是跨來源請求 → **後端加白名單** |
| 登入狀態 | `stores/auth.ts:45`、`api/index.ts:67` 把 token 放 `localStorage`；access 8 小時、refresh 30 天（`src/__init__.py:46-47`） | 平板是共用機：refresh token 改放 Keystore／Keychain；加「換班登出」與裝置綁定 |
| 收據／廚房單列印 | **POS 沒有任何列印**（README 寫的「列印收據 window.print()」是 WMS 時期的舊描述，要更正）；只有 `QrCodesView.vue:264` 用 `window.print()` 印桌號 QR | 列印是新功能，見第 3 節 |
| QR 點餐網址 | `QrCodesView.vue:95` 未設定時用 `window.location.origin` | App 內 origin 是 `localhost` → 印出的 QR 會錯；App 內只用後台設定的 `base_url`，未設定就禁止列印 |
| PWA | `app/pos/view.py:42` 有 `/pos/manifest.json`（橫向），但 `frontend/index.html` 沒有連結 manifest | 目前「加入主畫面＋鎖橫向」實際上不會生效；順手修 |
| 路由 | `createWebHistory()` | Capacitor 找不到路徑會回 `index.html`，原則可沿用；有問題再只在 App 建置改 hash 模式 |
| 即時更新 | 廚房看板用 SSE（`/customer-order/stream`，ticket 機制） | 平板休眠或 App 退背景時連線中斷 → 保持常亮、回前景重連 |
| 發票機台 | `app/invoice/view.py` 有每店「機台」（`/store/<sid>/terminals`），ECPay 設定可依機台 | 平板首次設定時綁定「店家＋機台」，結帳自動帶入 |
| 版面 | POS 已做平板橫向檢查（1180×820，見 `docs/FIXES.md` U17） | 主要沿用，實機再微調 |
| 付款 | LINE Pay／全支付為掃顧客付款碼，不經網頁轉址 | 不用處理 App 跳轉回呼；掃碼可改用相機原生外掛 |

## 3. 出單機（門市清單）

| 機型 | 類型 | 建議連線 | App 內控制方式 | 備註 |
|---|---|---|---|---|
| Star Micronics TSP143III（LAN） | 收據機 | 有線 LAN | StarXpand SDK（StarIO10） | 官方手冊列 TSP143III 系列；LAN 版須實機確認 |
| Star mC-Print3 | 收據機 | LAN／USB | StarXpand SDK | 也支援 Star CloudPRNT（由伺服器出單），可當備案 |
| EPSON TM-m10 | 收據機 | LAN／藍牙 | Epson ePOS SDK | iOS 走藍牙且要上 App Store 時，須先由 Epson 向 Apple 申請（MFi） |
| 普威爾 prowill PD-S8252X | 收據機 | 待確認介面 | 通用 ESC/POS（LAN raw TCP 9100） | 先確認實機介面與指令相容性 |
| GoDEX DT2x | 熱感標籤機 | 待確認介面 | GoDEX 指令（EZPL），需另找 SDK 或 raw TCP | 用途待確認（例如飲料杯貼） |

**做法比較**

| 方案 | 說明 | 優點 | 缺點 |
|---|---|---|---|
| A. App 內原生外掛（建議主線） | 用支援多品牌的 Capacitor 外掛（例如 `@delicity/capacitor-thermal-printer`，支援 Capacitor 8、Star／Epson／ESC/POS），或自己包 StarXpand＋ePOS SDK | 不依賴網路到伺服器；結帳當下就印 | 每個品牌都要實機測；換外掛有維護風險 |
| B. 伺服器出單 | Star CloudPRNT、Epson Server Direct Print：出單機定期向伺服器拿列印工作 | 平板、手機、電腦都能觸發；跟 App 無關 | 只支援部分機型；伺服器斷線就不能印 |
| C. 內網 raw TCP ESC/POS | App 直接對出單機 IP:9100 送 ESC/POS 位元組 | 最簡單、品牌無關 | 中文字型、圖片、切紙、錢箱指令要自己處理；不支援藍牙 |

建議：**A 為主、C 當通用退路**，並請門市**把收據機統一成 1～2 個型號**，測試量會少很多。

**要印的東西**：顧客收據（含電子發票資訊時依 ECPay 規範）、廚房單（可依菜單分類分送不同出單機）、補印、標籤（若 GoDEX 確定要用）。

## 4. 待辦

### 4.1 後端

| # | 工作 | 說明 |
|---|---|---|
| B1 | CORS 白名單 | 只允許 `https://localhost`、`capacitor://localhost`（Android 依設定加 `http://localhost`）；允許 `Authorization` header；SSE 端點也回 CORS header；**不可**用 `*` |
| B2 | App 版本檢查 | `GET /app/version`（免登入）回 `min_version`、`latest_version`、下載網址；低於最低版本強制更新 |
| B3 | 出單機設定 | 每店一組出單機：`name`、`brand`、`model`、`interface`（lan／bt／usb）、`address`、`role`（receipt／kitchen／label）、`categories`（廚房單依分類分送）、`copies`。API 走 `/store/<sid>/printers`，遵守多店家隔離 |
| B4 | 列印內容產生 | 收據／廚房單內容由後端組好（統一格式，App 只負責送到機器），例如 `GET /pos/sales/<sid>/print?type=receipt` 回結構化列印資料；前後端共用一份模板 |
| B5 | 平板裝置綁定 | 裝置註冊：`device_id`、`store_id`、`invoice_terminal_id`、`name`、`last_seen`；後台可停用遺失的平板 |
| B6 | API 相容約定 | App 上線後 API 欄位只增不刪；要刪改先升 `min_version`，寫進 `docs/API.md` |
| B7 | 測試 | CORS（允許／拒絕來源）、版本端點、出單機與裝置的店家隔離，加到 `tests/unit` |

### 4.2 前端（同一份 `frontend/`）

| # | 工作 | 說明 |
|---|---|---|
| F1 | API 網址可設定 | 新增 `src/api/base.ts`；`api/index.ts`、`KitchenView` 的 `EventSource`、兩個 `fetch` 匯出全部改用它 |
| F2 | 平台判斷 | `src/utils/platform.ts` 包 `Capacitor.isNativePlatform()`，各處只呼叫它 |
| F3 | Token 儲存 | `src/utils/secureStore.ts`：Web 用 `localStorage`、App 用安全儲存；`stores/auth.ts` 改非同步，啟動時等讀完再判斷登入 |
| F4 | 首次設定精靈 | 輸入或掃 QR 取得伺服器網址 → 登入 → 選店家與發票機台 → 綁定出單機 → 試印 |
| F5 | 列印服務 | `src/services/print.ts` 統一介面：App 呼叫外掛、Web 顯示「此裝置不支援直接列印」（或退回 `window.print`）；出單機離線時排隊重試並提示 |
| F6 | 結帳後自動出單 | 結帳成功自動印收據＋廚房單；銷售紀錄可「補印」；掃碼點餐、外送接單也可設定自動出廚房單 |
| F7 | 出單機設定頁 | 後台／平板設定頁：搜尋區網出單機、指定用途與分類、試印 |
| F8 | App 啟動頁與導覽 | 收銀員直接進 POS、廚房帳號直接進看板；`config/nav.ts` 加 `appHidden` 隱藏不適合平板的後台頁 |
| F9 | 常亮與橫向 | POS 與廚房看板保持螢幕常亮、鎖橫向；回前景時重連 SSE、重新整理今日銷售 |
| F10 | 斷線畫面 | 偵測斷網顯示「無法連線伺服器」與重試鈕，避免白畫面；結帳中斷網要明確提示「未完成」 |
| F11 | Android 返回鍵 | 有彈窗先關彈窗（接 `plugins/modalEnhancer.ts`），否則回上一頁；POS 首頁不離開 App |
| F12 | 匯出／QR 列印 | 匯出改寫檔＋系統分享；桌號 QR 改產 PDF 分享 |
| F13 | 建置模式 | `vite build --mode app`（`.env.app`），App 建置不含 PWA manifest |
| F14 | 修 PWA（順手） | `index.html` 依路由連結 `/pos/manifest.json`，Web 版平板也能加入主畫面鎖橫向 |

### 4.3 原生專案

| # | 工作 | 說明 |
|---|---|---|
| N1 | 初始化 | `frontend/` 加 `@capacitor/core`、`@capacitor/cli`、`@capacitor/android`（iOS 第二期）；`capacitor.config.ts` 設 appId（例：`com.<公司>.pos`） |
| N2 | 原生資料夾 | `frontend/android/` 納入 git；`build/` 等加入 `.gitignore`；簽章金鑰不進 git |
| N3 | 工具版本 | Capacitor 8 需 Node 22+、Android Studio 2025.2.1+（iOS 需 Xcode 26+）；目前 CLAUDE.md 寫 `nvm use 18`，App 建置要另用 Node 22 |
| N4 | 最低系統 | Capacitor 8：Android 7.0（API 24）、iOS 15；列印外掛可能要求更高（例如 Android minSdk 26），以選定外掛為準，**先盤點店內平板系統版本** |
| N5 | 權限 | Android：網路、藍牙（`BLUETOOTH_CONNECT`／`BLUETOOTH_SCAN`）、相機（掃碼）；iOS：區域網路（`NSLocalNetworkUsageDescription`）、藍牙、相機 |
| N6 | Kiosk 模式 | Android 用 MDM 或 lock task 把平板鎖在 POS App；關閉系統自動更新重開機時段 |
| N7 | 只用 HTTPS | 正式環境一律 HTTPS（`conf/nginx/host/https-letsencrypt.conf`）；debug 版才允許內網 HTTP |
| N8 | 版本號 | `versionName` 與 B2 同步，`versionCode` 每次遞增 |

### 4.4 發佈

| # | 工作 | 說明 |
|---|---|---|
| D1 | Android 先內部派送 | APK 直接安裝或 MDM；之後視需要改 Managed Google Play 私有 App |
| D2 | Google Play 規定 | 2026-08-31 起新 App 與更新須 target Android 16（API 36）；每年更新，排入年度維護 |
| D3 | iOS（第二期） | Apple 開發者帳號（公司名義）、TestFlight → Apple Business Manager；需要 Mac 建置 |
| D4 | 金鑰保管 | Android upload key、iOS 憑證放公司密碼庫，寫交接文件 |

### 4.5 測試

| 項目 | 方式 |
|---|---|
| 後端 | B7 單元測試 |
| 前端共用邏輯 | `platform.ts`、`base.ts`、`secureStore.ts`、`print.ts`（模擬外掛）以 Web 模式單元測試 |
| 出單機實機 | 第 3 節每台：中文字、金額對齊、切紙、QR／條碼、連續 20 單不漏印、出單機斷電後恢復、紙用完提示 |
| 平板實機 | 首次設定、自動續登、換班登出、結帳（現金／LINE Pay／全支付／電子發票）、廚房看板休眠喚醒重連、斷網畫面、返回鍵、整天開機不當機 |
| 多店家 | 綁定單店的平板只看得到本店菜單、銷售、出單機 |

## 5. 分期

| 期 | 內容 | 產出 |
|---|---|---|
| 0 | 決定第 6 節待決事項；採購或指定測試平板；門市出單機各借一台 | 機型清單、appId |
| 1 | B1、B2、B5、F1–F4、F8、F9、F10、F13、N1–N7：能登入、能收銀的 Android 版（先不列印） | 內部測試 APK |
| 2 | B3、B4、F5–F7：先接一個品牌出單機（建議門市最多的那台），收據＋廚房單 | 可列印測試版 |
| 3 | 其他品牌出單機、F11、F12、F14、實機測試清單全過、D1 內部派送 | 門市試營運版 |
| 4（選用） | iPad（D3）、標籤機、Kiosk／MDM、CI 自動建置 | 依需求 |

## 6. 待決事項（需業主決定）

1. **平板機型**：Android 平板還是 iPad？店內統一機型還是混用？系統版本多少？
2. **出單機**：門市清單五台是否都要支援？可否統一成 1～2 個型號？各台實際接法（LAN／藍牙／USB）？
3. **廚房單**：要不要分站（例如麵線、飲料各一台）？依菜單分類分還是依品項指定？
4. **標籤機 GoDEX DT2x 用途**：飲料杯貼？外帶封口？要印哪些欄位？
5. **斷網時能不能收銀**：目前設計是連不到伺服器就不能結帳；若要離線收銀（暫存後補傳），是一個大工程，需另外評估。
6. **伺服器網址**：每家客戶各自部署（首次設定輸入／掃 QR）還是只有一套（寫進建置設定）？
7. **發佈**：只內部派送，還是要上架公開商店？

## 7. 參考資料

- Capacitor 支援政策（v8 版本狀態、最低平台與工具版本）：https://capacitorjs.com/docs/v8/main/reference/support-policy
- Capacitor 8.5 發佈說明：https://ionic.io/blog/?p=6836
- Star StarXpand SDK 手冊（支援機型）：https://star-m.jp/products/s_print/sdk/starxpand/manual/en/index.html
- Epson ePOS SDK（含 iOS 藍牙上架需 Epson 先申請的說明）：https://download4.epson.biz/sec_pubs/pos/reference_en/technology/epson_epos_sdk.html
- 多品牌列印外掛範例 `@delicity/capacitor-thermal-printer`：https://www.pkgstats.com/pkg:@delicity/capacitor-thermal-printer
- Google Play target API 規定：https://developer.android.com/google/play/requirements/target-sdk
