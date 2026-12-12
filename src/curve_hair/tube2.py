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
P_ROOT = 'hc2_root'            # 根部轮廓对象名（留空 = 用内置）
P_TIP = 'hc2_tip'              # 梢部轮廓对象名（留空 = 用内置）
P_ROOT_UID = 'hc2_root_uid'    # 根部轮廓持久 UID（改名后仍能找到）
P_TIP_UID = 'hc2_tip_uid'      # 梢部轮廓持久 UID（改名后仍能找到）
P_PTS_ROOT = 'hc2_pts_root'    # 内置根部轮廓点列（JSON，留空 = DEFAULT_PROFILE）
P_PTS_TIP = 'hc2_pts_tip'      # 内置梢部轮廓点列（JSON，同上）
P_MESH = 'hc2_mesh'            # 子网格对象名
P_TAG = 'hc2_tube'             # 源曲线标记：这是两段轮廓管型
P_MESH_TAG = 'hc2_tube_mesh'   # 子网格标记：它属于哪条曲线
TAG_BOUND = 'hc2_is_bound'     # 绑标记（HairCurveToolkit 的 TAG_BOUND 同款）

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


def builtin_profile(obj, which='root'):
    """对象上存的内置轮廓点列；没有则返回默认方形。"""
    import json
    key = P_PTS_ROOT if which == 'root' else P_PTS_TIP
    raw = obj.get(key, '')
    if raw:
        try:
            pts = json.loads(raw)
            if isinstance(pts, list) and len(pts) >= 3:
                return [(float(p[0]), float(p[1])) for p in pts]
        except Exception:
            pass
    return list(DEFAULT_PROFILE)


def set_builtin_profile(obj, which, pts):
    import json
    key = P_PTS_ROOT if which == 'root' else P_PTS_TIP
    obj[key] = json.dumps([[float(x), float(y)] for x, y in pts])


def params(obj):
    pr = {k: obj.get(k, v) for k, v in DEFAULTS.items()}
    pr[P_ROOT] = obj.get(P_ROOT, '')
    pr[P_TIP] = obj.get(P_TIP, '')
    pr[P_MESH] = obj.get(P_MESH, '')
    return pr


def is_tube2(obj):
    return obj is not None and obj.type == 'CURVE' and bool(obj.get(P_TAG))


# ------------------------------------------------------------ 外部轮廓关联

def profile_uid(ob):
    """外部轮廓对象的持久 UID（marks.ensure_uid；失败返回 ''）。"""
    if ob is None:
        return ''
    try:
        from . import marks as MK
        return MK.ensure_uid(ob) or ''
    except Exception:
        return ''


def _object_by_uid(uid):
    if not uid:
        return None
    for ob in bpy.data.objects:
        try:
            if ob.get('hc_uid') == uid:
                return ob
        except Exception:
            pass
    return None


def external_profile(curve, name_key, uid_key):
    """取外部轮廓对象。

    优先按 UID 找（改名不丢关联），没记录 UID 或找不到时再按名字兜底。
    返回 CURVE 对象或 None（None = 用内置轮廓）。
    """
    if curve is None:
        return None
    uid = curve.get(uid_key, '') or ''
    ob = _object_by_uid(uid)
    if ob is not None and ob.type == 'CURVE':
        return ob
    name = curve.get(name_key, '') or ''
    ob = bpy.data.objects.get(name) if name else None
    if ob is not None and ob.type == 'CURVE':
        return ob
    return None


