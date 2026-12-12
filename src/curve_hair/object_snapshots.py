"""对象快照：基于单个网格 / 曲线对象做版本快照。

设计（v0.67.0，替代旧的 Text 数据块方案）：

为什么要重做：
  旧方案把快照序列化到 Text 数据块里 —— 看不见、摸不着，插件代码写错就可能
  丢数据，多个快照之间也不好比较、不好签出。

新方案：**快照就是真实对象**。
  · 创建快照 = 把对象完整复制一份，放进专门的集合，规范命名
  · 快照对象完全锁定（隐藏 + 不可选），只能通过面板控制显隐
  · 切换显示即可直观对比不同版本
  · 数据是 Blender 原生对象，插件挂了也还在

结构：
  HC 头发
  ├─ HC_hair_front / ...              现有分组
  ├─ HC 轮廓
  └─ HC 快照                          快照父集合（本模块建）
       └─ HC_snap_<uid>               每个源对象一个
            ├─ HC_snap_<uid>_v001     快照对象
            ├─ HC_snap_<uid>_v002
            └─ <轮廓名>__snap_v001    轮廓副本（仅发型曲线需要）

关键设计决定：
  · 快照对象**不存 hc_uid** —— 只靠 `hc_snap_of` 关联源对象。
    避免复制时继承源的 uid 导致两者冲突。
  · 顶点组跟着 data 走（实测 data.copy() 自带顶点组），不需要额外序列化。
  · 发型曲线的快照会**复制一份轮廓**并把 C&T 改指向副本 —— 这样以后改原轮廓
    不会影响已存的快照（已实测验证：原轮廓放大 3 倍，快照宽度不变）。
  · 应用快照时轮廓用副本数据**覆盖原轮廓对象**（C&T 指针不动）。
    如果该轮廓被多条曲线共用，会连带影响其它曲线 —— 这是预期行为。
  · 版本号单调递增，删掉中间版本后不复用编号。
  · 快照对象完全排除在分组管理 / 视图模式 / 烘焙扫描之外。
"""

import time

import bpy

from . import hair_sets as HS
from . import marks as MK

SNAP_ROOT_NAME = 'HC 快照'          # 快照父集合
SNAP_COLL_PREFIX = 'HC_snap_'       # 每个源对象一个子集合
SNAP_OBJ_PREFIX = 'HC_snap_'        # 快照对象名前缀
SNAP_PROFILE_SUFFIX = '__snap_v'    # 轮廓副本命名后缀

# 快照对象上的自定义属性
SNAP_OF = 'hc_snap_of'                  # 源对象的 hc_uid
SNAP_VERSION = 'hc_snap_version'        # 版本号（int，单调递增）
SNAP_TIME = 'hc_snap_time'              # 创建时间字符串
SNAP_NOTE = 'hc_snap_note'              # 用户备注
SNAP_SOURCE_NAME = 'hc_snap_source_name'  # 源对象当时名字
SNAP_PROFILE = 'hc_snap_profile'        # 轮廓副本名（仅发型曲线）
SNAP_ORIG_PROFILE_UID = 'hc_snap_orig_profile_uid'  # 原轮廓的 uid（应用时定位用）
SNAP_IS_PROFILE_COPY = 'hc_snap_profile_copy'  # 标记：这是轮廓副本

SNAP_TYPE_TAG = 'hc_snap_type'          # 源对象的类型（curve/mesh/profile）
SNAP_LAST_VER = 'hc_snap_last_ver'      # 源对象 / 快照集合上：已分配过的最大版本号


# 复制对象时会从源对象继承的业务属性。快照 / 轮廓副本必须全部剥掉 ——
# 否则它们会被 hair_sets / 烘焙扫描当成正常对象（收纳时挪走、重新烘焙时覆写）。
# 注意：`hc_marks` 不在列表里，轮廓副本必须保留它，应用快照时要写回原轮廓。
_INHERITED_KEYS = (
    MK.CURVE_UID,               # hc_uid
    MK.BAKED_FROM,              # hc_baked_from
    MK.BAKED_FROM_NAME,         # hc_baked_from_name
    HS.TYPE_TAG,                # hc_type
    HS.GROUP_OF,                # hc_group_of
    HS.OBJ_HIDDEN,              # hc_obj_hidden
    HS.JUST_ADOPTED,            # hc_just_adopted
    'hc_profile',
    'hc_hair',
    'hc_haircurve',
)


def _strip_inherited(ob):
    """删除复制对象时从源对象继承来的业务属性（保留 hc_marks）。"""
    if ob is None:
        return
    try:
        keys = list(ob.keys())
    except Exception:
        keys = list(_INHERITED_KEYS)
    for key in keys:
        if key not in _INHERITED_KEYS:
            continue
        try:
            del ob[key]
        except Exception:
            pass


# ---------------------------------------------------------------- 判定

def is_snapshot(ob):
    """是不是快照对象（含轮廓副本）。"""
    if ob is None:
        return False
    try:
        return bool(ob.get(SNAP_OF)) or bool(ob.get(SNAP_IS_PROFILE_COPY))
    except Exception:
        return False


def is_profile_copy(ob):
    try:
        return bool(ob.get(SNAP_IS_PROFILE_COPY))
    except Exception:
        return False


def snap_uid_of(ob):
    """快照对象关联的源对象 uid。"""
    if ob is None:
        return ''
    try:
        return ob.get(SNAP_OF) or ''
    except Exception:
        return ''


# ---------------------------------------------------------------- 集合

