"""
菜單 Model
Collection: menus
每份菜單包含：
  categories — embedded 分類陣列（{_id, name, sort_order, status}）
  items      — embedded 品項陣列（{_id, name, price, category, applied_group_ids, …}）
[POS] 已移除 WMS 版的庫存連結（consume_inventory、linked_products）；舊資料若帶這兩個欄位會被忽略。
品項的 category 欄位儲存分類名稱字串，與 categories[].name 對應。
"""
from datetime import datetime
from bson import ObjectId
from src.mongo import get_db
import re
import uuid

_COLOR_RE = re.compile(r'^#[0-9a-fA-F]{6}$')


def _clean_color(v) -> str:
    """[P4][P6] 顏色只接受 #RRGGBB，其他（含空值）一律存空字串＝不設定"""
    v = (v or '').strip() if isinstance(v, str) else ''
    return v.lower() if _COLOR_RE.match(v) else ''


def _new_item_id() -> str:
    """品項使用 UUID 字串作為 _id（embedded doc 不需 ObjectId）"""
    return str(uuid.uuid4())


def _parse_customizations(raw: list) -> list:
    """
    將前端傳入的客製化選項陣列轉換為 DB 儲存格式。
    每組：{_id, name, type('single'|'multiple'), required, choices[{_id,name,extra_price,is_default}]}
    """
    result = []
    for grp in (raw or []):
        name = (grp.get('name') or '').strip()
        if not name:
            continue
        is_multiple = grp.get('type') == 'multiple'
        choices = []
        for ch in (grp.get('choices') or []):
            ch_name = (ch.get('name') or '').strip()
            if not ch_name:
                continue
            choices.append({
                '_id':         ch.get('_id') or _new_item_id(),
                'name':        ch_name,
                'extra_price': max(0.0, float(ch.get('extra_price') or 0)),
                'is_default':  bool(ch.get('is_default', False)),
            })
        # 單選組：若多個選項都標記為預設，只保留第一個
        if not is_multiple:
            found = False
            for ch in choices:
                if ch['is_default']:
                    if found:
                        ch['is_default'] = False
                    else:
                        found = True
        result.append({
            '_id':      grp.get('_id') or _new_item_id(),
            'name':     name,
            'type':     'multiple' if is_multiple else 'single',
            'required': bool(grp.get('required', True)),
            'choices':  choices,
        })
    return result


def _fmt_menu(doc) -> dict:
    if doc is None:
        return None
    d = {k: v for k, v in doc.items() if k != '_id'}
    d['_id'] = str(doc['_id'])
    if d.get('store_id'):
        d['store_id'] = str(d['store_id'])
    for key in ('created_at', 'updated_at'):
        if key in d and d[key]:
            d[key] = d[key].isoformat() + 'Z'

    # 確保 option_groups 欄位存在（舊資料向下相容）
    if 'option_groups' not in d:
        d['option_groups'] = []
    # 建立 gid → group 查詢表，供品項解析 applied_group_ids 用
    og_lookup = {og['_id']: og for og in d['option_groups']}

    # 格式化 items
    for item in d.get('items', []):
        # [POS] 自 WMS 遷移的舊資料：庫存連結欄位（含 ObjectId，無法序列化）不輸出
        for k in ('linked_products', 'consume_inventory', 'consume_qty', 'product_id', 'warehouse_id'):
            item.pop(k, None)
        # 確保 customizations 欄位永遠存在（舊資料向下相容）
        if 'customizations' not in item:
            item['customizations'] = []
        # 確保 applied_group_ids 欄位永遠存在
        if 'applied_group_ids' not in item:
            item['applied_group_ids'] = []
        # 解析 applied_group_ids → applied_groups（供前端 & POS 直接使用）
        # [P5] 依菜單選項組的排列順序（可在管理頁上下移），不依品項勾選的先後
        applied = set(item['applied_group_ids'])
        item['applied_groups'] = [og for og in d['option_groups'] if og['_id'] in applied]
    return d


