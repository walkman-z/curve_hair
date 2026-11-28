"""两段轮廓管型（v0.25）：纯 Python 扫掠，生成子网格实时预览，可烘焙。

设计（参照 HairMesh 的 core/tube.py 结构）：
  - 几何数学全在纯 Python（无 bpy 依赖的部分可直接单测）
  - 根部轮廓 → 梢部轮廓逐点 lerp（同 HairMesh 的 profAt / HCT 的 root→tip 插值）
  - 源曲线保持可编辑（CURVE 对象），生成子网格对象 <曲线名>.tube 挂在同集合
  - depsgraph 变更时按签名比对，只在曲线/轮廓/参数真的变了才重建（实时预览）
  - 拓扑参数对齐 Blender 5.2 官方 Curve to Tube：Scale / Profile Resolution /
    Resample(+Mode/Count/Length/Scale) / Consider Curve Radius / Shade Smooth
  - 不封口（Caps 不做）

数据流：
  curve.evaluated_get(dg).to_mesh()   → 沿路径有序采样点
  → 弧长均匀重采样到 K 点
  → 平行传输帧（避免扭转）
  → 每点 j: lerp(root2d[j], tip2d[j], t) → 挂在帧上
  → verts + 四边面索引（不封口）
"""

import math

import bpy

# ---- 参数（都存在源曲线对象上，纯数据，禁用插件后不丢）----
P_SCALE = 'hc2_scale'
P_RINGS = 'hc2_rings'          # Profile Resolution：截面点数
P_SMOOTH = 'hc2_smooth'
P_RESAMPLE = 'hc2_resample'
P_RS_MODE = 'hc2_rs_mode'      # 'COUNT' | 'LENGTH'
P_RS_COUNT = 'hc2_rs_count'
P_RS_LENGTH = 'hc2_rs_length'
P_RS_SCALE = 'hc2_rs_scale'
P_RADIUS = 'hc2_use_radius'
P_TWIST = 'hc2_twist'          # 梢部轮廓绕轴旋转（度）——对齐两个轮廓的起点
P_ROOT = 'hc2_root'            # 根部轮廓对象名
P_TIP = 'hc2_tip'              # 梢部轮廓对象名
P_MESH = 'hc2_mesh'            # 子网格对象名
P_TAG = 'hc2_tube'             # 源曲线标记：这是两段轮廓管型
P_MESH_TAG = 'hc2_tube_mesh'   # 子网格标记：它属于哪条曲线

# 内置默认轮廓（不依赖外部对象）：头尾同一个形状，用户自己改成不同的
# 矩形 4 点，按逆时针；数值为半宽/半厚
DEFAULT_PROFILE = [(-0.03, -0.03), (0.03, -0.03), (0.03, 0.03), (-0.03, 0.03)]
DEFAULT_ROOT = DEFAULT_PROFILE          # 兼容旧引用
DEFAULT_TIP = DEFAULT_PROFILE

DEFAULTS = {
    P_SCALE: 1.0,
    P_RINGS: 12,
    P_SMOOTH: True,
    P_RESAMPLE: True,
    P_RS_MODE: 'COUNT',
    P_RS_COUNT: 48,
    P_RS_LENGTH: 0.05,
    P_RS_SCALE: 1.0,
    P_RADIUS: True,
    P_TWIST: 0.0,
}


def params(obj):
    pr = {k: obj.get(k, v) for k, v in DEFAULTS.items()}
    pr[P_ROOT] = obj.get(P_ROOT, '')
    pr[P_TIP] = obj.get(P_TIP, '')
    pr[P_MESH] = obj.get(P_MESH, '')
    return pr


def is_tube2(obj):
    return obj is not None and obj.type == 'CURVE' and bool(obj.get(P_TAG))


# =============================================================== 纯几何（无 bpy）

def _sub(a, b):
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def _add(a, b):
    return (a[0] + b[0], a[1] + b[1], a[2] + b[2])


def _mul(a, s):
    return (a[0] * s, a[1] * s, a[2] * s)


