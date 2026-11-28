"""轮廓点标记 → 转网格时自动生成锐边/缝合边。

为什么这样实现（实测依据，Blender 5.2 + 官方 Curve to Tube）：
- 5.2 的 legacy Curve 数据没有 attributes，无法把属性挂在轮廓点上并被
  Curve to Mesh 传递；所以在轮廓对象上以 ID 属性存点索引。
- Curve to Tube 的输出网格是【严格 ring-major】的：
      v = i * N + j     （i = 环号, j = 轮廓点号, N = 每环点数）
  因此纵向边（沿曲线方向的那一列）恰好满足 |a - b| == N，
  横向边是 |a-b| = 1（同环相邻）或 N-1（环闭合边），不会误判。
- N 的取法：Profile Mode = Custom 时 N = 轮廓点号数（该模式下 Profile
  Resolution 不生效，实测轮廓原样使用）；Profile Mode = Round 时
  N = Profile Resolution。
"""

import json
import math

import bpy

MARK_PROP = 'hc_marks'          # 轮廓对象上：{"seam": [i...], "sharp": [i...]}
C2T_NAME = 'Curve to Tube'


# ---------------------------------------------------------------- 标记存储

def get_marks(obj):
    """→ (seam 点索引集合, sharp 点索引集合)"""
    if obj is None:
        return set(), set()
    raw = obj.get(MARK_PROP, '')
    if not raw:
        return set(), set()
    try:
        d = json.loads(raw)
    except Exception:
        return set(), set()
    seam = {int(i) for i in (d.get('seam') or ()) if isinstance(i, (int, float))}
    sharp = {int(i) for i in (d.get('sharp') or ()) if isinstance(i, (int, float))}
    return seam, sharp


def set_marks(obj, seam, sharp):
    if obj is None:
        return
    obj[MARK_PROP] = json.dumps({'seam': sorted(seam), 'sharp': sorted(sharp)})


def has_marks(obj):
    seam, sharp = get_marks(obj)
    return bool(seam or sharp)


def toggle_mark(obj, indices, kind):
    """在给定点索引上切换某类标记（'seam' / 'sharp'）。返回切换后的状态(True=已标记)。"""
    seam, sharp = get_marks(obj)
    target = seam if kind == 'seam' else sharp
    other = sharp if kind == 'seam' else seam
    idx = [i for i in indices if i >= 0]
    if not idx:
        return False
    if all(i in target for i in idx):
        for i in idx:
            target.discard(i)
        state = False
    else:
        for i in idx:
            target.add(i)
            other.discard(i)          # 一个点只归一类
        state = True
    set_marks(obj, seam, sharp)
    return state


def remap_after_insert(obj, at_index):
    """在 at_index 之后插入了一个点：其后索引 +1。"""
    seam, sharp = get_marks(obj)
    if not seam and not sharp:
        return
    set_marks(obj,
              {i + 1 if i > at_index else i for i in seam},
              {i + 1 if i > at_index else i for i in sharp})


def remap_after_delete(obj, deleted):
    """删除了若干点：去掉它们的标记，其后索引按删除数前移。"""
    seam, sharp = get_marks(obj)
    if not seam and not sharp:
        return
    dead = set(deleted)

    def shift(i):
        if i in dead:
            return None
        return i - sum(1 for d in dead if d < i)
    set_marks(obj,
              {x for x in (shift(i) for i in seam) if x is not None},
              {x for x in (shift(i) for i in sharp) if x is not None})


# ---------------------------------------------------------------- 曲线采样（转换前）

# ---------------------------------------------------------------- 网格标边（几何判定）

