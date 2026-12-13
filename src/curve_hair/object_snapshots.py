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
  · 顶点组随对象复制保留；应用快照时仍按快照顺序显式重建
    （权重按组索引存储，不能假设 data.copy() 天然对齐）。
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
SNAP_SEL = 'hc_snap_sel'                # 源对象上：当前选定的快照对象名（UI 用）

# 面板底部「全部快照对象」总览的折叠状态（scene 自定义属性）
OVERVIEW_OPEN = 'hc_snap_overview_open'

# ---- 焦点离开自动归位（v0.68.2 / v0.68.3）
# _WATCHED_PREVIEWS：正在受监控的源对象 uid（进入快照查看时加入）
# _WATCHED_BASE_ACTIVE：进入快照并把源对象 hide_viewport=True 之后的基准活动指针
#   （用来区分「Blender 对隐藏对象把 active 返回 None」与「用户之后真的切走焦点」）
# _LAST_PREVIEW_UID：最近一次通过面板切入快照查看的源对象 uid（面板保持锁定的兜底）
# _RETURN_TO_EDIT：切快照前处于 EDIT 模式的源对象 uid（切回原对象时恢复）
# _IN_AUTO_RESTORE：重入守卫，防止 show_original 触发的 depsgraph 回调再次进来
_WATCHED_PREVIEWS = set()
_WATCHED_BASE_ACTIVE = {}
_LAST_PREVIEW_UID = ''
_RETURN_TO_EDIT = set()
_IN_AUTO_RESTORE = False


def _obj_ptr(ob):
    """返回对象内存指针（None 或已失效返回 None）。"""
    if ob is None:
        return None
    try:
        return ob.as_pointer()
    except Exception:
        return None


def _raw_active_object(context):
    """取活动对象：优先 context.active_object，为 None 时回退 view_layer.objects.active。

    Blender 5.2 GUI 的 3D 视口上下文在活动对象 hide_viewport=True 后，
    `context.active_object` 可能返回 None，但 `context.view_layer.objects.active`
    往往仍指向原对象。
    """
    if context is None:
        return None
    ob = getattr(context, 'active_object', None)
    if ob is not None:
        return ob
    try:
        vl = getattr(context, 'view_layer', None)
        if vl is not None:
            return vl.objects.active
    except Exception:
        pass
    return None


def _restore_focus(context, ob):
    """恢复原对象显示后，若对象可见且在当前视图层，顺手恢复活动与选中。"""
    if ob is None or context is None:
        return
    try:
        if ob.hide_viewport:
            return
        if ob.name not in context.view_layer.objects:
            return
        context.view_layer.objects.active = ob
        if not getattr(context, 'selected_objects', None):
            ob.select_set(True)
    except Exception:
        pass


def _resolve_panel_target(context):
    """面板与「拍快照」共用的目标对象解析（纯只读）。

    1) 优先取当前活动对象（context.active_object / view_layer.objects.active）；
    2) 若仍为 None（例如 GUI 隐藏原对象查看快照时 3D 视口把 active 置空），
       且当前确实有正在查看的快照，则回退到正在预览的源对象，
       保证点击 v2 后界面稳稳停留在当前对象的快照列表里，可连续切换 v1/v2/当前。
    """
    ob = _raw_active_object(context)
    if ob is not None:
        return ob
    if _LAST_PREVIEW_UID:
        src = _find_source(_LAST_PREVIEW_UID)
        if src is not None and current_preview_of(src) is not None:
            return src
    previews = active_previews()
    if len(previews) == 1 and previews[0][1] is not None:
        return previews[0][1]
    return None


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


# 绑定型修改器：无论 target 是否已填，都视为「外部依赖」——
# 它们的意义就是把网格绑到别的对象的数据上，快照复制不了那份数据。
_BIND_MOD_TYPES = {'SURFACE_DEFORM', 'MESH_DEFORM', 'LAPLACIANDEFORM'}

# 官方的自动平滑节点组按名字识别：它只有角度参数，没有对象 / 集合输入。
_SMOOTH_BY_ANGLE_HINT = 'smooth by angle'


def _mod_input_value(mod, ident):
    """读取几何节点修改器输入端口的当前值（兼容 ['value'] 与 .value 两种结构）。"""
    try:
        io = mod.properties.inputs[ident]
    except Exception:
        return None
    try:
        return io['value']
    except Exception:
        pass
    try:
        return io.value
    except Exception:
        return None


def _nodes_mod_object_deps(mod, ob):
    """NODES 修改器：收集指向外部对象 / 集合的 INPUT socket 依赖。"""
    deps = []
    ng = getattr(mod, 'node_group', None)
    if ng is None:
        return deps
    try:
        if _SMOOTH_BY_ANGLE_HINT in ng.name.lower():
            return deps      # Smooth by Angle 是纯局部修改器
    except Exception:
        pass
    try:
        items = list(ng.interface.items_tree)
    except Exception:
        return deps
    for item in items:
        try:
            if getattr(item, 'item_type', None) != 'SOCKET':
                continue
            if getattr(item, 'in_out', '') != 'INPUT':
                continue
            if getattr(item, 'socket_type', '') not in {
                    'NodeSocketObject', 'NodeSocketCollection'}:
                continue
        except Exception:
            continue
        ident = getattr(item, 'identifier', None)
        if not ident:
            continue
        ref = _mod_input_value(mod, ident)
        if ref is None:
            continue
        if isinstance(ref, bpy.types.Collection):
            deps.append(f'{mod.name}(→ {ref.name})')
        elif isinstance(ref, bpy.types.Object) and ref != ob:
            deps.append(f'{mod.name}(→ {ref.name})')
    return deps


