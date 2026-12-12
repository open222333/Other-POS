# Other-POS — POS 收銀系統

基於 Flask + MongoDB + Vue 3 的多店家餐飲 POS：現場收銀、掃碼點餐、廚房看板、外送平台串接、銷售報表。

> 本專案自 Python-ERP_WMS 分出（第一階段，見 `docs/POS_STANDALONE_PLAN.md`），**已移除庫存／倉儲功能**：沒有產品、倉庫、出入庫、庫存移動，結帳、掃碼點餐、外送接單都只寫銷售紀錄，不扣庫存。

- **後台管理**：JWT 認證 + 角色權限（admin / operator / cashier / viewer）+ 使用者頁面模板控制；多店家資料隔離（總部可看全部、店家帳號只看自己的店）
- **營業概況（儀表板）**：日 / 週 / 月 / 年營業額、單數、客單價、退款、銷售來源分布、熱銷品項、待處理掃碼／外送訂單
- **POS 收銀**：觸控友善 UI（PWA 橫向鎖定）；依登入帳號的店家自動帶入該店菜單（總部帳號可切換店家，同店多份菜單時可切換菜單）；現金/刷卡/LINE Pay/全支付/混合付款、計算機數字鍵盤（面額快鍵、+/− 模式、符合金額）、找零、印收據、退款；點擊品項以預設客製化選項加入購物車；點擊購物車品項可改客製化選項、點數量用數字鍵盤輸入
- **銷售記錄 / 報表**：查詢、篩選、CSV 匯出 / 歷史資料匯入；日 / 週 / 月 / 年多期間統計、付款方式分析
- **菜單管理**：菜單 / 分類 / 品項 CRUD、客製化選項組（single / multiple）、品項批次設定選項、JSON 匯出 / 匯入
- **顧客點餐頁**：時效 Token QR Code（`/order/?t=TOKEN`）自動帶入桌號，免登入；同桌多裝置共用 Session（Redis）；每 5 秒更新訂單狀態（輪詢，不佔長連線）；店家將訂單標為「完成」時自動建立銷售紀錄
- **QR 碼管理**：桌號識別碼 + 輪替安全 Token；Token TTL、手動刷新、啟用/停用、Session 活躍狀態與強制結束
- **廚房看板**：即時顯示待處理 / 處理中訂單（SSE），顯示已等待時間
- **外送平台**：UberEats（OAuth2）與 foodpanda（API Key）— Webhook 推播 + 主動拉取 + 菜單同步；訂單依平台店家代號自動歸屬分店；接單時建立銷售紀錄、取消時作廢；平台品項可對應到菜單品項（只用於統一品名），另有名稱式對應模板
- **電子發票**：綠界 ECPay 開立 / 作廢
- **操作紀錄 / 系統設定**：查詢、匯出、自動清除；POS 預設菜單、後台配色主題
- **後台安全**：登入速率限制（Redis 跨 Worker 共享計數）；`/apidocs` 生產環境預設關閉
- **Docker 部署**：nginx + Flask + MongoDB + Redis；或純主機部署（gunicorn + nginx）

測試環境：Python 3.11

---

## 主機需求

| 項目 | 最低限度 | 建議舒適 |
|---|---|---|
| vCPU | 1 | 2 |
| RAM | 1GB | 2GB |
| Disk | 20GB | 30GB |
| Swap | 1GB | 2GB |

### 依情況調整配置

- **RAM 只有 1GB（最低限度）**：務必先設定 Swap（見下），否則 MongoDB / 前端 build 過程容易觸發 OOM。`mongo` 服務已在 `docker-compose.db.yml` 設 `limits.memory: 1g`（超過會被容器 OOM kill），流量或資料量成長時建議調高：
  ```yaml
  # docker-compose.db.yml
  mongo:
    deploy:
      resources:
        limits:
          memory: 1g        # 資料量成長 / 常出現 OOM 時調高
        reservations:
          memory: 256m
  ```
- **api（Flask/gunicorn）記憶體**：`docker-compose.api.yml` 已設記憶體上限（預設 `512m`，保底 `128m`），可在 `.env` 用 `API_MEM_LIMIT` / `API_MEM_RESERVATION` 調整；超過上限容器會被 OOM kill 後自動重啟。
  - **程序數是最大的記憶體開關**：每個 gunicorn worker 程序約 80MB，執行緒共用程序記憶體。`gunicorn.py` 預設 `workers = max(2, CPU+1)`、`threads = 4`（1 vCPU = 2 程序 × 4 執行緒 = 8 併發）。實測 1 vCPU 情境由舊預設 3×2 改為 2×4 後，RSS 合計 290MB → 221MB，併發數反而 6 → 8。
  - **SSE 長連線佔用執行緒**：廚房看板每條連線佔一個執行緒（顧客點餐頁已改輪詢，不佔），總併發 = `WORKERS × THREADS`。同時在線裝置多時優先調高 `THREADS`（幾乎不增加記憶體），而不是 `WORKERS`。
  - **定期回收 worker**：預設每處理 1000 個請求（±100 隨機）優雅重啟該 worker，釋放長時間執行累積的記憶體碎片；被回收的 worker 上的 SSE 連線會斷線並由前端自動重連。可用 `MAX_REQUESTS=0` 停用。
  - 以上皆可用 `conf/config.ini` 的 `[GUNICORN]` 區段（`WORKERS` / `THREADS` / `MAX_REQUESTS` / `MAX_REQUESTS_JITTER`）或環境變數 `GUNICORN_*` 覆寫；調高 `WORKERS` 時記得同步調高 `API_MEM_LIMIT`。
- **MongoDB WiredTiger 快取**：容器記憶體上限 1g 時，MongoDB 7 會依 cgroup 上限自動把快取設為最小值 256MB，不需另外調整；若調高 `limits.memory`，快取會跟著放大（約為 (上限 − 1GB) × 50%）。
- **Disk 20GB 是最低限度**：主要消耗來自 Docker image/volume（`docker system df` 可查）與 MongoDB 資料增長；接近滿版時可執行 `docker image prune -f`、`docker builder prune -f`（**不要**用 `docker system prune -a --volumes`，會刪資料 volume）。長期營運或資料量大建議直接抓 30GB 以上。
- **容器日誌長期無限增長**：各服務已在 `docker-compose.{api,nginx,db}.yml` 設定 `logging.options`（`max-size: 10m`、`max-file: 3`），限制 Docker 擷取的 stdout/stderr（`docker logs` 可見的部分）。**但 nginx 的 access/error log 是透過 bind mount 直接寫到 `./logs/nginx/*.log`，不經過 Docker log driver，上述設定對它不生效**，需另外在主機設定 logrotate（範本：`conf/logrotate/wms-nginx`，用法見檔案開頭註解）。
- **Swap 是低 RAM 主機的安全網，不是效能來源**：1GB RAM 務必開 1GB 以上 swap，避免 build 前端或 MongoDB 索引重建時被 OOM kill；2GB 以上 RAM 可視情況減少依賴。設定範例（Ubuntu）：
  ```bash
  sudo fallocate -l 2G /swapfile
  sudo chmod 600 /swapfile
  sudo mkswap /swapfile
  sudo swapon /swapfile
  echo '/swapfile none swap sw 0 0' | sudo tee -a /etc/fstab
  ```
- **前端建置吃資源尖峰**：`npm run build`（Docker 生產模式下在 image build 階段執行）是全流程中記憶體與 CPU 用量最高的步驟。1 vCPU / 1GB RAM 主機若 build 失敗或極慢，建議改用「開發機建置、上傳 `frontend-dist/`」的部署方式（見下方主機 nginx 部署 Step 0），避免在低規格主機上本地 build。

---

## 快速開始

```bash
# 1. 複製設定檔
cp docker-compose.yml.default docker-compose.yml
cp docker-compose.db.yml.default docker-compose.db.yml
cp docker-compose.api.yml.default docker-compose.api.yml
cp docker-compose.nginx.yml.default docker-compose.nginx.yml
cp .env.default .env
cp conf/config.ini.default conf/config.ini
cp conf/flask.json.default conf/flask.json
```

```ini
# 2. 編輯 conf/config.ini（MongoDB 主機改為容器名稱）
[MONGO]
MONGO_URI=mongodb://mongo:27017
MONGO_DB=wms
```

```bash
# 3. 啟動（首次需 build，前端在 Docker 內自動編譯，不需本機安裝 Node.js）
docker compose up -d --build
```

後台：<http://127.0.0.1/admin/>　預設帳號：`admin`，隨機密碼印在首次啟動的 log（`docker compose logs app | grep admin`），**請立即登入修改密碼**

### 建立測試資料（選用）

```bash
pip install requests
python scripts/seed.py --admin-pass <密碼>   # 建立範例店家與菜單
```

### 常用指令

```bash
docker compose ps                                              # 查看狀態
docker compose logs -f api                                     # Flask 即時日誌
docker compose restart api                                     # 重啟後端（修改 Python 後）
docker compose build nginx && docker compose up -d nginx       # 更新前端
docker compose down                                            # 停止所有服務
```

### 開發模式（快速前端迭代）

```bash
# 啟動（nginx 改用 volume mount，不需 rebuild image）
docker compose -f docker-compose.yml -f docker-compose.dev.yml up -d

# 修改前端後更新（~30s）
nvm use 18 && cd frontend && npm run build
cd .. && docker compose -f docker-compose.yml -f docker-compose.dev.yml restart nginx
```

---

## 目錄