def mark_longitudinal(me, polyline, seam_idx, sharp_idx, profile2d):
    """给轮廓标记点对应的【纵向边列】加锐边/缝合边。

    实测（Blender 5.2 + 官方 Curve to Tube）：
      顶点严格按 v = i*n + j 排列（i=环号, j=轮廓点号, n=轮廓点数），
      且 j 与轮廓点序号是【反序】：j = n - 1 - 轮廓点号。
      纵向边的顶点索引差恰好为 n（横向边差 1 或 n-1）。
    所以：
      列号   = min(a, b) % n
      轮廓点号 = n - 1 - 列号
    标记某轮廓点 → 把该列所有顶点对的边都加上属性。

    polyline 参数保留但不再使用（早期几何推断方案遗留）。
    返回 (锐边数, 缝合边数, 命中列数, 总列数)。
    """
    n = len(profile2d or ())
    if n < 3 or not me.edges:
        return 0, 0, 0, 0
    if len(me.vertices) % n != 0:
        return 0, 0, 0, 0
    rings = len(me.vertices) // n

    # sharp_edge 是内置属性（网格自带默认值），必须整体清零
    if 'sharp_edge' not in me.attributes:
        me.attributes.new('sharp_edge', 'BOOLEAN', 'EDGE')
    if 'use_seam' not in me.attributes:
        me.attributes.new('use_seam', 'BOOLEAN', 'EDGE')
    a_sharp = me.attributes['sharp_edge']
    a_seam = me.attributes['use_seam']
    for d in a_sharp.data:
        d.value = False
    for d in a_seam.data:
        d.value = False

    # 校验布局：差值 == n 的边应恰好 (环数-1)*n 条
    vertical = 0
    for e in me.edges:
        if abs(e.vertices[0] - e.vertices[1]) == n:
            vertical += 1
    if vertical != (rings - 1) * n:
        return 0, 0, 0, 0            # 不是规整布局：不动（宁可不动也不标错）

    n_sharp = n_seam = 0
    hit_cols = set()
    for e in me.edges:
        a, b = e.vertices
        if abs(a - b) != n:
            continue
        col = min(a, b) % n
        prof_idx = n - 1 - col
        if prof_idx in sharp_idx:
            a_sharp.data[e.index].value = True
            n_sharp += 1
            hit_cols.add(col)
        elif prof_idx in seam_idx:
            a_seam.data[e.index].value = True
            n_seam += 1
            hit_cols.add(col)
    return n_sharp, n_seam, len(hit_cols), n


# ---------------------------------------------------------------- Curve to Tube 参数

def c2t_modifier(obj):
    """对象上的 Curve to Tube 修改器（第一个），没有则 None。"""
    if obj is None:
        return None
    for m in obj.modifiers:
        if m.type == 'NODES' and m.node_group is not None and C2T_NAME in m.node_group.name:
            return m
    # 退路：任何 NODES 修改器（用户可能复制过节点组，名字带后缀）
    for m in obj.modifiers:
        if m.type == 'NODES' and m.node_group is not None:
            return m
    return None


def _input(mod, key, default=None):
    try:
        return getattr(mod.properties.inputs, key).value
    except Exception:
        return default


def profile_object_of(mod):
    ob = _input(mod, 'Socket_3')
    return ob if (ob is not None and getattr(ob, 'type', None) == 'CURVE') else None


def profile_points2d(profile_ob):
    """轮廓对象的全部点（2D），按样条顺序。"""
    if profile_ob is None or profile_ob.type != 'CURVE' or not profile_ob.data.splines:
        return []
    sp = profile_ob.data.splines[0]
    if sp.type == 'BEZIER':
        return [(bp.co.x, bp.co.y) for bp in sp.bezier_points]
    return [(p.co.x, p.co.y) for p in sp.points]


def profile_point_count(profile_ob):
    """轮廓对象实际被消费的点数（求值后的顶点数；POLY 即点数）。"""
    if profile_ob is None:
        return 0
    try:
        dg = bpy.context.evaluated_depsgraph_get()
        ev = profile_ob.evaluated_get(dg)
        me = ev.to_mesh()
        n = len(me.vertices) if me is not None else 0
        ev.to_mesh_clear()
        return n
    except Exception:
        return 0


def ring_n_of(mod):
    """每环点数 N：Custom → 轮廓点数；Round → Profile Resolution。"""
    mode = _input(mod, 'Socket_4', 'Round') or 'Round'
    if str(mode).lower().startswith('custom'):
        prof = profile_object_of(mod)
        n = profile_point_count(prof)
        if n:
            return n
    try:
        return max(3, int(_input(mod, 'Socket_2', 12) or 12))
    except Exception:
        return 12


# ---------------------------------------------------------------- 操作符