def _modifier_object_deps(ob):
    """收集网格上所有修改器的外部对象 / 集合依赖（字符串列表）。"""
    deps = []
    try:
        mods = list(ob.modifiers)
    except Exception:
        return deps
    for m in mods:
        try:
            mtype = m.type
        except Exception:
            continue
        if mtype in _BIND_MOD_TYPES:
            # 绑定型：把已填的 target 名字带上（没有就只报修改器名）
            label = m.name
            for attr in ('target', 'object'):
                try:
                    ref = getattr(m, attr, None)
                except Exception:
                    ref = None
                if isinstance(ref, bpy.types.Object):
                    label = f'{m.name}(→ {ref.name})'
                    break
            deps.append(label)
            continue
        if mtype == 'NODES':
            deps.extend(_nodes_mod_object_deps(m, ob))
            continue
        # 非 NODES：遍历 RNA，找出一切指向「别的对象」的指针属性。
        # 覆盖 Armature.object / Mirror.mirror_object / Shrinkwrap.target /
        # Boolean.object / Lattice.object / Curve.object / DataTransfer.object /
        # Array.offset_object / SimpleDeform.origin / Cast.object / Hook.object /
        # Warp.object_from / Warp.object_to ...
        try:
            props = list(m.bl_rna.properties)
        except Exception:
            continue
        for prop in props:
            ident = getattr(prop, 'identifier', '')
            if not ident or ident == 'rna_type':
                continue
            try:
                if prop.type != 'POINTER':
                    continue
            except Exception:
                continue
            try:
                ref = getattr(m, ident, None)
            except Exception:
                continue
            if isinstance(ref, bpy.types.Object) and ref != ob:
                deps.append(f'{m.name}(→ {ref.name})')
    return deps


def mesh_snapshot_block_reason(ob):
    """网格快照的只读前置校验：返回拦截原因，允许时返回 ''。

    只针对 MESH —— 发型曲线 / 轮廓曲线的原有快照能力完全不变。

    两条边界：
      1) 父级只能是 None 或插件角色根 `HC_Root`（骨架 / 骨骼 / 普通空物体 /
         别的网格都不支持：快照复制不了父级，应用时也无法安全还原局部变换）；
      2) 修改器不得引用外部对象 / 集合（绑定型修改器一律视为外部依赖）。

    **纯只读**：不写 ob / 不写 scene，可在 Panel.draw() 里安全调用。
    """
    if ob is None:
        return ''
    try:
        if ob.type != 'MESH':
            return ''
    except Exception:
        return ''

    # ---- 父级
    par = getattr(ob, 'parent', None)
    if par is not None:
        try:
            allowed = HS.is_char_root(par)
        except Exception:
            allowed = False
        if not allowed:
            return f'暂不支持带外部父级的网格快照（父级：{par.name}）'

    # ---- 修改器外部依赖（按出现顺序去重）
    deps = []
    for d in _modifier_object_deps(ob):
        if d not in deps:
            deps.append(d)
    if deps:
        return f'暂不支持含外部修改器依赖的网格：{"、".join(deps)}'
    return ''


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
    """某个源对象的所有快照对象，按版本号升序。

    若 ob 与另一个非快照对象撞了同一个 hc_uid（例如未走 hair_sets 纳管的
    P 分离 / Shift+D 副本），只有真正的原主人返回快照列表，副本返回 []，
    杜绝串台显示/预览/覆盖原对象的快照。
    """
    if ob is None or is_snapshot(ob):
        return []
    uid = MK.curve_uid(ob)
    if not uid:
        return []
    owner = _find_source(uid)
    if owner is not None and owner is not ob:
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
    # 网格快照边界：外部父级 / 外部修改器依赖一律拒绝（曲线不受影响）
    if ob.type == 'MESH' and mesh_snapshot_block_reason(ob):
        return None

    old_uid = MK.curve_uid(ob)
    uid = MK.ensure_uid(ob)
    if not uid:
        return None
    # 若 ensure_uid 检测到撞 UID 并给分离/复制副本分配了新 UID，
    # 同步清掉从原对象继承来的版本号水位和选定记录，确保新对象从 v1 起步。
    if old_uid and uid != old_uid:
        for k in (SNAP_LAST_VER, SNAP_SEL):
            try:
                if k in ob.keys():
                    del ob[k]
            except Exception:
                pass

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
    # 用户是在源对象上点的「看快照」→ 开始监控焦点，离开时自动归位
    global _LAST_PREVIEW_UID
    try:
        cur = _raw_active_object(bpy.context)
        if src is not None and (cur is src or cur is None):
            _LAST_PREVIEW_UID = uid
            if cur is src:
                _WATCHED_PREVIEWS.add(uid)
                _WATCHED_BASE_ACTIVE[uid] = _obj_ptr(cur)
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
    # 退出查看：不再监控该对象的焦点
    global _LAST_PREVIEW_UID
    _WATCHED_PREVIEWS.discard(uid)
    _WATCHED_BASE_ACTIVE.pop(uid, None)
    if _LAST_PREVIEW_UID == uid:
        _LAST_PREVIEW_UID = ''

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


def hide_all_snapshots(restore_originals=False):
    """隐藏所有快照对象（回到只看原对象的状态）。

    restore_originals=False（默认）是纯隐藏，供 hair_sets.apply_view_mode()
    等批量显隐逻辑使用，绝不动源对象。
    restore_originals=True 时，在隐藏前先记下所有「正在预览」的快照对应的
    源对象，隐藏完再逐一 show_original() 恢复它们（v0.70.0 UX 修复：
    避免「退出预览后原对象也失踪」的死锁）。
    """
    restore = []
    preview_uids = set()
    if restore_originals:
        for snap, src in active_previews():
            if src is not None and src not in restore:
                restore.append(src)
    for snap, _src in active_previews():
        uid = snap_uid_of(snap)
        if uid:
            preview_uids.add(uid)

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

    # 退出预览后不再监控这些对象的焦点
    global _LAST_PREVIEW_UID
    for uid in preview_uids:
        _WATCHED_PREVIEWS.discard(uid)
        _WATCHED_BASE_ACTIVE.pop(uid, None)
        _RETURN_TO_EDIT.discard(uid)
        if _LAST_PREVIEW_UID == uid:
            _LAST_PREVIEW_UID = ''

    if restore_originals:
        for src in restore:
            try:
                show_original(src)
            except Exception:
                pass
        _auto_select_restored(bpy.context, restore)
    return n


def _has_dup_suffix(name):
    s = str(name or '')
    i = s.rfind('.')
    return i > 0 and s[i + 1:].isdigit()