- [快速開始](#快速開始)
- [Docker 部署（完整設定）](#docker-部署)
- [測試資料（Seed）](#測試資料seed)
- [自動化測試（k6）](#自動化測試k6)
- [主機 nginx 部署](#主機-nginx-部署)（Docker app + 主機 nginx）
- [純主機部署（不使用 Docker）](#純主機部署不使用-docker)
- [快速開始（本機直接跑 Flask）](#快速開始本機)
- [API 端點總覽](#api-端點總覽)
  - [菜單管理 /menu](#菜單管理-menu)
  - [顧客點餐 /customer-order](#顧客點餐-customer-order)
- [業務流程說明](#業務流程說明)
- [角色與權限](#角色與權限)
- [設定檔說明](#設定檔說明)
- [MongoDB Collections](#mongodb-collections)
- [已知技術債與優化狀態](#已知技術債與優化狀態)
- [注意事項](#注意事項)
- [專案結構](#專案結構)

---

## 快速開始（本機）

### 前置需求

- Python 3.11+
- MongoDB（本機或遠端，預設 `localhost:27017`）

### 步驟一：複製設定檔

```bash
cp conf/config.ini.default conf/config.ini
cp conf/flask.json.default conf/flask.json
```

> `flask.json` 的 `SECRET_KEY` 留空即可，`run.py` 啟動時會自動產生並寫入。

### 步驟二：設定 MongoDB 連線

編輯 `conf/config.ini`，調整 MongoDB 連線資訊：

```ini
[SETTING]
ADMIN_TITLE=POS 收銀系統

[MONGO]
MONGO_URI=mongodb://localhost:27017
MONGO_DB=wms
```

> 資料庫名稱建議設為 `wms`，系統會在首次使用時自動建立所需 collection。

### 步驟三：安裝套件

```bash
pip install -r requirements.txt
```

### 步驟四：啟動服務

```bash
python run.py
```

首次啟動會自動輸出：

```
[init] 已自動產生 SECRET_KEY 並寫入 conf/flask.json
[init] ⚠ 已建立預設帳號 admin，隨機密碼如下（僅顯示這一次）：
[init]     admin / <隨機密碼>
```

### 步驟五：開啟後台

> 本機開發模式不含 nginx，直接連 Flask。

| 服務 | 網址 |
|---|---|
| **後台管理** | http://127.0.0.1:3000/admin/（Vite dev server，`cd frontend && npm run dev`） |
| **POS 收銀** | http://127.0.0.1:3000/pos |
| Swagger UI | http://127.0.0.1:5000/apidocs |
| 健康檢查 | http://127.0.0.1:5000/ |

預設帳號：`admin`，密碼於首次執行 `run.py` 時印在終端機　**→ 請立即登入修改密碼**

### 環境變數（選用）

可建立 `.env` 或直接匯出：

| 變數 | 說明 | 預設值 |
|---|---|---|
| `FLASK_ENV` | 執行環境（`production` / `development` / `testing`），控制載入哪個 Config 類別 | `production` |
| `FLASK_PORT` | Flask 內部埠號（本機直接存取用） | `5000` |
| `JWT_ACCESS_TOKEN_EXPIRES_HOURS` | Token 有效時數 | `8` |

> macOS 的 AirPlay Receiver 預設佔用 port 5000，本機開發建議改為 `FLASK_PORT=5001`。
> `FLASK_ENV=development` 會啟用 Flask debug 模式；正式環境請保持預設 `production`（debug 關閉）。

---

## Docker 部署

架構：`nginx（對外）→ app（Flask）→ mongo（MongoDB）`

```
使用者 → nginx:80 → Flask:5000 → MongoDB:27017
```

### 步驟一：準備設定檔

```bash
cp docker-compose.yml.default docker-compose.yml
cp docker-compose.db.yml.default docker-compose.db.yml
cp docker-compose.api.yml.default docker-compose.api.yml
cp docker-compose.nginx.yml.default docker-compose.nginx.yml
cp .env.default .env
cp conf/config.ini.default conf/config.ini
cp conf/flask.json.default conf/flask.json
```

> 主檔 `docker-compose.yml` 透過 `include:` 引入另外三個檔案，執行 `docker compose up -d` 即可一次啟動全部服務。各服務設定獨立維護，不需修改主檔。

### 步驟二：調整 .env

```env
APP_PORT=80          # nginx 對外 port（使用者實際連線的 port）
FLASK_PORT=5000      # Flask 內部 port（容器內 nginx → app 通訊用，不對外）
JWT_ACCESS_TOKEN_EXPIRES_HOURS=8

# Redis（登入速率限制後端）
REDIS_HOST=redis
REDIS_PORT=6379
REDIS_PASSWORD=      # 留空（Redis 僅限內網，無需密碼）
REDIS_DB=0
```

> `FLASK_PORT` 在 nginx 架構下僅影響容器內部通訊，不影響對外網址。

### 步驟三：調整 config.ini（MongoDB 主機名稱）

```ini
[SETTING]
ADMIN_TITLE=POS 收銀系統

[MONGO]
MONGO_URI=mongodb://mongo:27017
MONGO_DB=wms
```

### 步驟四：首次啟動（建置 image）

```bash
docker compose up -d --build
```

> `--build` 會同時建置兩個自訂 image：
> - **`wms-api`**（`docker/Dockerfile`）：Flask API
> - **`wms-nginx`**（`docker/Dockerfile.nginx`）：Vue 3 前端 multi-stage build → nginx
>
> 前端在 `Dockerfile.nginx` 內部由 Node.js 自動編譯，**不需在本機安裝 Node.js**，也不需手動執行 `npm run build`。

> 之後若只修改 Python 程式碼，**不需重新 build**：
>
> ```bash
> docker compose restart api
> ```
>
> 若修改前端原始碼（`frontend/`），需重新 build nginx image：
>
> ```bash
> docker compose build nginx && docker compose up -d nginx
> ```
>
> 只有異動 `requirements.txt` 或 `docker/Dockerfile` 時，才需重新 build api：
>
> ```bash
> docker compose build api && docker compose up -d api
> ```

> **Gunicorn 參數調整**（Worker 數、Timeout 等）：編輯 `conf/config.ini` 的 `[GUNICORN]` 區塊後，`docker compose restart api` 即生效，不需 rebuild。

### 服務一覽

| 服務 | 映像 | 對外 Port | 說明 |
|---|---|---|---|
| `nginx` | nginx:1.26-alpine | `APP_PORT`（預設 80） | 反向代理，對外唯一入口 |
| `app` | 本地建置 | 僅內部 5000（不對外） | Flask POS API |
| `mongo` | mongo:7 | 僅內部 | MongoDB |
| `redis` | redis:7-alpine | 僅內部 | 速率限制計數器（登入保護） |

### 開啟後台（Docker）

| 服務 | 網址 |
|---|---|
| **後台管理** | http://127.0.0.1/admin/ |
| **POS 收銀** | http://127.0.0.1/pos |
| **顧客點餐** | http://127.0.0.1/order/ |
| **廚房看板** | http://127.0.0.1/kitchen/ |
| Swagger UI | http://127.0.0.1/apidocs |
| 健康檢查 | http://127.0.0.1/ |

> `APP_PORT` 若改為非 80，例如 `APP_PORT=8080`，則網址改為 `http://127.0.0.1:8080/...`

### 部署自訂域名（含 HTTPS）

nginx 模式透過 `.env` 的 `NGINX_MODE` 控制，**不需要手動換設定檔**，只要改 `.env` 再重啟即可。

| `NGINX_MODE` | 說明 | 適用情境 |
|---|---|---|
| `http` | 純 HTTP（預設） | 本機、無域名、內網 |
| `cloudflare` | Cloudflare Origin CA SSL | 域名走 Cloudflare 代理 |

---

#### 模式一：HTTP（預設，無需額外設定）

`.env` 保持預設即可：

```env
NGINX_MODE=http
```

---

#### 模式二：Cloudflare SSL

##### 1. DNS 設定

Cloudflare Dashboard → 你的域名 → DNS → 新增 A Record：

```
類型   名稱   值              Proxy
A      @      伺服器 IP       ☁ Proxied
```

##### 2. 伺服器開放 Port

```bash
ufw allow 80 && ufw allow 443
```

##### 3. 建立 Cloudflare Origin CA 憑證

Cloudflare Dashboard → **SSL/TLS → Origin Server → Create Certificate**

- 選 RSA，有效期 15 年
- 複製 **Origin Certificate** 和 **Private Key**

```bash
# 存放到伺服器
mkdir -p /etc/ssl/cloudflare
nano /etc/ssl/cloudflare/origin.pem   # 貼上 Origin Certificate
nano /etc/ssl/cloudflare/origin.key   # 貼上 Private Key
chmod 600 /etc/ssl/cloudflare/origin.key
```

##### 4. 更新 `.env` 並編輯 nginx 範本

```env
NGINX_MODE=cloudflare
CF_CERT_DIR=/etc/ssl/cloudflare
```

編輯 `conf/nginx/conf.d/default.conf.cloudflare.template`，搜尋取代：
- `admin.example.com` → 實際後台域名
- `order.example.com` → 實際點餐域名（不需時可刪除對應 server block）

##### 5. 啟動

```bash
docker compose up -d
```

> Cloudflare SSL/TLS 模式記得設為 **Full (Strict)**，確保 Cloudflare ↔ 伺服器端對端加密。

### 更新前端

前端原始碼（`frontend/`）修改後，需重新 build nginx image：

```bash
docker compose build nginx
docker compose up -d nginx
```

> 無需重啟 api 或 db。build 過程由 `docker/Dockerfile.nginx` 自動執行 `npm ci && npm run build`，**不需在本機安裝 Node.js**。
>
> 若 build 使用了 Docker layer cache 而沒有重新編譯前端，可加 `--no-cache`：
> ```bash
> docker compose build --no-cache nginx && docker compose up -d nginx
> ```

### 常用指令

```bash
docker compose ps                       # 查看運行狀態
docker compose logs -f api              # 即時查看 Flask 日誌
docker compose logs -f nginx            # 即時查看 nginx 日誌
docker compose exec api bash            # 進入 Flask 容器
docker compose restart nginx            # 重載 nginx 設定
docker compose restart api              # 重啟應用
docker compose down                     # 停止所有服務
docker compose down -v                  # 停止並清除資料（不可逆）
docker compose build --no-cache api     # 重新建置 Flask 映像
docker compose build --no-cache nginx   # 重新建置 nginx + 前端映像
```

### 開發模式（快速前端迭代）

前端每次修改不需跑完整 Docker build（約 2-3 分鐘），可用 **Dev 覆寫模式**：

```bash
# 1. 啟動（使用 docker-compose.dev.yml 覆寫）
docker compose -f docker-compose.yml -f docker-compose.dev.yml up -d

# 2. 之後每次改完前端原始碼
nvm use 18
cd frontend && npm run build   # ~30s
cd .. && docker compose -f docker-compose.yml -f docker-compose.dev.yml restart nginx  # 瞬間
```

> `docker-compose.dev.yml` 將 nginx 改為掛載本機 `frontend-dist/`，restart nginx 即立即生效，不需重 build image。

或使用 **Vite 熱更新**（最快，適合純前端開發）：

```bash
# 終端 1：Flask
python run.py

# 終端 2：Vite dev server（port 3000，自動 proxy 到 Flask:5000）
cd frontend && nvm use 18 && npm install && npm run dev
```

瀏覽器開 `http://localhost:3000/admin/`，存檔即時更新，無需重啟任何服務。

> Vite dev server 預設 port 3000（`vite.config.ts` 設定），API 請求透過 proxy 自動轉發至 Flask:5000，無 CORS 問題。

---

## 測試資料（Seed）

首次部署後資料庫為空，可執行 Seed 腳本建立範例店家與菜單：

```bash
pip install requests

# 本機直連 Flask（admin 密碼：首次啟動 run.py 時會印出）
python scripts/seed.py --base http://localhost:5000 --admin-pass <密碼>

# 順便產生 30 筆模擬銷售
python scripts/seed.py --base http://localhost:5000 --admin-pass <密碼> --orders 30
```

Seed 會建立：
- 店家：精誠店、健行店（各自一份菜單；「總代理」店家與菜單在首次啟動時自動建立）
- 每份菜單：分類、客製化選項組（辣度／蒜頭）、11 個品項
- `--orders N`：在各店隨機產生 N 筆 POS 銷售

## 自動化測試（k6）

腳本位於 `tests/k6/`：

```bash
brew install k6     # 或 docker run --rm -i grafana/k6 run - < tests/k6/smoke.js

# Smoke Test：登入 → 菜單 → 結帳 → 銷售查詢 → 報表
k6 run --env ADMIN_PASS=<密碼> tests/k6/smoke.js

# 讀取端點負載測試（預設 10 VU）
k6 run --env BASE_URL=http://your-server --env ADMIN_PASS=<密碼> --env VUS=20 tests/k6/load.js
```

## 主機 nginx 部署

> **適用情境**：主機上已安裝 nginx（或已有其他服務佔用 80/443 port），不希望在 Docker 中額外跑一個 nginx 容器。

```
使用者 → 主機 nginx:80/443 → 127.0.0.1:5000（Docker app 容器）→ MongoDB 容器
                ↓ 靜態檔
         /opt/wms/frontend-dist/（主機本地目錄）
```

設定檔位置：

| 檔案 | 說明 |
|---|---|
| `conf/nginx/host/http.conf` | 純 HTTP（IP 直連或 Cloudflare 代理） |
| `conf/nginx/host/cloudflare.conf` | Cloudflare Origin CA SSL |
| `conf/nginx/host/https-letsencrypt.conf` | Let's Encrypt 免費 SSL |

每個設定檔均包含兩個 `server {}` 區塊（預設使用 `admin.example.com` / `order.example.com` 作為範例域名，部署前搜尋取代為實際值）：
- **後台管理**（`admin.example.com`）— 完整入口（所有 API + Vue SPA）
- **顧客點餐**（`order.example.com`）— 僅 `/customer-order/`，其餘路由回 403；不需獨立點餐域名時可刪除此 block

---

### Step 0：建置前端（在開發機或伺服器上執行）

```bash
# 於開發機建置後上傳
cd frontend
npm ci && npm run build          # 產物輸出至 ../frontend-dist/

# 同步至伺服器（以 /opt/wms 為例）
rsync -av --delete frontend-dist/ user@server:/opt/wms/frontend-dist/
```

> 若直接在伺服器上 build，需先安裝 Node.js 18+（`apt install -y nodejs npm` 或 nvm）。
> Build 完成後即可解除安裝，nginx 只需要 `frontend-dist/` 目錄。

---

### Step 1：調整 compose 設定

不使用 Docker nginx 時，直接**不複製** `docker-compose.nginx.yml.default`，並在 `docker-compose.api.yml` 中將 `expose` 改為 `ports`，讓 `app` 容器將 port 暴露至主機 localhost：

```yaml
# docker-compose.api.yml
services:
  app:
    # ... 其他設定不變 ...
    ports:
      - "127.0.0.1:5000:5000"   # 只綁 localhost，不直接對外暴露
```

同時編輯 `docker-compose.yml`，移除 `include:` 中的 `docker-compose.nginx.yml` 那行：

```yaml
include:
  - docker-compose.db.yml
  - docker-compose.api.yml
  # docker-compose.nginx.yml  ← 不使用 Docker nginx 時移除此行
```

### Step 2：安裝 nginx（Ubuntu / Debian）

```bash
sudo apt update && sudo apt install -y nginx
sudo systemctl enable --now nginx
```

### Step 3：建立 nginx 站台設定

選擇其中一種模式：

設定檔使用字面值範例（`admin.example.com` / `order.example.com` / `/opt/wms`），複製前在編輯器中搜尋取代為實際值：

```bash
# ── 模式一：HTTP ────────────────────────────────────────────
# 編輯 conf/nginx/host/http.conf，搜尋取代：
#   admin.example.com → 後台管理域名（或 _ 接受所有請求）
#   order.example.com → 顧客點餐域名
#   /opt/wms          → 專案根目錄（含 frontend-dist/）
sudo cp conf/nginx/host/http.conf /etc/nginx/sites-available/flask-app

# ── 模式二：Cloudflare Origin CA SSL ──────────────────────
# 前置：建立 Cloudflare 憑證（參見檔案頂部說明；萬用字元憑證 *.example.com 可覆蓋兩個域名）
# 編輯 conf/nginx/host/cloudflare.conf，同上搜尋取代後：
sudo cp conf/nginx/host/cloudflare.conf /etc/nginx/sites-available/flask-app

# ── 模式三：Let's Encrypt SSL ──────────────────────────────
sudo apt install -y certbot python3-certbot-nginx
# 先以模式一（HTTP）啟動後申請憑證：
sudo certbot certonly --nginx -d admin.example.com   # 替換為實際域名
sudo certbot certonly --nginx -d order.example.com   # 替換為實際域名
# 編輯 conf/nginx/host/https-letsencrypt.conf，同上搜尋取代後：
sudo cp conf/nginx/host/https-letsencrypt.conf /etc/nginx/sites-available/flask-app
```

### Step 4：啟用站台並重載

```bash
sudo ln -sf /etc/nginx/sites-available/flask-app /etc/nginx/sites-enabled/flask-app
sudo rm -f /etc/nginx/sites-enabled/default   # 移除預設站台（若存在）
sudo nginx -t                                  # 驗證設定語法
sudo systemctl reload nginx
```

### Step 5：啟動 Docker 容器（不含 nginx）

```bash
docker compose up -d --build app mongo
```

### 常用指令

```bash
sudo nginx -t                                       # 驗證設定語法
sudo systemctl reload nginx                         # 重載（不中斷連線）
sudo systemctl restart nginx                        # 完整重啟
sudo tail -f /var/log/nginx/flask-app-error.log    # 錯誤日誌
sudo tail -f /var/log/nginx/flask-app-access.log   # 訪問日誌
sudo certbot renew --dry-run                        # 測試 Let's Encrypt 自動續約
```

---

## 純主機部署（不使用 Docker）

> **適用情境**：伺服器上不安裝 Docker，直接以 Python + gunicorn 跑 Flask，再以 nginx 作為反向代理。

```
使用者 → nginx:80/443 → 127.0.0.1:5000（gunicorn）→ MongoDB（本機或遠端）
```

### 前置需求

| 項目 | 版本建議 |
|---|---|
| Python | 3.11+ |
| MongoDB | 6.0 / 7.0 |
| nginx | 1.18+ |
| gunicorn | 21+ |

---

### Step 1：安裝系統套件

```bash
# Ubuntu / Debian
sudo apt update
sudo apt install -y python3 python3-pip python3-venv nginx

# 安裝 MongoDB（官方 repo，以 Ubuntu 22.04 為例）
curl -fsSL https://www.mongodb.org/static/pgp/server-7.0.asc | \
  sudo gpg -o /usr/share/keyrings/mongodb-server-7.0.gpg --dearmor
echo "deb [ arch=amd64,arm64 signed-by=/usr/share/keyrings/mongodb-server-7.0.gpg ] \
  https://repo.mongodb.org/apt/ubuntu jammy/mongodb-org/7.0 multiverse" | \
  sudo tee /etc/apt/sources.list.d/mongodb-org-7.0.list
sudo apt update && sudo apt install -y mongodb-org
sudo systemctl enable --now mongod
```

---

### Step 2：建立專案目錄與虛擬環境

> **注意：請勿將專案放在 `/root/` 下。**  
> nginx 以 `www-data` 執行，`/root/` 權限為 `700`，nginx 無法讀取靜態檔，會出現 `(13: Permission denied)` 錯誤。  
> 若已部署在 `/root/`，請先搬移：
> ```bash
> sudo mv /root/erp_wms /opt/wms
> sudo chown -R www-data:www-data /opt/wms
> ```

```bash
# 建議放在 /opt/wms（可自訂）
sudo mkdir -p /opt/wms
sudo chown -R www-data:www-data /opt/wms

# 上傳或 git clone 專案（以 www-data 身份，或 clone 後再 chown）
cd /opt/wms
git clone <你的倉庫網址> .   # 或 scp / rsync 上傳
sudo chown -R www-data:www-data /opt/wms

# 建立虛擬環境並安裝套件
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
pip install gunicorn          # 正式部署用 WSGI 伺服器
```

---

### Step 2.5：建置前端（Vue SPA）

```bash
# 在開發機 build 後 rsync 上傳（推薦）
cd frontend
npm ci && npm run build        # 輸出至 ../frontend-dist/
rsync -av --delete ../frontend-dist/ user@server:/opt/wms/frontend-dist/

# 或直接在伺服器上 build（需 Node.js 18+）
# curl -fsSL https://deb.nodesource.com/setup_20.x | sudo -E bash -
# sudo apt install -y nodejs
cd /opt/wms/frontend && npm ci && npm run build
```

> `frontend-dist/` 為純靜態檔案，build 後 Node.js 可以移除，不影響 nginx serving。

---

### Step 3：複製並調整設定檔

```bash
cp conf/config.ini.default conf/config.ini
cp conf/flask.json.default conf/flask.json
```

編輯 `conf/config.ini`：

```ini
[SETTING]
ADMIN_TITLE=POS 收銀系統

[MONGO]
MONGO_URI=mongodb://127.0.0.1:27017   # 本機 MongoDB
MONGO_DB=wms
```

> `flask.json` 的 `SECRET_KEY` 留空，`run.py` 啟動時自動產生並寫入。

---

### Step 4：建立 systemd 服務（gunicorn）

Gunicorn 參數統一在 `conf/config.ini` 的 `[GUNICORN]` 區塊設定，`gunicorn.py` 自動讀取，不需在 systemd 服務檔重複撰寫。

先調整 `conf/config.ini`（依實際環境修改）：

```ini
[GUNICORN]
WORKERS=3               # 2 × CPU + 1，記憶體不足時降為 2
THREADS=2
BIND=127.0.0.1:5000     # 純主機部署綁 127.0.0.1
TIMEOUT=120
```

建立服務檔 `/etc/systemd/system/wms.service`：

```ini
[Unit]
Description=POS Flask App (gunicorn)
After=network.target mongod.service

[Service]
User=www-data
Group=www-data
WorkingDirectory=/opt/wms
Environment="PATH=/opt/wms/venv/bin"
ExecStart=/opt/wms/venv/bin/gunicorn -c gunicorn.py run:app
Restart=on-failure
RestartSec=5

[Install]
WantedBy=multi-user.target
```

```bash
# 也需要讓 www-data 能讀取專案（包含 conf/）
sudo chown -R www-data:www-data /opt/wms

# 啟用並啟動服務
sudo systemctl daemon-reload
sudo systemctl enable --now wms

# 確認狀態
sudo systemctl status wms
```

---

### Step 5：設定 nginx

三種 SSL 模式的 nginx 設定邏輯相同：API 路徑（帶 trailing slash）proxy 到 gunicorn，其餘路徑由 nginx 直接 serve Vue SPA 靜態檔並做 SPA fallback。

**模式一：HTTP（無 SSL）**

建立 `/etc/nginx/sites-available/wms`：

```nginx
server {
    listen 80;
    server_name _;   # 或填入你的域名 / IP

    client_max_body_size 20M;

    # ── Flask API（trailing slash 區分 API vs SPA 路由）──────
    location ~* ^/(auth|user|log|analytics|pos|delivery|menu|store|settings|customer-order|invoice|docs|apidocs)/ {
        proxy_pass         http://127.0.0.1:5000;
        proxy_set_header   Host              $host;
        proxy_set_header   X-Real-IP         $remote_addr;
        proxy_set_header   X-Forwarded-For   $proxy_add_x_forwarded_for;
        proxy_set_header   X-Forwarded-Proto $scheme;
        proxy_read_timeout 120s;
    }

    location = /apidocs {
        return 301 /apidocs/;
    }

    # ── Vue SPA 靜態檔案 ─────────────────────────────────────
    location / {
        root  /opt/wms/frontend-dist;
        try_files $uri $uri/ /index.html;
    }
}
```

**模式二：Cloudflare SSL**

```nginx
upstream gunicorn {
    server 127.0.0.1:5000;
}

server {
    listen 80;
    server_name your.domain.com;
    return 301 https://$host$request_uri;
}

server {
    listen 443 ssl;
    server_name your.domain.com;

    ssl_certificate     /etc/ssl/cloudflare/origin.pem;
    ssl_certificate_key /etc/ssl/cloudflare/origin.key;
    ssl_protocols       TLSv1.2 TLSv1.3;
    ssl_ciphers         HIGH:!aNULL:!MD5;
    ssl_session_cache   shared:SSL:10m;

    client_max_body_size 20M;

    # Cloudflare 真實 IP 還原（略，參見 conf/nginx/host/cloudflare.conf）

    location ~* ^/(auth|user|log|analytics|pos|delivery|menu|store|settings|customer-order|invoice|docs|apidocs)/ {
        proxy_pass         http://gunicorn;
        proxy_set_header   Host              $host;
        proxy_set_header   X-Real-IP         $remote_addr;
        proxy_set_header   X-Forwarded-For   $proxy_add_x_forwarded_for;
        proxy_set_header   X-Forwarded-Proto $scheme;
        proxy_read_timeout 120s;
    }

    location = /apidocs {
        return 301 /apidocs/;
    }

    location / {
        root  /opt/wms/frontend-dist;
        try_files $uri $uri/ /index.html;
    }
}
```

**模式三：Let's Encrypt SSL**

```bash
# 先以 HTTP 模式（模式一）啟動 nginx，再申請憑證
sudo certbot --nginx -d your.domain.com
# certbot 自動加入 HTTPS block 後，手動補上 API regex location 與 Vue root（同模式二邏輯）
```

**啟用站台**：

```bash
sudo ln -sf /etc/nginx/sites-available/wms /etc/nginx/sites-enabled/wms
sudo rm -f /etc/nginx/sites-enabled/default
sudo nginx -t      # 驗證語法
sudo systemctl reload nginx
```

---

### Step 6：初次啟動與確認

```bash
# 手動執行一次以產生 SECRET_KEY 並建立預設 admin（需在虛擬環境中）
cd /opt/wms
source venv/bin/activate
python run.py   # 看到 [init] 訊息後 Ctrl+C，交由 systemd 管理

# 重啟 gunicorn 服務
sudo systemctl restart wms

# 檢查是否正常
curl http://127.0.0.1/
```

| 服務 | 網址 |
|---|---|
| **後台管理** | http://你的IP或域名/admin/ |
| **POS 收銀** | http://你的IP或域名/pos/ |
| **顧客點餐** | http://你的IP或域名/order/ |
| Swagger UI | http://你的IP或域名/apidocs |

---

### 常用維運指令

```bash
# Flask 應用
sudo systemctl status wms           # 查看狀態
sudo systemctl restart wms          # 重啟（更新程式碼後）
sudo systemctl stop wms             # 停止
sudo journalctl -u wms -f           # 即時 log（journald）
sudo tail -f /var/log/wms/error.log # gunicorn error log

# nginx
sudo nginx -t                       # 驗證設定語法
sudo systemctl reload nginx         # 重載（不中斷連線）
sudo tail -f /var/log/nginx/error.log

# MongoDB
sudo systemctl status mongod
mongosh wms --eval "db.users.countDocuments()"   # 快速確認資料
```

### 更新程式碼

```bash
cd /opt/wms
git pull                           # 拉取最新版本

# 若有新套件
source venv/bin/activate
pip install -r requirements.txt

# ── 若有前端變更 ──────────────────────────────────────────────
# 方式一：直接在伺服器上 build（需已安裝 Node.js 18+）
cd /opt/wms/frontend
npm ci && npm run build            # 產物輸出至 ../frontend-dist/
cd /opt/wms

# 方式二：在開發機 build 後 rsync 上傳（不需伺服器安裝 Node.js）
# rsync -av --delete frontend-dist/ user@server:/opt/wms/frontend-dist/

sudo systemctl restart wms         # 重啟 gunicorn（後端程式碼變更後必做）
```

> **注意**：前端（Vue）程式碼修改後，**必須重新 build** 才會生效。`git pull` 只更新原始碼，不會自動套用到使用者看到的頁面。

---

## API 端點總覽

所有受保護端點需帶 Header：`Authorization: Bearer <token>`

### Base URL

| 環境 | Base URL |
|---|---|
| 本機開發（直接跑 Flask） | `http://127.0.0.1:5000` |
| Docker 部署（經 nginx） | `http://127.0.0.1`（預設 80，不需加 port） |

以下 curl 範例均以 Docker 環境（`http://127.0.0.1`）為準。

---

### 認證 `/auth`

| 方法 | 路徑 | 說明 |
|---|---|---|
| POST | `/auth/login` | 帳號密碼登入，回傳 JWT token 與角色 |
| GET | `/auth/me` | 驗證 Token 有效性，回傳目前使用者資訊 |

```bash
curl -X POST http://127.0.0.1/auth/login \
  -H "Content-Type: application/json" \
  -d '{"username": "admin", "password": "admin"}'
# → {"success": true, "token": "<jwt>", "role": "admin"}
```

---

### 分析報表 `/analytics`

| 方法 | 路徑 | 角色 | 說明 |
|---|---|---|---|
| GET | `/analytics/summary` | 已登入 | 日/週/月/年營業額、單數、客單價、退款、來源分布、熱銷品項，及待處理的掃碼/外送訂單數（依店家隔離，台北時區切日） |

### POS 收銀 `/pos`

| 方法 | 路徑 | 角色 | 說明 |
|---|---|---|---|
| GET | `/pos/` | 任何人 | POS 收銀頁面（PWA） |
| GET | `/pos/manifest.json` | - | PWA Manifest（橫向鎖定） |
| POST | `/pos/sale` | cashier+ | 建立銷售單（結帳） |
| GET | `/pos/sales` | cashier+ | 查詢銷售記錄（支援日期/收銀員/狀態/來源篩選） |
| GET | `/pos/sales/export` | cashier+ | 依篩選條件匯出全部銷售記錄為 CSV |
| POST | `/pos/sales/import` | admin | 批次匯入歷史銷售記錄（CSV/JSON） |
| GET | `/pos/sales/<id>` | cashier+ | 查詢單筆銷售 |
| POST | `/pos/sales/<id>/refund` | operator+ | 退款（改狀態；LINE Pay／全支付會呼叫第三方退款） |
| GET | `/pos/payment-methods` | 已登入 | 取得 POS 付款方式清單 |
| PUT | `/pos/payment-methods` | admin | 更新 POS 付款方式 |
| GET | `/pos/summary` | cashier+ | 銷售報表（日/週/月/年） |

#### POST `/pos/sale` — 結帳

```bash
curl -X POST http://127.0.0.1/pos/sale \
  -H "Authorization: Bearer <token>" \
  -H "Content-Type: application/json" \
  -d '{
    "store_id": "<sid>",
    "items": [
      {"menu_item_id": "<item id>", "product_name": "大腸麵線（大）",
       "quantity": 2, "unit_price": 80,
       "customizations_selected": [{"group_name": "辣度", "option_name": "小辣", "price_adjustment": 0}]}
    ],
    "payment": {"type": "cash", "cash_amount": 400},
    "discount": 50,
    "remark": ""
  }'
```

| `payment.type` | 說明 |
|---|---|
| `cash` | 純現金（需帶 `cash_amount`） |
| `card` | 純刷卡（需帶 `card_amount`） |
| `mixed` | 混合（同時帶 `cash_amount` 與 `card_amount`） |

#### GET `/pos/summary` — 銷售報表

支援 `period` 參數切換多種統計粒度：

| `period` | 參數 | 說明 |
|---|---|---|
| `day`（預設） | `date=YYYY-MM-DD` | 單日；回傳 `orders` 個別訂單列表 |
| `week` | `date=YYYY-MM-DD` | 指定日期所在週（週一起始）；回傳 `breakdown` 每日彙總 |
| `month` | `month=YYYY-MM` | 指定月份；回傳 `breakdown` 每日彙總 |
| `year` | `year=YYYY` | 指定年份；回傳 `breakdown` 每月彙總 |

**日模式回傳範例（`period=day`）：**

```json
{
  "success": true,
  "data": {
    "period": "day",
    "date": "2026-05-28",
    "total_orders": 15,
    "total_amount": 8750.0,
    "total_discount": 200.0,
    "cash_total": 5500.0,
    "card_total": 3250.0,
    "orders": [
      {"_id": "...", "order_no": "POS-20260528-A1B2",
       "total_amount": 350.0, "payment_type": "cash", "status": "completed", ...}
    ]
  }
}
```

**週/月模式回傳範例（`period=week`）：**

```json
{
  "success": true,
  "data": {
    "period": "week",
    "date_from": "2026-05-25",
    "date_to": "2026-05-31",
    "total_orders": 87,
    "total_amount": 52300.0,
    "breakdown": [
      {"period": "2026-05-25", "orders": 12, "amount": 7200.0, "discount": 100.0},
      {"period": "2026-05-26", "orders": 15, "amount": 9500.0, "discount": 200.0}
    ]
  }
}
```

#### GET `/pos/sales/export` — 匯出 CSV

依目前篩選條件匯出全部銷售記錄，不受筆數限制。支援 `date_from`、`date_to`、`cashier`、`status`、`source` 篩選參數。

CSV 欄位：`order_no, source, cashier, items_count, subtotal, discount, total_amount, payment_type, cash_amount, change_amount, status, remark, created_at`

#### POST `/pos/sales/import` — 匯入 CSV/JSON（admin）

從 CSV 或 JSON 檔案批次匯入歷史銷售記錄，僅寫入 `pos_orders` collection。

```bash
curl -X POST http://127.0.0.1/pos/sales/import \
  -H "Authorization: Bearer <admin-token>" \
  -F "file=@/path/to/sales.csv"
# → {"success": true, "inserted": 120}
```

---

### 操作紀錄 `/log`

| 方法 | 路徑 | 角色 | 說明 |
|---|---|---|---|
| GET | `/log/` | 已登入 | 查詢操作紀錄（支援 `username`/`action`/日期範圍/`limit`） |
| GET | `/log/export` | 已登入 | 依篩選條件匯出全部紀錄為 CSV（不限筆數） |
| POST | `/log/import` | admin | 從 CSV 或 JSON 批次匯入操作紀錄 |
| GET | `/log/stats` | 已登入 | 取得統計（總筆數 + 超齡筆數） |
| POST | `/log/cleanup` | admin | 立即清除超齡紀錄 |

**自動清除機制**：每次讀取操作紀錄頁時，若「系統設定」已設定保留天數且距上次清除 ≥ 24 小時，系統自動觸發清除，無需額外排程器。

---

### 系統設定 `/settings`

| 方法 | 路徑 | 角色 | 說明 |
|---|---|---|---|
| GET | `/settings/` | 已登入 | 取得所有系統設定 |
| PUT | `/settings/` | admin | 批次更新系統設定（key-value） |

**已支援的設定鍵值**

| 鍵 | 說明 | 預設 |
|---|---|---|
| `pos_default_menu_id` | POS 收銀台預設載入的菜單 ID | _(空)_ |
| `log_retention_days` | 操作紀錄保留天數（0 = 不自動清除） | `0` |
| `log_last_cleanup_at` | 上次清除操作紀錄的 UTC 時間（ISO 格式） | _(空)_ |
| `pos_payment_methods` | POS 付款方式清單（JSON） | 見 POS 端點說明 |
| `table_tokens` | 各桌號 Token 資料（`{table_no: {token, code, label, enabled, expires_at}}`），由 QR 碼管理頁維護；`code` 為 SKU 式識別碼（`T-001`，自動生成可手動改） | _(空)_ |
| `qr_token_ttl_hours` | QR Token 有效時數；`0` = 禁用（不自動刷新、Token 永不過期） | `0（禁用）` |
| `qr_token_last_refresh` | 上次刷新 Token 的 UTC 時間（ISO 格式），用於懶觸發自動刷新判斷 | _(空)_ |
| `qr_order_base_url` | 顧客點餐頁的自訂基礎網址（QR 碼管理頁儲存，用於獨立點餐域名） | _(空)_ |
| `admin_theme` | 後台側欄主題 ID（`midnight` / `forest` / `purple` / `slate` / `crimson` / `amber` / `teal` / `rose` / `custom`） | `midnight` |
| `admin_dark` | 後台深色模式（`'1'` = 深色，`'0'` = 淺色） | `'0'` |
| `admin_custom_theme` | 自訂主題顏色 JSON（`{"sidebarBg":"#...","sidebarHover":"#...","accent":"#..."}`），僅 `admin_theme=custom` 時生效 | _(空)_ |

---

### 外送平台 `/delivery`

#### Webhook（不需 JWT）

| 方法 | 路徑 | 說明 |
|---|---|---|
| POST | `/delivery/webhook/ubereats` | 接收 UberEats 推播（驗 HMAC-SHA256 簽名） |
| POST | `/delivery/webhook/foodpanda` | 接收 foodpanda 推播（驗 HMAC-SHA256 簽名） |

Webhook URL 請填入各平台 Developer Dashboard：
- UberEats：`https://你的域名/delivery/webhook/ubereats`
- foodpanda：`https://你的域名/delivery/webhook/foodpanda`

#### 訂單管理

| 方法 | 路徑 | 角色 | 說明 |
|---|---|---|---|
| GET | `/delivery/orders` | cashier+ | 查詢外送訂單（platform / status / date） |
| GET | `/delivery/orders/<id>` | cashier+ | 單筆訂單詳情 |
| PUT | `/delivery/orders/<id>/status` | operator+ | 更新狀態（同步回原平台）。只能往前推進、不可倒退，非法轉移回 400；進入已接單狀態時依店家有效設定建 POS 銷售，已接單後取消會作廢銷售 |

**訂單狀態**：`new` → `confirmed` → `preparing` → `ready` → `picked_up` → `delivered`，或 `cancelled`。只能往前推進（可跳過中間狀態），任何非終態可轉 `cancelled`，`delivered`／`cancelled` 為終態。平台原始狀態（如 UberEats `ACCEPTED`／`CANCELED`）由各 adapter 的 `STATUS_MAP` 轉成內部狀態，原始值保留在 `platform_status`；無法辨識的值記 warning log。

#### 主動拉取 & 菜單同步

| 方法 | 路徑 | 角色 | 說明 |
|---|---|---|---|
| POST | `/delivery/sync/<platform>` | operator+ | 主動從平台拉取最新訂單 |
| POST | `/delivery/menu/sync/<platform>` | operator+ | 從平台拉取菜單並同步至菜單（含客製化選項群組） |

```bash
# 拉取 UberEats 訂單
curl -X POST http://127.0.0.1/delivery/sync/ubereats \
  -H "Authorization: Bearer <token>"
# → {"success": true, "new_count": 3, "errors": []}

# 從 foodpanda 同步菜單與客製化選項
curl -X POST http://127.0.0.1/delivery/menu/sync/foodpanda \
  -H "Authorization: Bearer <token>"
# → {"success": true, "synced": 42, "groups_created": 5, "groups_updated": 3}
```

**菜單同步說明**：從外送平台拉回菜單時，會一併同步客製化選項群組（UberEats `modifier_groups` / foodpanda `topping_groups`）至菜單的 `option_groups`，並自動建立品項與選項群組的連結。

#### 品項映射 & 平台設定

| 方法 | 路徑 | 角色 | 說明 |
|---|---|---|---|
| GET | `/delivery/mappings` | operator+ | 列出平台品項映射 |
| POST | `/delivery/mappings` | operator+ | 新增/更新映射（upsert）。必填 `menu_id` + `menu_item_id`（對應到菜單品項，銷售紀錄改用菜單品名） |
| DELETE | `/delivery/mappings/<id>` | operator+ | 刪除映射 |
| GET | `/delivery/settings/<platform>` | admin | 取得全域平台設定 |
| PUT | `/delivery/settings/<platform>` | admin | 更新全域平台設定（啟用、自動接單、store_id 等） |

#### 店家專屬設定 & 品項對應模板

| 方法 | 路徑 | 角色 | 說明 |
|---|---|---|---|
| GET | `/delivery/store/` | admin | 列出所有店家的外送設定摘要 |
| GET | `/delivery/store/<store_id>/settings/<platform>` | admin | 取得店家平台設定 |
| PUT | `/delivery/store/<store_id>/settings/<platform>` | admin | 更新店家平台設定（啟用、自動接單、`item_mappings`、`mapping_template_id`、平台店家代號 `store_id` / `vendor_code`） |
| GET | `/delivery/mapping-templates/` | admin | 列出品項對應模板 |
| POST | `/delivery/mapping-templates/` | admin | 新增模板（`items[].system_items` 為 `type: 'menu_item'` 菜單品項） |
| PUT | `/delivery/mapping-templates/<tid>/` | admin | 更新模板 |
| DELETE | `/delivery/mapping-templates/<tid>/` | admin | 刪除模板 |

**店家歸屬**：店家設定填入平台店家代號（UberEats Store ID / foodpanda Vendor Code）後，webhook 訂單會自動歸屬該店（`store_ref`），接單時採用該店的有效設定（店家值優先、空值回退全域）。

---

### 菜單管理 `/menu`

#### 菜單 CRUD

| 方法 | 路徑 | 角色 | 說明 |
|---|---|---|---|
| GET | `/menu/` | 已登入 | 列出菜單（`?status=1` 只取啟用） |
| GET | `/menu/<mid>` | 已登入 | 取得單一菜單（含品項、分類、選項組） |
| POST | `/menu/` | operator+ | 建立菜單（`name`、`description`、`sort_order`） |
| PUT | `/menu/<mid>` | operator+ | 更新菜單基本資料 |
| DELETE | `/menu/<mid>` | admin | 刪除菜單 |

#### 品項 CRUD

| 方法 | 路徑 | 角色 | 說明 |
|---|---|---|---|
| POST | `/menu/<mid>/item` | operator+ | 新增品項（`name`、`price`、`category`、`consume_inventory`、`applied_group_ids` 等） |
| PUT | `/menu/<mid>/item/<item_id>` | operator+ | 更新品項 |
| DELETE | `/menu/<mid>/item/<item_id>` | operator+ | 刪除品項 |

#### 分類 CRUD

| 方法 | 路徑 | 角色 | 說明 |
|---|---|---|---|
| POST | `/menu/<mid>/category` | operator+ | 新增分類 |
| PUT | `/menu/<mid>/category/<cat_id>` | operator+ | 更新分類（改名時同步更新品項 `category` 欄位） |
| DELETE | `/menu/<mid>/category/<cat_id>` | operator+ | 刪除分類（品項 `category` 字串保留，不清除） |

#### 客製化選項組

| 方法 | 路徑 | 角色 | 說明 |
|---|---|---|---|
| GET | `/menu/<mid>/option-group` | 已登入 | 列出所有選項組 |
| POST | `/menu/<mid>/option-group` | operator+ | 新增選項組（`name`、`type: single\|multiple`、`required`、`choices`） |
| PUT | `/menu/<mid>/option-group/<gid>` | operator+ | 更新選項組 |
| DELETE | `/menu/<mid>/option-group/<gid>` | operator+ | 刪除選項組（自動從品項 `applied_group_ids` 移除） |

**選項組結構**：
```json
{
  "name": "辣度",
  "type": "single",
  "required": true,
  "choices": [
    {"name": "不辣", "extra_price": 0, "is_default": true},
    {"name": "小辣", "extra_price": 0},
    {"name": "大辣", "extra_price": 10}
  ]
}
```

#### 菜單匯出 / 匯入

| 方法 | 路徑 | 角色 | 說明 |
|---|---|---|---|
| GET | `/menu/<mid>/export` | operator+ | 匯出單一菜單（含分類、選項組、品項）為 JSON 檔 |
| POST | `/menu/<mid>/import` | operator+ | 匯入 JSON 至指定菜單（分類/選項組同名略過，品項同名更新）；選項組 ID 自動重映射 |
| GET | `/menu/export-all` | operator+ | 匯出**全部**菜單為 JSON 檔（適合整機備份） |
| POST | `/menu/import-all` | operator+ | 從 JSON 批次匯入全部菜單（菜單同名沿用，不覆蓋基本資料） |

---

### 顧客點餐 `/customer-order`

| 方法 | 路徑 | 登入 | 說明 |
|---|---|---|---|
| GET | `/customer-order/menu` | 不需要 | 取得點餐用菜單；帶 `?t=TOKEN` 時驗證 QR Token，建立（或取回）桌號共享 Session，回傳 `session_token`（Redis TableSession）並自動帶入桌號，同時觸發 Token 懶觸發刷新 |
| POST | `/customer-order/` | 不需要 | 建立訂單；Body 帶 `session_token` 以驗證桌號 Session；Session 無效回傳 401 |
| GET | `/customer-order/session` | 不需要 | 顧客驗證 Session Token（`?token=TOKEN`），回傳桌號與標籤資訊；Token 無效回傳 401 |
| GET | `/customer-order/my-orders` | 不需要 | 本桌今日訂單（`?token=TOKEN&v=VERSION`），前端每 5 秒輪詢；`closed: true` 時顯示「感謝光臨」 |
| DELETE | `/customer-order/session/<table_no>` | operator+ | 管理員手動關閉指定桌號 Session（顧客頁下次輪詢顯示結束畫面） |
| GET | `/customer-order/` | 需要 | 查詢訂單列表（可篩選 `status`、`date`） |
| GET | `/customer-order/active` | 需要 | 廚房用：取得待處理 + 處理中訂單（先進先出） |
| GET | `/customer-order/stats` | 需要 | 今日各狀態訂單數量與金額 |
| GET | `/customer-order/<oid>` | 需要 | 取得單筆訂單 |
| PUT | `/customer-order/<oid>/status` | operator+ | 更新訂單狀態（`pending→processing→completed\|cancelled`）；狀態變為 `completed` 或 `cancelled` 時自動關閉該桌 Session |
| GET | `/customer-order/tokens` | admin | 取得桌號 Token 清單、TTL 設定、上次刷新時間，以及各桌目前 Session 活躍狀態（`sessions` 欄位） |
| POST | `/customer-order/tokens/refresh` | admin | 立即刷新所有桌號 Token（可同時更新 TTL） |
| PUT | `/customer-order/tokens/tables` | admin | 新增 / 更新桌號清單，保留現有 Token；`enabled` 欄位可啟停個別桌號 |

**POST `/customer-order/` — 建立訂單（QR 掃碼模式）**：

```bash
curl -X POST http://127.0.0.1/customer-order/ \
  -H "Content-Type: application/json" \
  -d '{
    "session_token": "<table_session_token>",
    "items": [
      {
        "item_id": "<item_id>",
        "item_name": "珍珠奶茶",
        "qty": 2,
        "price": 55,
        "customizations": [
          {"group_id": "<gid>", "group_name": "甜度", "choice_id": "<cid>", "choice_name": "七分", "extra_price": 0}
        ]
      }
    ],
    "total": 110,
    "remark": "少冰",
    "menu_id": "<mid>"
  }'
# → {"success": true, "order_id": "...", "order_no": "20260530-0001"}
```

> `session_token` 由 `GET /customer-order/menu?t=TOKEN` 回傳，存於 `localStorage`。Session 無效（過期 / 已關閉）時回傳 401，顧客需重新掃碼。

**訂單狀態流程**：`pending（待處理）→ processing（處理中）→ completed（已完成）| cancelled（已取消）`

> 訂單狀態變為 `completed` 或 `cancelled` 時，系統自動關閉對應桌號的 TableSession，顧客頁下次輪詢 `/my-orders` 得到 `closed: true`，顯示「感謝光臨」畫面（此行為待釐清，見 `docs/POS_STANDALONE_PLAN.md` Q12）。

---

### 使用者管理 `/user`

| 方法 | 路徑 | 角色 | 說明 |
|---|---|---|---|
| GET | `/user/` | admin | 列出使用者 |
| POST | `/user/` | admin | 新增使用者 |
| PUT | `/user/<id>` | admin | 更新密碼或角色 |
| DELETE | `/user/<id>` | admin | 刪除使用者（系統預設 admin 不可刪） |

**使用者模板（page_permissions）**：admin 可為每位非 admin 使用者指定「頁面顯示模板」，控制側邊欄可見的功能頁面。模板設定存於 `users` collection 的 `page_permissions` 陣列，可包含任意頁面鍵（如 `pos-sales`、`pos-report`、`menus`、`settings` 等）。

---

## 業務流程說明

### POS 收銀流程

```
1. 開啟 /pos/（觸控友善 PWA，建議橫向使用）
2. 登入（JWT 存至 localStorage，重整不需重登）
3. 自動帶入登入帳號所屬店家的菜單（總部帳號可在上方切換店家；同店多份菜單時可切換）
4. 加入購物車（搜尋 / 選擇菜單品項）
   ├─ 點擊品項 → 直接以預設客製化選項加入購物車（無需彈窗）
   ├─ 點擊購物車品項名稱 → 開啟客製化選項視窗編輯
   └─ 點擊購物車品項數量 → Numpad 計算機鍵盤輸入任意數量
5. 點擊「結帳」→ 選擇付款方式（現金 / 刷卡 / 混合）
      ↓ 建立 pos_orders 紀錄（含 store_id）
6. 顯示找零金額
7. 列印收據：尚未實作（出單機規劃見 `docs/TABLET_APP_PLAN.md`）
```

**退款**：後台「銷售記錄」→ 查看詳情 → 退款（operator+ 限定）  
退款只把銷售單狀態改為 refunded（POS 版沒有庫存可回補）。

**銷售記錄匯出 / 匯入**：後台「銷售記錄」右上角可匯出 CSV（依目前篩選條件），或匯入 CSV/JSON 歷史資料（僅 admin）。

### 銷售報表多期間切換

後台「銷售報表」支援四種統計粒度，直接點擊按鈕切換：

| 模式 | 選擇器 | 顯示內容 |
|---|---|---|
| 日 | 日期選擇器 | 當日摘要 + 個別訂單列表 + 付款方式分析 |
| 週 | 日期選擇器（取所在週） | 本週摘要 + 每日銷售明細 |
| 月 | 月份選擇器（YYYY-MM） | 本月摘要 + 每日銷售明細 |
| 年 | 年份下拉（近 5 年） | 全年摘要 + 每月銷售明細 |

### 操作紀錄管理

```
自動清除（懶觸發）：
  每次開啟「操作紀錄」頁面時 → 檢查系統設定的 log_retention_days
  若已設定且距上次清除 ≥ 24 小時 → 自動刪除超齡紀錄

手動操作（系統設定頁面）：
  ├─ 設定保留天數（0 = 不自動清除）
  ├─ 查看統計：總筆數 + 超齡筆數
  └─ 立即清除（按鈕 → confirm → 刪除超齡紀錄）

匯出 CSV：
  支援 username / action / 日期範圍 篩選，不受顯示筆數限制

匯入（admin）：
  支援 CSV 或 JSON 格式批次匯入歷史操作紀錄
```

### 外送訂單流程

```
A. 即時推播（Webhook，推薦）
   平台發送訂單 → POST /delivery/webhook/<platform>
       ↓ 驗 HMAC-SHA256 簽名
       ↓ 正規化訂單格式（含平台店家代號 → 自動歸屬分店 store_ref）
       ↓ 平台狀態轉為內部狀態，儲存／依合法轉移推進 delivery_orders
       ↓ （若該店有效設定啟用自動接單）回呼平台確認 API
       ↓ 進入「已接單」狀態（不論由本系統或平台端接單）→ 建立 POS 銷售紀錄
         （品名依下方「品項對應解析順序」換成菜單品名）
       ↓ 已接單後平台端取消 → 作廢銷售紀錄

B. 主動拉取（Polling，備用）
   POST /delivery/sync/<platform>
       ↓ 呼叫平台 API 取得訂單列表
       ↓ Upsert（相同 external_order_id 不重複建立）

C. 後台操作
   後台「外送訂單」→ 查看 → 確認接單 / 拒絕 / 更新進度
       ↓ 系統同步呼叫平台 API 更新訂單狀態
       ↓ 進入已接單狀態時建立 POS 銷售紀錄；已接單後取消則作廢，
         使用訂單所屬店家的有效設定（店家優先、空值回退全域）

品項對應解析順序（每個訂單品項）：
   1. external_id 對應（delivery_mappings）
      - 對應到菜單品項 → 銷售紀錄用菜單品名與 menu_item_id
   2. 名稱式對應（店家設定 item_mappings；為空且綁模板 → 用對應模板內容）
   3. 無對應 → 用平台品名記錄銷售（skipped_items 回報）

D. 菜單同步（含客製化選項群組）
   後台「平台設定」→「匯入菜單」
       ↓ 從平台拉回菜單品項
       ↓ 同步 option_groups（modifier_groups / topping_groups）
       ↓ 建立品項與選項群組的 applied_group_ids 連結
```

### POS 銷售單狀態

```
completed（已完成）
    ↓ refund（operator+）── 先原子 CAS 設為 refunding（防止並發重複退款）
refunding（退款處理中）── 中間鎖定態；退款失敗自動回滾至 completed
    ↓ 退款成功
refunded（已退款）   ← 終態
```

> **並發保護**：退款前以 `find_one_and_update` 原子操作將狀態從 `completed` 改為 `refunding`；若同時有第二筆退款請求，CAS 失敗即回傳 409，不會重複呼叫金流。退款過程發生例外時自動回滾狀態至 `completed`。

### 外送訂單狀態機

```
new（新訂單）
    ↓ confirm
confirmed（已確認）
    ↓ preparing
preparing（備餐中）
    ↓ ready
ready（待取餐）
    ↓ picked_up
picked_up（已取餐）
    ↓ delivered
delivered（已送達）  ← 終態

new / confirmed
    ↓ cancel
cancelled（已取消）  ← 終態
```

---

## 角色與權限

| 角色 | 說明 | 主要權限 |
|---|---|---|
| `admin` | 管理員 | 完整權限：使用者管理、店家管理、刪除資料、外送平台設定、系統設定、操作紀錄清除/匯入、銷售匯入 |
| `operator` | 操作員 | 菜單管理、QR 碼管理、POS 退款、訂單狀態更新 |
| `cashier` | 收銀員 | POS 結帳、查詢銷售紀錄、查詢外送訂單、匯出銷售 CSV |
| `viewer` | 唯讀 | 僅查詢，無法新增/修改/刪除任何資料 |

```python
from src.permissions import require_role

@require_role('admin')                       # 僅 admin
@require_role('admin', 'operator')           # admin 或 operator
@require_role('admin', 'operator', 'cashier')# admin、operator 或 cashier
```

**使用者頁面模板**：admin 可在「使用者管理」為非 admin 帳號設定頁面顯示模板，僅開放指定功能頁面的側邊欄連結，不影響 API 權限。

---

## 設定檔說明

### conf/config.ini

| 區塊 | 參數 | 說明 | 預設值 |
|---|---|---|---|
| `[LOG]` | `LOG_DISABLE` | 關閉 log（1=關閉） | `False` |
| | `LOG_PATH` | log 目錄 | `logs` |
| | `LOG_LEVEL` | 等級 DEBUG/INFO/WARNING/ERROR | `WARNING` |
| | `LOG_FILE_DISABLE` | 關閉寫入檔案 | `False` |
| `[SETTING]` | `ADMIN_TITLE` | 後台頁面標題 | `POS 收銀系統` |
| `[MONGO]` | `MONGO_URI` | MongoDB 連線 URI | `mongodb://localhost:27017` |
| | `MONGO_DB` | 資料庫名稱 | `wms` |
| `[GUNICORN]` | `WORKERS` | Worker 進程數（建議 2×CPU+1；記憶體不足時設 2） | `2` |
| | `THREADS` | 每個 Worker 的執行緒數（`worker_class=gthread`） | `2` |
| | `WORKER_CLASS` | Worker 類型：`gthread`（省記憶體）/ `gevent`（高並發） | `gthread` |
| | `TIMEOUT` | 請求逾時秒數（SSE 長連線建議 120 以上） | `120` |
| | `BIND` | 綁定位址（Docker 用 `0.0.0.0:5000`；主機部署用 `127.0.0.1:5000`） | `0.0.0.0:5000` |
| `[UBEREATS]` | `CLIENT_ID` | UberEats OAuth2 Client ID | _(空)_ |
| | `CLIENT_SECRET` | UberEats OAuth2 Client Secret | _(空)_ |
| | `STORE_ID` | UberEats 餐廳 Store ID | _(空)_ |
| | `WEBHOOK_SECRET` | Webhook HMAC 驗簽密鑰 | _(空)_ |
| `[FOODPANDA]` | `API_KEY` | foodpanda Vendor API Key | _(空)_ |
| | `VENDOR_CODE` | foodpanda Vendor Code | _(空)_ |
| | `BASE_URL` | foodpanda API Base URL | `https://tw.fd-api.com` |
| | `WEBHOOK_SECRET` | Webhook HMAC 驗簽密鑰 | _(空)_ |

> 外送平台 API 金鑰**僅填入 config.ini**，不存入資料庫，確保不外洩。

### conf/flask.json

```json
{ "SECRET_KEY": "" }
```

`SECRET_KEY` 留空時，`run.py` 啟動會自動產生並寫入，無需手動填寫。

---

## MongoDB Collections

| Collection | 說明 |
|---|---|
| `users` | 使用者帳號（bcrypt 加密密碼）+ `page_permissions` 頁面模板；`locked: true` 為系統保護帳號（`__guest__`）不可刪改 |
| `logs` | 所有操作紀錄（支援自動清除） |
| `system_settings` | 系統設定 key-value（POS 預設菜單、紀錄保留天數等） |
| `stores` | 店家（`總代理` 為總部） |
| `pos_orders` | POS 銷售單（含 embedded items、付款資訊、`store_id`、`source` 區分 pos/delivery/cust_order） |
| `menus` | POS 菜單（含 `categories`、`option_groups`、`items`，全 embedded） |
| `customer_orders` | 顧客點餐訂單（`table_no` / 帳號識別，含品項、客製化選項、狀態） |
| _(Redis)_ `table_session:{table_no}` | TableSession（桌號共享 Session Token，JSON 儲存；`table_session_tok:{token}` 提供反向查詢；`table_session_closed:{table_no}` 為關閉旗標，5 分鐘 TTL） |
| `delivery_orders` | 外送平台訂單（UberEats / foodpanda），含 `store_ref`（依平台店家代號自動歸屬分店） |
| `delivery_mappings` | 平台品項映射：目標為 `menu_id` + `menu_item_id`（菜單品項；只用於把平台品名換成菜單品名） |
| `delivery_settings` | 平台設定（全域一筆 + 每店家每平台一筆）：啟用、自動接單、`item_mappings`、`mapping_template_id`、平台店家代號 |
| `delivery_mapping_templates` | 名稱式品項對應模板（可跨店共用，`system_items` 為菜單品項） |
| `counters` | 原子流水號計數器（`customer_orders` 等使用；`find_one_and_update + $inc` 在多 Worker / 多進程下保證序號不重複） |

---

## 外送平台申請

### UberEats

1. 前往 [developer.uber.com](https://developer.uber.com) 建立應用程式
2. 申請 `eats.order`、`eats.store.menu.read`、`eats.store.menu.write` scope
3. 取得 `Client ID` 與 `Client Secret`
4. 取得餐廳 `Store ID`（在 Uber Eats Manager 後台）
5. 填入 `conf/config.ini` 的 `[UBEREATS]` 段落
6. 後台「平台設定」→ 複製 Webhook URL → 貼至 Uber Developer Dashboard

### foodpanda

1. 聯繫 foodpanda 商業夥伴（[vendor.foodpanda.tw](https://vendor.foodpanda.tw)）申請 Vendor API 存取
2. 取得 `API Key` 與 `Vendor Code`
3. 填入 `conf/config.ini` 的 `[FOODPANDA]` 段落
4. 後台「平台設定」→ 複製 Webhook URL → 提供給 foodpanda 技術支援

---

## 已知技術債與優化狀態

> 完整分析、規格與逐項驗證記錄見 [`docs/OPTIMIZATION_REPORT.md`](docs/OPTIMIZATION_REPORT.md)；接續未完成項目前建議先讀該檔，避免重複盤點或重工。已修復項目的細節見 [`docs/FIXES.md`](docs/FIXES.md)。

**已完成的大型項目**（僅列標題，細節見報告）：單元測試套件（POS 版 159 tests）、狀態常數化、POS Service 層拆分、SSE 一次性 ticket、PosView 拆分、pydantic 驗證層、MongoDB 交易一致性、可觀測性（request-id/結構化日誌/慢請求）、熱點快取、前端 JS→TS 全遷移、delivery 模組測試與 view 拆分＋菜單品項對應、`/apidocs` 存取控制與容器日誌上限、記憶體優化（gunicorn 少程序多執行緒、匯出改真串流、api 容器記憶體上限）。報告最初（2026-07-04）列出的 P0/P1/P2 問題清單已逐項修復，僅 SSE 改 Change Streams 與大列表虛擬滾動仍開放（見下表）。

**尚未處理**（依報告最新一輪盤點，未排程或依條件延後）：

| 項目 | 說明 |
|---|---|
| 無健康檢查端點 | 無 `/health`／`/healthz`；api/nginx/redis 服務的 `docker-compose.*.yml` 無 `healthcheck`（僅 mongo 有），服務未就緒時仍可能被路由進來 |
| nginx 安全 headers 不完整 | HSTS 已寫好但被註解掉；全站缺 X-Frame-Options / X-Content-Type-Options / Referrer-Policy |
| `logs/` 資料夾為死設定 | `LOG_PATH` 建立資料夾但從未被 FileHandler 寫入；gunicorn 已正確輸出至 stdout |
| `invoice`／`analytics` 模組零測試覆蓋 | `delivery` 已補測試（2026-07-17），`invoice`（ECPay 開立/作廢）與 `analytics`（儀表板統計）仍無對應測試；`invoice` 涉稅務合規，風險最高 |
| SSE 改 MongoDB Change Streams | 需 replica set；現行 2 秒輪詢已有去重與筆數上限，非急迫 |
| 大列表虛擬滾動 | 待單列表資料量 >1000 筆時再處理（PosSalesView / LogsView） |
| UI 待改善（U9–U13） | U1–U8 已於 2026-10-25 完成（分頁、時區、確認框、彈窗 Esc、深色模式等，見 `docs/FIXES.md`）；U9–U13 已於 Python-ERP_WMS 完成；剩手機實機確認，詳見 `docs/OPTIMIZATION_REPORT.md` 第六輪 |
| Backlog（未排程，依價值排序） | CI/CD（pytest + vue-tsc + build 自動化）、公開端點 rate limit、MongoDB 備份、nginx 靜態資源快取、E2E 測試（Playwright）、依賴弱點掃描（pip-audit/npm audit）、swagger docstring 抽 YAML |

---

## 注意事項

| 項目 | 說明 |
|---|---|
| `conf/flask.json` | 含 `SECRET_KEY`，**勿提交至版控**（已加入 .gitignore） |
| `conf/config.ini` | 含資料庫連線與外送平台 API 金鑰，**勿提交至版控** |
| nginx 設定 | `conf/nginx/conf.d/default.conf` 不納入版控；從 `*.default` 範本複製後修改 |
| 預設帳號 | `admin`，隨機密碼於首次啟動時印出一次，**登入後立即修改** |
| 銷售匯入 | 批次匯入歷史銷售記錄，僅寫入 `pos_orders` |
| 操作紀錄清除 | 自動清除為懶觸發（每次打開紀錄頁面時檢查），無需額外排程器；保留天數設為 0 則永不自動清除 |
| 不扣庫存 | POS 版沒有庫存：POS 結帳、掃碼點餐完成、外送接單都只寫 `pos_orders`；退款只改狀態，外送取消會作廢對應銷售 |
| Webhook 安全 | **必須**設定 `WEBHOOK_SECRET`，系統驗證 HMAC-SHA256 簽名；留空時系統**拒絕**所有 Webhook 請求並記錄 error log（不再略過驗簽） |
| debug 模式 | 預設開啟，正式部署請改用 `ProductionConfig` 並設定 `debug=False` |
| 正式部署 | Docker 部署預設使用 gunicorn（`CMD gunicorn -c gunicorn.py run:app`）；純主機部署亦同；參數統一在 `conf/config.ini [GUNICORN]` 設定 |
| POS PWA | `/pos` 支援「加入主畫面」（PWA），加入後可從手機桌面直接啟動並自動鎖定橫向 |
| MongoDB 索引 | `create_app()` 啟動時自動建立複合索引；索引建立失敗僅記錄 error log，不中斷啟動 |
| Redis | 用於登入速率限制；僅內網時無需設密碼；`swallow_errors=True` 確保 Redis 斷線時靜默放行，不影響正常登入 |
| `__guest__` 帳號 | 啟動時自動建立，`locked=True` 防止誤刪；為系統保留帳號，不提供正常登入能力 |
| TableSession | 顧客點餐 Session 存於 Redis（非 MongoDB）；桌號共享，同桌多支裝置使用同一 Token；結帳 / 取消後自動刪除並設置 5 分鐘關閉旗標 |
| QR 點餐域名隔離 | 點餐域名（`order.example.com`）的 nginx 設定在 API 層封鎖所有後台路由（403），掃碼顧客無從得知後台入口 |

---

## 專案結構

```
Other-POS/
├── run.py                              # 啟動入口（自動產生 SECRET_KEY、建立預設 admin）
├── gunicorn.py                         # Gunicorn 設定檔（讀取 conf/config.ini [GUNICORN]）
├── requirements.txt
├── docker-compose.yml.default          # 主檔（include 引入下列三個服務檔）
├── docker-compose.db.yml.default       # MongoDB + Redis
├── docker-compose.api.yml.default      # Flask app
├── docker-compose.nginx.yml.default    # nginx
├── .env.default
│
├── app/                                # Flask 應用程式（Blueprint 模組）
│   ├── __init__.py                     # 初始化、JWT / Swagger、藍圖註冊、速率限制
│   ├── extensions.py                   # Flask 擴充套件單例（Limiter）避免循環引用
│   ├── auth/view.py                    # POST /auth/login（10/min 速率限制）  GET /auth/me
│   ├── user/view.py                    # 使用者 CRUD（admin；locked 系統帳號受保護）
│   ├── log/view.py                     # 操作紀錄（查詢/匯出/匯入/清除）
│   ├── settings/view.py                # 系統設定 CRUD
│   ├── analytics/view.py               # 營業概況（儀表板）
│   ├── store/view.py                   # 店家 CRUD（建立店家時自動建一份菜單）
│   ├── invoice/                        # 綠界 ECPay 電子發票
│   ├── pos/view.py                     # POS 收銀（銷售、退款、CSV 匯出入、銷售報表）
│   ├── menu/view.py                    # 菜單管理（菜單/分類/品項/選項組 CRUD + JSON 匯出入）
│   ├── customer_order/
│   │   └── view.py                     # 公開：取得菜單 / 建立訂單；登入：查詢 / 狀態更新
│   ├── delivery/                       # 外送平台整合
│   │   ├── view.py                     # 相容入口（re-export blueprint）
│   │   ├── views/                      # 路由分檔：base / webhooks / orders / menu_sync / mappings / settings
│   │   └── adapters/
│   │       ├── ubereats.py             # UberEats Marketplace API client（含選項群組解析）
│   │       └── foodpanda.py            # foodpanda Vendor API client（含選項群組解析）
│   └── templates/docs/                 # /docs/ 使用手冊（沿用 WMS 版，含已移除的庫存章節，待改寫）
│
├── frontend/                           # Vue 3 + Vite SPA（後台、/pos、/order、/kitchen、/customer 都在這）
│
├── conf/
│   ├── config.py                       # Flask Config 類別
│   ├── config.ini.default              # 設定範本 ← 複製為 config.ini
│   ├── flask.json.default              # SECRET_KEY 範本 ← 複製為 flask.json
│   └── nginx/
│       ├── nginx.conf                  # nginx 主設定（worker、gzip、log 格式）
│       ├── certs/cloudflare/           # Cloudflare 憑證放置目錄（http 模式不需要）
│       ├── conf.d/                     # Docker nginx envsubst template（依 NGINX_MODE 選用）
│       │   ├── default.conf.http.template              # HTTP 模式
│       │   ├── default.conf.cloudflare.template        # Cloudflare Origin CA SSL 模式
│       │   └── default.conf.https-letsencrypt.template # Let's Encrypt SSL 模式
│       └── host/                       # 主機 nginx 設定範本（後台 + QR 點餐雙域名）
│           ├── http.conf               # 純 HTTP
│           ├── cloudflare.conf         # Cloudflare Origin CA SSL
│           └── https-letsencrypt.conf  # Let's Encrypt SSL
│
└── src/
    ├── __init__.py                     # 全域設定參數（含外送平台設定讀取）
    ├── mongo.py                        # MongoDB singleton
    ├── permissions.py                  # @require_role 裝飾器
    └── models/
        ├── user.py                     # 使用者（bcrypt）
        ├── log.py                      # 操作紀錄（含 bulk_insert / cleanup_old）
        ├── settings.py                 # 系統設定（key-value 儲存）
        ├── pos.py                      # PosOrder（POS 銷售單 + bulk_import）
        ├── menu.py                     # Menu（菜單/分類/品項/選項組，全 embedded）
        ├── customer_order.py           # CustomerOrder（顧客點餐訂單）
        ├── table_session.py            # TableSession（Redis 桌號共享 Session，結帳 / 取消時自動關閉）
        ├── user_template.py            # UserTemplate（頁面權限模板）
        ├── store.py / store_role.py    # 店家、店家角色
        ├── invoice.py                  # 電子發票紀錄
        └── delivery.py                 # DeliveryOrder、DeliveryMapping、DeliverySettings、DeliveryMappingTemplate
```
