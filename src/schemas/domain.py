# [REFACTOR] 各領域寫入端點的 pydantic schema
#
# 設計原則：只驗「型別與結構」，欄位一律 Optional——
# 必填與業務規則仍由端點既有手寫檢查負責（保留原錯誤訊息），
# schema 攔截的是手寫檢查涵蓋不到的畸形輸入（錯誤型別、非數字、非法 ObjectId、巢狀結構錯誤）。
from typing import List, Optional, Union

from .base import BaseSchema, LooseObjectIdStr


# ── customer order（公開端點，最重要）──────────────────
class CustomerOrderItem(BaseSchema):
    item_name: Optional[str] = None
    qty: Optional[float] = None
    price: Optional[float] = None
    note: Optional[str] = None
    customizations: Optional[list] = None


class CustomerOrderCreate(BaseSchema):
    session_token: Optional[str] = None
    qr_token: Optional[str] = None
    table_no: Optional[Union[str, int]] = None
    items: Optional[List[CustomerOrderItem]] = None
    total: Optional[float] = None
    remark: Optional[str] = None
    menu_id: Optional[str] = None


# ── pos checkout（頂層結構）────────────────────────────
class PosPayment(BaseSchema):
    type: Optional[str] = None
    cash_amount: Optional[float] = None
    card_amount: Optional[float] = None


class PosCheckoutItem(BaseSchema):
    menu_item_id: Optional[str] = None
    product_name: Optional[str] = None   # 品項名稱（欄位名沿用 WMS 版）
    quantity: Optional[int] = None
    unit_price: Optional[float] = None
    qty: Optional[float] = None
    price: Optional[float] = None


class PosCheckout(BaseSchema):
    store_id: LooseObjectIdStr = None
    discount: Optional[float] = None
    items: Optional[List[PosCheckoutItem]] = None
    payment: Optional[PosPayment] = None
    client_request_id: Optional[str] = None   # 冪等鍵（前端每次結帳產生，重送時沿用）