def _find_by_uid(uid):
    """按 hc_uid 找对象（跳过快照/轮廓副本）。

    当 P 分离 / Shift+D 产生重复 hc_uid 时，稳定挑选真正的原主人：
      1) 名字匹配已有快照记录的 SNAP_SOURCE_NAME；
      2) 名字匹配 UID 编码的原名（`name#1` 的 `name`）；
      3) 不带 `.001` 后缀的对象优先于带后缀的副本。
    """
    if not uid:
        return None
    cands = [o for o in bpy.data.objects
             if not is_snapshot(o) and MK.curve_uid(o) == uid]
    if not cands:
        return None
    if len(cands) == 1:
        return cands[0]
    snap_names = set()
    for o in bpy.data.objects:
        try:
            if o.get(SNAP_OF) == uid and not is_profile_copy(o):
                sn = o.get(SNAP_SOURCE_NAME)
                if sn:
                    snap_names.add(str(sn))
        except Exception:
            pass
    base = str(uid).rsplit('#', 1)[0] if '#' in str(uid) else str(uid)
    for o in cands:
        if o.name in snap_names:
            return o
    for o in cands:
        if o.name == base:
            return o
    for o in cands:
        if not _has_dup_suffix(o.name):
            return o
    return cands[0]


def _find_source(uid):
    """按 uid 找源对象（同 _find_by_uid，语义化别名）。"""
    return _find_by_uid(uid)


def current_preview_of(ob):
    """该对象下当前可见（正在预览）的快照；没有返回 None。

    纯只读查询：只认 `hide_viewport = False` 的非轮廓副本快照。
    不读写任何自定义属性，可在 Panel.draw() / handler 里安全调用。
    """
    if ob is None:
        return None
    for s in list_snapshots(ob):
        try:
            if not s.hide_viewport:
                return s
        except Exception:
            pass
    return None



# ---------------------------------------------------------------- 面板查询

def _version_of(snap):
    """快照版本号（容错）。"""
    try:
        return int(snap.get(SNAP_VERSION, 0) or 0)
    except Exception:
        return 0


def snapshots_of_uid(uid):
    """某个 uid 下的所有版本快照（不含轮廓副本），按版本号升序。"""
    if not uid:
        return []
    out = []
    for o in bpy.data.objects:
        if is_profile_copy(o):
            continue
        try:
            if o.get(SNAP_OF) != uid:
                continue
        except Exception:
            continue
        out.append(o)
    out.sort(key=_version_of)
    return out


def active_previews():
    """当前场景中所有正在预览的快照：[(snap, src_or_None), ...]。

    只认「非轮廓副本」且 hide_viewport=False 的快照对象。src 按 SNAP_OF
    找回；源对象已删除时返回 None（孤儿快照也能正常显示横幅）。
    """
    out = []
    for o in bpy.data.objects:
        if is_profile_copy(o):
            continue
        if not is_snapshot(o):
            continue
        try:
            if o.hide_viewport:
                continue
        except Exception:
            continue
        out.append((o, _find_source(snap_uid_of(o))))
    out.sort(key=lambda pair: (snap_uid_of(pair[0]), _version_of(pair[0])))
    return out


def get_selected_snapshot(ob, snaps=None):
    """当前对象的「有效选定快照」（纯只读）。

    规则：正在预览的快照 > ob['hc_snap_sel'] 匹配的快照 > 最新一条 snaps[-1]。
    """
    if ob is None:
        return None
    if snaps is None:
        snaps = list_snapshots(ob)
    if not snaps:
        return None
    for s in snaps:
        try:
            if not s.hide_viewport:
                return s
        except Exception:
            pass
    try:
        sel = ob.get(SNAP_SEL) or ''
    except Exception:
        sel = ''
    if sel:
        for s in snaps:
            if s.name == sel:
                return s
    return snaps[-1]


def list_snapshot_owners():
    """汇总当前文件所有「有快照」的源对象。

    返回 [{'uid', 'source': ob_or_None, 'name': str,
           'count': int, 'previewing': snap_or_None}, ...]
    源对象已删除时 source=None，name 用快照记录的源对象名兜底。
    """
    owners = {}
    for o in bpy.data.objects:
        if is_profile_copy(o):
            continue
        if not is_snapshot(o):
            continue
        uid = snap_uid_of(o)
        if not uid:
            continue
        ent = owners.get(uid)
        if ent is None:
            src = _find_source(uid)
            if src is not None:
                name = src.name
            else:
                name = str(o.get(SNAP_SOURCE_NAME) or o.name)
            ent = {'uid': uid, 'source': src, 'name': name,
                   'count': 0, 'previewing': None}
            owners[uid] = ent
        ent['count'] += 1
        try:
            if not o.hide_viewport:
                ent['previewing'] = o
        except Exception:
            pass
    out = list(owners.values())
    out.sort(key=lambda e: (e['source'] is None, e['name'].lower()))
    return out


def related_object(ob):
    """曲线 ↔ 烘焙网格的关联对象；优先返回有快照的那个。"""
    if ob is None:
        return None
    candidates = []
    if ob.type == 'CURVE':
        for o in bpy.data.objects:
            if o is ob or o.type != 'MESH' or is_snapshot(o):
                continue
            try:
                if MK.baked_by(o, ob):
                    candidates.append(o)
            except Exception:
                pass
    elif ob.type == 'MESH':
        try:
            links = MK.baked_source_uids(ob)
        except Exception:
            links = []
        for uid, nm in links:
            src = None
            if uid:
                src = _find_by_uid(uid)
            elif nm:
                src = bpy.data.objects.get(nm)
            if (src is not None and src is not ob and src.type == 'CURVE'
                    and not is_snapshot(src) and src not in candidates):
                candidates.append(src)
    if not candidates:
        return None
    for c in candidates:
        if list_snapshots(c):
            return c
    return candidates[0]


def _select_object(context, ob):
    """安全选中并激活对象（不抛异常）。"""
    if ob is None:
        return False
    try:
        ob.select_set(True)
    except Exception:
        pass
    try:
        context.view_layer.objects.active = ob
        return True
    except Exception:
        pass
    try:
        bpy.context.view_layer.objects.active = ob
        return True
    except Exception:
        return False


def _auto_select_restored(context, restored):
    """context 没有活动对象、或活动对象被隐藏时，自动选中恢复后的原对象。"""
    if context is None or not restored:
        return
    try:
        active = getattr(context, 'active_object', None)
    except Exception:
        active = None
    need = active is None
    if active is not None:
        try:
            need = bool(active.hide_viewport or active.hide_get())
        except Exception:
            need = bool(getattr(active, 'hide_viewport', False))
    if not need:
        return
    for src in restored:
        if _select_object(context, src):
            return