def snap_root(create=True):
    """快照父集合「HC 快照」（挂在根集合 HC 头发 下）。

    优先按自定义属性 `hc_snap_root` 查找 —— 集合真名可能被 Blender 截断
    到 63 字节，不能拿名字当唯一键。
    """
    for c in bpy.data.collections:
        try:
            if c.get('hc_snap_root'):
                return c
        except Exception:
            pass
    # 兼容旧文件：集合存在但还没打标记时补上
    col = bpy.data.collections.get(SNAP_ROOT_NAME)
    if col is not None:
        try:
            col['hc_snap_root'] = True
        except Exception:
            pass
        return col
    if not create:
        return None
    root = HS.root_collection(create=True)
    if root is None:
        return None
    col = bpy.data.collections.new(SNAP_ROOT_NAME)
    root.children.link(col)
    col['hc_snap_root'] = True
    return col


def snap_collection(uid, create=True):
    """某个源对象的快照集合 HC_snap_<uid>。

    优先按 `hc_snap_of` 属性查找。用户 uid 常带中文，`HC_snap_<uid>` 超过
    63 字节时 Blender 会把集合名截断，`bpy.data.collections.get(全名)` 永远
    查不到 —— 以前每次创建都会多出一个重复集合。
    """
    if not uid:
        return None
    for c in bpy.data.collections:
        try:
            if c.get(SNAP_OF) == uid:
                return c
        except Exception:
            pass
    name = SNAP_COLL_PREFIX + _safe_name(uid)
    col = bpy.data.collections.get(name)
    if col is not None:
        # 兼容旧文件：名字对得上但还没写 SNAP_OF
        try:
            if not col.get(HS.GROUP_TAG) and not col.get('hc_root'):
                col[SNAP_OF] = uid
                return col
        except Exception:
            pass
    if not create:
        return None
    parent = snap_root(create=True)
    if parent is None:
        return None
    col = bpy.data.collections.new(name)
    parent.children.link(col)
    col[SNAP_OF] = uid
    return col


def _safe_name(s):
    """把 uid 转成可用作名字的字符串。

    uid 形如 `hair_001#1`，`#` 在 Blender 名字里合法（实测），
    但保留原样更可读，所以只去掉极少数会出问题的字符。
    """
    return str(s or '').replace('/', '_').replace('\\', '_')


# ---------------------------------------------------------------- 查询

def list_snapshots(ob):
    """某个源对象的所有快照对象，按版本号升序。"""
    if ob is None:
        return []
    uid = MK.curve_uid(ob)
    if not uid:
        return []
    out = []
    for o in bpy.data.objects:
        if o.type not in {'MESH', 'CURVE'}:
            continue
        if o.get(SNAP_OF) != uid:
            continue
        if o.get(SNAP_IS_PROFILE_COPY):
            continue
        out.append(o)
    out.sort(key=lambda o: int(o.get(SNAP_VERSION, 0)))
    return out


def next_version(uid, ob=None):
    """下一个版本号（单调递增，不复用）。

    光看现存快照的最大版本还不够：用户删掉 v002 后，现存最大可能是 v001，
    下一个就会复用 v002。所以在源对象和快照集合上记录 `hc_snap_last_ver`，
    取三者最大值 + 1。
    """
    if not uid:
        return 1
    mx = 0
    for o in bpy.data.objects:
        if o.get(SNAP_OF) == uid and not o.get(SNAP_IS_PROFILE_COPY):
            try:
                mx = max(mx, int(o.get(SNAP_VERSION, 0)))
            except Exception:
                pass
    col = snap_collection(uid, create=False)
    if col is not None:
        try:
            mx = max(mx, int(col.get(SNAP_LAST_VER, 0) or 0))
        except Exception:
            pass
    if ob is not None:
        try:
            mx = max(mx, int(ob.get(SNAP_LAST_VER, 0) or 0))
        except Exception:
            pass
    return mx + 1


def snapshot_profile_ob(snap):
    """快照对应的轮廓副本对象（仅发型曲线）；没有返回 None。

    先按名字找；轮廓副本被用户改名后，再按
    `(SNAP_IS_PROFILE_COPY, SNAP_OF == uid, SNAP_VERSION == ver)` 兜底，
    这样改名不会误判损坏，删除也不会漏删。
    """
    if snap is None:
        return None
    name = snap.get(SNAP_PROFILE)
    if name:
        ob = bpy.data.objects.get(name)
        if ob is not None:
            return ob
    uid = snap.get(SNAP_OF)
    ver = snap.get(SNAP_VERSION)
    if not uid or ver is None:
        return None
    try:
        want_ver = int(ver)
    except Exception:
        return None
    for o in bpy.data.objects:
        try:
            if not is_profile_copy(o):
                continue
            if o.get(SNAP_OF) != uid:
                continue
            if int(o.get(SNAP_VERSION, -1)) == want_ver:
                return o
        except Exception:
            pass
    return None


def snap_is_broken(snap):
    """快照是否已损坏（轮廓副本丢失导致 C&T 指向 None）。"""
    if snap is None or snap.type != 'CURVE':
        return False
    want_prof = snap.get(SNAP_PROFILE)
    if not want_prof:
        return False
    return snapshot_profile_ob(snap) is None


# ---------------------------------------------------------------- 创建

def _lock_snapshot(ob):
    """把对象设成「用户不可见、不可选」。"""
    ob.hide_viewport = True
    ob.hide_render = True
    ob.hide_select = True
    try:
        ob.lock_location = (True, True, True)
        ob.lock_rotation = (True, True, True)
        ob.lock_scale = (True, True, True)
    except Exception:
        pass
    try:
        ob.hide_set(True)
    except Exception:
        pass


