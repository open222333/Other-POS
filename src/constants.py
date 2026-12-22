# [REFACTOR] 訂單狀態常數模組：集中管理散落於 app/、src/models/ 的狀態 magic string。
# 所有常數值維持原本的小寫字串（'pending' 等），API 回傳值與 DB 內容完全不變。
"""
訂單狀態常數

- CustomerOrderStatus  : 顧客點單（customer_orders）
- PosOrderStatus       : POS 銷售單（pos_orders）
- DeliveryOrderStatus  : 外送平台訂單（delivery_orders）
- InvoiceStatus        : 電子發票（invoices）
"""


class CustomerOrderStatus:
    """顧客點單狀態機：pending → processing → completed | cancelled

    [REFACTOR] VALID_TRANSITIONS 由 app/customer_order/view.py 的
    inline 狀態機驗證表遷移至此；LABELS 由 src/models/customer_order.py
    的 ORDER_STATUS_LABEL 遷移至此（原處保留別名，行為不變）。
    """
    PENDING    = 'pending'
    PROCESSING = 'processing'
    COMPLETED  = 'completed'
    CANCELLED  = 'cancelled'

    ALL = (PENDING, PROCESSING, COMPLETED, CANCELLED)

    # 廚房顯示用（find_active 的 $in 查詢條件）
    ACTIVE = (PENDING, PROCESSING)

    LABELS = {
        PENDING:    '待處理',
        PROCESSING: '處理中',
        COMPLETED:  '已完成',
        CANCELLED:  '已取消',
    }

    VALID_TRANSITIONS = {
        PENDING:    (PROCESSING, CANCELLED),
        PROCESSING: (COMPLETED, CANCELLED),
        COMPLETED:  (),
        CANCELLED:  (),
    }

    @classmethod
    def is_valid_transition(cls, from_status: str, to_status: str) -> bool:
        return to_status in cls.VALID_TRANSITIONS.get(from_status, ())


class PosOrderStatus:
    """POS 銷售單狀態：completed →（退款鎖定 refunding）→ refunded

    refunding 為退款期間的暫時鎖定狀態（防並發雙重退款），
    退款失敗會回復為 completed，故不定義嚴格的單向 transitions 表。

    第三方支付（LINE Pay／全支付）結帳流程：先建 pending 單（單號即第三方 orderId）→ 扣款
      成功 → completed；平台明確拒絕 → payment_failed；連線中斷等結果不明 → payment_error（需人工確認）
    退款時第三方已退款、但本系統記帳失敗 → refund_error（不回到 completed，可再按一次退款補記）
    """
    PENDING        = 'pending'
    COMPLETED      = 'completed'
    REFUNDING      = 'refunding'
    REFUNDED       = 'refunded'
    PAYMENT_FAILED = 'payment_failed'
    PAYMENT_ERROR  = 'payment_error'
    REFUND_ERROR   = 'refund_error'

    ALL = (PENDING, COMPLETED, REFUNDING, REFUNDED, PAYMENT_FAILED, PAYMENT_ERROR, REFUND_ERROR)

    # 可執行退款的狀態（refund 的 $in 查詢條件）
    REFUNDABLE = (COMPLETED, REFUNDING)

    # 歷史匯入允許的狀態（bulk_import 白名單）
    IMPORTABLE = (COMPLETED, REFUNDED)


class OrderType:
    """[P11] 銷售單訂單類型（POS 結帳前選擇；外送單自動為 delivery、掃碼點單自動為 dine_in）"""
    DINE_IN  = 'dine_in'
    TAKEOUT  = 'takeout'
    PHONE    = 'phone'
    DELIVERY = 'delivery'
    ONLINE   = 'online'

    ALL = (DINE_IN, TAKEOUT, PHONE, DELIVERY, ONLINE)
    LABELS = {DINE_IN: '內用', TAKEOUT: '外帶', PHONE: '電話訂餐', DELIVERY: '外送', ONLINE: '線上點餐'}


class DeliveryOrderStatus:
    """外送平台訂單狀態。

    [D1] 狀態只能往前推進（new → confirmed → preparing → ready → picked_up → delivered），
    可跳過中間狀態（平台推播常會略過），任何非終態皆可轉為 cancelled；不可倒退。
    平台原始狀態字串由各 adapter 的 STATUS_MAP 轉成本類別的內部狀態，見
    app/delivery/adapters/*.py。
    """
    NEW       = 'new'
    CONFIRMED = 'confirmed'
    PREPARING = 'preparing'
    READY     = 'ready'
    PICKED_UP = 'picked_up'
    DELIVERED = 'delivered'
    CANCELLED = 'cancelled'
    REFUNDED  = 'refunded'

    ALL = frozenset({NEW, CONFIRMED, PREPARING, READY,
                     PICKED_UP, DELIVERED, CANCELLED, REFUNDED})

    # 終態：進入後不可再轉移
    TERMINAL_STATES = frozenset({DELIVERED, CANCELLED})

    # [D2] 「店家已接單」的狀態：由非接單狀態進入這些狀態時建立銷售紀錄；
    # 由這些狀態轉為 cancelled 時作廢銷售紀錄
    ACCEPTED_STATES = frozenset({CONFIRMED, PREPARING, READY, PICKED_UP, DELIVERED})

    # 前進順序（數字越大越後面）；cancelled 另外處理
    _ORDER = {NEW: 0, CONFIRMED: 1, PREPARING: 2, READY: 3, PICKED_UP: 4, DELIVERED: 5}

    @classmethod
    def is_valid_transition(cls, from_status: str, to_status: str) -> bool:
        """
        合法轉移：
        - 終態（delivered / cancelled）不可再轉移
        - 任何非終態可轉 cancelled
        - 其餘只能往前（可跳過中間狀態），不可倒退
        - refunded 保留給既有資料，不作為轉移目標
        相同狀態視為冪等，由呼叫端另行處理（不在此回 True）。
        """
        if from_status in cls.TERMINAL_STATES or to_status not in cls.ALL:
            return False
        if to_status == cls.CANCELLED:
            return True
        if from_status not in cls._ORDER or to_status not in cls._ORDER:
            return False
        return cls._ORDER[to_status] > cls._ORDER[from_status]


class InvoiceStatus:
    """電子發票狀態：pending → issued → voided；開立失敗 → error"""
    PENDING = 'pending'
    ISSUED  = 'issued'
    VOIDED  = 'voided'
    ERROR   = 'error'

    ALL = (PENDING, ISSUED, VOIDED, ERROR)
