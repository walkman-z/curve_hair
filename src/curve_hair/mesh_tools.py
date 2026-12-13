"""网格统一管理：细分修改器 + 着色（平滑 / 平直 / 按角度自动平滑）。

作用范围：插件管理的全部网格（分组集合内的 MESH，给「独立网格」饰品也算），
不依赖选中状态 —— 和「只看网格」「全部隐藏」的作用域一致。

Blender 5.2 事实（本机实测）：
  · mesh.use_auto_smooth / auto_smooth_angle 已被移除（4.1 起）
  · 「按角度自动平滑」= 一个几何节点修改器 ``Smooth by Angle``
      - 输入 identifier：Input_0(Mesh) / Input_1(Angle) / Socket_1(Ignore Sharpness)
      - 读值：``mod.properties.inputs['Input_1']['value']``  ← 字典下标，不是 .value
      - 算子 ``object.shade_auto_smooth`` 会顺带把面设成平滑
      - ``shade_smooth`` / ``shade_flat`` 都会【移除】该修改器
      - Angle 默认 0.5236 rad（30°），Ignore Sharpness 默认 False
  · 细分修改器类型 'SUBSURF'，关键参数 levels / render_levels /
    subdivision_type / quality / uv_smooth / boundary_smooth /
    use_limit_surface / show_only_control_edges
"""

import bpy

from . import hair_sets as HS

SMOOTH_BY_ANGLE = 'Smooth by Angle'      # 5.2 内置自动平滑节点组名
SUBDIV_TYPE = 'SUBSURF'


# ---------------------------------------------------------------- 目标收集

def _root_plugin_objects():
    """根集合里【还没分组】的插件对象（初始化样条等）。"""
    root = HS.root_collection(create=False)
    if root is None:
        return
    for ob in root.objects:
        if HS.is_snapshot(ob) or HS.is_char_root(ob):
            continue
        if HS.object_type(ob) == HS.T_PROFILE:
            continue
        if not (ob.get(HS.TYPE_TAG) or ob.get('hc_baked_from')
                or ob.get('hc_baked_from_name')):
            continue        # 不是插件对象，别碰
        yield ob


def _scan_group_collections():
    """细分/着色只扫头发子树；还没有 hair 总组时兼容旧的平铺分组。"""
    cols = HS.hair_group_collections()
    if cols:
        return cols
    return HS.group_collections()


def managed_meshes():
    """插件管理的头发网格（头发子树 + 根集合未分组头发对象）。

    v0.70.0：严格排除 body / head / cloth / item / 骨骼 等非头发集合，
    避免一键细分或平滑误伤角色身体、头部、衣服、道具。
    """
    out = []
    seen = set()
    for g in _scan_group_collections():
        for ob in g.objects:
            if HS.is_snapshot(ob):
                continue
            if ob.type != 'MESH':
                continue
            if HS.object_type(ob) == HS.T_PROFILE:
                continue
            if ob.name in seen:
                continue
            seen.add(ob.name)
            out.append(ob)
    # v0.69.0：根集合里未分组的插件对象也要纳管（和视图模式一致）
    for ob in _root_plugin_objects():
        if ob.type != 'MESH' or ob.name in seen:
            continue
        seen.add(ob.name)
        out.append(ob)
    out.sort(key=lambda o: o.name)
    return out


def managed_curves():
    """插件管理的发型曲线（头发子树 + 根集合未分组的、非轮廓）。

    v0.61.0：曲线也能加细分修改器（实测有效 —— 普通曲线 13→71 顶点、
    带倒角 288→4512、C&T 之后 39→602）。视图模式切到「只看曲线」时，
    0/1/2/3 档管的就是这些曲线的细分。
    v0.70.0：只扫头发集合子树，非头发分组里的曲线（如衣服背带）不碰。
    """
    out = []
    seen = set()
    for g in _scan_group_collections():
        for ob in g.objects:
            if HS.is_snapshot(ob):
                continue
            if ob.type != 'CURVE':
                continue
            if HS.object_type(ob) == HS.T_PROFILE:
                continue
            if ob.name in seen:
                continue
            seen.add(ob.name)
            out.append(ob)
    for ob in _root_plugin_objects():
        if ob.type != 'CURVE' or ob.name in seen:
            continue
        seen.add(ob.name)
        out.append(ob)
    out.sort(key=lambda o: o.name)
    return out