def exit_all_previews(context=None):
    """退出所有预览：隐藏快照 + 恢复被预览隐藏的源对象（+ 安全自动选中）。

    返回退出预览的快照数量。
    """
    if context is None:
        try:
            context = bpy.context
        except Exception:
            context = None
    previews = active_previews()
    restore = []
    for snap, src in previews:
        if src is not None and src not in restore:
            restore.append(src)
    hide_all_snapshots()
    for src in restore:
        try:
            show_original(src)
        except Exception:
            pass
    _auto_select_restored(context, restore)
    return len(previews)


# ---------------------------------------------------------------- 焦点自动归位

def auto_restore_unfocused_previews(context=None):
    """焦点离开快照查看时，把被预览隐藏的源对象恢复回原对象。

    规则（绝不抢占用户新选中的对象）：
      · 焦点仍在源对象上 → 不动；
      · 焦点是同一对象的快照对象 → 不动（用户在 Outliner 里点快照）；
      · 其它任何情况（点选了别的物体 / 误点空白 / 删除对象导致 active=None）
        → 恢复源对象显示。**不修改 active_object / 选区 / 模式**。

    返回是否有对象被恢复。可在测试里独立调用。
    """
    global _IN_AUTO_RESTORE, _LAST_PREVIEW_UID
    if _IN_AUTO_RESTORE or not _WATCHED_PREVIEWS:
        return False
    if context is None:
        try:
            context = bpy.context
        except Exception:
            context = None
    cur = _raw_active_object(context)

    _IN_AUTO_RESTORE = True
    changed = False
    try:
        for uid in list(_WATCHED_PREVIEWS):
            src = _find_source(uid)
            if src is None or current_preview_of(src) is None:
                # 对象已删除 / 已不在预览 → 清掉监控记录
                _WATCHED_PREVIEWS.discard(uid)
                _WATCHED_BASE_ACTIVE.pop(uid, None)
                _RETURN_TO_EDIT.discard(uid)
                if _LAST_PREVIEW_UID == uid:
                    _LAST_PREVIEW_UID = ''
                continue
            if cur is src:
                continue        # 焦点仍在原对象上
            try:
                if (cur is not None and is_snapshot(cur)
                        and snap_uid_of(cur) == uid):
                    continue    # 用户选中了该对象自己的快照，不隐藏
            except Exception:
                pass
            if cur is None:
                # 若进入快照后基准 active 本身就是 None（隐藏对象被 GUI 上下文过滤），
                # 绝不能误当成"用户离开焦点"把刚点出来的快照隐藏回去。
                if _WATCHED_BASE_ACTIVE.get(uid) is None:
                    continue
            # 明确切到了别的物体，或原本非空的活动对象变空：
            # 恢复源对象，但绝不碰 active / 选区 / 模式
            _WATCHED_PREVIEWS.discard(uid)
            _WATCHED_BASE_ACTIVE.pop(uid, None)
            _RETURN_TO_EDIT.discard(uid)
            if _LAST_PREVIEW_UID == uid:
                _LAST_PREVIEW_UID = ''
            try:
                if show_original(src):
                    changed = True
            except Exception:
                pass
    finally:
        _IN_AUTO_RESTORE = False
    return changed


@bpy.app.handlers.persistent
def on_depsgraph_update(scene, depsgraph):
    """depsgraph 更新时检查焦点是否离开快照查看（空集合时零开销）。"""
    if not _WATCHED_PREVIEWS or _IN_AUTO_RESTORE:
        return
    try:
        auto_restore_unfocused_previews(bpy.context)
    except Exception:
        pass


@bpy.app.handlers.persistent
def on_load_post(*_args):
    """切换文件 / 新建文件后清空监控状态（对象指针已失效）。"""
    global _LAST_PREVIEW_UID
    _WATCHED_PREVIEWS.clear()
    _WATCHED_BASE_ACTIVE.clear()
    _LAST_PREVIEW_UID = ''
    _RETURN_TO_EDIT.clear()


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
    #
    # 防瞬移：只有在父级完全一致（对象 / parent_type / parent_bone）时才写回
    # 快照的局部变换。用户若把对象从骨架改挂到空物体，局部坐标系已变，
    # 照搬旧局部变换会让对象瞬移到别处。
    try:
        same_parent = (
            getattr(snap, 'parent', None) == getattr(target, 'parent', None)
            and getattr(snap, 'parent_type', '') == getattr(target, 'parent_type', '')
            and getattr(snap, 'parent_bone', '') == getattr(target, 'parent_bone', '')
        )
    except Exception:
        same_parent = False
    if same_parent:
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


# ---------------------------------------------------------------- 孤儿恢复

def _strip_snap_props(ob):
    """剥掉对象上所有 hc_snap_* 属性（快照身份彻底解除）。"""
    if ob is None:
        return
    for key in list(ob.keys()):
        if str(key).startswith('hc_snap_'):
            try:
                del ob[key]
            except Exception:
                pass


def _make_editable(ob):
    """解除快照锁定：可见、可渲染、可选、可变换。"""
    if ob is None:
        return
    try:
        ob.hide_viewport = False
    except Exception:
        pass
    try:
        ob.hide_render = False
    except Exception:
        pass
    try:
        ob.hide_select = False
    except Exception:
        pass
    try:
        ob.hide_set(False)
    except Exception:
        pass
    for attr in ('lock_location', 'lock_rotation', 'lock_scale'):
        try:
            setattr(ob, attr, (False, False, False))
        except Exception:
            pass


def _move_to_scene_collection(ob):
    """把对象从 HC 快照 集合移到场景根集合。"""
    if ob is None:
        return
    for c in list(ob.users_collection):
        try:
            c.objects.unlink(ob)
        except Exception:
            pass
    try:
        bpy.context.scene.collection.objects.link(ob)
    except Exception:
        pass