def _copy_profile_for(uid, version, prof, col):
    """为发型曲线快照复制一份轮廓，返回副本对象。

    命名：<原轮廓名>__snap_v001（Blender 自动去重）
    """
    if prof is None:
        return None
    try:
        p = prof.copy()
        p.data = prof.data.copy()
        _strip_inherited(p)
        col.objects.link(p)
        base = prof.name
        p.name = f'{base}{SNAP_PROFILE_SUFFIX}{version:03d}'
        # 标记这是轮廓副本
        p[SNAP_IS_PROFILE_COPY] = True
        p[SNAP_OF] = uid
        p[SNAP_VERSION] = version
        _lock_snapshot(p)
        return p
    except Exception:
        return None


def _point_c2t_at(ob, prof):
    """把对象上【Curve to Tube】修改器的 Profile Object 指向 prof。

    只在 MK.c2t_modifier() 找到的 C&T 修改器上改，绝不盲改同对象上其它
    NODES 修改器的 'Socket_3'（那可能是用户的另一个节点组）。
    兼容官方资产不同版本的 Socket_3 / Socket_27。
    """
    if prof is None or ob is None:
        return
    mod = MK.c2t_modifier(ob)
    if mod is None or mod.type != 'NODES':
        return
    for ident in ('Socket_3', 'Socket_27'):
        try:
            mod.properties.inputs[ident]['value'] = prof
            continue
        except Exception:
            pass
        try:
            getattr(mod.properties.inputs, ident).value = prof
        except Exception:
            pass


def create_snapshot(ob, note=''):
    """给对象创建一份快照。返回快照对象，失败返回 None。

    支持：发型曲线 / 烘焙网格 / 轮廓曲线。
    发型曲线会额外复制它用的轮廓并把 C&T 改指向副本。
    """
    if ob is None or ob.type not in {'CURVE', 'MESH'}:
        return None
    if is_snapshot(ob):
        return None          # 不给快照再拍快照

    uid = MK.ensure_uid(ob)
    if not uid:
        return None

    col = snap_collection(uid, create=True)
    if col is None:
        return None

    ver = next_version(uid, ob)

    # ---- 复制对象本体
    try:
        # 编辑模式下 data 里还是旧几何，必须先把编辑结果写回对象数据
        if getattr(ob, 'mode', 'OBJECT') == 'EDIT':
            try:
                ob.update_from_editmode()
            except Exception:
                pass
        snap = ob.copy()
        snap.data = ob.data.copy() if ob.data is not None else None
    except Exception:
        return None
    col.objects.link(snap)

    # ---- 快照对象【不存任何源业务属性】（hc_uid / hc_baked_from / hc_type ...）
    _strip_inherited(snap)

    base = ob.name
    snap.name = f'{SNAP_OBJ_PREFIX}{_safe_name(uid)}_v{ver:03d}'

    # ---- 元数据
    try:
        snap[SNAP_OF] = uid
        snap[SNAP_VERSION] = ver
        snap[SNAP_TIME] = time.strftime('%Y-%m-%d %H:%M:%S')
        snap[SNAP_NOTE] = note or ''
        snap[SNAP_SOURCE_NAME] = base
        snap[SNAP_TYPE_TAG] = HS.object_type(ob) or ob.type.lower()
    except Exception:
        pass

    # ---- 版本号水位：删掉中间版本后也不复用
    try:
        col[SNAP_LAST_VER] = ver
    except Exception:
        pass
    try:
        ob[SNAP_LAST_VER] = ver
    except Exception:
        pass

    # ---- 发型曲线：复制轮廓 + 改 C&T / 倒角指向
    if ob.type == 'CURVE':
        prof, kind = MK.curve_profile(ob)
        if prof is not None and prof != ob:
            # 记录原轮廓的 uid —— 应用快照时按它定位，不依赖源对象当前的修改器
            # （用户可能删掉/换掉修改器，那时靠 curve_profile() 找不到原轮廓）
            try:
                snap[SNAP_ORIG_PROFILE_UID] = MK.ensure_uid(prof)
            except Exception:
                pass
            p_copy = _copy_profile_for(uid, ver, prof, col)
            if p_copy is not None:
                try:
                    snap[SNAP_PROFILE] = p_copy.name
                except Exception:
                    pass
                if kind == 'BEVEL':
                    # 原生倒角：只改 data.bevel_object，不动修改器
                    try:
                        if snap.data is not None:
                            snap.data.bevel_object = p_copy
                    except Exception:
                        pass
                else:
                    _point_c2t_at(snap, p_copy)

    _lock_snapshot(snap)
    return snap


# ---------------------------------------------------------------- 显隐

def _ensure_collection_visible(col):
    """确保集合没有被 hide_viewport / 大纲 exclude 挡住。"""
    if col is None:
        return
    try:
        col.hide_viewport = False
    except Exception:
        pass
    try:
        col.hide_render = False
    except Exception:
        pass
    try:
        vl = bpy.context.view_layer
    except Exception:
        return

    def find_lc(lc, target):
        if lc.collection == target:
            return lc
        for ch in lc.children:
            r = find_lc(ch, target)
            if r is not None:
                return r
        return None

    try:
        lc = find_lc(vl.layer_collection, col)
    except Exception:
        return
    if lc is None:
        return
    try:
        lc.exclude = False
    except Exception:
        pass
    try:
        lc.hide_viewport = False
    except Exception:
        pass
    try:
        vl.update()
    except Exception:
        pass