def _dot(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _cross(a, b):
    return (a[1] * b[2] - a[2] * b[1],
            a[2] * b[0] - a[0] * b[2],
            a[0] * b[1] - a[1] * b[0])


def _norm(a):
    l = math.sqrt(_dot(a, a))
    return (a[0] / l, a[1] / l, a[2] / l) if l > 1e-12 else (0.0, 0.0, 1.0)


def poly_length(pts):
    return sum(math.dist(pts[i], pts[i + 1]) for i in range(len(pts) - 1))


def resample_polyline(pts, count):
    """按弧长均匀重采样到 count 个点（保留首尾）。"""
    if count < 2 or len(pts) < 2:
        return list(pts[:count]) if pts else []
    total = poly_length(pts)
    if total <= 1e-12:
        return [pts[0]] * count
    step = total / (count - 1)
    out = [pts[0]]
    target = step
    acc = 0.0
    i = 0
    while len(out) < count - 1 and i < len(pts) - 1:
        seg = math.dist(pts[i], pts[i + 1])
        if acc + seg >= target - 1e-12 and seg > 1e-12:
            u = (target - acc) / seg
            out.append(tuple(pts[i][k] + (pts[i + 1][k] - pts[i][k]) * u for k in range(3)))
            target += step
        else:
            acc += seg
            i += 1
    while len(out) < count:
        out.append(pts[-1])
    return out


def resample_profile(pts2d, count):
    """2D 闭合多边形按弧长均匀重采样到 count 点（起点保持 pts2d[0]）。"""
    n = len(pts2d)
    if n == 0:
        return []
    if n == count:
        return list(pts2d)
    ring = [tuple(p) for p in pts2d] + [tuple(pts2d[0])]
    segs = []
    total = 0.0
    for i in range(len(ring) - 1):
        d = math.dist(ring[i], ring[i + 1])
        segs.append(d)
        total += d
    if total <= 1e-12:
        return [tuple(pts2d[0])] * count
    out = []
    step = total / count
    acc = 0.0
    si = 0
    for k in range(count):
        target = k * step
        while si < len(segs) - 1 and acc + segs[si] < target - 1e-12:
            acc += segs[si]
            si += 1
        seg = segs[si]
        u = (target - acc) / seg if seg > 1e-12 else 0.0
        u = max(0.0, min(1.0, u))
        a, b = ring[si], ring[si + 1]
        out.append((a[0] + (b[0] - a[0]) * u, a[1] + (b[1] - a[1]) * u))
    return out


def frames(pts):
    """平行传输帧（rotation-minimizing）：返回 [(tangent, normal, binormal)]，避免扭转。"""
    n = len(pts)
    if n < 2:
        return [((0.0, 0.0, 1.0), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0))]
    tans = []
    for i in range(n):
        a = pts[max(i - 1, 0)]
        b = pts[min(i + 1, n - 1)]
        tans.append(_norm(_sub(b, a)))
    # 初始法向：与切线不平行的一个轴
    t0 = tans[0]
    ref = (0.0, 0.0, 1.0) if abs(_dot(t0, (0.0, 0.0, 1.0))) < 0.9 else (1.0, 0.0, 0.0)
    nrm = _norm(_cross(t0, ref))                    # 与切线垂直
    out = []
    prev_t = t0
    for i in range(n):
        t = tans[i]
        # 把上一帧的法向绕 (prev_t × t) 转到当前切线方向
        axis = _cross(prev_t, t)
        axis_len = math.sqrt(_dot(axis, axis))
        if axis_len > 1e-9:
            ang = math.atan2(axis_len, _dot(prev_t, t))
            ax = _mul(axis, 1.0 / axis_len)
            # Rodrigues 旋转
            c, s = math.cos(ang), math.sin(ang)
            nrm = _add(_add(_mul(nrm, c), _mul(_cross(ax, nrm), s)),
                       _mul(ax, _dot(ax, nrm) * (1 - c)))
            nrm = _norm(nrm)
        b = _norm(_cross(t, nrm))
        nrm = _norm(_cross(b, t))
        out.append((t, nrm, b))
        prev_t = t
    return out


def sweep(points, root2d, tip2d, ring_count, scale=1.0,
          radii=None, twist_deg=0.0):
    """两段轮廓扫掠。

    points: [(x,y,z)] 沿曲线的采样点（≥2）
    root2d / tip2d: [(x,y)] 截面点（会被重采样到 ring_count）
    radii: 每个曲线点的半径系数（Consider Curve Radius），None 表示全 1
    返回 (verts, faces)；faces 是四边面，不封口。
    """
    k_len = len(points)
    if k_len < 2 or ring_count < 3:
        return [], []
    root = resample_profile(root2d, ring_count)
    tip = resample_profile(tip2d, ring_count)
    fr = frames(points)
    twist = math.radians(twist_deg)
    verts = []
    for i in range(k_len):
        t = i / (k_len - 1)
        _tan, nrm, bin_ = fr[i]
        rad = (radii[i] if radii else 1.0) * scale
        c, s_ = math.cos(twist * t), math.sin(twist * t)
        for j in range(ring_count):
            px = root[j][0] + (tip[j][0] - root[j][0]) * t
            py = root[j][1] + (tip[j][1] - root[j][1]) * t
            if twist:
                px, py = px * c - py * s_, px * s_ + py * c
            verts.append((points[i][0] + bin_[0] * px * rad + nrm[0] * py * rad,
                          points[i][1] + bin_[1] * px * rad + nrm[1] * py * rad,
                          points[i][2] + bin_[2] * px * rad + nrm[2] * py * rad))
    faces = []
    for i in range(k_len - 1):
        for j in range(ring_count):
            j1 = (j + 1) % ring_count
            a = i * ring_count + j
            b = i * ring_count + j1
            c2 = (i + 1) * ring_count + j1
            d = (i + 1) * ring_count + j
            faces.append([a, b, c2, d])
    return verts, faces


