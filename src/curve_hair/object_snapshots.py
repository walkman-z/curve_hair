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
    """快照父集合「HC 快照」（挂在根集合 HC 头发 下）。"""
    col = bpy.data.collections.get(SNAP_ROOT_NAME)
    if col is not None:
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
    """某个源对象的快照集合 HC_snap_<uid>。"""
    if not uid:
        return None
    name = SNAP_COLL_PREFIX + _safe_name(uid)
    col = bpy.data.collections.get(name)
    if col is not None:
        return col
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


def next_version(uid):
    """下一个版本号（单调递增，不复用）。"""
    if not uid:
        return 1
    mx = 0
    for o in bpy.data.objects:
        if o.get(SNAP_OF) == uid and not o.get(SNAP_IS_PROFILE_COPY):
            try:
                mx = max(mx, int(o.get(SNAP_VERSION, 0)))
            except Exception:
                pass
    return mx + 1


def snapshot_profile_ob(snap):
    """快照对应的轮廓副本对象（仅发型曲线）；没有返回 None。"""
    if snap is None:
        return None
    name = snap.get(SNAP_PROFILE)
    if not name:
        return None
    return bpy.data.objects.get(name)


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
    """把对象上 C&T 修改器的 Profile Object 指向 prof。"""
    if prof is None:
        return
    for m in ob.modifiers:
        if m.type != 'NODES' or m.node_group is None:
            continue
        for ident in ('Socket_3',):
            try:
                m.properties.inputs[ident]['value'] = prof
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

    ver = next_version(uid)

    # ---- 复制对象本体
    try:
        snap = ob.copy()
        snap.data = ob.data.copy() if ob.data is not None else None
    except Exception:
        return None
    col.objects.link(snap)

    base = ob.name
    snap.name = f'{SNAP_OBJ_PREFIX}{_safe_name(uid)}_v{ver:03d}'

    # ---- 快照对象【不存 hc_uid】（避免和源对象冲突）
    try:
        if MK.CURVE_UID in snap.keys():
            del snap[MK.CURVE_UID]
    except Exception:
        pass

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

    # ---- 发型曲线：复制轮廓 + 改 C&T 指向
    if ob.type == 'CURVE':
        prof, _kind = MK.curve_profile(ob)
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
                _point_c2t_at(snap, p_copy)

    _lock_snapshot(snap)
    return snap


# ---------------------------------------------------------------- 显隐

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
    """隐藏该对象的所有快照，恢复显示源对象。"""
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
    try:
        ob.hide_viewport = False
        ob.hide_set(False)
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

def apply_snapshot(snap, target):
    """把快照内容写回原对象。返回 (成功, 提示信息)。

    - 数据：target.data = snap.data.copy()（顶点组跟着 data 走，实测不会丢）
    - 修改器：清空后按快照重建
    - 轮廓（发型曲线）：用快照的轮廓副本数据【覆盖原轮廓对象】，
      C&T 指针不动 —— 如果该轮廓被多条曲线共用，会连带影响它们（预期行为）
    """
    if snap is None or target is None:
        return False, '参数为空'
    if is_snapshot(target):
        return False, '不能把快照应用到快照对象上'
    if snap.data is None:
        return False, '快照没有数据'

    # ---- 轮廓（先处理，避免曲线重建后引用失效）
    p_copy = snapshot_profile_ob(snap)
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
            old_data = orig_prof.data
            orig_prof.data = p_copy.data.copy()
            if old_data is not None and old_data.users == 0:
                try:
                    bpy.data.curves.remove(old_data)
                except Exception:
                    pass
        except Exception as e:
            return False, f'覆盖轮廓失败：{e}'

    # ---- 数据
    try:
        target.data = snap.data.copy()
    except Exception as e:
        return False, f'写回数据失败：{e}'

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

    # ---- 修正几何节点修改器的对象引用（v0.67.1）
    #
    # 坑：快照的 C&T 指向【轮廓副本】，直接照搬设置会让原对象的 C&T 也指向
    # 副本 —— 那原对象就依赖快照集合了，删快照就断。
    # 这里把「指向快照轮廓副本」的引用改回「指向原对象的轮廓」。
    _repoint_profile_refs(target, p_copy, orig_prof)

    return True, '已应用'