def show_snapshot(snap):
    """只显示这一个快照，隐藏同源对象的其它快照和源对象本身。

    v0.67.2：拒绝轮廓副本 —— 它和快照共享 SNAP_OF，但它不是「版本」，
    显示出来会变成一根孤立的轮廓曲线。
    """
    if snap is None:
        return False
    if is_profile_copy(snap):
        return False
    uid = snap_uid_of(snap)
    if not uid:
        return False
    # 先保证快照集合本身没被隐藏 / 排除，否则对象打开了也看不见
    _ensure_collection_visible(snap_root(create=False))
    _ensure_collection_visible(snap_collection(uid, create=False))
    # 隐藏同 uid 的所有快照
    for o in bpy.data.objects:
        if o.get(SNAP_OF) != uid:
            continue
        try:
            o.hide_viewport = True
            o.hide_set(True)
        except Exception:
            pass
    # 隐藏源对象
    src = _find_source(uid)
    if src is not None:
        try:
            src.hide_viewport = True
        except Exception:
            pass
    # 显示目标
    try:
        snap.hide_viewport = False
        snap.hide_set(False)
    except Exception:
        pass
    return True


def show_original(ob):
    """隐藏该对象的所有快照，恢复显示源对象。

    v0.68.0：受 hair_sets 管理的对象必须走 `sync_object_visibility()`，
    严格遵循 `desired_visible()` —— 不能强行点亮隐藏分组里的对象，也不能
    用 hide_set(False) 抹掉用户按 H 留下的临时隐藏。只有未纳管的普通
    对象才直接写 hide_viewport。
    """
    if ob is None:
        return False
    uid = MK.curve_uid(ob)
    if not uid:
        return False
    for o in bpy.data.objects:
        if o.get(SNAP_OF) != uid:
            continue
        try:
            o.hide_viewport = True
            o.hide_set(True)
        except Exception:
            pass

    managed = False
    try:
        managed = (HS.object_type(ob) is not None
                   or HS.group_of_object(ob) is not None)
    except Exception:
        managed = False
    if managed:
        try:
            HS.sync_object_visibility(ob)
        except Exception:
            try:
                ob.hide_viewport = False
            except Exception:
                pass
    else:
        try:
            ob.hide_viewport = False
        except Exception:
            pass
    return True


def hide_all_snapshots():
    """隐藏所有快照对象（回到只看原对象的状态）。"""
    n = 0
    for o in bpy.data.objects:
        if not is_snapshot(o):
            continue
        try:
            o.hide_viewport = True
            o.hide_set(True)
            n += 1
        except Exception:
            pass
    return n


def _find_by_uid(uid):
    """按 hc_uid 找对象（跳过快照/轮廓副本）。"""
    if not uid:
        return None
    for o in bpy.data.objects:
        if is_snapshot(o):
            continue
        if MK.curve_uid(o) == uid:
            return o
    return None


def _find_source(uid):
    """按 uid 找源对象（同 _find_by_uid，语义化别名）。"""
    return _find_by_uid(uid)


# ---------------------------------------------------------------- 应用

def _remove_data_block(data):
    """数据块的 users 归零后按类型删除，避免孤儿泄漏。"""
    if data is None:
        return
    try:
        if int(data.users) != 0:
            return
    except Exception:
        return
    try:
        if isinstance(data, bpy.types.Mesh):
            bpy.data.meshes.remove(data)
        elif isinstance(data, bpy.types.Curve):
            bpy.data.curves.remove(data)
    except Exception:
        pass


def _ensure_object_mode(target=None):
    """把当前模式安全切回 OBJECT（例如 target / 原轮廓正在编辑模式）。"""
    try:
        if bpy.context.mode == 'OBJECT':
            return True
    except Exception:
        return True
    try:
        bpy.ops.object.mode_set(mode='OBJECT')
        return True
    except Exception:
        pass
    try:
        if target is not None:
            bpy.context.view_layer.objects.active = target
        bpy.ops.object.mode_set(mode='OBJECT')
        return True
    except Exception:
        return False


def _copy_transform(src, dst):
    """恢复对象变换（位置 / 旋转 / 缩放）。"""
    for attr in ('location', 'rotation_mode', 'rotation_euler',
                 'rotation_quaternion', 'rotation_axis_angle', 'scale'):
        try:
            sv = getattr(src, attr)
        except Exception:
            continue
        try:
            setattr(dst, attr, sv)
            continue
        except Exception:
            pass
        try:
            dv = getattr(dst, attr)
            n = min(len(sv), len(dv))
            for i in range(n):
                dv[i] = sv[i]
        except Exception:
            pass


def _restore_material_slots(src, dst):
    """恢复 OBJECT 级材质槽（DATA 级材质跟着 data.copy() 走）。"""
    try:
        s_slots = list(src.material_slots)
        d_slots = list(dst.material_slots)
    except Exception:
        return
    for i, s_slot in enumerate(s_slots):
        if i >= len(d_slots):
            break
        try:
            if getattr(s_slot, 'link', 'DATA') != 'OBJECT':
                continue
        except Exception:
            continue
        d_slot = d_slots[i]
        try:
            d_slot.link = 'OBJECT'
        except Exception:
            pass
        try:
            d_slot.material = s_slot.material
        except Exception:
            pass


