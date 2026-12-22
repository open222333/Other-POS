# [REFACTOR] POS 結帳/退款業務邏輯自 app/pos/view.py 抽出至 Service 層。
#            view 僅保留 HTTP 相關（request 解析、jsonify）；本模組負責：
#            輸入驗證、第三方支付（LINE Pay / 全支付）扣款與退款、
#            訂單寫入（委派 PosOrder.create_sale / PosOrder.refund）與操作 Log。
# [POS] 自 Python-ERP_WMS 分出：拿掉庫存，結帳不再需要倉庫、不扣庫存。
"""
POS Service 層

介面（回傳 (payload_dict, http_status_code)，view 端 jsonify(payload), status 即可）：
  PosService.checkout(data, operator) : POST /pos/sale 結帳
  PosService.refund(sid, reason, operator) : POST /pos/sales/<sid>/refund 退款

注意：checkout / refund 需在 Flask request context 內呼叫
（store_id 解析依賴 JWT claims：get_jwt / get_current_store_id）。
"""
import logging
from datetime import datetime

from bson import ObjectId
from bson.errors import InvalidId
from flask_jwt_extended import get_jwt

from src.mongo import get_db
from src.models.pos import PosOrder
from src.models.log import Log
from src.permissions import get_current_store_id
from src.constants import PosOrderStatus, OrderType
from src.payment_providers.gateway import PROVIDER_CLASSES, get_provider
from pymongo.errors import DuplicateKeyError

logger = logging.getLogger(__name__)


# ── 第三方支付實例（依系統設定）────────────────────────────────
# [REFACTOR] 自 app/pos/view.py 原樣搬移（原 _get_linepay / _get_zpay）
def get_linepay():
    from src.payment_providers.linepay import LinePayCPM
    from src.models.settings import SystemSettings
    s = SystemSettings.get('linepay_settings') or {}
    channel_id     = s.get('channel_id', '').strip()
    channel_secret = s.get('channel_secret', '').strip()
    sandbox        = s.get('sandbox', True)
    if not channel_id or not channel_secret:
        raise ValueError('尚未設定 LINE Pay Channel ID / Secret，請先至付款設定填寫')
    return LinePayCPM(channel_id=channel_id, channel_secret=channel_secret, sandbox=sandbox)


def get_zpay():
    from src.payment_providers.zpay import ZPayCPM
    from src.models.settings import SystemSettings
    s = SystemSettings.get('zpay_settings') or {}
    merchant_id     = s.get('merchant_id', '').strip()
    merchant_secret = s.get('merchant_secret', '').strip()
    sandbox         = s.get('sandbox', True)
    if not merchant_id or not merchant_secret:
        raise ValueError('尚未設定全支付 Merchant ID / Secret，請先至付款設定填寫')
    return ZPayCPM(merchant_id=merchant_id, merchant_secret=merchant_secret, sandbox=sandbox)