def subdiv_targets(mode=None):
    """当前视图模式下，细分按钮该管哪些对象。

      MESH  → 受管网格（含独立网格饰品）
      CURVE → 受管发型曲线
      其它  → 空（全隐藏模式不提供细分功能）
    """
    if mode is None:
        mode = HS.current_view_mode()
    if mode == 'MESH':
        return managed_meshes()
    if mode == 'CURVE':
        return managed_curves()
    return []


def shade_available(mode=None):
    """着色功能只在「只看网格」下提供。

    曲线没有面级平滑开关（只有样条 use_smooth，语义不同），
    着色对曲线没有意义，所以只在网格模式下显示。
    """
    if mode is None:
        mode = HS.current_view_mode()
    return mode == 'MESH'


# ---------------------------------------------------------------- 细分

def find_subdiv(ob):
    """对象上第一个细分修改器（网格和曲线都适用）。"""
    if ob is None:
        return None
    for m in ob.modifiers:
        if m.type == SUBDIV_TYPE:
            return m
    return None


def subdiv_info(ob):
    """(有细分?, levels, render_levels)"""
    m = find_subdiv(ob)
    if m is None:
        return False, 0, 0
    return True, int(m.levels), int(m.render_levels)


def add_subdiv(ob, levels=1, render_levels=None):
    """给对象添加细分修改器；已有则只更新层级。

    返回 (新建?, 修改器)。网格和曲线都支持 —— 追加到修改器栈【末尾】：
      · 网格上可能已挂着「Smooth by Angle」，细分排它后面更符合直觉
      · 曲线上必须排在 Curve to Tube【之后】，否则细分的是原始曲线而非管体
        （实测 C&T→SUBSURF 39→602 顶点正常；顺序反了细化的是曲线本身）
    """
    if ob is None or ob.type not in {'MESH', 'CURVE'}:
        return False, None
    if render_levels is None:
        render_levels = max(levels, 1)
    m = find_subdiv(ob)
    created = False
    if m is None:
        try:
            m = ob.modifiers.new('Subdivision', SUBDIV_TYPE)
        except Exception:
            return False, None
        created = True
    try:
        m.levels = int(levels)
        m.render_levels = int(render_levels)
    except Exception:
        pass
    return created, m


def set_subdiv_levels(levels, render_levels=None):
    """把所有【已有】细分修改器的层级设为统一值。

    返回 (改了几个对象, 跳过了几个没有细分的)。
    """
    if render_levels is None:
        render_levels = levels
    n = skipped = 0
    for ob in managed_meshes():
        m = find_subdiv(ob)
        if m is None:
            skipped += 1
            continue
        try:
            m.levels = int(levels)
            m.render_levels = int(render_levels)
            n += 1
        except Exception:
            skipped += 1
    return n, skipped


def set_subdiv_uniform(levels, render_levels=None, mode=None):
    """统一的细分设置（面板 0/1/2/3 四个按钮）。

    levels == 0  → 移除所有细分修改器
    levels  > 0  → 确保有细分修改器并把层级设为该值（缺的自动添加）

    作用对象由【当前视图模式】决定（v0.61.0）：
      MESH  → 受管网格
      CURVE → 受管发型曲线
      其它  → 不做任何事（全隐藏模式不提供细分功能）

    返回 {'removed': n, 'created': n, 'updated': n}
    """
    levels = int(levels)
    if render_levels is None:
        render_levels = max(levels, 1)
    removed = created = updated = 0
    for ob in subdiv_targets(mode):
        if levels <= 0:
            # 有 2+ 个同类修改器时也要一次清干净
            removed_any = False
            for m in list(ob.modifiers):
                if m.type != SUBDIV_TYPE:
                    continue
                try:
                    ob.modifiers.remove(m)
                    removed_any = True
                except Exception:
                    pass
            if removed_any:
                removed += 1
            continue
        m = find_subdiv(ob)
        if m is None:
            try:
                m = ob.modifiers.new('Subdivision', SUBDIV_TYPE)
            except Exception:
                continue
            created += 1
        else:
            updated += 1
        try:
            m.levels = levels
            m.render_levels = int(render_levels)
        except Exception:
            pass
    return {'removed': removed, 'created': created, 'updated': updated}