def _restore_vertex_groups(src, dst):
    """对齐目标对象的顶点组名字与顺序（权重按索引存储）。

    Blender 5.2 在 `dst.data = new_data` 时会按新数据里的 deform 权重自动
    重建同名顶点组。这里不再 clear（clear 会清掉刚换上的权重），只做名字对齐：
      · 名字完全一致 → 什么都不做
      · 多出来的组从末尾删掉
      · 名字不同 → 按索引改名；缺少的补建
    """
    try:
        desired = [vg.name for vg in src.vertex_groups]
    except Exception:
        return
    try:
        cur = [vg.name for vg in dst.vertex_groups]
    except Exception:
        cur = []
    if cur == desired:
        return
    # 先从末尾删掉多出来的组（不移动其它索引）
    while True:
        try:
            if len(dst.vertex_groups) <= len(desired):
                break
            dst.vertex_groups.remove(dst.vertex_groups[-1])
        except Exception:
            break
    for i, name in enumerate(desired):
        try:
            if i < len(dst.vertex_groups):
                if dst.vertex_groups[i].name != name:
                    dst.vertex_groups[i].name = name
            else:
                dst.vertex_groups.new(name=name)
        except Exception:
            pass


def apply_snapshot(snap, target):
    """把快照内容写回原对象。返回 (成功, 提示信息)。

    - 数据：target.data = snap.data.copy()（顶点组按快照顺序重建）
    - 修改器：清空后按快照重建
    - 轮廓（发型曲线）：用快照的轮廓副本数据【覆盖原轮廓对象】，
      C&T / 倒角指针改回原轮廓 —— 如果该轮廓被多条曲线共用，会连带影响
      它们（预期行为）
    """
    if snap is None or target is None:
        return False, '参数为空'
    if is_snapshot(target):
        return False, '不能把快照应用到快照对象上'
    if snap.data is None:
        return False, '快照没有数据'
    if snap.type != target.type:
        return False, f'类型不匹配：快照是 {snap.type}，原对象是 {target.type}'

    # ---- 轮廓副本丢失：立刻返回，绝不继续把原曲线 C&T 写坏成 None
    want_profile = snap.get(SNAP_PROFILE)
    p_copy = snapshot_profile_ob(snap)
    if want_profile and p_copy is None:
        return False, '快照的轮廓副本已丢失，无法应用'

    # 编辑模式下替换数据会出错，先安全切回 OBJECT
    _ensure_object_mode(target)

    # ---- 先把所有新数据准备好，再执行替换（任一步失败都不破坏原对象）
    try:
        new_data = snap.data.copy()
    except Exception as e:
        return False, f'复制快照数据失败：{e}'
    new_prof_data = None
    prof_marks = None
    if p_copy is not None:
        try:
            new_prof_data = p_copy.data.copy()
            prof_marks = MK.get_marks(p_copy)
        except Exception as e:
            return False, f'复制轮廓数据失败：{e}'

    # ---- 轮廓（先处理，避免曲线重建后引用失效）
    orig_prof = None
    if p_copy is not None:
        # v0.67.2：优先按【快照记录的原轮廓 uid】定位。
        # 不能只靠 MK.curve_profile(target) —— 用户可能删掉了修改器，
        # 或者把 C&T 指向了别的轮廓（那种情况下会误改新轮廓）。
        want_uid = snap.get(SNAP_ORIG_PROFILE_UID)
        if want_uid:
            orig_prof = _find_by_uid(want_uid)
        if orig_prof is None:
            orig_prof, _kind = MK.curve_profile(target)
        if orig_prof is None:
            return False, ('原对象的轮廓已不存在（快照记录的原轮廓 uid 找不到，'
                           '当前对象也没有轮廓）')
        if orig_prof == target:
            return False, '原对象的轮廓就是它自己，无法应用'
        try:
            # 用副本数据覆盖原轮廓的数据
            old_prof_data = orig_prof.data
            orig_prof.data = new_prof_data
            _remove_data_block(old_prof_data)
            # 轮廓点标记是对象级属性，不跟 data 走 —— 显式写回原轮廓
            if prof_marks is not None:
                MK.set_marks(orig_prof, prof_marks[0], prof_marks[1])
        except Exception as e:
            return False, f'覆盖轮廓失败：{e}'

    # ---- 数据
    #
    # 顶点组必须先清空、再换 data、最后重建：
    #   `vertex_groups.clear()` 会连带清掉当前 data 上的 deform 权重。
    #   若先换 data 再 clear，快照里的权重就全丢了。
    old_groups = []
    if snap.type == 'MESH':
        try:
            old_groups = [vg.name for vg in target.vertex_groups]
        except Exception:
            old_groups = []
    try:
        if snap.type == 'MESH':
            try:
                target.vertex_groups.clear()
            except Exception:
                pass
        old_data = target.data
        target.data = new_data
        _remove_data_block(old_data)
    except Exception as e:
        # 失败时尽量把原有顶点组名补回去（旧 data 上的权重还在）
        if snap.type == 'MESH':
            for name in old_groups:
                try:
                    target.vertex_groups.new(name=name)
                except Exception:
                    pass
        return False, f'写回数据失败：{e}'

    # ---- 顶点组：网格要按快照顺序重建（权重按索引存储）
    if snap.type == 'MESH':
        _restore_vertex_groups(snap, target)

    # ---- 修改器：清空后按快照重建
    try:
        for m in list(target.modifiers):
            target.modifiers.remove(m)
        for sm in snap.modifiers:
            try:
                nm = target.modifiers.new(sm.name, sm.type)
                _copy_modifier_settings(sm, nm)
            except Exception:
                pass
    except Exception as e:
        return False, f'重建修改器失败：{e}'

    # ---- 修正几何节点 / 倒角的轮廓引用（v0.67.1）
    #
    # 坑：快照的 C&T 指向【轮廓副本】，直接照搬设置会让原对象的 C&T 也指向
    # 副本 —— 那原对象就依赖快照集合了，删快照就断。
    # 这里把「指向快照轮廓副本」的引用改回「指向原对象的轮廓」。
    _repoint_profile_refs(target, p_copy, orig_prof)

    # ---- 对象变换 + OBJECT 级材质槽
    _copy_transform(snap, target)
    _restore_material_slots(snap, target)

    return True, '已应用'


