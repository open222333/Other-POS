"""
前後端各維護一份的代碼表要一致：訂單類型（id 與名稱）、角色等級、前端權限表的最低角色。
前端檔案以文字解析（不需要 Node），改一邊忘了改另一邊時這裡會失敗。
"""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
FE = ROOT / 'frontend' / 'src'


def test_order_types_match_backend():
    from src.constants import OrderType
    src = (FE / 'components' / 'pos' / 'types.ts').read_text(encoding='utf-8')
    fe = dict(re.findall(r"\{ id: '(\w+)',\s*label: '([^']+)'", src))
    assert fe == OrderType.LABELS
    assert set(fe) == set(OrderType.ALL)


def test_role_levels_match_backend():
    from src.permissions import ROLE_LEVELS
    src = (FE / 'config' / 'permissions.ts').read_text(encoding='utf-8')
    i = src.index('export const ROLE_LEVELS')
    block = src[i:src.index('}', i)]
    fe = {k: int(v) for k, v in re.findall(r'(\w+):\s*(\d+)', block)}
    assert fe == ROLE_LEVELS


def test_frontend_permissions_match_endpoints(app):
    """PERMISSIONS 每一項都要標註對應端點，且最低角色與後端 @require_role 相同"""
    from src.permissions import ROLE_LEVELS
    src = (FE / 'config' / 'permissions.ts').read_text(encoding='utf-8')
    block = src[src.index('PERMISSIONS = {'):src.index('} as const')]
    rows = re.findall(r"'([\w.]+)':\s*'(\w+)',\s*//\s*(GET|POST|PUT|DELETE|PATCH)\s+(\S+)", block)
    assert rows, '每個權限都要在註解寫出對應端點'
    for action, min_role, method, path in rows:
        rule_path = re.sub(r'<\w+>', '<sid>', path)
        rule = next(r for r in app.url_map.iter_rules()
                    if re.sub(r'<[^>]+>', '<sid>', r.rule) == rule_path and method in r.methods)
        view = app.view_functions[rule.endpoint]
        # require_role 的閉包裡記著 min_level
        levels = [c.cell_contents for f in _unwrap_chain(view) for c in (f.__closure__ or [])
                  if isinstance(c.cell_contents, int)]
        assert ROLE_LEVELS[min_role] in levels, f'{action}：後端 {path} 的最低角色不是 {min_role}'


def _unwrap_chain(fn):
    seen = []
    while fn is not None and fn not in seen:
        seen.append(fn)
        fn = getattr(fn, '__wrapped__', None)
    return seen