# ---------------------------------------------------------------- 着色

def find_smooth_by_angle(ob):
    """对象上的「按角度自动平滑」修改器。"""
    if ob is None:
        return None
    for m in ob.modifiers:
        if (m.type == 'NODES' and m.node_group is not None
                and SMOOTH_BY_ANGLE in m.node_group.name):
            return m
    return None


def _node_input(mod, ident, key='value', default=None):
    """读几何节点修改器输入（5.2 是字典下标，不是 .value 属性）。"""
    try:
        return mod.properties.inputs[ident][key]
    except Exception:
        return default


def _set_node_input(mod, ident, value, key='value'):
    """写几何节点修改器输入。"""
    try:
        mod.properties.inputs[ident][key] = value
        return True
    except Exception:
        return False


ANGLE_ID = 'Input_1'          # Smooth by Angle 的 Angle 输入
IGNORE_SHARP_ID = 'Socket_1'  # Ignore Sharpness
DEFAULT_ANGLE = 0.5235987901687622   # 30°


def smooth_by_angle_setup(ob, angle=None, ignore_sharpness=False):
    """确保对象有「按角度自动平滑」，并设置参数。

    返回 (新建?, 修改器)。
    ignore_sharpness=False 是刻意的默认 —— 我们要让轮廓标记出的锐边继续生效。
    """
    if ob is None or ob.type != 'MESH':
        return False, None
    m = find_smooth_by_angle(ob)
    created = False
    if m is None:
        # 用算子建（它会创建节点组并设好面的平滑标记），再调参数
        created = _add_smooth_by_angle_op(ob)
        m = find_smooth_by_angle(ob)
    if m is None:
        return False, None
    _set_node_input(m, ANGLE_ID, DEFAULT_ANGLE if angle is None else float(angle))
    _set_node_input(m, IGNORE_SHARP_ID, bool(ignore_sharpness))
    return created, m


def _find_smooth_by_angle_group():
    """场景里已有的 Smooth by Angle 几何节点组（没有返回 None）。"""
    for ng in bpy.data.node_groups:
        if ng.type == 'GEOMETRY' and SMOOTH_BY_ANGLE in ng.name:
            return ng
    return None


def _add_smooth_by_angle_op(ob):
    """创建 Smooth by Angle。

    优先直接挂场景里已有的几何节点组 —— 不需要动选区和可见性，隐藏对象
    也能处理。只有首次从资产导入时才调用官方算子（它会把面设为平滑）。
    """
    ng = _find_smooth_by_angle_group()
    if ng is not None:
        try:
            mod = ob.modifiers.new(SMOOTH_BY_ANGLE, 'NODES')
            mod.node_group = ng
            _set_faces_smooth(ob.data, True)
            return True
        except Exception:
            pass        # 退回到算子路径

    ctx = bpy.context
    try:
        prev_active = ctx.view_layer.objects.active
    except Exception:
        prev_active = None
    prev_sel = [o for o in ctx.selected_objects]

    # 隐藏对象（组被隐藏 / 用户 H）无法被算子选中，临时打开
    prev_hide_vp = bool(getattr(ob, 'hide_viewport', False))
    try:
        prev_hide_get = bool(ob.hide_get())
    except Exception:
        prev_hide_get = None
    try:
        try:
            ob.hide_viewport = False
        except Exception:
            pass
        if prev_hide_get:
            try:
                ob.hide_set(False)
            except Exception:
                pass
        for o in list(ctx.selected_objects):
            try:
                o.select_set(False)
            except Exception:
                pass
        ob.select_set(True)
        ctx.view_layer.objects.active = ob
        bpy.ops.object.shade_auto_smooth('EXEC_DEFAULT')
        return find_smooth_by_angle(ob) is not None
    except Exception:
        return False
    finally:
        # 先清空选区，再逐个恢复 —— 单个对象失败不影响其它对象
        try:
            for o in list(bpy.context.selected_objects):
                o.select_set(False)
        except Exception:
            pass
        for o in prev_sel:
            try:
                if o.name in bpy.data.objects:
                    o.select_set(True)
            except Exception:
                pass
        try:
            if prev_active is not None and prev_active.name in bpy.data.objects:
                bpy.context.view_layer.objects.active = prev_active
        except Exception:
            pass
        # 恢复对象自身的隐藏状态
        try:
            ob.hide_viewport = prev_hide_vp
        except Exception:
            pass
        if prev_hide_get is not None:
            try:
                ob.hide_set(prev_hide_get)
            except Exception:
                pass


