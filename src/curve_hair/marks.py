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

def curve_polyline(curve_obj):
    """曲线对象 → (点列表, 切线列表)。直接读曲线数据，不受修改器影响。

    必须在 convert 之前调用：转换后曲线数据就没了。
    """
    if curve_obj is None or curve_obj.type != 'CURVE':
        return [], []
    pts = []
    tmp_data = None
    if curve_obj.modifiers or curve_obj.mode == 'EDIT':
        # 有修改器 / 编辑中：借独立副本求值（副本没有修改器，且带着编辑中的坐标）
        try:
            tmp_data = curve_obj.data.copy()
        except Exception:
            tmp_data = None
    data = tmp_data or curve_obj.data
    tmp = bpy.data.objects.new('__mk_probe', data)
    bpy.context.scene.collection.objects.link(tmp)
    try:
        dg = bpy.context.evaluated_depsgraph_get()
        ev = tmp.evaluated_get(dg)
        me = ev.to_mesh()
        if me is not None:
            pts = _ordered_chains(me)
        ev.to_mesh_clear()
    except Exception:
        pts = []
    finally:
        try:
            bpy.data.objects.remove(tmp, do_unlink=True)
        except Exception:
            pass
        if tmp_data is not None:
            try:
                if tmp_data.users == 0:
                    bpy.data.curves.remove(tmp_data)
            except Exception:
                pass
    return pts, _tangents(pts)


def _ordered_chains(me):
    """mesh 的边 → 连通分量 → 每链有序点列（一个 spline 一条链）。"""
    adj = {}
    for e in me.edges:
        a, b = e.vertices
        adj.setdefault(a, []).append(b)
        adj.setdefault(b, []).append(a)
    seen, out = set(), []
    for v in adj:
        if v in seen:
            continue
        stack, comp = [v], []
        while stack:
            c = stack.pop()
            if c in seen:
                continue
            seen.add(c)
            comp.append(c)
            stack.extend(adj.get(c, ()))
        if len(comp) < 2:
            continue
        cs = set(comp)
        start = next((x for x in comp
                      if len([n for n in adj.get(x, ()) if n in cs]) == 1), comp[0])
        order, vis = [start], {start}
        cur = start
        while True:
            nx = next((n for n in adj.get(cur, ()) if n not in vis), None)
            if nx is None:
                break
            order.append(nx)
            vis.add(nx)
            cur = nx
        out.extend((me.vertices[i].co.x, me.vertices[i].co.y, me.vertices[i].co.z)
                   for i in order)
    return out


def _tangents(pts):
    out = []
    n = len(pts)
    for i in range(n):
        a = pts[max(i - 1, 0)]
        b = pts[min(i + 1, n - 1)]
        d = (b[0] - a[0], b[1] - a[1], b[2] - a[2])
        L = math.sqrt(d[0] ** 2 + d[1] ** 2 + d[2] ** 2) or 1.0
        out.append((d[0] / L, d[1] / L, d[2] / L))
    return out


def _nearest(pts, p):
    best, bd = 0, float('inf')
    for i, q in enumerate(pts):
        d = (p[0] - q[0]) ** 2 + (p[1] - q[1]) ** 2 + (p[2] - q[2]) ** 2
        if d < bd:
            bd, best = d, i
    return best


def _frame_at(pts, tans, p):
    """点 p 处：切线 t、离曲线点的偏移在截面基上的 (u, w) 分量。"""
    i = _nearest(pts, p)
    t = tans[i]
    q = pts[i]
    off = (p[0] - q[0], p[1] - q[1], p[2] - q[2])
    ax = (1.0, 0.0, 0.0) if abs(t[0]) < 0.9 else (0.0, 1.0, 0.0)
    d = ax[0] * t[0] + ax[1] * t[1] + ax[2] * t[2]
    u = (ax[0] - t[0] * d, ax[1] - t[1] * d, ax[2] - t[2] * d)
    L = math.sqrt(u[0] ** 2 + u[1] ** 2 + u[2] ** 2) or 1.0
    u = (u[0] / L, u[1] / L, u[2] / L)
    w = (t[1] * u[2] - t[2] * u[1],
         t[2] * u[0] - t[0] * u[2],
         t[0] * u[1] - t[1] * u[0])
    return t, (off[0] * u[0] + off[1] * u[1] + off[2] * u[2],
               off[0] * w[0] + off[1] * w[1] + off[2] * w[2])