# =============================================================== Blender 侧

def _walk_chain(adj, start):
    """从 start 沿边走到端点，返回有序顶点索引。"""
    order, seen = [start], {start}
    cur = start
    while True:
        nxt = next((v for v in adj.get(cur, ()) if v not in seen), None)
        if nxt is None:
            return order
        order.append(nxt)
        seen.add(nxt)
        cur = nxt


def _ordered_curve_chains(obj, dg):
    """沿曲线路径有序的采样点，按 spline 拆分（多 spline / spline 分离合并都支持）。
    返回 [[(x,y,z), ...], ...]——每个连通分量（=一条 spline）一条链。"""
    try:
        ev = obj.evaluated_get(dg)
        me = ev.to_mesh()
    except Exception:
        return []
    try:
        if me is None or not me.vertices:
            return []
        adj = {}
        for e in me.edges:
            a, b = e.vertices
            adj.setdefault(a, []).append(b)
            adj.setdefault(b, []).append(a)
        # 连通分量（一个 spline = 一条链；曲线闭合时无端点，从任意点起走完一圈）
        seen, chains = set(), []
        for v in adj:
            if v in seen:
                continue
            stack, comp = [v], []
            while stack:
                cur = stack.pop()
                if cur in seen:
                    continue
                seen.add(cur)
                comp.append(cur)
                stack.extend(adj.get(cur, ()))
            if len(comp) < 2:
                continue
            cset = set(comp)
            start = next((x for x in comp if len([n for n in adj.get(x, ()) if n in cset]) == 1), comp[0])
            order = _walk_chain(adj, start)
            chains.append([(me.vertices[i].co.x, me.vertices[i].co.y, me.vertices[i].co.z)
                           for i in order])
        return chains
    finally:
        try:
            ev.to_mesh_clear()
        except Exception:
            pass


def _ordered_curve_points(obj, dg):
    """兼容单链调用：返回第一条链。"""
    ch = _ordered_curve_chains(obj, dg)
    return ch[0] if ch else []


def _profile_points(obj, dg):
    """轮廓对象 → 2D 点列（第一条样条，闭合与否都按环处理）。"""
    if obj is None or obj.type != 'CURVE' or not obj.data.splines:
        return []
    sp = obj.data.splines[0]
    if sp.type == 'BEZIER':
        return [(bp.co.x, bp.co.y) for bp in sp.bezier_points]
    return [(p.co.x, p.co.y) for p in sp.points]


def _radii_along(obj, count):
    """曲线点半径（Consider Curve Radius）：按索引线性取样到 count 个。"""
    if obj is None or obj.type != 'CURVE' or not obj.data.splines:
        return None
    sp = obj.data.splines[0]
    src = ([bp.radius for bp in sp.bezier_points] if sp.type == 'BEZIER'
           else [p.radius for p in sp.points])
    if not src:
        return None
    if all(abs(r - 1.0) < 1e-6 for r in src):
        return None                       # 全 1：不用半径
    n = len(src)
    out = []
    for i in range(count):
        f = (i / (count - 1)) * (n - 1) if count > 1 else 0.0
        k = min(int(f), n - 2) if n > 1 else 0
        u = f - k
        a = src[k]
        b = src[min(k + 1, n - 1)]
        out.append(a + (b - a) * u)
    return out