def restore_orphan_snapshot(snap):
    """把孤儿快照（源对象已删除）恢复成可编辑的独立对象。

    曲线快照会连轮廓副本一起恢复，并保持 C&T / 倒角仍指向该副本。
    成功返回恢复后的对象（就是原快照对象），失败返回 None。
    """
    if snap is None or not is_snapshot(snap) or is_profile_copy(snap):
        return None
    uid = snap_uid_of(snap)
    if not uid:
        return None
    if _find_source(uid) is not None:
        return None           # 源对象还在，不是孤儿

    source_name = str(snap.get(SNAP_SOURCE_NAME) or '')
    p_copy = snapshot_profile_ob(snap)

    # 轮廓副本先独立出来（保留数据与 hc_marks，C&T 指针不动）
    if p_copy is not None:
        _move_to_scene_collection(p_copy)
        _strip_snap_props(p_copy)
        _make_editable(p_copy)
        try:
            MK.ensure_uid(p_copy)
        except Exception:
            pass

    _move_to_scene_collection(snap)
    _strip_snap_props(snap)
    _make_editable(snap)
    if source_name:
        try:
            snap.name = source_name
        except Exception:
            pass
    try:
        MK.ensure_uid(snap)
    except Exception:
        pass

    try:
        cleanup_empty_collection(uid)
    except Exception:
        pass

    try:
        _ensure_object_mode(snap)
        _select_object(bpy.context, snap)
    except Exception:
        pass
    return snap


# ---------------------------------------------------------------- 算子

class CH_OT_snap_create(bpy.types.Operator):
    """为当前选中对象创建快照"""
    bl_idname = 'curve_hair.snap_create'
    bl_label = '拍快照'
    bl_description = ('一键把选中对象完整复制一份存为快照（发型曲线会连同轮廓一起复制）。'
                      '快照完全锁定，只能通过本面板切换显示；需要写备注时用「备注」按钮')
    bl_options = {'REGISTER', 'UNDO'}

    name: bpy.props.StringProperty(default='')
    note: bpy.props.StringProperty(name='备注', default='')

    @classmethod
    def poll(cls, context):
        ob = _resolve_panel_target(context)
        if ob is None or ob.type not in {'CURVE', 'MESH'} or is_snapshot(ob):
            return False
        if ob.type == 'MESH' and mesh_snapshot_block_reason(ob):
            return False
        return True

    def execute(self, context):
        ob = bpy.data.objects.get(self.name) if self.name else None
        if ob is None:
            ob = _resolve_panel_target(context)
        if ob is None:
            self.report({'WARNING'}, '没有选中的对象')
            return {'CANCELLED'}
        if ob.type == 'MESH':
            reason = mesh_snapshot_block_reason(ob)
            if reason:
                self.report({'WARNING'}, reason)
                return {'CANCELLED'}
        snap = create_snapshot(ob, self.note)
        if snap is None:
            self.report({'WARNING'}, '创建快照失败')
            return {'CANCELLED'}
        # 拍完立刻记为「选定快照」，原对象保持可见，不打断建模
        try:
            ob[SNAP_SEL] = snap.name
        except Exception:
            pass
        # 用户看着旧快照点「拍快照」：拍的是原对象最新状态，随即切回「当前（最新）」
        try:
            if current_preview_of(ob) is not None:
                show_original(ob)
                _restore_focus(context, ob)
        except Exception:
            pass
        ver = snap.get(SNAP_VERSION, '?')
        self.report({'INFO'}, f'已拍摄快照 v{ver}')
        return {'FINISHED'}


class CH_OT_snap_show(bpy.types.Operator):
    """显示选中的快照（隐藏其它版本和原对象）"""
    bl_idname = 'curve_hair.snap_show'
    bl_label = '显示快照'
    # 纯切换查看：绝不写进 Ctrl+Z 撤销栈
    bl_options = {'REGISTER'}

    name: bpy.props.StringProperty(default='')
    toggle: bpy.props.BoolProperty(
        name='切换', default=False,
        description='若该快照正在预览，则再点一次切回原对象')

    def execute(self, context):
        snap = bpy.data.objects.get(self.name)
        if snap is None or not is_snapshot(snap):
            return {'CANCELLED'}
        uid = snap_uid_of(snap)
        src = _find_source(uid)
        # 当前是否正在预览这条快照
        try:
            is_previewing = not snap.hide_viewport
        except Exception:
            is_previewing = False

        if self.toggle and is_previewing:
            # 兼容旧脚本：再点一次切回原对象（新面板使用纯单选，不传 toggle）
            if src is not None:
                try:
                    src[SNAP_SEL] = snap.name
                except Exception:
                    pass
                show_original(src)
            else:
                # 孤儿快照没有原对象可恢复，至少把它自己收起来
                for o in snapshots_of_uid(uid):
                    try:
                        o.hide_viewport = True
                        o.hide_set(True)
                    except Exception:
                        pass
            return {'FINISHED'}

        # ---- 编辑模式无缝往返：先提交编辑，再安全切回 OBJECT
        if src is not None:
            try:
                active = getattr(context, 'active_object', None)
                mode = str(getattr(context, 'mode', 'OBJECT') or 'OBJECT')
                if active is src and mode.startswith('EDIT'):
                    try:
                        src.update_from_editmode()
                    except Exception:
                        pass
                    _RETURN_TO_EDIT.add(uid)
                    try:
                        bpy.ops.object.mode_set(mode='OBJECT')
                    except Exception:
                        pass
                    try:
                        context.view_layer.objects.active = src
                    except Exception:
                        pass
            except Exception:
                pass

        if not show_snapshot(snap):
            return {'CANCELLED'}
        if src is not None:
            global _LAST_PREVIEW_UID
            try:
                src[SNAP_SEL] = snap.name
            except Exception:
                pass
            # 尽量把 view_layer.objects.active 保持在源对象上，
            # 防止隐藏源对象后活动引用丢失。
            try:
                if context is not None and src.name in context.view_layer.objects:
                    context.view_layer.objects.active = src
            except Exception:
                pass
            # 进入查看：记录当前预览源对象与进入后的基准活动指针，
            # 既保证面板稳稳留在列表页，又能在点选别的物体时自动归位。
            _LAST_PREVIEW_UID = uid
            _WATCHED_PREVIEWS.add(uid)
            _WATCHED_BASE_ACTIVE[uid] = _obj_ptr(_raw_active_object(context))
        return {'FINISHED'}