class PosService:
    """POS 結帳 / 退款協調邏輯（原 app/pos/view.py 的 create_sale / refund_sale 本體）"""

    # ─────────────────────────────────────────────────────────
    #  結帳
    # ─────────────────────────────────────────────────────────
    @staticmethod
    def checkout(data: dict, operator: str):
        """
        建立 POS 銷售（結帳）。

        data     : request body dict（items / payment / discount / remark / store_id）
        operator : 收銀員帳號（JWT identity）
        回傳 (payload: dict, status_code: int)
        """
        items        = data.get('items', [])
        payment      = data.get('payment', {})
        try:
            discount = float(data.get('discount', 0))
        except (ValueError, TypeError):
            return {'success': False, 'message': '折扣格式錯誤'}, 400
        if discount < 0:
            return {'success': False, 'message': '折扣不得為負數'}, 400
        remark       = data.get('remark', '')

        if not items:
            return {'success': False, 'message': '購物車為空'}, 400
        # [POS] 每個品項需有名稱、數量（正整數）與單價（不可負）
        for it in items:
            if not isinstance(it, dict) or not str(it.get('product_name') or '').strip():
                return {'success': False, 'message': '品項資料不完整（缺少名稱）'}, 400
            try:
                it['quantity']   = int(it.get('quantity'))
                it['unit_price'] = float(it.get('unit_price'))
            except (TypeError, ValueError):
                return {'success': False, 'message': f"品項「{it.get('product_name')}」數量或單價格式錯誤"}, 400
            if it['quantity'] <= 0 or it['unit_price'] < 0:
                return {'success': False, 'message': f"品項「{it.get('product_name')}」數量需大於 0、單價不可為負"}, 400
        if not payment.get('type'):
            return {'success': False, 'message': '請選擇付款方式'}, 400
        # [P11] 訂單類型（選填，向下相容舊版前端；有帶就必須是合法值）
        order_type = (data.get('order_type') or '').strip() or None
        if order_type and order_type not in OrderType.ALL:
            return {'success': False, 'message': '訂單類型無效'}, 400

        # 折扣不可超過小計（否則應收為負數，營收報表會被扣減）；現金付款收現不可少於應收
        subtotal = round(sum(it['quantity'] * it['unit_price'] for it in items), 2)
        if discount > subtotal:
            return {'success': False, 'message': f'折扣（{discount:g}）不可大於小計（{subtotal:g}）'}, 400
        if payment.get('type') == 'cash':
            try:
                cash_amount = float(payment.get('cash_amount') or 0)
            except (TypeError, ValueError):
                return {'success': False, 'message': '收現金額格式錯誤'}, 400
            if cash_amount < round(subtotal - discount, 2):
                return {'success': False, 'message': '收現金額不足'}, 400

        pay_type = payment.get('type')
        provider_cls = PROVIDER_CLASSES.get(pay_type)
        pay_code = provider_cls.code_field(payment) if provider_cls else ''
        if provider_cls and not pay_code:
            return {'success': False, 'message': provider_cls.missing_code_msg}, 400

        # ── 冪等：同一個 client_request_id 只會建一筆（網路逾時重送、兩個分頁同時送出）──
        client_request_id = str(data.get('client_request_id') or '').strip()[:64] or None
        if client_request_id:
            dup = PosService._existing_for_request(client_request_id)
            if dup is not None:
                return dup

        # 優先使用前端明確指定的 store_id（多店家帳號依 POS 設定切換）
        request_store_id = (data.get('store_id') or '').strip()
        if request_store_id:
            jwt_claims    = get_jwt()
            jwt_store_ids = jwt_claims.get('store_ids', [])
            if jwt_claims.get('role') == 'super_admin' or not jwt_store_ids or request_store_id in jwt_store_ids:
                store_id = request_store_id
            else:
                store_id = get_current_store_id()
        else:
            store_id = get_current_store_id()
            if not store_id:
                from src.models.settings import SystemSettings
                store_id = SystemSettings.get('pos_default_store_id') or None

        # 第三方付款不在銷售單內保存顧客付款碼
        clean_payment = {k: v for k, v in payment.items() if k not in ('linepay_key', 'zpay_code')}
        try:
            result = PosOrder.create_sale(
                items=items, payment=clean_payment,
                discount=discount, cashier=operator, remark=remark,
                store_id=store_id, order_type=order_type,
                status=PosOrderStatus.PENDING if provider_cls else PosOrderStatus.COMPLETED,
                client_request_id=client_request_id,
            )
        except DuplicateKeyError:
            # 兩個請求同時通過上方檢查：以先寫入的那筆為準
            return PosService._existing_for_request(client_request_id) or (
                {'success': False, 'message': '結帳處理中，請稍候再查看銷售紀錄'}, 409)
        if not result['success']:
            return {'success': False, 'message': result['error']}, 400
        order = result['order']

        # ── LINE Pay／全支付：先建 pending 單，以單號作為第三方 orderId 扣款 ──
        # 原本先扣款再建單：建單失敗或程序中斷時顧客已被扣款卻沒有銷售單；
        # orderId 用「秒＋帳號前 4 碼」，同一秒重送會撞號
        if provider_cls:
            resp = PosService._charge_pending(order, pay_type, pay_code)
            if resp is not None:
                return resp

        Log.create(operator, 'POS 結帳',
                   f"order_no={order['order_no']} total={order['total_amount']}")
        return {'success': True, 'order': order}, 201

    @staticmethod
    def _existing_for_request(client_request_id: str):
        """已有同一冪等鍵的銷售單時回傳對應回應；沒有回 None"""
        existing = PosOrder.find_by_request_id(client_request_id)
        if not existing:
            return None
        if existing['status'] == PosOrderStatus.PENDING:
            return {'success': False, 'message': '這筆結帳仍在處理中，請稍候再查看銷售紀錄'}, 409
        return {'success': True, 'order': existing, 'duplicate': True}, 200

    @staticmethod
    def _charge_pending(order: dict, pay_type: str, pay_code: str):
        """對 pending 單扣款。成功回 None（呼叫端照常回 201），失敗回 (payload, status)"""
        sid = order['_id']
        amount = max(0, int(round(order['total_amount'], 0)))
        try:
            provider = get_provider(pay_type)
        except ValueError as ve:                       # 金鑰未設定：沒有扣款
            PosOrder.mark_payment_issue(sid, PosOrderStatus.PAYMENT_FAILED, str(ve))
            return {'success': False, 'message': str(ve)}, 400
        try:
            res = provider.charge(pay_code, order['order_no'], amount)
        except Exception as e:
            # 連線中斷、逾時：不知道平台端是否已扣款 → 標記需人工確認，不能當作失敗讓收銀員重刷
            logger.exception('%s charge failed order_no=%s', pay_type, order['order_no'])
            PosOrder.mark_payment_issue(sid, PosOrderStatus.PAYMENT_ERROR, f'{provider.name} 連線失敗：{e}')
            Log.create(order.get('cashier', ''), 'POS 付款結果不明',
                       f"order_no={order['order_no']} type={pay_type} error={e}")
            return {'success': False, 'order_no': order['order_no'],
                    'message': f'{provider.name} 連線失敗，付款結果不明（單號 {order["order_no"]}）。'
                               f'請先確認顧客是否已被扣款，再至銷售紀錄處理'}, 502
        if not res.ok:
            PosOrder.mark_payment_issue(sid, PosOrderStatus.PAYMENT_FAILED, res.message)
            payload = {'success': False, 'message': f'{provider.name}：{res.message}'}
            if res.code and pay_type == 'linepay':
                payload['lp_code'] = res.code
            return payload, 400
        try:
            paid = PosOrder.mark_paid(sid, res.txn_id)
        except Exception:
            logger.exception('mark_paid failed order_no=%s', order['order_no'])
            paid = False
        if not paid:
            # 已扣款但記帳失敗：自動退款，退不掉就標記人工處理
            try:
                ok, msg = provider.refund(res.txn_id, amount)
            except Exception as e:
                ok, msg = False, str(e)
            note = '已自動退款' if ok else f'自動退款失敗（{msg}），請人工處理'
            try:
                PosOrder.mark_payment_issue(sid, PosOrderStatus.PAYMENT_ERROR,
                                            f'扣款成功但記帳失敗，{note}（交易 {res.txn_id}）')
            except Exception:
                logger.exception('mark_payment_issue failed order_no=%s', order['order_no'])
            return {'success': False, 'message': f'記帳失敗，{note}（單號 {order["order_no"]}）'}, 500
        order['status'] = PosOrderStatus.COMPLETED
        order['provider_txn_id'] = res.txn_id
        return None

    # ─────────────────────────────────────────────────────────
    #  退款
    # ─────────────────────────────────────────────────────────
    @staticmethod
    def refund(sid: str, reason: str, operator: str, store_filter: dict = None):
        """
        退款：原子搶佔退款名額 → 第三方退款（失敗回復 completed）→
        PosOrder.refund 標記已退款 → Log。

        回傳 (payload: dict, status_code: int)
        """
        try:
            sid_oid = ObjectId(sid)
        except (InvalidId, TypeError):  # [OPT] 精確捕捉 ObjectId 轉換錯誤並記錄
            logger.warning('refund_sale: 無效的銷售單 ID %r', sid)
            return {'success': False, 'message': '無效的銷售單 ID'}, 400

        # [SEC] 多店家隔離：店家帳號只能退本店的單（他店一律 404，不透露是否存在），
        # 原本只用 _id，A 店帳號拿到 B 店銷售 ID 就能退款，還會實際呼叫第三方退款
        _orders_col = get_db()['pos_orders']
        scope = dict(store_filter or {})
        if scope and not _orders_col.find_one({'_id': sid_oid, **scope}, {'_id': 1}):
            return {'success': False, 'message': '銷售單不存在'}, 404

        # ── 原子搶佔退款名額（completed／refund_error → refunding），防止並發雙重退款 ──
        # refund_error：第三方已退款、本系統記帳失敗的單，再按一次只補記帳，不再呼叫第三方
        before = _orders_col.find_one_and_update(
            {'_id': sid_oid, 'status': {'$in': [PosOrderStatus.COMPLETED, PosOrderStatus.REFUND_ERROR]}, **scope},
            {'$set': {'status': PosOrderStatus.REFUNDING}},
            return_document=False,
        )
        if not before:
            return {'success': False, 'message': '銷售單不存在或已退款'}, 400
        order = before
        provider_done = before.get('status') == PosOrderStatus.REFUND_ERROR

        def _restore(status=PosOrderStatus.COMPLETED):
            _orders_col.update_one({'_id': sid_oid}, {'$set': {'status': status}})

        txn_id = order.get('provider_txn_id') or order.get('linepay_transaction_id') or ''
        provider_cls = PROVIDER_CLASSES.get(order.get('payment_type'))
        if provider_cls and txn_id and not provider_done:
            name = provider_cls.name
            try:
                provider = get_provider(order['payment_type'])
                ok, msg = provider.refund(txn_id, round(order['total_amount']))
            except ValueError as ve:
                _restore()
                return {'success': False, 'message': str(ve)}, 400
            except Exception as e:
                logger.exception('%s refund failed', order.get('payment_type'))
                _restore()
                return {'success': False, 'message': f'{name} 退款連線失敗：{e}'}, 500
            if not ok:
                _restore()
                return {'success': False, 'message': f'{name} 退款失敗：{msg}'}, 400
            provider_done = True

        # 第三方已退款之後記帳失敗：標 refund_error（不回 completed，否則帳上顯示未退款、還能再退一次）
        fail_status = PosOrderStatus.REFUND_ERROR if provider_done else PosOrderStatus.COMPLETED
        try:
            result = PosOrder.refund(sid, reason, operator=operator)
        except Exception as e:
            logger.exception('PosOrder.refund failed for sid=%s', sid)
            _restore(fail_status)
            return {'success': False, 'message': f'退款處理失敗：{e}'}, 500
        if not result['success']:
            _restore(fail_status)
            return {'success': False, 'message': result['error']}, 400
        Log.create(operator, 'POS 退款', f'sale_id={sid} reason={reason}')
        return {'success': True}, 200