class Menu:
    COLLECTION = 'menus'

    @classmethod
    def _col(cls):
        return get_db()[cls.COLLECTION]

    # ── 查詢 ──────────────────────────────────────
    @classmethod
    def find_all(cls, status: int = None, store_filter: dict = None) -> list:
        q = dict(store_filter or {})
        if status is not None:
            q['status'] = status
        docs = cls._col().find(q).sort('sort_order', 1)
        return [_fmt_menu(d) for d in docs]

    @classmethod
    def find_by_id(cls, mid: str, store_filter: dict = None) -> dict:
        try:
            q = {'_id': ObjectId(mid)}
            if store_filter:
                q.update(store_filter)
            return _fmt_menu(cls._col().find_one(q))
        except Exception:
            return None

    # ── 菜單 CRUD ─────────────────────────────────
    @classmethod
    def create(cls, name: str, description: str = '',
               sort_order: int = 0, store_id: str = None) -> str:
        from bson import ObjectId as _ObjId
        now = datetime.utcnow()
        doc = {
            'name':          name,
            'description':   description,
            'status':        1,
            'sort_order':    sort_order,
            'categories':    [],
            'items':         [],
            'option_groups': [],
            'created_at':    now,
            'updated_at':    now,
        }
        if store_id:
            doc['store_id'] = _ObjId(store_id)
        return str(cls._col().insert_one(doc).inserted_id)

    @classmethod
    def update(cls, mid: str, **kwargs) -> bool:
        fields = {'updated_at': datetime.utcnow()}
        for k in ('name', 'description', 'sort_order'):
            if k in kwargs:
                fields[k] = kwargs[k]
        if 'status' in kwargs:
            fields['status'] = int(kwargs['status'])
        r = cls._col().update_one({'_id': ObjectId(mid)}, {'$set': fields})
        return r.matched_count > 0

    @classmethod
    def delete(cls, mid: str) -> bool:
        r = cls._col().delete_one({'_id': ObjectId(mid)})
        return r.deleted_count > 0

    # ── 品項 CRUD（embedded） ─────────────────────
    @classmethod
    def add_item(cls, mid: str, data: dict) -> dict:
        """
        新增品項，回傳完整品項 dict。
        data 欄位：
          name, price, category, applied_group_ids, sort_order, description, status
        """
        raw_gids = data.get('applied_group_ids') or []
        item = {
            '_id':               _new_item_id(),
            'name':              data.get('name', '').strip(),
            'description':       data.get('description', ''),
            'price':             float(data.get('price', 0)),
            'category':          data.get('category', '').strip(),
            'customizations':    _parse_customizations(data.get('customizations', [])),
            'applied_group_ids': [str(g) for g in raw_gids],
            'sort_order':        int(data.get('sort_order', 0)),
            'status':            int(data.get('status', 1)),
            'color':             _clean_color(data.get('color')),   # [P4] POS 品項格子顏色
        }
        cls._col().update_one(
            {'_id': ObjectId(mid)},
            {'$push': {'items': item},
             '$set':  {'updated_at': datetime.utcnow()}},
        )
        return item

    @classmethod
    def update_item(cls, mid: str, item_id: str, data: dict) -> bool:
        set_fields = {'updated_at': datetime.utcnow()}
        for k in ('name', 'description', 'category'):
            if k in data:
                set_fields[f'items.$[el].{k}'] = data[k]
        if 'price' in data:
            set_fields['items.$[el].price'] = float(data['price'])
        if 'sort_order' in data:
            set_fields['items.$[el].sort_order'] = int(data['sort_order'])
        if 'status' in data:
            set_fields['items.$[el].status'] = int(data['status'])
        if 'color' in data:
            set_fields['items.$[el].color'] = _clean_color(data['color'])   # [P4]
        if 'customizations' in data:
            set_fields['items.$[el].customizations'] = \
                _parse_customizations(data['customizations'])
        if 'applied_group_ids' in data:
            set_fields['items.$[el].applied_group_ids'] = \
                [str(g) for g in (data['applied_group_ids'] or [])]

        r = cls._col().update_one(
            {'_id': ObjectId(mid)},
            {'$set': set_fields},
            array_filters=[{'el._id': item_id}],
        )
        return r.matched_count > 0

    @classmethod
    def delete_item(cls, mid: str, item_id: str) -> bool:
        r = cls._col().update_one(
            {'_id': ObjectId(mid)},
            {'$pull': {'items': {'_id': item_id}},
             '$set':  {'updated_at': datetime.utcnow()}},
        )
        return r.matched_count > 0

    # ── 取得單一品項 ──────────────────────────────
    @classmethod
    def find_item(cls, mid: str, item_id: str) -> dict:
        """
        取得單一菜單品項（含 applied_groups 完整格式化），
        找不到回傳 None。mid 為 None 時跨菜單以 item_id 搜尋（品項 _id 為
        UUID，全域唯一）。不用位置投影（$）以維持 mongomock 相容。
        """
        try:
            if mid:
                doc = cls._col().find_one(
                    {'_id': ObjectId(mid), 'items._id': str(item_id)})
            else:
                doc = cls._col().find_one({'items._id': str(item_id)})
            menu = _fmt_menu(doc)
            if not menu:
                return None
            for item in menu.get('items', []):
                if str(item.get('_id')) == str(item_id):
                    item['menu_id'] = menu['_id']
                    return item
            return None
        except Exception:
            return None

    # ── 分類 CRUD（embedded） ──────────────────────
    @classmethod
    def add_category(cls, mid: str, data: dict) -> dict:
        """
        新增分類，回傳完整分類 dict。
        data 欄位：name（必填）、sort_order、status
        """
        cat = {
            '_id':        _new_item_id(),
            'name':       data.get('name', '').strip(),
            'sort_order': int(data.get('sort_order', 0)),
            'status':     int(data.get('status', 1)),
        }
        cls._col().update_one(
            {'_id': ObjectId(mid)},
            {'$push': {'categories': cat},
             '$set':  {'updated_at': datetime.utcnow()}},
        )
        return cat

    @classmethod
    def update_category(cls, mid: str, cat_id: str, data: dict) -> bool:
        set_fields = {'updated_at': datetime.utcnow()}
        old_name = None
        if 'name' in data:
            doc = cls._col().find_one(
                {'_id': ObjectId(mid), 'categories._id': cat_id},
                {'categories.$': 1},
            )
            if doc and doc.get('categories'):
                old_name = doc['categories'][0].get('name', '')
            set_fields['categories.$[c].name'] = data['name']
        if 'sort_order' in data:
            set_fields['categories.$[c].sort_order'] = int(data['sort_order'])
        if 'status' in data:
            set_fields['categories.$[c].status'] = int(data['status'])
        # 先更新 categories，再同步品項 category 字串，確保兩者一致
        r = cls._col().update_one(
            {'_id': ObjectId(mid)},
            {'$set': set_fields},
            array_filters=[{'c._id': cat_id}],
        )
        if r.matched_count > 0 and old_name is not None and old_name != data.get('name'):
            cls._col().update_one(
                {'_id': ObjectId(mid)},
                {'$set': {'items.$[i].category': data['name']}},
                array_filters=[{'i.category': old_name}],
            )
        return r.matched_count > 0

    @classmethod
    def delete_category(cls, mid: str, cat_id: str) -> bool:
        r = cls._col().update_one(
            {'_id': ObjectId(mid)},
            {'$pull': {'categories': {'_id': cat_id}},
             '$set':  {'updated_at': datetime.utcnow()}},
        )
        return r.matched_count > 0

    # ── 選項組 CRUD（embedded option_groups） ──────
    @classmethod
    def add_option_group(cls, mid: str, data: dict) -> dict:
        """
        新增選項組，回傳完整 dict。
        data 欄位：
          name（必填）、type('single'|'multiple')、required、
          choices[{name, extra_price, is_default}]
        """
        og = {
            '_id':      _new_item_id(),
            'name':     (data.get('name') or '').strip(),
            'type':     'multiple' if data.get('type') == 'multiple' else 'single',
            'required': bool(data.get('required', True)),
            'color':    _clean_color(data.get('color')),   # [P6] 客製化選項組顏色
            'choices':  [],
        }
        for ch in (data.get('choices') or []):
            ch_name = (ch.get('name') or '').strip()
            if not ch_name:
                continue
            og['choices'].append({
                '_id':         ch.get('_id') or _new_item_id(),
                'name':        ch_name,
                'extra_price': max(0.0, float(ch.get('extra_price') or 0)),
                'is_default':  bool(ch.get('is_default', False)),
            })
        # 單選組：只保留第一個 is_default
        if og['type'] == 'single':
            found = False
            for ch in og['choices']:
                if ch['is_default']:
                    if found:
                        ch['is_default'] = False
                    else:
                        found = True
        cls._col().update_one(
            {'_id': ObjectId(mid)},
            {'$push': {'option_groups': og},
             '$set':  {'updated_at': datetime.utcnow()}},
        )
        return og

    @classmethod
    def update_option_group(cls, mid: str, gid: str, data: dict) -> bool:
        set_fields = {'updated_at': datetime.utcnow()}
        if 'name' in data:
            set_fields['option_groups.$[g].name'] = (data['name'] or '').strip()
        if 'type' in data:
            set_fields['option_groups.$[g].type'] = \
                'multiple' if data['type'] == 'multiple' else 'single'
        if 'required' in data:
            set_fields['option_groups.$[g].required'] = bool(data['required'])
        if 'color' in data:
            set_fields['option_groups.$[g].color'] = _clean_color(data['color'])   # [P6]
        if 'choices' in data:
            choices = []
            for ch in (data['choices'] or []):
                ch_name = (ch.get('name') or '').strip()
                if not ch_name:
                    continue
                choices.append({
                    '_id':         ch.get('_id') or _new_item_id(),
                    'name':        ch_name,
                    'extra_price': max(0.0, float(ch.get('extra_price') or 0)),
                    'is_default':  bool(ch.get('is_default', False)),
                })
            set_fields['option_groups.$[g].choices'] = choices
        r = cls._col().update_one(
            {'_id': ObjectId(mid)},
            {'$set': set_fields},
            array_filters=[{'g._id': gid}],
        )
        return r.matched_count > 0

    @classmethod
    def reorder_option_groups(cls, mid: str, ordered_ids: list) -> bool:
        """
        [P5] 依 ordered_ids 重排選項組（POS 與點餐頁的客製化視窗照此順序顯示）。
        ordered_ids 必須剛好是現有全部選項組 ID（不多不少），否則回 False。
        """
        doc = cls._col().find_one({'_id': ObjectId(mid)}, {'option_groups': 1})
        if not doc:
            return False
        groups = doc.get('option_groups') or []
        by_id = {g['_id']: g for g in groups}
        ids = [str(i) for i in ordered_ids or []]
        if len(ids) != len(groups) or set(ids) != set(by_id):
            return False
        cls._col().update_one(
            {'_id': ObjectId(mid)},
            {'$set': {'option_groups': [by_id[i] for i in ids], 'updated_at': datetime.utcnow()}},
        )
        return True

    @classmethod
    def delete_option_group(cls, mid: str, gid: str) -> bool:
        """刪除選項組，同時從所有品項的 applied_group_ids 中移除該 gid。"""
        r = cls._col().update_one(
            {'_id': ObjectId(mid)},
            {
                '$pull': {'option_groups': {'_id': gid}},
                '$set':  {'updated_at': datetime.utcnow()},
            },
        )
        # 清除品項中的參照
        cls._col().update_one(
            {'_id': ObjectId(mid)},
            {'$pull': {'items.$[].applied_group_ids': gid}},
        )
        return r.matched_count > 0
