"""外送平台 adapter 共用：webhook 驗簽（兩個平台都是 HMAC-SHA256(secret, payload) 的 hex）"""
import hashlib
import hmac
import logging

logger = logging.getLogger(__name__)


class WebhookVerifierMixin:
    """子類別需有 self.webhook_secret，並設定 PLATFORM_LABEL、CONFIG_SECTION"""
    PLATFORM_LABEL = ''
    CONFIG_SECTION = ''

    def verify_webhook(self, payload_bytes: bytes, signature: str) -> bool:
        if not getattr(self, 'webhook_secret', ''):
            logger.error('%s webhook_secret 未設定，所有 webhook 請求將被拒絕（請在設定檔加入 [%s] WEBHOOK_SECRET）',
                         self.PLATFORM_LABEL, self.CONFIG_SECTION)
            return False
        expected = hmac.new(self.webhook_secret.encode(), payload_bytes, hashlib.sha256).hexdigest()
        return hmac.compare_digest(expected, signature or '')