class CH_OT_snap_show_original(bpy.types.Operator):
    """恢复显示原对象（隐藏所有快照）"""
    bl_idname = 'curve_hair.snap_show_original'
    bl_label = '显示原对象'
    # 纯切换查看：绝不写进 Ctrl+Z 撤销栈
    bl_options = {'REGISTER'}

    name: bpy.props.StringProperty(default='')

    def execute(self, context):
        ob = None
        name = getattr(self, 'name', '')
        if name:
            ob = bpy.data.objects.get(name)
        if ob is None:
            ob = _resolve_panel_target(context)
        if ob is None:
            return {'CANCELLED'}
        if is_snapshot(ob):
            ob = _find_source(snap_uid_of(ob)) or ob
        show_original(ob)
        # 切回「当前（最新）」后，若原对象可见则顺手恢复活动与选中，
        # 让用户直接就能按 G / Tab 继续编辑，无需再点一次物体。
        _restore_focus(context, ob)
        try:
            uid = MK.curve_uid(ob)
        except Exception:
            uid = ''
        if uid:
            _WATCHED_PREVIEWS.discard(uid)
            _WATCHED_BASE_ACTIVE.pop(uid, None)
            # 进入快照前在编辑模式 → 无缝切回 EDIT，让用户继续调点
            if uid in _RETURN_TO_EDIT:
                _RETURN_TO_EDIT.discard(uid)
                try:
                    visible = not ob.hide_viewport
                except Exception:
                    visible = False
                if visible:
                    try:
                        if ob.name in context.view_layer.objects:
                            context.view_layer.objects.active = ob
                            bpy.ops.object.mode_set(mode='EDIT')
                    except Exception:
                        pass
        return {'FINISHED'}


class CH_OT_snap_hide_all(bpy.types.Operator):
    """退出预览：隐藏所有快照，恢复被预览隐藏的原对象"""
    bl_idname = 'curve_hair.snap_hide_all'
    bl_label = '退出预览并恢复原对象'
    bl_description = '隐藏所有快照，并把正在预览时被隐藏的原对象恢复显示'
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        n = exit_all_previews(context)
        if n:
            self.report({'INFO'}, f'已退出 {n} 个快照预览并恢复原对象')
        else:
            self.report({'INFO'}, '当前没有正在预览的快照')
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
        if snap_is_broken(snap):
            self.report({'ERROR'}, '快照的轮廓副本已丢失，无法应用')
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
        if snap_is_broken(snap):
            self.report({'ERROR'}, '快照的轮廓副本已丢失，无法应用')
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
            _restore_focus(context, target)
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
        # 删之前先记住：正在看的快照删掉后要切回原对象，避免视口变空
        try:
            was_previewing = not snap.hide_viewport
        except Exception:
            was_previewing = False
        src = _find_source(uid)
        if not delete_snapshot(snap):
            self.report({'WARNING'}, '删除失败')
            return {'CANCELLED'}
        _WATCHED_PREVIEWS.discard(uid)
        # delete_snapshot() 内部已经清理空集合，这里不再重复调用
        if was_previewing and src is not None:
            try:
                show_original(src)
                _restore_focus(context, src)
            except Exception:
                pass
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


class CH_OT_snap_select_object(bpy.types.Operator):
    """选中快照对应的原对象（孤儿快照则选中快照本身）"""
    bl_idname = 'curve_hair.snap_select_object'
    bl_label = '选中对象'
    bl_description = '安全选中并激活快照对应的原对象；原对象已删除时选中快照本身'
    bl_options = {'REGISTER', 'UNDO'}

    name: bpy.props.StringProperty(default='')

    def execute(self, context):
        ob = bpy.data.objects.get(self.name)
        if ob is None:
            self.report({'WARNING'}, '对象不存在')
            return {'CANCELLED'}
        target = ob
        if is_snapshot(ob):
            target = _find_source(snap_uid_of(ob))
            if target is None:
                # 孤儿快照：直接预览并选中它，方便用户恢复或删除
                if not is_profile_copy(ob):
                    try:
                        show_snapshot(ob)
                    except Exception:
                        pass
                try:
                    _ensure_object_mode(ob)
                except Exception:
                    pass
                if not _select_object(context, ob):
                    return {'CANCELLED'}
                return {'FINISHED'}
        if target is None:
            self.report({'WARNING'}, '找不到对应的原对象')
            return {'CANCELLED'}
        try:
            if target.hide_viewport:
                show_original(target)
        except Exception:
            pass
        try:
            _ensure_object_mode(target)
        except Exception:
            pass
        if not _select_object(context, target):
            self.report({'WARNING'}, '选中对象失败')
            return {'CANCELLED'}
        return {'FINISHED'}


class CH_OT_snap_restore_orphan(bpy.types.Operator):
    """把孤儿快照恢复成可编辑的独立对象"""
    bl_idname = 'curve_hair.snap_restore_orphan'
    bl_label = '恢复为独立对象'
    bl_description = ('源对象已删除的快照可以恢复成普通对象：解除锁定、剥离快照属性、'
                      '移出 HC 快照集合；曲线会连轮廓副本一起恢复')
    bl_options = {'REGISTER', 'UNDO'}

    name: bpy.props.StringProperty(default='')

    def execute(self, context):
        snap = bpy.data.objects.get(self.name)
        if snap is None or not is_snapshot(snap) or is_profile_copy(snap):
            self.report({'WARNING'}, '不是可恢复的孤儿快照')
            return {'CANCELLED'}
        restored = restore_orphan_snapshot(snap)
        if restored is None:
            self.report({'WARNING'}, '恢复失败：源对象仍存在或对象无效')
            return {'CANCELLED'}
        self.report({'INFO'}, f'已恢复为独立对象：{restored.name}')
        return {'FINISHED'}


class CH_OT_snap_toggle_overview(bpy.types.Operator):
    """展开 / 折叠底部「全部快照对象」总览"""
    bl_idname = 'curve_hair.snap_toggle_overview'
    bl_label = '全部快照对象'
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        sc = getattr(context, 'scene', None)
        if sc is None:
            return {'CANCELLED'}
        cur = bool(sc.get(OVERVIEW_OPEN, False))
        sc[OVERVIEW_OPEN] = not cur
        return {'FINISHED'}



# ---------------------------------------------------------------- 面板