def _repoint_profile_refs(target, snap_prof, orig_prof):
    """把 target 上指向 snap_prof 的几何节点对象输入 / 倒角，改回 orig_prof。"""
    if target is None or snap_prof is None or orig_prof is None:
        return
    if orig_prof == snap_prof:
        return
    # 原生倒角（Bevel 曲线）
    try:
        if target.data is not None and target.data.bevel_object == snap_prof:
            target.data.bevel_object = orig_prof
    except Exception:
        pass
    for m in target.modifiers:
        if m.type != 'NODES' or m.node_group is None:
            continue
        for item in m.node_group.interface.items_tree:
            if getattr(item, 'in_out', '') != 'INPUT':
                continue
            if getattr(item, 'socket_type', '') != 'NodeSocketObject':
                continue
            ident = item.identifier
            try:
                cur = m.properties.inputs[ident]['value']
            except Exception:
                continue
            if cur == snap_prof:
                try:
                    m.properties.inputs[ident]['value'] = orig_prof
                except Exception:
                    pass


_MOD_COMMON_ATTRS = (
    'show_viewport', 'show_render', 'show_in_editmode', 'show_on_cage',
)


def _copy_modifier_settings(src, dst):
    """把修改器设置从 src 复制到 dst。

    NODES：复制节点组 + 全部 INPUT socket（含 use_attribute / attribute_name）。
    其它：遍历 bl_rna.properties 通用复制 —— 覆盖 MIRROR / SUBSURF / ARRAY /
          BEVEL / SOLIDIFY / CURVE / WELD / DISPLACE / SMOOTH / SIMPLE_DEFORM /
          SHRINKWRAP 等所有修改器参数，不再依赖手写白名单。
    两类都复制 show_viewport / show_render / show_in_editmode / show_on_cage。
    """
    # 通用开关（NODES 也要）
    for attr in _MOD_COMMON_ATTRS:
        try:
            if hasattr(src, attr) and hasattr(dst, attr):
                setattr(dst, attr, getattr(src, attr))
        except Exception:
            pass

    if src.type == 'NODES':
        try:
            if src.node_group is None:
                return
            dst.node_group = src.node_group
        except Exception:
            return
        try:
            items = list(src.node_group.interface.items_tree)
        except Exception:
            items = []
        for item in items:
            if getattr(item, 'item_type', None) != 'SOCKET':
                continue
            if getattr(item, 'in_out', '') != 'INPUT':
                continue
            ident = getattr(item, 'identifier', None)
            if not ident:
                continue
            try:
                s_io = src.properties.inputs[ident]
                d_io = dst.properties.inputs[ident]
            except Exception:
                continue
            try:
                d_io['value'] = s_io['value']
            except Exception:
                try:
                    d_io.value = s_io.value
                except Exception:
                    pass
            # 属性输入（Attribute / Named Attribute 等）
            for attr in ('use_attribute', 'attribute_name'):
                try:
                    if attr in s_io.keys():
                        d_io[attr] = s_io[attr]
                        continue
                except Exception:
                    pass
                try:
                    if hasattr(s_io, attr):
                        setattr(d_io, attr, getattr(s_io, attr))
                except Exception:
                    pass
        return

    # 非几何节点：通用属性复制
    try:
        props = list(src.bl_rna.properties)
    except Exception:
        return
    for prop in props:
        ident = getattr(prop, 'identifier', '')
        if not ident or ident in {'rna_type', 'name', 'type'}:
            continue
        try:
            if prop.is_readonly:
                continue
        except Exception:
            pass
        if not hasattr(dst, ident):
            continue
        try:
            sv = getattr(src, ident)
        except Exception:
            continue
        try:
            if isinstance(sv, str) or sv is None:
                setattr(dst, ident, sv)
            elif isinstance(sv, (int, float, bool)):
                setattr(dst, ident, sv)
            elif hasattr(sv, '__len__'):
                dv = getattr(dst, ident)
                if hasattr(dv, '__len__') and len(dv) == len(sv):
                    for i in range(len(sv)):
                        dv[i] = sv[i]
                else:
                    setattr(dst, ident, sv)
            else:
                setattr(dst, ident, sv)
        except Exception:
            pass


# ---------------------------------------------------------------- 删除

def delete_snapshot(snap):
    """删除快照对象，连带清理它的轮廓副本和空集合。"""
    if snap is None or not is_snapshot(snap):
        return False
    # 先记下 uid（对象删掉后就取不到了）
    uid = snap_uid_of(snap)
    # 先删轮廓副本
    if not is_profile_copy(snap):
        p = snapshot_profile_ob(snap)
        if p is not None:
            data = p.data
            try:
                bpy.data.objects.remove(p, do_unlink=True)
            except Exception:
                pass
            if data is not None and data.users == 0:
                try:
                    bpy.data.curves.remove(data)
                except Exception:
                    pass
    data = snap.data
    try:
        bpy.data.objects.remove(snap, do_unlink=True)
    except Exception:
        return False
    if data is not None and data.users == 0:
        try:
            if isinstance(data, bpy.types.Mesh):
                bpy.data.meshes.remove(data)
            elif isinstance(data, bpy.types.Curve):
                bpy.data.curves.remove(data)
        except Exception:
            pass
    # v0.67.1：API 层也自动清理空集合（不只算子层做）
    try:
        cleanup_empty_collection(uid)
    except Exception:
        pass
    return True