def set_shade(mode, angle=None):
    """统一设置所有管理网格的着色。

    mode:
      'SMOOTH' → 面全平滑，移除 Smooth by Angle
      'FLAT'   → 面全平直，移除 Smooth by Angle
      'AUTO'   → 平滑 + 按角度自动平滑（保留锐边）

    v0.69.0：入口临时切回 OBJECT 模式（结束后恢复原模式）。EDIT 模式下
    直接改 mesh 数据会被退出编辑时的 BMesh 覆盖，AUTO 的算子 poll 也会失败。

    返回 {'changed': n, 'skipped': n}
    """
    changed = skipped = 0
    ctx = bpy.context
    prev_mode = ctx.mode
    try:
        prev_active = ctx.view_layer.objects.active
    except Exception:
        prev_active = None
    switched = False
    if prev_mode != 'OBJECT':
        try:
            bpy.ops.object.mode_set(mode='OBJECT')
            switched = True
        except Exception:
            pass
    try:
        for ob in managed_meshes():
            try:
                if mode == 'AUTO':
                    c, m = smooth_by_angle_setup(ob, angle=angle,
                                                ignore_sharpness=False)
                    if m is None:
                        skipped += 1
                    else:
                        changed += 1
                elif mode == 'SMOOTH':
                    _remove_sba(ob)
                    _set_faces_smooth(ob.data, True)
                    changed += 1
                elif mode == 'FLAT':
                    _remove_sba(ob)
                    _set_faces_smooth(ob.data, False)
                    changed += 1
                else:
                    skipped += 1
            except Exception:
                skipped += 1
    finally:
        if switched:
            try:
                if prev_active is not None and prev_active.name in bpy.data.objects:
                    bpy.context.view_layer.objects.active = prev_active
            except Exception:
                pass
            # bpy.context.mode 是 'EDIT_MESH' / 'EDIT_CURVE'，而
            # object.mode_set 只接受 'EDIT'（直接传 EDIT_MESH 会失败）
            restore = 'EDIT' if prev_mode.startswith('EDIT') else prev_mode
            try:
                bpy.ops.object.mode_set(mode=restore)
            except Exception:
                pass
    return {'changed': changed, 'skipped': skipped}


def _remove_sba(ob):
    """移除对象上【所有】Smooth by Angle 修改器（可能有 2+ 个）。"""
    for m in list(ob.modifiers):
        if (m.type == 'NODES' and m.node_group is not None
                and SMOOTH_BY_ANGLE in m.node_group.name):
            try:
                ob.modifiers.remove(m)
            except Exception:
                pass


def _set_faces_smooth(me, smooth):
    if me is None or not me.polygons:
        return
    me.polygons.foreach_set('use_smooth', [bool(smooth)] * len(me.polygons))
    me.update()


def shade_state(ob):
    """当前着色状态：'AUTO' / 'SMOOTH' / 'FLAT' / 'MIXED' / 'UNKNOWN'

    面板每次重绘都会调用：用短路遍历，发现第一个不一致立刻返回，
    不构造全量 Python 列表。
    """
    if ob is None or ob.type != 'MESH':
        return 'UNKNOWN'
    if find_smooth_by_angle(ob) is not None:
        return 'AUTO'
    me = ob.data
    if me is None or not me.polygons:
        return 'UNKNOWN'
    polys = me.polygons
    first = bool(polys[0].use_smooth)
    for i in range(1, len(polys)):
        if bool(polys[i].use_smooth) != first:
            return 'MIXED'
    return 'SMOOTH' if first else 'FLAT'


