"""
外送平台 Webhooks（不需 JWT）
- POST /delivery/webhook/ubereats
- POST /delivery/webhook/foodpanda

[D1][D2] 訂單寫入與狀態推進一律經 src/services/delivery_service：
平台狀態先由 adapter 轉成內部狀態；平台端取消會作廢銷售；
平台端已接單（不論是否由本系統接單）會建立銷售。
自動接單時依訂單 store_ref 取有效設定（店家優先、回退全域）。
"""
from dataclasses import dataclass
from typing import Callable

from flask import request, jsonify

from src.models.delivery import DeliveryOrder, DeliverySettings
from src.permissions import isolation  # 店家隔離標記
from src.constants import DeliveryOrderStatus
from src.services import delivery_service
from app.delivery.adapters.ubereats import UberEatsClient
from app.delivery.adapters.foodpanda import FoodpandaClient
from app.delivery.views.base import (
    app_delivery, logger, _get_ubereats_client, _get_foodpanda_client,
)


def _auto_confirm(platform: str, oid: str, accept_fn) -> None:
    """新單且店家設定自動接單：先呼叫平台接單 API，成功才在本系統轉為 confirmed。"""
    order = DeliveryOrder.find_by_id(oid)
    if not order or order['status'] != DeliveryOrderStatus.NEW:
        return
    settings = DeliverySettings.effective(platform, order.get('store_ref'))
    if not settings.get('auto_confirm'):
        return
    try:
        if accept_fn(order.get('external_order_id', '')):
            delivery_service.change_status(oid, DeliveryOrderStatus.CONFIRMED, 'system')
    except Exception as e:
        logger.error('%s 自動接單失敗 order=%s：%s', platform, oid, e)


@dataclass(frozen=True)
class _WebhookSpec:
    platform:     str
    label:        str
    sig_header:   str
    event_key:    str
    events:       tuple          # 會寫入訂單的事件
    placed_event: str            # 新單事件（才觸發自動接單）
    get_client:   Callable
    order_of:     Callable       # body → 原始訂單 dict
    normalize:    Callable       # 原始訂單 → 標準格式
    accept:       str            # client 上的接單方法名稱


def _handle_webhook(spec: _WebhookSpec):
    """兩個平台共用的 webhook 流程：驗簽 → 正規化 → 寫入／推進狀態 → 新單自動接單"""
    payload = request.get_data()
    sig     = request.headers.get(spec.sig_header, '')

    client = spec.get_client()
    if not client:
        return jsonify({'success': False, 'message': f'{spec.label} 未設定'}), 503
    if not client.verify_webhook(payload, sig):
        return jsonify({'success': False, 'message': '簽名驗證失敗'}), 403

    try:
        body  = request.get_json(force=True) or {}
        event = body.get(spec.event_key, '')
        if event in spec.events:
            normalized = spec.normalize(spec.order_of(body))
            oid, is_new, _ = delivery_service.ingest_normalized(normalized)
            if is_new and event == spec.placed_event:
                _auto_confirm(spec.platform, oid, getattr(client, spec.accept))
    except Exception as e:
        logger.exception('%s webhook processing error: %s', spec.label, e)
        return jsonify({'success': False, 'message': 'internal error'}), 500

    return jsonify({'success': True}), 200


_UBEREATS = _WebhookSpec(
    platform='ubereats', label='UberEats', sig_header='X-Uber-Signature',
    event_key='event_type', events=('eats.order.placed', 'eats.order.updated'),
    placed_event='eats.order.placed', get_client=lambda: _get_ubereats_client(),
    order_of=lambda body: body.get('meta', {}).get('resource_href_data', body),
    normalize=UberEatsClient.normalize_order, accept='accept_order',
)
_FOODPANDA = _WebhookSpec(
    platform='foodpanda', label='foodpanda', sig_header='X-FP-Signature',
    event_key='event', events=('order.placed', 'order.status_updated'),
    placed_event='order.placed', get_client=lambda: _get_foodpanda_client(),
    order_of=lambda body: body.get('order', body),
    normalize=FoodpandaClient.normalize_order, accept='confirm_order',
)


@app_delivery.route('/webhook/ubereats', methods=['POST'])
@isolation('public', '平台 webhook，HMAC 驗簽；依平台店家代號歸屬分店')
def webhook_ubereats():
    """
    接收 UberEats 推播通知
    ---
    tags:
      - Delivery
    responses:
      200:
        description: 已接收
    """
    return _handle_webhook(_UBEREATS)


@app_delivery.route('/webhook/foodpanda', methods=['POST'])
@isolation('public', '平台 webhook，HMAC 驗簽；依平台店家代號歸屬分店')
def webhook_foodpanda():
    """
    接收 foodpanda 推播通知
    ---
    tags:
      - Delivery
    responses:
      200:
        description: 已接收
    """
    return _handle_webhook(_FOODPANDA)