def _resolved_profiles(curve):
    """(根部轮廓, 梢部轮廓) —— 最近一次解析结果。"""
    return (external_profile(curve, P_ROOT, P_ROOT_UID),
            external_profile(curve, P_TIP, P_TIP_UID))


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
          radii=None, twists=None, twist_deg=0.0):
    """两段轮廓扫掠。

    points: [(x,y,z)] 沿曲线的采样点（≥2）
    root2d / tip2d: [(x,y)] 截面点（会被重采样到 ring_count）
    radii: 每个曲线点的半径系数（曲线点的 radius 属性）
    twists: 每个曲线点的倾斜（弧度，曲线点的 tilt 属性），绕切线旋转截面
    twist_deg: 整体扭转（梢部相对根部的额外旋转，度）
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
        tilt = twists[i] if twists else 0.0        # Blender 的 tilt 已是弧度
        ang = tilt + twist * t
        c, s_ = math.cos(ang), math.sin(ang)
        for j in range(ring_count):
            px = root[j][0] + (tip[j][0] - root[j][0]) * t
            py = root[j][1] + (tip[j][1] - root[j][1]) * t
            if ang:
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


def _chains_from_mesh(me):
    """一整个 mesh 的边 → 连通分量 → 每条链的有序点列。

    一个 spline = 一条链（Blender 把每条 spline 求值成一条独立边链）。
    闭合 spline 无端点：从任意点起走完一圈。
    """
    adj = {}
    for e in me.edges:
        a, b = e.vertices
        adj.setdefault(a, []).append(b)
        adj.setdefault(b, []).append(a)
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
        start = next((x for x in comp
                      if len([n for n in adj.get(x, ()) if n in cset]) == 1), comp[0])
        order = _walk_chain(adj, start)
        chains.append([(me.vertices[i].co.x, me.vertices[i].co.y, me.vertices[i].co.z)
                       for i in order])
    return chains


def _ordered_curve_chains(obj, dg=None):
    """每条 spline 的路径点（不经过修改器）。

    两种求值路径，按对象有没有修改器决定：
    - 无修改器：直接 obj.evaluated_get(dg).to_mesh()
      ← Edit Mode 下只有这条能拿到【编辑中的最新坐标】
        （实测 data.copy() 副本读到的还是旧点）
    - 有修改器：临时对象共享 data（天然无修改器），Object Mode 下准确

    返回 [[(x,y,z), ...], ...]（局部坐标，与对象矩阵同一空间）。
    """
    if obj is None or obj.type != 'CURVE' or not obj.data.splines:
        return []
    dg2 = bpy.context.evaluated_depsgraph_get()
    if not obj.modifiers:
        # 直接求值本对象：Edit Mode 也能拿到最新几何
        ev = None
        me = None
        try:
            ev = obj.evaluated_get(dg2)
            me = ev.to_mesh()
            if me is None or not me.edges:
                return []
            return _chains_from_mesh(me)
        except Exception:
            return []
        finally:
            # 必须对【同一个已求值对象】to_mesh_clear；重新 evaluated_get
            # 在对象被删/改名时会拿到另一个实例，旧临时网格泄漏。
            try:
                if ev is not None and me is not None:
                    ev.to_mesh_clear()
            except Exception:
                pass
    # 有修改器：借临时对象（共享 data）只求曲线本身
    tmp = bpy.data.objects.new('__hc2_path_probe', obj.data)
    tmp.hide_render = True
    bpy.context.scene.collection.objects.link(tmp)
    ev = None
    me = None
    try:
        ev = tmp.evaluated_get(bpy.context.evaluated_depsgraph_get())
        me = ev.to_mesh()
        if me is None or not me.edges:
            return []
        return _chains_from_mesh(me)
    except Exception:
        return []
    finally:
        try:
            if ev is not None and me is not None:
                ev.to_mesh_clear()
        except Exception:
            pass
        try:
            bpy.data.objects.remove(tmp, do_unlink=True)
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


def _per_point_values(curve, chain_index, count, attr):
    """按链取曲线点的逐点属性（radius / tilt），线性重采样到 count 个。
    返回 None 表示该属性全为默认值（不参与）。"""
    if curve is None or curve.type != 'CURVE':
        return None
    if chain_index >= len(curve.data.splines):
        return None
    sp = curve.data.splines[chain_index]
    src = ([getattr(bp, attr) for bp in sp.bezier_points] if sp.type == 'BEZIER'
           else [getattr(p, attr) for p in sp.points])
    if not src:
        return None
    default = 1.0 if attr == 'radius' else 0.0
    if all(abs(v - default) < 1e-6 for v in src):
        return None                        # 全默认：不用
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


def _radii_along(obj, count, chain_index=0):
    return _per_point_values(obj, chain_index, count, 'radius')


def _tilts_along(obj, count, chain_index=0):
    return _per_point_values(obj, chain_index, count, 'tilt')


def _signature(curve, dg, pr):
    """重建判定签名：每条链的所有点、轮廓所有点、参数。

    v0.68.0：以前只采样曲线首尾 2 点、轮廓前 3 点 —— 拖动中间控制点、
    编辑 4 点以后的外部轮廓都不触发刷新。现在完整参与签名。
    """
    chains = _ordered_curve_chains(curve, dg)
    root, tip = _resolved_profiles(curve)
    rpts = _profile_points(root, dg) if root is not None else builtin_profile(curve, 'root')
    tpts = _profile_points(tip, dg) if tip is not None else builtin_profile(curve, 'tip')
    chain_sig = tuple(
        (len(ch), tuple(round(c, 5) for p in ch for c in p))
        for ch in chains)
    # 逐链的 radius / tilt（改这两个也要重建）
    rt_sig = []
    for ci, ch in enumerate(chains):
        rr = _radii_along(curve, max(2, len(ch)), ci)
        tt = _tilts_along(curve, max(2, len(ch)), ci)
        rt_sig.append((tuple(round(v, 5) for v in rr) if rr else None,
                       tuple(round(v, 5) for v in tt) if tt else None))
    bp = (tuple(round(c, 5) for p in builtin_profile(curve, 'root') for c in p),
          tuple(round(c, 5) for p in builtin_profile(curve, 'tip') for c in p))
    sig = (chain_sig, tuple(rt_sig), bp,
           len(rpts), tuple(round(c, 5) for p in rpts for c in p),
           len(tpts), tuple(round(c, 5) for p in tpts for c in p),
           tuple(pr[k] for k in (P_SCALE, P_RINGS, P_RESAMPLE, P_RS_MODE,
                                 P_RS_COUNT, P_RS_LENGTH, P_RS_SCALE, P_RADIUS, P_TWIST)),
           # 曲线自身的 use_path（影响子对象排布）
           bool(curve.data.use_path),
           # 平滑开关也参与（只改着色、不重建就不会生效）
           bool(curve.get(P_SMOOTH, True)))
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
    root, tip = _resolved_profiles(curve)
    rpts = _profile_points(root, dg) if root is not None else builtin_profile(curve, 'root')
    tpts = _profile_points(tip, dg) if tip is not None else builtin_profile(curve, 'tip')
    if len(rpts) < 3:
        rpts = builtin_profile(curve, 'root')
    if len(tpts) < 3:
        tpts = builtin_profile(curve, 'tip')
    rings = max(3, int(pr[P_RINGS]))
    verts, faces = [], []
    for ci, pts in enumerate(chains):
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
        radii = _radii_along(curve, len(pts), ci) if pr[P_RADIUS] else None
        tilts = _tilts_along(curve, len(pts), ci)
        # 曲线点半径全 1.0 时 _radii_along 返回 None（表示「无逐点半径」），
        # 但 Resample Scale 仍要生效 —— 用等值列表补齐。
        rs_scale = float(pr[P_RS_SCALE])
        if radii is not None:
            radii = [r * rs_scale for r in radii]
        elif abs(rs_scale - 1.0) > 1e-9:
            radii = [rs_scale] * len(pts)
        v, f = sweep(pts, rpts, tpts, rings,
                     scale=float(pr[P_SCALE]),
                     radii=radii,
                     twists=tilts,
                     twist_deg=float(pr[P_TWIST]))
        if not v:
            continue
        base = len(verts)
        verts.extend(v)
        faces.extend([[i + base for i in fc] for fc in f])
    if not verts:
        # 曲线被删空 / 退化：清掉子网格里的旧几何，不残留上一次的模型
        child = _child_of(curve, pr)
        if child is not None and child.type == 'MESH':
            me = child.data
            try:
                me.clear_geometry()
                me.update()
            except Exception:
                pass
        return child
    # 顶点写【局部坐标】：子网格已挂成曲线的子对象，父级变换（位移/旋转/
    # 缩放）由 Blender 自动应用，顶点只需曲线局部空间的坐标。
    pass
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
    # 按名字找不到（源曲线/子网格被改名）：先从子对象里复用带标记的网格，
    # 否则每次重建都会再建一个 <曲线名>.tube，越堆越多。
    for c in list(getattr(curve, 'children', ()) or ()):
        try:
            if c.type == 'MESH' and c.get(P_MESH_TAG):
                _bind_to_curve(c, curve)
                c[P_MESH_TAG] = curve.name
                curve[P_MESH] = c.name
                pr[P_MESH] = c.name
                return c
        except Exception:
            pass
    # 名字残留但对象已删（用户手删/上次清理）：清掉标记，下面重建
    if name and child is None:
        try:
            if P_MESH in curve:
                del curve[P_MESH]
        except Exception:
            pass
        pr[P_MESH] = ''
    if not create:
        return None
    # 建子网格：同集合、命名 <曲线名>.tube
    me = bpy.data.meshes.new(curve.name + '_tube')
    child = bpy.data.objects.new(curve.name + '.tube', me)
    child[P_MESH_TAG] = curve.name
    cols = curve.users_collection
    (cols[0] if cols else bpy.context.scene.collection).objects.link(child)
    # 防误操作 + 子对象绑定（HairCurveToolkit 的 _bind_mesh_to_hair 同款：
    # parent = hair，matrix_parent_inverse / matrix_basis 全设 Identity）
    child.hide_select = True
    _bind_to_curve(child, curve)
    curve[P_MESH] = child.name
    return child


def _bound_child(curve):
    """反查绑定到这条曲线的子网格（HCT 的 _bound_mesh）。"""
    for ob in bpy.data.objects:
        if ob.get(TAG_BOUND) and ob.get(P_MESH_TAG) == curve.name:
            return ob
    name = curve.get(P_MESH)
    ob = bpy.data.objects.get(name) if name else None
    return ob if (ob is not None and ob.type == 'MESH') else None


def _unbind(child):
    """解除绑定（HCT 的 _unbind_mesh）：先断开 parent 再删。"""
    if child is None:
        return
    try:
        child.parent = None
    except Exception:
        pass
    try:
        if TAG_BOUND in child.keys():
            del child[TAG_BOUND]
    except Exception:
        pass


def _bind_to_curve(child, curve):
    """把子网格挂成曲线的子对象。

    关键防护：曲线数据的 use_path（路径动画）开着时，Blender 会把子对象
    摆到路径上的位置（实测 matrix_world 被改写成路径某点坐标 → 网格整体偏移，
    且任何 Identity/补偿都会被每帧覆盖）。所以绑定时关掉它并提示。
    """
    was_path = bool(curve.data.use_path)
    if was_path:
        curve.data.use_path = False
        print(f'[curve_hair] 已关闭 {curve.name} 的路径动画（use_path）：'
              f'它会让管型子网格偏离曲线。如需保留请告知。')
    try:
        child.parent = curve
        child.matrix_parent_inverse.identity()
        child.matrix_basis.identity()
        child.location = (0.0, 0.0, 0.0)
        child.rotation_euler = (0.0, 0.0, 0.0)
        child.scale = (1.0, 1.0, 1.0)
        child[TAG_BOUND] = True
    finally:
        if was_path:
            curve.data.use_path = False      # 保持关闭：开着就会偏移


def detach(curve):
    """删掉子网格与标记（烘焙/清理用）。"""
    pr = params(curve)
    child = bpy.data.objects.get(pr.get(P_MESH, '') or '')
    if child is not None:
        _unbind(child)
        me = child.data
        bpy.data.objects.remove(child, do_unlink=True)
        if me.users == 0:
            bpy.data.meshes.remove(me)
    if P_MESH in curve:
        del curve[P_MESH]
    _cache.pop(curve.name, None)


# =============================================================== 实时预览

_rebuilding = [False]


# 待重建的曲线名（handler 只登记，真正重建放到定时器里）
_pending = set()
TIMER_DELAY = 0.06          # 去抖：拖点时合并成一次重建


@bpy.app.handlers.persistent
def _depsgraph_update(scene, depsgraph):
    """曲线/轮廓/参数变了就登记待重建，由定时器去抖后执行。

    为什么不在 handler 里直接重建：重建要用临时对象求值曲线路径
    （见 _ordered_curve_chains），而在 depsgraph 回调里增删对象不安全。
    """
    if _rebuilding[0]:
        return
    try:
        if not _pending and _cache is None:
            return
        hit = False
        for o in bpy.data.objects:
            if is_tube2(o):
                _pending.add(o.name)
                hit = True
        if hit and not bpy.app.timers.is_registered(_flush):
            bpy.app.timers.register(_flush, first_interval=TIMER_DELAY)
    except Exception:
        pass


def _flush():
    """定时器：把登记的曲线重建一遍（签名没变的会直接跳过）。"""
    # 先清理孤儿：源曲线已被删除、但子网格还在。
    # 注意：曲线【改名】后标记里还是旧名字，但 parent 仍指向有效的 tube2
    # 曲线 —— 这种情况是改名而不是删除，必须自动同步标记，绝不能删网格。
    try:
        for ob in list(bpy.data.objects):
            owner = ob.get(P_MESH_TAG)
            if not owner:
                continue
            if bpy.data.objects.get(owner) is not None:
                continue
            par = ob.parent
            if par is not None and is_tube2(par):
                try:
                    ob[P_MESH_TAG] = par.name
                    par[P_MESH] = ob.name
                except Exception:
                    pass
                continue
            _unbind(ob)
            me = ob.data
            bpy.data.objects.remove(ob, do_unlink=True)
            if me is not None and me.users == 0:
                bpy.data.meshes.remove(me)
    except Exception:
        pass
    names = list(_pending)
    _pending.clear()
    if not names:
        return None
    _rebuilding[0] = True
    try:
        for n in names:
            ob = bpy.data.objects.get(n)
            if ob is not None and is_tube2(ob):
                try:
                    rebuild(ob)
                except Exception as e:
                    print(f'[curve_hair] tube2 重建失败 {n}: {e!r}')
    finally:
        _rebuilding[0] = False
    return None


# =============================================================== 内置轮廓编辑

EDITOR_PREFIX = 'HC2_内置轮廓_'
HIDDEN_COLL_NAME = 'HC2_临时轮廓编辑'


def _hidden_collection():
    """内置轮廓编辑对象专用的隐藏集合（Outliner 里排除、视图层禁用）。"""
    col = bpy.data.collections.get(HIDDEN_COLL_NAME)
    if col is None:
        col = bpy.data.collections.new(HIDDEN_COLL_NAME)
        bpy.context.scene.collection.children.link(col)
        col.hide_viewport = True
        col.hide_render = True
        # Outliner 里也看不到（视图层排除）
        try:
            lc = bpy.context.view_layer.layer_collection.children.get(HIDDEN_COLL_NAME)
            if lc is not None:
                lc.exclude = True
        except Exception:
            pass
    return col


def drop_editor_objects():
    """删除所有内置轮廓编辑用的临时对象与隐藏集合（编辑结束/取消时调用）。"""
    col = bpy.data.collections.get(HIDDEN_COLL_NAME)
    if col is None:
        return
    for ob in list(col.objects):
        data = ob.data
        bpy.data.objects.remove(ob, do_unlink=True)
        try:
            if data is not None and data.users == 0:
                bpy.data.curves.remove(data)
        except Exception:
            pass
    try:
        bpy.data.collections.remove(col)
    except Exception:
        pass


def editor_object(curve, which='root'):
    """取/建这条曲线的内置轮廓编辑对象（隐藏的临时曲线，帧编辑器在上面工作）。
    which: 'root' / 'tip'。编辑器改完点「应用」写回对象属性。"""
    name = f'{EDITOR_PREFIX}{which}_{curve.name}'
    ob = bpy.data.objects.get(name)
    pts = builtin_profile(curve, which)
    if ob is None:
        cu = bpy.data.curves.new(name, 'CURVE')
        cu.dimensions = '2D'
        sp = cu.splines.new('POLY')
        sp.points.add(len(pts) - 1)
        for i, (x, y) in enumerate(pts):
            sp.points[i].co = (x, y, 0.0, 1.0)
        sp.use_cyclic_u = True
        ob = bpy.data.objects.new(name, cu)
        _hidden_collection().objects.link(ob)
        ob.hide_viewport = True
        ob.hide_select = True
        ob[T2_EDITOR] = curve.name
        ob[T2_EDITOR_WHICH] = which
    else:
        # 已有：同步点列（对象属性可能被外部改过）
        if not ob.data.splines:
            sp = ob.data.splines.new('POLY')
            sp.points.add(max(0, len(pts) - 1))
            sp.use_cyclic_u = True
        sp = ob.data.splines[0]
        n = len(sp.points)
        if len(pts) > n:
            sp.points.add(len(pts) - n)
        elif len(pts) < n:
            # 缩点：POLY 样条不能逐点删除，只能重建（否则残留多余点）
            ob.data.splines.clear()
            sp = ob.data.splines.new('POLY')
            sp.points.add(max(0, len(pts) - 1))
            sp.use_cyclic_u = True
        for i, (x, y) in enumerate(pts[:len(sp.points)]):
            sp.points[i].co = (x, y, 0.0, 1.0)
    return ob


def apply_from_editor(curve, which='root'):
    """把编辑对象的点列写回曲线的内置轮廓属性。"""
    ob = bpy.data.objects.get(f'{EDITOR_PREFIX}{which}_{curve.name}')
    if ob is None or not ob.data.splines:
        return False
    sp = ob.data.splines[0]
    pts = [(p.co.x, p.co.y) for p in sp.points]
    if len(pts) < 3:
        return False
    set_builtin_profile(curve, which, pts)
    _cache.pop(curve.name, None)
    rebuild(curve, force=True)
    return True


T2_EDITOR = 'hc2_editor_for'
T2_EDITOR_WHICH = 'hc2_editor_which'


def _invoke_profile_editor(profile_name):
    """拉起帧编辑器（单独成函数，便于测试/热重载替换）。"""
    return bpy.ops.curve_hair.profile_frame_edit('INVOKE_DEFAULT',
                                                 profile=profile_name)


def start_builtin_edit(curve, which='root'):
    """打开帧编辑器编辑内置轮廓；失败时清理临时对象/集合。

    返回 {'FINISHED'} 或 {'CANCELLED'}。只有帧编辑器真的进入 modal
    （返回 {'RUNNING_MODAL'}）才设置 on_end，否则临时编辑对象和
    `HC2_临时轮廓编辑` 集合会残留，污染后续会话。
    """
    from . import profile_frame as PF
    ob = editor_object(curve, which)
    curve_name = curve.name

    def on_end(_ctx, commit):
        """帧编辑器关闭时：确认则写回并重建，然后删掉临时对象（不留在场景里）。"""
        try:
            c2 = bpy.data.objects.get(curve_name)
            if c2 is not None:
                if commit:
                    apply_from_editor(c2, which)
                else:
                    # 取消：丢弃改动
                    _cache.pop(c2.name, None)
        finally:
            drop_editor_objects()

    try:
        res = _invoke_profile_editor(ob.name)
    except Exception:
        drop_editor_objects()
        return {'CANCELLED'}
    if res != {'RUNNING_MODAL'}:
        drop_editor_objects()
        return {'CANCELLED'}
    PF.STATE['on_end'] = on_end
    return {'FINISHED'}


class CH_OT_hair2_edit_builtin(bpy.types.Operator):
    """编辑这条曲线的内置轮廓（根部或梢部）：打开帧编辑器，改完自动写回"""
    bl_idname = "curve_hair.hair2_edit_builtin"
    bl_label = "编辑内置轮廓"
    bl_description = ("在帧编辑器里编辑内置轮廓（无需外部轮廓物体），改完自动应用"
                      "到这条曲线的所有 spline（多 spline 共用同一轮廓）")
    bl_options = {'REGISTER', 'UNDO'}

    which: bpy.props.EnumProperty(
        name='Which', default='ROOT',
        items=(('ROOT', '根部', ''), ('TIP', '梢部', '')))

    @classmethod
    def poll(cls, context):
        # 帧编辑器只能在 3D 视口里 modal 运行；其它区域（属性编辑器/控制台）
        # 调起会立刻失败并留下临时对象。
        area = getattr(context, 'area', None)
        return (area is not None and area.type == 'VIEW_3D'
                and is_tube2(context.active_object))

    def execute(self, context):
        curve = context.active_object
        if curve is None:
            self.report({'WARNING'}, "没有活动曲线")
            return {'CANCELLED'}
        which = 'root' if self.which == 'ROOT' else 'tip'
        res = start_builtin_edit(curve, which)
        if res == {'FINISHED'}:
            return {'FINISHED'}
        self.report({'WARNING'}, "帧编辑器未启动（请在 3D 视口中操作），已清理临时轮廓对象")
        return {'CANCELLED'}


class CH_OT_hair2_apply_builtin(bpy.types.Operator):
    """把内置轮廓编辑对象的改动应用回曲线"""
    bl_idname = "curve_hair.hair2_apply_builtin"
    bl_label = "应用内置轮廓"
    bl_options = {'REGISTER', 'UNDO'}

    which: bpy.props.EnumProperty(
        name='Which', default='ROOT',
        items=(('ROOT', '根部', ''), ('TIP', '梢部', '')))

    @classmethod
    def poll(cls, context):
        return is_tube2(context.active_object)

    def execute(self, context):
        curve = context.active_object
        which = 'root' if self.which == 'ROOT' else 'tip'
        if apply_from_editor(curve, which):
            self.report({'INFO'}, "内置轮廓已应用")
            return {'FINISHED'}
        self.report({'WARNING'}, "没有可应用的编辑对象")
        return {'CANCELLED'}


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
        # 同时记 UID：外部轮廓改名后仍能找到（名字只作兜底）
        curve[P_ROOT_UID] = profile_uid(root)
        curve[P_TIP_UID] = profile_uid(tip)
        for k, v in DEFAULTS.items():
            if k not in curve:
                curve[k] = v
        child = rebuild(curve, force=True)
        if child is None:
            self.report({'WARNING'}, "子网格生成失败")
            return {'CANCELLED'}
        child.select_set(False)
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
        # 子网格顶点是曲线的局部坐标，直接沿用曲线的世界矩阵，
        # 烘焙结果才不会瞬移回原点。
        ob.matrix_world = curve.matrix_world.copy()
        cols = curve.users_collection
        (cols[0] if cols else context.scene.collection).objects.link(ob)
        detach(curve)
        bpy.data.objects.remove(curve, do_unlink=True)
        # 只取消当前视图层里能选中的对象：对 exclude=True 集合里的对象
        # 调 select_set() 会直接抛错。
        for o in list(context.selected_objects):
            try:
                o.select_set(False)
            except Exception:
                pass
        ob.select_set(True)
        context.view_layer.objects.active = ob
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


classes = (CH_OT_hair2_add, CH_OT_hair2_bake, CH_OT_hair2_rebuild,
           CH_OT_hair2_edit_builtin, CH_OT_hair2_apply_builtin)


def register():
    for c in classes:
        bpy.utils.register_class(c)
    if _depsgraph_update not in bpy.app.handlers.depsgraph_update_post:
        bpy.app.handlers.depsgraph_update_post.append(_depsgraph_update)


def unregister():
    # 用 while 而不是 if：热重载期间若 handler 被重复挂上，一次清干净。
    while _depsgraph_update in bpy.app.handlers.depsgraph_update_post:
        bpy.app.handlers.depsgraph_update_post.remove(_depsgraph_update)
    # 注销定时器：否则热重载后旧模块的 _flush 还会在后台跑一次，
    # 用旧代码重建网格（且持有已失效的 _cache）。
    try:
        if bpy.app.timers.is_registered(_flush):
            bpy.app.timers.unregister(_flush)
    except Exception:
        pass
    _pending.clear()
    _cache.clear()
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