# ---------------------------------------------------------------- 网格标边（几何判定）

def mark_longitudinal(me, polyline, seam_idx, sharp_idx, profile2d=None):
    """按【几何方向】给纵向边加锐边/缝合边（不依赖顶点索引顺序）。

    纵向边 = 方向与曲线局部切线夹角小（沿管身）；横向边 = 绕截面。
    纵向边按连通分量聚成"列"，再按截面角度与轮廓点配对，
    于是"轮廓第 j 点被标记"→"第 j 列整列加边"。

    返回 (锐边数, 缝合边数, 命中列数, 总列数)。
    """
    pts, tans = polyline
    if not pts or not me.edges:
        return 0, 0, 0, 0
    # sharp_edge 是内置属性（网格创建时已带默认值），必须整体清零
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

    # 1) 分环：每个顶点按"最近的曲线采样点索引"归到一圈截面
    #    （这比"边方向 vs 切线"稳：急弯处切线变化快，方向判据会断链，
    #      把一列拆成碎片，进而配错轮廓点）
    ring_of = {}
    for v in me.vertices:
        co = v.co
        ring_of[v.index] = _nearest(pts, (co.x, co.y, co.z))

    # 2) 纵向边 = 连接【相邻两环】的边；同环的边是横向边
    longs = []
    for e in me.edges:
        a, b = e.vertices
        ra, rb = ring_of.get(a), ring_of.get(b)
        if ra is None or rb is None or ra == rb:
            continue
        if abs(ra - rb) > 2:                # 跨太多环：不是同一列的相邻段
            continue
        longs.append(e)
    if not longs:
        return 0, 0, 0, 0

    # 3) 纵向边 → 连通分量 = 列（每列是沿管身的一条边链）
    adj = {}
    for e in longs:
        a, b = e.vertices
        adj.setdefault(a, []).append(b)
        adj.setdefault(b, []).append(a)
    seen, cols = set(), []
    for v in adj:
        if v in seen:
            continue
        stack, vs = [v], []
        while stack:
            c = stack.pop()
            if c in seen:
                continue
            seen.add(c)
            vs.append(c)
            stack.extend(adj.get(c, ()))
        if vs:
            cols.append(vs)
    if not cols:
        return 0, 0, 0, 0

    # 3) 列 → 轮廓点：在【同一圈截面】上统一算角度
    #
    # 为什么必须用同一圈：每列各自用自己的切线构造 (u, w) 基，切线变化时
    # 手性/朝向可能翻转，导致"按角度排序"的整体顺序错乱（直管没问题，
    # 弯曲管会错位）。做法：把顶点按"最近曲线点索引"分组成环，取含列数
    # 最多的那一环作参照，在它上面统一算每列角度，再与轮廓点按角度配对。
    ring_of = {}
    by_ring = {}
    for k, vs in enumerate(cols):
        for v in vs:
            co = me.vertices[v].co
            r = _nearest(pts, (co.x, co.y, co.z))
            ring_of[v] = r
            by_ring.setdefault(r, {})[k] = v
    ref_ring, ref_best = None, -1
    for r, m_cols in by_ring.items():
        if len(m_cols) > ref_best:
            ref_best, ref_ring = len(m_cols), r
    if ref_ring is None or ref_best <= 0:
        return 0, 0, 0, 0
    ref_cols = by_ring[ref_ring]
    ref_t = tans[ref_ring]
    ref_q = pts[ref_ring]
    ax = (1.0, 0.0, 0.0) if abs(ref_t[0]) < 0.9 else (0.0, 1.0, 0.0)
    dproj = ax[0] * ref_t[0] + ax[1] * ref_t[1] + ax[2] * ref_t[2]
    u_ax = (ax[0] - ref_t[0] * dproj, ax[1] - ref_t[1] * dproj, ax[2] - ref_t[2] * dproj)
    L = math.sqrt(u_ax[0] ** 2 + u_ax[1] ** 2 + u_ax[2] ** 2) or 1.0
    u_ax = (u_ax[0] / L, u_ax[1] / L, u_ax[2] / L)
    w_ax = (ref_t[1] * u_ax[2] - ref_t[2] * u_ax[1],
            ref_t[2] * u_ax[0] - ref_t[0] * u_ax[2],
            ref_t[0] * u_ax[1] - ref_t[1] * u_ax[0])
    angles = {}
    for k, v in ref_cols.items():
        co = me.vertices[v].co
        off = (co.x - ref_q[0], co.y - ref_q[1], co.z - ref_q[2])
        angles[k] = math.atan2(off[0] * w_ax[0] + off[1] * w_ax[1] + off[2] * w_ax[2],
                               off[0] * u_ax[0] + off[1] * u_ax[1] + off[2] * u_ax[2])

    n = len(cols)
    prof = [(i, math.atan2(p[1], p[0])) for i, p in enumerate(profile2d or ())]
    col_to_prof = {}
    if len(prof) == n and len(angles) == n:
        # 两侧都是环状有序：按角度排序后找一个旋转量，使总角差最小
        by_col = sorted(range(n), key=lambda k: angles[k])
        by_prof = sorted(prof, key=lambda x: x[1])
        ca = [angles[k] for k in by_col]
        pa = [a for _i, a in by_prof]

        def cost(r):
            s = 0.0
            for k in range(n):
                s += abs((ca[k] - pa[(k + r) % n] + math.pi) % (2 * math.pi) - math.pi)
            return s
        best_r = min(range(n), key=cost)
        for k in range(n):
            col_to_prof[by_col[k]] = by_prof[(k + best_r) % n][0]
    else:
        # 点数不一致：每列取角度最近的轮廓点
        for k in range(n):
            a = angles.get(k)
            if a is None:
                co = me.vertices[cols[k][0]].co
                _t, (ou, ow) = _frame_at(pts, tans, (co.x, co.y, co.z))
                a = math.atan2(ow, ou)
            best, bd = 0, 1e9
            for i, pa2 in prof:
                dd = abs((a - pa2 + math.pi) % (2 * math.pi) - math.pi)
                if dd < bd:
                    bd, best = dd, i
            col_to_prof[k] = best

    # 4) 标边
    col_edges = {k: [] for k in range(n)}
    col_of_v = {}
    for k, vs in enumerate(cols):
        for v in vs:
            col_of_v[v] = k
    for e in longs:
        a, b = e.vertices
        col_edges[col_of_v.get(a, -1)].append(e)

    n_sharp = n_seam = 0
    hit = 0
    for k in range(n):
        pi = col_to_prof.get(k)
        want_sharp = pi in sharp_idx
        want_seam = pi in seam_idx
        if not (want_sharp or want_seam):
            continue
        hit += 1
        for e in col_edges.get(k, ()):
            if want_sharp:
                a_sharp.data[e.index].value = True
                n_sharp += 1
            else:
                a_seam.data[e.index].value = True
                n_seam += 1
    return n_sharp, n_seam, hit, n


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
        # 转换前先采样曲线路径（convert 之后曲线数据就没了）
        poly = curve_polyline(ob)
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
        ns, nse, hit, total = mark_longitudinal(me, poly, seam, sharp, prof2d)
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