def _repoint_profile_refs(target, snap_prof, orig_prof):
    """把 target 上指向 snap_prof 的几何节点对象输入，改回 orig_prof。"""
    if target is None or snap_prof is None or orig_prof is None:
        return
    if orig_prof == snap_prof:
        return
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


_MOD_ATTRS = (
    'levels', 'render_levels', 'subdivision_type', 'use_limit_surface',
    'quality', 'uv_smooth', 'boundary_smooth', 'use_creases',
    'show_only_control_edges', 'use_clip', 'use_mirror_merge',
    'merge_threshold', 'mirror_object', 'use_mirror_vertex_groups',
    'use_mirror_u', 'use_mirror_v', 'offset', 'thickness',
    'use_even_offset', 'use_quality_normals', 'use_rim',
    'show_viewport', 'show_render', 'use_axis', 'use_bisect_axis',
)


def _copy_modifier_settings(src, dst):
    """把修改器设置从 src 复制到 dst（几何节点要单独处理）。"""
    if src.type == 'NODES':
        try:
            dst.node_group = src.node_group
            for item in src.node_group.interface.items_tree:
                if getattr(item, 'in_out', '') != 'INPUT':
                    continue
                ident = item.identifier
                try:
                    val = src.properties.inputs[ident]['value']
                    dst.properties.inputs[ident]['value'] = val
                except Exception:
                    pass
            return
        except Exception:
            return
    for attr in _MOD_ATTRS:
        if not hasattr(src, attr) or not hasattr(dst, attr):
            continue
        try:
            sv = getattr(src, attr)
            if isinstance(sv, (int, float, bool, str)):
                setattr(dst, attr, sv)
            elif hasattr(sv, '__len__') and not isinstance(sv, str):
                dv = getattr(dst, attr)
                for i in range(min(len(sv), len(dv))):
                    dv[i] = sv[i]
            else:
                setattr(dst, attr, sv)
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
        cleanup_empty_collection(uid)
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
        ob = context.active_object

        # ---- 当前对象
        if ob is None:
            box = layout.box()
            box.label(text='先选中一个网格或曲线对象', icon='INFO')
            return
        if is_snapshot(ob):
            box = layout.box()
            box.label(text=f'当前是快照对象：{ob.name}', icon='INFO')
            box.label(text='  请选中原对象再操作')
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
                op = row.operator('curve_hair.snap_show', text=f'v{ver:03d}',
                                  icon='RADIOBUT_ON' if visible else 'RADIOBUT_OFF',
                                  depress=visible)
                op.name = s.name
                row.label(text=short_t)
                if broken:
                    row.label(text='轮廓丢失', icon='ERROR')
                elif note:
                    row.label(text=note)
                # 备注
                op = row.operator('curve_hair.snap_set_note', text='',
                                  icon='TEXT')
                op.name = s.name
                # 删除
                op = row.operator('curve_hair.snap_delete', text='',
                                  icon='X')
                op.name = s.name

        # ---- 操作按钮
        layout.separator()
        row = layout.row(align=True)
        row.operator('curve_hair.snap_create', text='创建快照', icon='ADD')
        row.operator('curve_hair.snap_show_original', text='显示原对象',
                     icon='LOOP_BACK')

        # 提示
        if snaps:
            layout.label(text='点版本号切换显示（同时只显示一个）',
                         icon='INFO')


classes = (
    CH_OT_snap_create,
    CH_PT_object_snaps,
    CH_OT_snap_show,
    CH_OT_snap_show_original,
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