def cleanup_empty_collection(uid):
    """快照集合空了就删掉。"""
    if not uid:
        return
    col = snap_collection(uid, create=False)
    if col is None:
        return
    if len(col.objects) == 0 and len(col.children) == 0:
        try:
            bpy.data.collections.remove(col)
        except Exception:
            pass
    # 父集合空了也删
    root = snap_root(create=False)
    if root is not None and len(root.objects) == 0 and len(root.children) == 0:
        try:
            bpy.data.collections.remove(root)
        except Exception:
            pass


# ---------------------------------------------------------------- 算子

class CH_OT_snap_create(bpy.types.Operator):
    """为当前选中对象创建快照"""
    bl_idname = 'curve_hair.snap_create'
    bl_label = '创建快照'
    bl_description = ('把选中对象完整复制一份存为快照（发型曲线会连同轮廓一起复制）。'
                      '快照完全锁定，只能通过本面板切换显示')
    bl_options = {'REGISTER', 'UNDO'}

    note: bpy.props.StringProperty(name='备注', default='')

    @classmethod
    def poll(cls, context):
        ob = context.active_object
        return (ob is not None and ob.type in {'CURVE', 'MESH'}
                and not is_snapshot(ob))

    def invoke(self, context, event):
        return context.window_manager.invoke_props_dialog(self, width=320)

    def execute(self, context):
        ob = context.active_object
        snap = create_snapshot(ob, self.note)
        if snap is None:
            self.report({'WARNING'}, '创建快照失败')
            return {'CANCELLED'}
        ver = snap.get(SNAP_VERSION, '?')
        self.report({'INFO'}, f'已创建快照 v{ver}：{snap.name}')
        return {'FINISHED'}


class CH_OT_snap_show(bpy.types.Operator):
    """显示选中的快照（隐藏其它版本和原对象）"""
    bl_idname = 'curve_hair.snap_show'
    bl_label = '显示快照'
    bl_options = {'REGISTER', 'UNDO'}

    name: bpy.props.StringProperty(default='')

    def execute(self, context):
        snap = bpy.data.objects.get(self.name)
        if snap is None or not is_snapshot(snap):
            return {'CANCELLED'}
        if not show_snapshot(snap):
            return {'CANCELLED'}
        return {'FINISHED'}


class CH_OT_snap_show_original(bpy.types.Operator):
    """恢复显示原对象（隐藏所有快照）"""
    bl_idname = 'curve_hair.snap_show_original'
    bl_label = '显示原对象'
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        ob = context.active_object
        if ob is None:
            return {'CANCELLED'}
        show_original(ob)
        return {'FINISHED'}


class CH_OT_snap_hide_all(bpy.types.Operator):
    """隐藏所有快照（退出快照预览，只看原对象）"""
    bl_idname = 'curve_hair.snap_hide_all'
    bl_label = '隐藏全部快照'
    bl_description = '隐藏所有快照对象，回到只看原对象的状态'
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        n = hide_all_snapshots()
        self.report({'INFO'}, f'已隐藏 {n} 个快照')
        return {'FINISHED'}


class CH_OT_snap_apply(bpy.types.Operator):
    """把选中的快照内容应用回原对象"""
    bl_idname = 'curve_hair.snap_apply'
    bl_label = '应用快照'
    bl_description = ('把快照的数据写回原对象。发型曲线会同时用快照里的轮廓'
                      '覆盖原轮廓 —— 若该轮廓被多条曲线共用，它们也会一起变')
    bl_options = {'REGISTER', 'UNDO'}

    name: bpy.props.StringProperty(default='')

    def invoke(self, context, event):
        snap = bpy.data.objects.get(self.name)
        if snap is None:
            return {'CANCELLED'}
        ver = snap.get(SNAP_VERSION, '?')
        return context.window_manager.invoke_confirm(
            self, event, title='应用快照',
            message=(f'把快照 v{ver} 的数据写回原对象？\n'
                     f'会覆盖原对象的数据和修改器；\n'
                     f'发型曲线还会用快照轮廓覆盖原轮廓'
                     f'（共用该轮廓的其它曲线也会受影响）'),
            confirm_text='应用')

    def execute(self, context):
        snap = bpy.data.objects.get(self.name)
        if snap is None or not is_snapshot(snap):
            return {'CANCELLED'}
        uid = snap_uid_of(snap)
        target = _find_source(uid)
        if target is None:
            self.report({'WARNING'}, '找不到快照对应的原对象')
            return {'CANCELLED'}
        ok, msg = apply_snapshot(snap, target)
        if not ok:
            self.report({'ERROR'}, msg)
            return {'CANCELLED'}
        # 应用完不要把用户留在「被锁定的快照预览」里：隐藏该源对象的快照、
        # 恢复显示原对象（受管理的对象会遵循 desired_visible）。
        try:
            show_original(target)
        except Exception:
            hide_all_snapshots()
        self.report({'INFO'}, f'已应用快照到「{target.name}」')
        return {'FINISHED'}


class CH_OT_snap_delete(bpy.types.Operator):
    """删除快照"""
    bl_idname = 'curve_hair.snap_delete'
    bl_label = '删除快照'
    bl_options = {'REGISTER', 'UNDO'}

    name: bpy.props.StringProperty(default='')

    def execute(self, context):
        snap = bpy.data.objects.get(self.name)
        if snap is None or not is_snapshot(snap):
            return {'CANCELLED'}
        uid = snap_uid_of(snap)
        ver = snap.get(SNAP_VERSION, '?')
        if not delete_snapshot(snap):
            self.report({'WARNING'}, '删除失败')
            return {'CANCELLED'}
        # delete_snapshot() 内部已经清理空集合，这里不再重复调用
        self.report({'INFO'}, f'已删除快照 v{ver}')
        return {'FINISHED'}


