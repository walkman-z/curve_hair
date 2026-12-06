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

def managed_meshes():
    """插件管理的全部网格对象（分组集合内、非轮廓）。"""
    out = []
    seen = set()
    for g in HS.group_collections():
        for ob in g.objects:
            if ob.type != 'MESH':
                continue
            if HS.object_type(ob) == HS.T_PROFILE:
                continue
            if ob.name in seen:
                continue
            seen.add(ob.name)
            out.append(ob)
    out.sort(key=lambda o: o.name)
    return out


# ---------------------------------------------------------------- 细分

def find_subdiv(ob):
    """对象上第一个细分修改器。"""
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


def add_subdiv(ob, levels=1, render_levels=None, on_top=True):
    """给对象添加细分修改器；已有则只更新层级。

    返回 (新建?, 修改器)。

    放在修改器栈【末尾】：
      · 烘焙出的网格上可能已挂着「Smooth by Angle」，细分排它后面更符合直觉
        （先细分再按角度判平滑）
      · 网格对象上一般只剩 Smooth by Angle，追加到末尾不会打乱别的
    """
    if ob is None or ob.type != 'MESH':
        return False, None
    if render_levels is None:
        render_levels = max(levels, 2)
    m = find_subdiv(ob)
    created = False
    if m is None:
        m = ob.modifiers.new('Subdivision', SUBDIV_TYPE)
        if not on_top:
            while ob.modifiers[-1] != m:
                bpy.ops.object.modifier_move_up(
                    {'object': ob}, modifier=m.name)
        created = True
    m.levels = int(levels)
    m.render_levels = int(render_levels)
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


def add_subdiv_all(levels=1, render_levels=None):
    """给所有缺细分的网格添加；已有的更新层级。返回 (新增数, 更新数)。"""
    created = updated = 0
    for ob in managed_meshes():
        c, _m = add_subdiv(ob, levels, render_levels)
        if c:
            created += 1
        else:
            updated += 1
    return created, updated


def remove_subdiv_all():
    """移除所有网格上的细分修改器。返回移除的对象数。"""
    n = 0
    for ob in managed_meshes():
        m = find_subdiv(ob)
        if m is None:
            continue
        try:
            ob.modifiers.remove(m)
            n += 1
        except Exception:
            pass
    return n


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


def _add_smooth_by_angle_op(ob):
    """用官方算子创建 Smooth by Angle（后台也要能跑）。"""
    prev_active = bpy.context.view_layer.objects.active
    prev_sel = [o for o in bpy.context.selected_objects]
    try:
        for o in bpy.context.selected_objects:
            o.select_set(False)
        ob.select_set(True)
        bpy.context.view_layer.objects.active = ob
        bpy.ops.object.shade_auto_smooth('EXEC_DEFAULT')
        return True
    except Exception:
        return False
    finally:
        try:
            for o in prev_sel:
                if o.name in bpy.data.objects:
                    o.select_set(True)
            bpy.context.view_layer.objects.active = prev_active
        except Exception:
            pass


def set_shade(mode, angle=None):
    """统一设置所有管理网格的着色。

    mode:
      'SMOOTH' → 面全平滑，移除 Smooth by Angle
      'FLAT'   → 面全平直，移除 Smooth by Angle
      'AUTO'   → 平滑 + 按角度自动平滑（保留锐边）

    返回 {'changed': n, 'skipped': n}
    """
    changed = skipped = 0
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
    return {'changed': changed, 'skipped': skipped}


def _remove_sba(ob):
    m = find_smooth_by_angle(ob)
    if m is not None:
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
    """当前着色状态：'AUTO' / 'SMOOTH' / 'FLAT' / 'MIXED' / 'UNKNOWN'"""
    if ob is None or ob.type != 'MESH':
        return 'UNKNOWN'
    if find_smooth_by_angle(ob) is not None:
        return 'AUTO'
    me = ob.data
    if me is None or not me.polygons:
        return 'UNKNOWN'
    flags = [p.use_smooth for p in me.polygons]
    if all(flags):
        return 'SMOOTH'
    if not any(flags):
        return 'FLAT'
    return 'MIXED'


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
    """统一设置所有管理网格的细分层级"""
    bl_idname = 'curve_hair.mesh_subdiv'
    bl_label = '设置细分层级'
    bl_description = '把所有插件管理网格的细分修改器设为该层级（无细分的跳过）'
    bl_options = {'REGISTER', 'UNDO'}

    levels: bpy.props.IntProperty(name='层级', default=1, min=0, max=6)
    render_levels: bpy.props.IntProperty(name='渲染层级', default=2, min=0, max=6)

    def execute(self, context):
        n, skipped = set_subdiv_levels(self.levels, self.render_levels)
        self.report({'INFO'}, f'已设置 {n} 个网格的细分层级'
                              f'（跳过 {skipped} 个没有细分的）')
        return {'FINISHED'}


class CH_OT_mesh_subdiv_add(bpy.types.Operator):
    """为所有网格添加细分修改器（已有的更新层级）"""
    bl_idname = 'curve_hair.mesh_subdiv_add'
    bl_label = '添加细分'
    bl_description = '给所有插件管理网格添加细分修改器；已有细分的更新层级'
    bl_options = {'REGISTER', 'UNDO'}

    levels: bpy.props.IntProperty(name='层级', default=1, min=0, max=6)
    render_levels: bpy.props.IntProperty(name='渲染层级', default=2, min=0, max=6)

    def execute(self, context):
        created, updated = add_subdiv_all(self.levels, self.render_levels)
        self.report({'INFO'}, f'新增细分 {created} 个，更新 {updated} 个')
        return {'FINISHED'}


class CH_OT_mesh_subdiv_remove(bpy.types.Operator):
    """移除所有网格上的细分修改器"""
    bl_idname = 'curve_hair.mesh_subdiv_remove'
    bl_label = '移除细分'
    bl_description = '移除所有插件管理网格上的细分修改器'
    bl_options = {'REGISTER', 'UNDO'}

    def invoke(self, context, event):
        return context.window_manager.invoke_confirm(
            self, event, title='移除细分',
            message='移除所有管理网格上的细分修改器？此操作可用 Ctrl+Z 撤销',
            confirm_text='移除')

    def execute(self, context):
        n = remove_subdiv_all()
        self.report({'INFO'}, f'已移除 {n} 个网格的细分修改器')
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
    CH_OT_mesh_subdiv_add,
    CH_OT_mesh_subdiv_remove,
    CH_OT_mesh_shade,
)


def register():
    for c in classes:
        bpy.utils.register_class(c)


def unregister():
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