def common_shade_state():
    """所有管理网格的一致状态；不一致返回 'MIXED'。"""
    states = {shade_state(ob) for ob in managed_meshes()}
    if not states:
        return 'UNKNOWN'
    if len(states) == 1:
        return states.pop()
    return 'MIXED'


def auto_smooth_angle(ob):
    """读对象的自动平滑角度（度）；没有自动平滑返回 None。"""
    m = find_smooth_by_angle(ob)
    if m is None:
        return None
    rad = _node_input(m, ANGLE_ID, 'value', None)
    if rad is None:
        return None
    try:
        import math
        return math.degrees(rad)
    except Exception:
        return None


# ---------------------------------------------------------------- 算子

class CH_OT_mesh_subdiv(bpy.types.Operator):
    """统一设置细分层级（作用对象由当前视图模式决定）"""
    bl_idname = 'curve_hair.mesh_subdiv'
    bl_label = '设置细分层级'
    bl_description = ('统一设置细分：0 = 移除细分修改器，1/2/3 = 设置对应层级'
                      '（缺细分的自动添加）。只看网格时管网格，只看曲线时管曲线')
    bl_options = {'REGISTER', 'UNDO'}

    levels: bpy.props.IntProperty(name='层级', default=1, min=0, max=6)
    render_levels: bpy.props.IntProperty(name='渲染层级', default=2, min=0, max=6)

    def execute(self, context):
        mode = HS.current_view_mode()
        kind = '曲线' if mode == 'CURVE' else '网格'
        if not subdiv_targets(mode):
            self.report({'WARNING'},
                        '当前视图模式下没有可操作的对象（全隐藏模式不提供细分）')
            return {'CANCELLED'}
        if self.levels <= 0:
            r = set_subdiv_uniform(0, mode=mode)
            self.report({'INFO'},
                        f'已移除 {r["removed"]} 个{kind}的细分修改器')
            return {'FINISHED'}
        r = set_subdiv_uniform(self.levels, self.render_levels, mode=mode)
        self.report({'INFO'},
                    f'{kind}细分 {self.levels}：新增 {r["created"]} 个、'
                    f'更新 {r["updated"]} 个')
        return {'FINISHED'}


class CH_OT_mesh_shade(bpy.types.Operator):
    """统一切换所有管理网格的着色方式"""
    bl_idname = 'curve_hair.mesh_shade'
    bl_label = '着色方式'
    bl_description = ('统一切换所有插件管理网格的着色：平滑 / 平直 / 按角度自动平滑。'
                      '自动平滑会保留锐边标记')
    bl_options = {'REGISTER', 'UNDO'}

    mode: bpy.props.EnumProperty(items=(
        ('SMOOTH', '平滑', '所有面平滑着色'),
        ('FLAT', '平直', '所有面平直着色'),
        ('AUTO', '自动平滑', '平滑着色 + 按角度自动平滑（保留锐边）'),
    ), default='SMOOTH')
    angle: bpy.props.FloatProperty(name='角度', default=30.0, min=0.0, max=180.0)

    def execute(self, context):
        import math
        if not shade_available(HS.current_view_mode()):
            self.report({'WARNING'}, '着色只在「只看网格」模式下可用')
            return {'CANCELLED'}
        angle_rad = None if self.mode != 'AUTO' else math.radians(self.angle)
        r = set_shade(self.mode, angle=angle_rad)
        label = {'SMOOTH': '平滑', 'FLAT': '平直', 'AUTO': '自动平滑'}[self.mode]
        msg = f'{label}：{r["changed"]} 个网格'
        if r['skipped']:
            msg += f'（{r["skipped"]} 个跳过）'
        self.report({'INFO'}, msg)
        return {'FINISHED'}


classes = (
    CH_OT_mesh_subdiv,
    CH_OT_mesh_shade,
)


def register():
    for c in classes:
        bpy.utils.register_class(c)


def unregister():
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