def _signature(curve, dg, pr):
    """重建判定签名：每条链的点、轮廓点、参数。"""
    chains = _ordered_curve_chains(curve, dg)
    root = bpy.data.objects.get(pr[P_ROOT]) if pr[P_ROOT] else None
    tip = bpy.data.objects.get(pr[P_TIP]) if pr[P_TIP] else None
    rpts = _profile_points(root, dg) if root is not None else list(DEFAULT_PROFILE)
    tpts = _profile_points(tip, dg) if tip is not None else list(DEFAULT_PROFILE)
    chain_sig = tuple(
        (len(ch), tuple(round(c, 5) for p in ch[:2] for c in p),
         tuple(round(c, 5) for p in ch[-2:] for c in p))
        for ch in chains)
    sig = (chain_sig,
           len(rpts), tuple(round(c, 5) for p in rpts[:3] for c in p),
           len(tpts), tuple(round(c, 5) for p in tpts[:3] for c in p),
           tuple(pr[k] for k in (P_SCALE, P_RINGS, P_RESAMPLE, P_RS_MODE,
                                 P_RS_COUNT, P_RS_LENGTH, P_RS_SCALE, P_RADIUS, P_TWIST)))
    return chains, sig


_cache = {}       # curve 名 -> 上次签名


def rebuild(curve, dg=None, force=False):
    """重建子网格（原地重填，不换数据块）。返回子网格对象或 None。"""
    if not is_tube2(curve):
        return None
    dg = dg or bpy.context.evaluated_depsgraph_get()
    pr = params(curve)
    chains, sig = _signature(curve, dg, pr)
    if not force and _cache.get(curve.name) == sig:
        return _child_of(curve, pr)
    _cache[curve.name] = sig
    root = bpy.data.objects.get(pr[P_ROOT]) if pr[P_ROOT] else None
    tip = bpy.data.objects.get(pr[P_TIP]) if pr[P_TIP] else None
    rpts = _profile_points(root, dg) if root is not None else list(DEFAULT_PROFILE)
    tpts = _profile_points(tip, dg) if tip is not None else list(DEFAULT_PROFILE)
    if len(rpts) < 3:
        rpts = list(DEFAULT_PROFILE)
    if len(tpts) < 3:
        tpts = list(DEFAULT_PROFILE)
    rings = max(3, int(pr[P_RINGS]))
    verts, faces = [], []
    for pts in chains:
        if len(pts) < 2:
            continue
        # Resample（对齐 C&T）
        if pr[P_RESAMPLE]:
            if pr[P_RS_MODE] == 'COUNT':
                k = max(2, int(pr[P_RS_COUNT]))
            else:
                length = max(1e-4, float(pr[P_RS_LENGTH]))
                k = max(2, int(poly_length(pts) / length) + 1)
            pts = resample_polyline(pts, k)
        radii = _radii_along(curve, len(pts)) if pr[P_RADIUS] else None
        v, f = sweep(pts, rpts, tpts, rings,
                     scale=float(pr[P_SCALE]),
                     radii=[r * pr[P_RS_SCALE] for r in radii] if radii else None,
                     twist_deg=float(pr[P_TWIST]))
        if not v:
            continue
        base = len(verts)
        verts.extend(v)
        faces.extend([[i + base for i in fc] for fc in f])
    if not verts:
        return _child_of(curve, pr)
    child = _child_of(curve, pr, create=True)
    me = child.data
    me.clear_geometry()
    me.from_pydata(verts, [], faces)
    me.validate()
    if pr[P_SMOOTH]:
        for p in me.polygons:
            p.use_smooth = True
    me.update()
    return child


def _child_of(curve, pr=None, create=False):
    pr = pr or params(curve)
    name = pr.get(P_MESH)
    child = bpy.data.objects.get(name) if name else None
    if child is not None and child.type == 'MESH':
        return child
    if not create:
        return None
    # 建子网格：同集合、命名 <曲线名>.tube
    me = bpy.data.meshes.new(curve.name + '_tube')
    child = bpy.data.objects.new(curve.name + '.tube', me)
    child[P_MESH_TAG] = curve.name
    cols = curve.users_collection
    (cols[0] if cols else bpy.context.scene.collection).objects.link(child)
    curve[P_MESH] = child.name
    return child


def detach(curve):
    """删掉子网格与标记（烘焙/清理用）。"""
    pr = params(curve)
    child = bpy.data.objects.get(pr.get(P_MESH, '') or '')
    if child is not None:
        me = child.data
        bpy.data.objects.remove(child, do_unlink=True)
        if me.users == 0:
            bpy.data.meshes.remove(me)
    if P_MESH in curve:
        del curve[P_MESH]
    _cache.pop(curve.name, None)


# =============================================================== 实时预览

_rebuilding = [False]