def _op(layout, idname, **kw):
    """layout.operator() 在算子未注册时返回 None；统一判空避免面板崩。"""
    try:
        return layout.operator(idname, **kw)
    except Exception:
        return None


def _short_time(value):
    """时间只显示 MM-DD HH:MM。"""
    t = str(value or '')
    return t[5:16] if len(t) >= 16 else t


def _snap_label(snap):
    """列表行按钮文字：版本号完整，绝不截断。"""
    ver = _version_of(snap)
    if snap_is_broken(snap):
        return f'v{ver} · 轮廓丢失'
    note = str(snap.get(SNAP_NOTE, '') or '')
    if note:
        return f'v{ver} · {note}'
    return f'v{ver} · {_short_time(snap.get(SNAP_TIME, ""))}'


def _draw_current_row(parent, ob, preview_snap):
    """列表第 1 行：「当前（最新）」= 原对象本身（单选语义）。"""
    viewing_current = preview_snap is None
    text = '当前（最新）'
    managed = False
    try:
        managed = (HS.object_type(ob) is not None
                   or HS.group_of_object(ob) is not None)
    except Exception:
        managed = False
    if managed:
        try:
            if not HS.desired_visible(ob):
                text = '当前（最新 · 视图隐藏）'
        except Exception:
            pass
    row = parent.row(align=True)
    op = _op(row, 'curve_hair.snap_show_original', text=text,
             icon='RADIOBUT_ON' if viewing_current else 'RADIOBUT_OFF',
             depress=viewing_current)
    if op is not None:
        op.name = ob.name


def _draw_snapshot_row(parent, snap, preview_snap):
    """一条快照：占满整行的单个按钮（编号完整，绝不截断）。"""
    row = parent.row(align=True)
    if snap_is_broken(snap):
        row.alert = True
    is_this = (preview_snap is not None
               and snap.name == preview_snap.name)
    op = _op(row, 'curve_hair.snap_show', text=_snap_label(snap),
             icon='RADIOBUT_ON' if is_this else 'RADIOBUT_OFF',
             depress=is_this)
    if op is not None:
        op.name = snap.name
        op.toggle = False


def _draw_selected_details(layout, snap):
    """当前选定快照的只读详情行。"""
    ver = _version_of(snap)
    text = f'v{ver} · {_short_time(snap.get(SNAP_TIME, ""))}'
    if snap.type == 'CURVE' and snap.get(SNAP_PROFILE):
        if snap_is_broken(snap):
            text += ' · 轮廓副本丢失'
        else:
            text += ' · 含轮廓'
    layout.label(text=text, icon='INFO')
    note = str(snap.get(SNAP_NOTE, '') or '')
    if note:
        layout.label(text=f'备注：{note}', icon='TEXT')


def _draw_selected_actions(layout, snap):
    """选定快照操作栏：应用 / 备注 / 删除。"""
    row = layout.row(align=True)
    if snap_is_broken(snap):
        # 真正禁用：放在独立子布局里设 enabled=False（op.enabled 对按钮无效）
        sub = row.row(align=True)
        sub.enabled = False
        op = _op(sub, 'curve_hair.snap_apply', text='应用', icon='CHECKMARK')
    else:
        op = _op(row, 'curve_hair.snap_apply', text='应用', icon='CHECKMARK')
    if op is not None:
        op.name = snap.name
    op = _op(row, 'curve_hair.snap_set_note', text='备注', icon='TEXT')
    if op is not None:
        op.name = snap.name
    op = _op(row, 'curve_hair.snap_delete', text='删除', icon='TRASH')
    if op is not None:
        op.name = snap.name


def _draw_no_snaps(layout, ob):
    """没有快照时的空状态 + 曲线 ↔ 烘焙网格关联提示（竖排，窄栏不挤）。"""
    layout.label(text='这个对象还没有快照', icon='INFO')
    peer = related_object(ob)
    if peer is None:
        return
    peer_snaps = list_snapshots(peer)
    if not peer_snaps:
        return
    layout.label(text=f'关联的「{peer.name}」有 {len(peer_snaps)} 个快照',
                 icon='INFO')
    row = layout.row(align=True)
    op = _op(row, 'curve_hair.snap_select_object',
             text='切换过去', icon='OBJECT_DATA')
    if op is not None:
        op.name = peer.name


def _draw_snapshot_object(layout, ob):
    """当前选中的是快照对象本身（含轮廓副本）。"""
    box = layout.box()
    uid = snap_uid_of(ob)
    ver = _version_of(ob)
    src = _find_source(uid)
    if is_profile_copy(ob):
        box.label(text=f'当前是轮廓副本：{ob.name}', icon='INFO')
        if src is not None:
            box.label(text=f'属于「{src.name}」的快照 v{ver}', icon='OBJECT_DATA')
            op = _op(box, 'curve_hair.snap_select_object',
                     text='选中原对象', icon='OBJECT_DATA')
            if op is not None:
                op.name = src.name
        else:
            box.label(text='原对象已删除', icon='ERROR')
        return

    box.label(text=f'当前是快照对象：{ob.name}', icon='INFO')
    box.label(text=f'版本：v{ver}', icon='OBJECT_DATA')
    if src is not None:
        box.label(text=f'源对象：{src.name}', icon='OBJECT_DATA')
        op = _op(box, 'curve_hair.snap_select_object',
                 text='选中原对象', icon='OBJECT_DATA')
        if op is not None:
            op.name = src.name
    else:
        box.label(text='原对象已删除（孤儿快照）', icon='ERROR')
        row = box.row(align=True)
        op = _op(row, 'curve_hair.snap_restore_orphan',
                 text='恢复为独立对象', icon='LOOP_BACK')
        if op is not None:
            op.name = ob.name
        op = _op(row, 'curve_hair.snap_delete',
                 text='删除此孤儿快照', icon='TRASH')
        if op is not None:
            op.name = ob.name