class CH_OT_snap_set_note(bpy.types.Operator):
    """修改快照备注"""
    bl_idname = 'curve_hair.snap_set_note'
    bl_label = '快照备注'
    bl_options = {'REGISTER', 'UNDO'}

    name: bpy.props.StringProperty(default='')
    note: bpy.props.StringProperty(name='备注', default='')

    def invoke(self, context, event):
        snap = bpy.data.objects.get(self.name)
        if snap is None:
            return {'CANCELLED'}
        self.note = snap.get(SNAP_NOTE, '')
        return context.window_manager.invoke_props_dialog(self, width=320)

    def execute(self, context):
        snap = bpy.data.objects.get(self.name)
        if snap is None:
            return {'CANCELLED'}
        try:
            snap[SNAP_NOTE] = self.note or ''
        except Exception:
            return {'CANCELLED'}
        return {'FINISHED'}



# ---------------------------------------------------------------- 面板

def _op(layout, idname, **kw):
    """layout.operator() 在算子未注册时返回 None；统一判空避免面板崩。"""
    try:
        return layout.operator(idname, **kw)
    except Exception:
        return None


class CH_PT_object_snaps(bpy.types.Panel):
    """对象快照：基于单个对象的版本快照"""
    bl_idname = 'CH_PT_object_snaps'
    bl_label = '对象快照'
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = '曲线头发'
    bl_order = 2

    def draw(self, context):
        layout = self.layout
        ob = getattr(context, 'active_object', None)

        # ---- 当前对象
        if ob is None:
            box = layout.box()
            box.label(text='先选中一个网格或曲线对象', icon='INFO')
            _op(layout, 'curve_hair.snap_hide_all',
                text='隐藏全部快照', icon='HIDE_ON')
            return
        if is_snapshot(ob):
            box = layout.box()
            box.label(text=f'当前是快照对象：{ob.name}', icon='INFO')
            box.label(text='  请选中原对象再操作')
            _op(layout, 'curve_hair.snap_hide_all',
                text='隐藏全部快照', icon='HIDE_ON')
            return
        # 只支持网格 / 曲线，摄像机和空物体不渲染创建 / 应用 / 显示原对象
        if ob.type not in {'CURVE', 'MESH'}:
            box = layout.box()
            box.label(text='对象快照只支持网格和曲线对象', icon='INFO')
            return

        kind = HS.object_type(ob)
        kind_label = {'curve': '发型曲线', 'mesh': '网格',
                      'profile': '轮廓'}.get(kind, ob.type.lower())
        box = layout.box()
        row = box.row()
        row.label(text=f'当前：{ob.name}', icon='OBJECT_DATA')
        row.label(text=f'（{kind_label}）')

        snaps = list_snapshots(ob)
        if not snaps:
            box2 = layout.box()
            box2.label(text='这个对象还没有快照', icon='INFO')
        else:
            col = box.column(align=True)
            for s in snaps:
                ver = s.get(SNAP_VERSION, 0)
                t = str(s.get(SNAP_TIME, ''))
                # 时间只显示 月-日 时:分
                short_t = t[5:16] if len(t) >= 16 else t
                note = str(s.get(SNAP_NOTE, ''))
                broken = snap_is_broken(s)

                row = col.row(align=True)
                if broken:
                    row.alert = True
                # 单选：显示按钮（当前可见的用不同图标）
                visible = not s.hide_viewport
                op = _op(row, 'curve_hair.snap_show',
                         text=f'v{ver:03d}',
                         icon='RADIOBUT_ON' if visible else 'RADIOBUT_OFF',
                         depress=visible)
                if op is not None:
                    op.name = s.name
                row.label(text=short_t)
                if broken:
                    row.label(text='轮廓丢失', icon='ERROR')
                elif note:
                    row.label(text=note)
                # 应用快照（轮廓副本丢失时禁用）
                op = _op(row, 'curve_hair.snap_apply',
                         text='应用', icon='CHECKMARK')
                if op is not None:
                    op.name = s.name
                    if broken:
                        try:
                            op.enabled = False
                        except Exception:
                            pass
                # 备注
                op = _op(row, 'curve_hair.snap_set_note', text='',
                         icon='TEXT')
                if op is not None:
                    op.name = s.name
                # 删除
                op = _op(row, 'curve_hair.snap_delete', text='', icon='X')
                if op is not None:
                    op.name = s.name

        # ---- 操作按钮
        layout.separator()
        row = layout.row(align=True)
        _op(row, 'curve_hair.snap_create', text='创建快照', icon='ADD')
        _op(row, 'curve_hair.snap_show_original', text='显示原对象',
            icon='LOOP_BACK')
        _op(layout, 'curve_hair.snap_hide_all',
            text='隐藏全部快照（退出预览）', icon='HIDE_ON')

        # 提示
        if snaps:
            layout.label(text='点版本号切换显示（同时只显示一个）',
                         icon='INFO')


classes = (
    CH_OT_snap_create,
    CH_PT_object_snaps,
    CH_OT_snap_show,
    CH_OT_snap_show_original,
    CH_OT_snap_hide_all,
    CH_OT_snap_apply,
    CH_OT_snap_delete,
    CH_OT_snap_set_note,
)


def register():
    for c in classes:
        bpy.utils.register_class(c)


def unregister():
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