def _depsgraph_update(scene, depsgraph):
    """曲线/轮廓/参数变了就重建子网格（带签名短路，不动就不算）。"""
    if _rebuilding[0]:
        return
    try:
        curves = [o for o in bpy.data.objects if is_tube2(o)]
        if not curves:
            return
        _rebuilding[0] = True
        try:
            for c in curves:
                try:
                    rebuild(c, depsgraph)
                except Exception:
                    pass
        finally:
            _rebuilding[0] = False
    except Exception:
        pass


# =============================================================== 操作符

class CH_OT_hair2_add(bpy.types.Operator):
    """给选中的曲线加上两段轮廓管型（根部轮廓 → 梢部轮廓，实时子网格预览）"""
    bl_idname = "curve_hair.hair2_add"
    bl_label = "两段轮廓管型"
    bl_description = ("把选中曲线变成两段轮廓管型：根部/梢部两个轮廓沿长度插值，"
                      "实时生成子网格；参数与 Curve to Tube 对齐（Scale/Profile Resolution/Resample）")
    bl_options = {'REGISTER', 'UNDO'}

    root: bpy.props.StringProperty(default='', description='根部轮廓对象名（留空=当前轮廓面板的轮廓）')
    tip: bpy.props.StringProperty(default='', description='梢部轮廓对象名（留空=同根部）')

    @classmethod
    def poll(cls, context):
        return context.active_object is not None and context.active_object.type == 'CURVE'

    def execute(self, context):
        curve = context.active_object
        root = bpy.data.objects.get(self.root) if self.root else None
        if root is None:
            from .items import active_item, is_item
            cand = active_item(context, 'profile')
            root = cand if is_item(cand, 'profile') else None      # 也允许 None → 用内置默认
        tip = bpy.data.objects.get(self.tip) if self.tip else root
        curve[P_TAG] = True
        curve[P_ROOT] = root.name if root is not None else ''
        curve[P_TIP] = tip.name if tip is not None else ''
        for k, v in DEFAULTS.items():
            if k not in curve:
                curve[k] = v
        child = rebuild(curve, force=True)
        if child is None:
            self.report({'WARNING'}, "子网格生成失败")
            return {'CANCELLED'}
        child.select_set(False)
        bpy.ops.ed.undo_push(message="两段轮廓管型")
        self.report({'INFO'}, f"已添加：{curve.name} → {child.name}")
        return {'FINISHED'}


class CH_OT_hair2_bake(bpy.types.Operator):
    """把子网格烘焙成独立的网格对象（去掉源曲线与预览子网格）"""
    bl_idname = "curve_hair.hair2_bake"
    bl_label = "烘焙为网格"
    bl_description = "把两段轮廓管型的子网格复制成独立网格对象，并移除源曲线与预览子网格"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return is_tube2(context.active_object)

    def execute(self, context):
        curve = context.active_object
        child = _child_of(curve)
        if child is None:
            self.report({'WARNING'}, "没有可烘焙的子网格")
            return {'CANCELLED'}
        me = child.data.copy()
        ob = bpy.data.objects.new(curve.name, me)
        ob['hc_hair'] = True                      # 作为普通 M 类发型（mesh）
        cols = curve.users_collection
        (cols[0] if cols else context.scene.collection).objects.link(ob)
        detach(curve)
        bpy.data.objects.remove(curve, do_unlink=True)
        for o in bpy.data.objects:
            o.select_set(False)
        ob.select_set(True)
        context.view_layer.objects.active = ob
        bpy.ops.ed.undo_push(message="烘焙两段轮廓管型")
        self.report({'INFO'}, f"已烘焙为网格：{ob.name}")
        return {'FINISHED'}


class CH_OT_hair2_rebuild(bpy.types.Operator):
    """强制重建两段轮廓管型的子网格"""
    bl_idname = "curve_hair.hair2_rebuild"
    bl_label = "重建管型网格"
    bl_options = {'REGISTER'}

    @classmethod
    def poll(cls, context):
        return is_tube2(context.active_object)

    def execute(self, context):
        c = context.active_object
        _cache.pop(c.name, None)
        rebuild(c, force=True)
        return {'FINISHED'}


classes = (CH_OT_hair2_add, CH_OT_hair2_bake, CH_OT_hair2_rebuild)


def register():
    for c in classes:
        bpy.utils.register_class(c)
    if _depsgraph_update not in bpy.app.handlers.depsgraph_update_post:
        bpy.app.handlers.depsgraph_update_post.append(_depsgraph_update)


def unregister():
    if _depsgraph_update in bpy.app.handlers.depsgraph_update_post:
        bpy.app.handlers.depsgraph_update_post.remove(_depsgraph_update)
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