def _draw_overview(context, layout):
    """底部可折叠「全部快照对象」总览（严格只读，折叠状态由算子写）。"""
    owners = list_snapshot_owners()
    if not owners:
        return
    total = sum(e['count'] for e in owners)
    sc = getattr(context, 'scene', None)
    try:
        is_open = bool(sc.get(OVERVIEW_OPEN, False)) if sc is not None else False
    except Exception:
        is_open = False

    box = layout.box()
    _op(box, 'curve_hair.snap_toggle_overview',
        text=f'全部快照 ({len(owners)} 对象 · {total} 版本)',
        icon='TRIA_DOWN' if is_open else 'TRIA_RIGHT')
    if not is_open:
        return

    for ent in owners:
        row = box.row(align=True)
        src = ent['source']
        pv = ent['previewing']
        if src is not None:
            text = f"{ent['name']} ({ent['count']})"
            if pv is not None:
                text += f' [预览 v{_version_of(pv)}]'
            op = _op(row, 'curve_hair.snap_select_object',
                     text=text, icon='OBJECT_DATA')
            if op is not None:
                op.name = src.name
            continue

        snaps = snapshots_of_uid(ent['uid'])
        text = f"原对象已删 · {ent['count']} 个孤儿"
        if pv is not None:
            text += f' [预览 v{_version_of(pv)}]'
        op = _op(row, 'curve_hair.snap_select_object',
                 text=text, icon='ERROR')
        target = pv or (snaps[-1] if snaps else None)
        if op is not None and target is not None:
            op.name = target.name
        if target is not None:
            op = _op(row, 'curve_hair.snap_restore_orphan',
                     text='', icon='LOOP_BACK')
            if op is not None:
                op.name = target.name
            op = _op(row, 'curve_hair.snap_delete',
                     text='', icon='TRASH')
            if op is not None:
                op.name = target.name


class CH_PT_object_snaps(bpy.types.Panel):
    """对象快照：基于单个对象的版本快照"""
    bl_idname = 'CH_PT_object_snaps'
    bl_label = '对象快照'
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = '角色工具'
    bl_order = 2

    def draw(self, context):
        layout = self.layout

        ob = _resolve_panel_target(context)

        # ---- 当前对象
        if ob is None:
            box = layout.box()
            box.label(text='先选中一个网格或曲线对象', icon='INFO')
            _draw_overview(context, layout)
            return
        if is_snapshot(ob):
            _draw_snapshot_object(layout, ob)
            _draw_overview(context, layout)
            return
        # 骨骼对象：快照复制不了骨架 / 骨骼绑定，直接给友好提示
        if ob.type == 'ARMATURE':
            box = layout.box()
            box.label(text='骨骼对象暂不支持快照', icon='INFO')
            _draw_overview(context, layout)
            return
        # 只支持网格 / 曲线，摄像机和空物体不渲染创建 / 应用按钮
        if ob.type not in {'CURVE', 'MESH'}:
            box = layout.box()
            box.label(text='对象快照只支持网格和曲线对象', icon='INFO')
            _draw_overview(context, layout)
            return

        # 网格快照边界（纯只读）：外部父级 / 外部修改器依赖
        block_reason = mesh_snapshot_block_reason(ob) if ob.type == 'MESH' else ''

        kind = HS.object_type(ob)
        kind_label = {'curve': '发型曲线', 'mesh': '网格',
                      'profile': '轮廓'}.get(kind, ob.type.lower())
        box = layout.box()
        # 顶部当前对象：单个 label 占满 100% 宽度，绝不两列平分
        box.label(text=f'当前：{ob.name}（{kind_label}）', icon='OBJECT_DATA')
        if block_reason:
            warn = box.row()
            warn.alert = True
            warn.label(text=block_reason, icon='ERROR')

        snaps = list_snapshots(ob)
        preview_snap = current_preview_of(ob)

        if not snaps:
            # 0 个快照：不画孤零零的「当前（最新）」，直接空状态 + 关联提示
            _draw_no_snaps(box, ob)
        else:
            # 统一单选列表：第 1 行永远是「当前（最新）」，下面版本号倒序
            col = box.column(align=True)
            _draw_current_row(col, ob, preview_snap)
            for s in list(reversed(snaps)):
                _draw_snapshot_row(col, s, preview_snap)

            if preview_snap is not None:
                # 正在看某个版本：只读详情（时间 / 含轮廓 / 备注）
                _draw_selected_details(box, preview_snap)

        # ---- 操作栏：「所见即所选」
        if preview_snap is not None:
            # 看某个快照：应用 / 备注 / 删除 + 仍可拍新快照
            _draw_selected_actions(layout, preview_snap)
        # 拍快照：被边界拦截时放进独立子容器真正禁用（按钮仍显示，原因在上方）
        row = layout.row(align=True)
        sub = row.row(align=True)
        sub.enabled = not bool(block_reason)
        op = _op(sub, 'curve_hair.snap_create', text='拍快照', icon='ADD')
        if op is not None:
            op.name = ob.name

        # ---- 底部全局总览
        _draw_overview(context, layout)


classes = (
    CH_OT_snap_create,
    CH_PT_object_snaps,
    CH_OT_snap_show,
    CH_OT_snap_show_original,
    CH_OT_snap_hide_all,
    CH_OT_snap_apply,
    CH_OT_snap_delete,
    CH_OT_snap_set_note,
    CH_OT_snap_select_object,
    CH_OT_snap_restore_orphan,
    CH_OT_snap_toggle_overview,
)


def _add_handler(handlers, fn):
    """幂等挂载 handler（避免重复注册导致双触发）。"""
    try:
        if not any(h is fn for h in handlers):
            handlers.append(fn)
    except Exception:
        pass


def _remove_handler(handlers, fn):
    """按函数对象身份移除 handler（重复挂载也清干净）。"""
    try:
        while any(h is fn for h in handlers):
            for h in list(handlers):
                if h is fn:
                    handlers.remove(h)
                    break
            else:
                break
    except Exception:
        pass


def register():
    for c in classes:
        bpy.utils.register_class(c)
    _add_handler(bpy.app.handlers.depsgraph_update_post, on_depsgraph_update)
    _add_handler(bpy.app.handlers.load_post, on_load_post)


def unregister():
    global _LAST_PREVIEW_UID
    _remove_handler(bpy.app.handlers.depsgraph_update_post, on_depsgraph_update)
    _remove_handler(bpy.app.handlers.load_post, on_load_post)
    _WATCHED_PREVIEWS.clear()
    _WATCHED_BASE_ACTIVE.clear()
    _LAST_PREVIEW_UID = ''
    _RETURN_TO_EDIT.clear()
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