class CH_OT_marks_toggle(bpy.types.Operator):
    """给帧编辑器选中的轮廓点切换标记（锐边 / 缝合边）"""
    bl_idname = "curve_hair.marks_toggle"
    bl_label = "标记轮廓点"
    bl_options = {'REGISTER', 'UNDO'}

    kind: bpy.props.EnumProperty(items=(('SEAM', '缝合边', ''), ('SHARP', '锐边', '')))

    profile: bpy.props.StringProperty(default='')

    def execute(self, context):
        from . import profile_frame as PF
        prof = bpy.data.objects.get(self.profile) if self.profile else None
        op = PF.STATE.get('op')
        if prof is None and op is not None:
            prof = op.prof
        if prof is None:
            prof = getattr(context, 'active_object', None)
        if prof is None or prof.type != 'CURVE':
            return {'CANCELLED'}
        k = 'seam' if self.kind == 'SEAM' else 'sharp'
        # 帧编辑器里选中/悬停的点优先
        idx = []
        if op is not None and op.prof == prof:
            idx = [i for kk, i in op.sel if kk == 0]
            if not idx and op.hover is not None and op.hover[1] >= 0:
                idx = [op.hover[1]]
        if not idx:
            self.report({'INFO'}, "先选中轮廓点（帧编辑器里点选）")
            return {'CANCELLED'}
        state = toggle_mark(prof, idx, k)
        if op is not None and context.area is not None:
            context.area.tag_redraw()
        self.report({'INFO'}, f"{'已标记' if state else '已取消'} {len(idx)} 个点")
        return {'FINISHED'}


class CH_OT_marks_clear(bpy.types.Operator):
    """清除轮廓上的所有标记"""
    bl_idname = "curve_hair.marks_clear"
    bl_label = "清除轮廓标记"
    bl_options = {'REGISTER', 'UNDO'}

    profile: bpy.props.StringProperty(default='')

    def execute(self, context):
        prof = bpy.data.objects.get(self.profile) if self.profile else None
        if prof is None:
            prof = getattr(context, 'active_object', None)
        if prof is None:
            return {'CANCELLED'}
        set_marks(prof, set(), set())
        return {'FINISHED'}


class CH_OT_c2t_bake_marked(bpy.types.Operator):
    """把曲线（带 Curve to Tube）转为网格，并按轮廓点标记自动生成锐边/缝合边"""
    bl_idname = "curve_hair.c2t_bake_marked"
    bl_label = "转为网格（按标记加边）"
    bl_description = ("应用 Curve to Tube 转成网格，并把轮廓上标记的点的纵向边设为"
                      "锐边 / 缝合边。轮廓未标记时等同普通转换")
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        ob = context.active_object
        return (ob is not None and ob.type == 'CURVE' and c2t_modifier(ob) is not None)

    def execute(self, context):
        ob = context.active_object
        mod = c2t_modifier(ob)
        if mod is None:
            self.report({'WARNING'}, "当前曲线没有 Curve to Tube 修改器")
            return {'CANCELLED'}
        prof = profile_object_of(mod)
        seam, sharp = get_marks(prof)
        prof2d = profile_points2d(prof)
        name = ob.name
        try:
            with context.temp_override(object=ob, active_object=ob,
                                       selected_objects=[ob],
                                       selected_editable_objects=[ob]):
                bpy.ops.object.convert(target='MESH')
        except RuntimeError as e:
            self.report({'WARNING'}, f"转换失败: {e}")
            return {'CANCELLED'}
        ob = context.view_layer.objects.active or bpy.data.objects.get(name) or ob
        if ob.type != 'MESH':
            cand = bpy.data.objects.get(name)
            if cand is not None and cand.type == 'MESH':
                ob = cand
            else:
                self.report({'WARNING'}, "转换后没找到网格对象")
                return {'CANCELLED'}
        me = ob.data
        if not hasattr(me, 'vertices'):
            self.report({'WARNING'}, "转换结果不是网格数据")
            return {'CANCELLED'}
        if not (seam or sharp):
            self.report({'INFO'}, f"已转为网格（{len(me.vertices)} 顶点；轮廓无标记，未加边）")
            return {'FINISHED'}
        ns, nse, hit, total = mark_longitudinal(me, None, seam, sharp, prof2d)
        me.update()
        self.report({'INFO'},
                    f"已转为网格：锐边 {ns} 条、缝合边 {nse} 条"
                    f"（{len(me.vertices)} 顶点；命中 {hit}/{total} 列）")
        return {'FINISHED'}


classes = (CH_OT_marks_toggle, CH_OT_marks_clear, CH_OT_c2t_bake_marked)


def register():
    for c in classes:
        bpy.utils.register_class(c)


def unregister():
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
