"""
付款 provider 統一介面（LINE Pay、全支付）。

PosService 結帳與退款只透過這裡操作第三方，新增付款方式（例如門市回饋 P7）時
只要在 _PROVIDERS 加一筆，不必再複製一段扣款／退款流程。

每個 provider：
  name                                  顯示名稱
  code_field(payment) -> str            從前端 payment 取出顧客付款碼
  charge(code, order_id, amount)        -> ChargeResult
  refund(txn_id, amount)                -> (ok: bool, message: str)
"""
from dataclasses import dataclass


@dataclass
class ChargeResult:
    ok: bool
    txn_id: str = ''
    message: str = ''
    code: str = ''


class _LinePay:
    type = 'linepay'
    name = 'LINE Pay'
    missing_code_msg = '請掃描顧客 LINE Pay 付款條碼'

    def __init__(self, client):
        self.client = client

    @staticmethod
    def code_field(payment: dict) -> str:
        return str(payment.get('linepay_key') or '').strip()

    def charge(self, code: str, order_id: str, amount: int) -> ChargeResult:
        r = self.client.charge(one_time_key=code, order_id=order_id, amount=amount)
        if r.get('returnCode') != '0000':
            return ChargeResult(False, message=r.get('returnMessage', 'LINE Pay 付款失敗'),
                                code=str(r.get('returnCode') or ''))
        return ChargeResult(True, txn_id=str((r.get('info') or {}).get('transactionId', '')))

    def refund(self, txn_id: str, amount: int):
        r = self.client.refund(txn_id, amount)
        return r.get('returnCode') == '0000', r.get('returnMessage', '退款失敗')


class _ZPay:
    type = 'zpay'
    name = '全支付'
    missing_code_msg = '請掃描顧客全支付付款條碼'

    def __init__(self, client):
        self.client = client

    @staticmethod
    def code_field(payment: dict) -> str:
        # 舊版頁面把全支付條碼放在 linepay_key，兩者都接受
        return str(payment.get('zpay_code') or payment.get('linepay_key') or '').strip()

    def charge(self, code: str, order_id: str, amount: int) -> ChargeResult:
        r = self.client.charge(qr_code=code, order_id=order_id, amount=amount)
        if r.get('returnCode') != '0000':
            return ChargeResult(False, message=r.get('returnMessage', '全支付付款失敗'),
                                code=str(r.get('returnCode') or ''))
        return ChargeResult(True, txn_id=str(r.get('transactionId', '')))

    def refund(self, txn_id: str, amount: int):
        r = self.client.refund(txn_id, amount)
        return r.get('returnCode') == '0000', r.get('returnMessage', '退款失敗')


PROVIDER_CLASSES = {'linepay': _LinePay, 'zpay': _ZPay}
THIRD_PARTY_TYPES = tuple(PROVIDER_CLASSES)


def get_provider(pay_type: str):
    """回傳 provider；非第三方付款回 None。金鑰未設定時 client 建立會丟 ValueError。"""
    # 延遲 import：讓測試可以 monkeypatch pos_service.get_linepay / get_zpay
    from src.services import pos_service
    if pay_type == 'linepay':
        return _LinePay(pos_service.get_linepay())
    if pay_type == 'zpay':
        return _ZPay(pos_service.get_zpay())
    return None
