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
BAKED_FROM = 'hc_baked_from'    # 网格对象上：来源曲线的【持久 UID】（v0.63.0）
BAKED_FROM_NAME = 'hc_baked_from_name'   # 兼容/兜底：来源曲线名（旧文件只有这个）
CURVE_UID = 'hc_uid'            # 曲线对象上：持久 UID（改名不变，存文件后不变）
MARK_MOD_TAG = 'hc_mark_mod'    # 我们复制到网格对象上的后续修改器
C2T_NAME = 'Curve to Tube'

# 快照对象标记（与 hair_sets / object_snapshots 保持一致）。
# marks 被 hair_sets 反向引用，这里不 import，避免循环依赖。
SNAP_OF_TAG = 'hc_snap_of'
SNAP_PROFILE_COPY = 'hc_snap_profile_copy'


def _is_snapshot_object(ob):
    """快照对象（含轮廓副本）不参与 UID 冲突判定 / 烘焙网格查找。"""
    if ob is None:
        return False
    try:
        return bool(ob.get(SNAP_OF_TAG)) or bool(ob.get(SNAP_PROFILE_COPY))
    except Exception:
        return False


def _has_dup_suffix(name):
    """Blender 自动去重名：`hair.001` / `hair.002`。"""
    s = str(name or '')
    i = s.rfind('.')
    return i > 0 and s[i + 1:].isdigit()


def _uid_base(uid):
    """UID 形如 `<分配时的对象名>#<序号>`，取出对象名部分。"""
    s = str(uid or '')
    return s.rsplit('#', 1)[0] if '#' in s else s


def _mesh_points_at(uid, name):
    """是否已有烘焙网格指向 (uid, name) —— 用来判断谁才是 UID 的原主人。"""
    if not uid or not name:
        return False
    try:
        for m in bpy.data.objects:
            if m.type != 'MESH' or _is_snapshot_object(m):
                continue
            if m.get(BAKED_FROM) == uid and m.get(BAKED_FROM_NAME) == name:
                return True
    except Exception:
        pass
    return False


def _fresh_uid(ob):
    """给对象分配一个新的、全文件唯一的 UID（不覆盖任何其他对象）。"""
    i = 1
    base = ob.name
    while any(o is not ob and o.get(CURVE_UID) == f'{base}#{i}'
              for o in bpy.data.objects):
        i += 1
    uid = f'{base}#{i}'
    try:
        ob[CURVE_UID] = uid
    except Exception:
        return ''
    return uid


def ensure_uid(ob):
    """取得/分配对象的持久 UID。

    为什么需要：网格靠 `hc_baked_from` 记住「我是由哪条曲线烘出来的」。
    以前存的是【名字】，曲线一改名关联就断了 —— 实测会导致
      1) 收纳曲线时找不到它的烘焙网格（网格留在外面）
      2) 再次烘焙不覆盖旧网格，而是新建一个（产生重复对象）
    UID 存在对象自定义属性里，改名不影响、存盘后保留。

    v0.68.0：Shift+D 复制对象会连自定义属性一起复制，导致两条曲线共用
    同一个 hc_uid。这里检测「其他非快照对象持有相同 UID」并给副本重新
    分配新 UID，保证原曲线和它的烘焙网格不被复制品劫持。
    """
    if ob is None:
        return ''
    uid = ob.get(CURVE_UID)
    if not uid:
        return _fresh_uid(ob)

    # 快照/轮廓副本本来就不该有 hc_uid（object_snapshots 会删掉）；
    # 万一旧文件里有，也不参与冲突判定。
    if _is_snapshot_object(ob):
        return uid

    others = [o for o in bpy.data.objects
              if o is not ob and o.get(CURVE_UID) == uid
              and not _is_snapshot_object(o)]
    if not others:
        return uid

    # 谁保留原 UID？
    #   1) 某个对象有烘焙网格明确记录着它的名字 → 它才是原主人
    #   2) UID 里编码的「分配时对象名」-> 名字匹配者优先
    #   3) 否则看名字：不带 .001 后缀的是原对象，带后缀的是复制品
    base = _uid_base(uid)
    keeper = None
    for o in others:
        if _mesh_points_at(uid, o.name) or o.name == base:
            keeper = o
            break
    if keeper is None:
        ob_is_owner = (_mesh_points_at(uid, ob.name) or ob.name == base)
        ob_numbered = _has_dup_suffix(ob.name)
        others_numbered = [_has_dup_suffix(o.name) for o in others]
        if ob_is_owner or (not ob_numbered and all(others_numbered)):
            return uid
        keeper = others[0]

    if keeper is not None:
        return _fresh_uid(ob)
    return uid


def curve_uid(ob):
    """读对象的 UID（不分配）。"""
    if ob is None:
        return ''
    try:
        return ob.get(CURVE_UID) or ''
    except Exception:
        return ''


def _looks_like_uid(val):
    """hc_baked_from 里存的到底是 UID 还是旧格式的曲线名？

    UID 由 ensure_uid() 生成，格式是 "<名字>#<序号>"。
    旧文件里存的是纯曲线名（可能本身也带 #，但不会有 "#数字" 结尾
    且同时存在同名曲线的情况）。这里用「是否能对应到某个对象的 UID」
    来判断最可靠。
    """
    if not val:
        return False
    try:
        return any(o.get(CURVE_UID) == val for o in bpy.data.objects)
    except Exception:
        return False


def baked_source_uids(mesh_ob):
    """网格记录的「来源曲线」标识列表：[(uid, name), ...]。

    v0.63.0：
      · 新格式：hc_baked_from = UID，hc_baked_from_name = 名字
      · 旧格式：hc_baked_from = 名字（hc_baked_from_name 不存在）
    两种都要能匹配，所以这里先判断 hc_baked_from 的内容类型。
    """
    if mesh_ob is None:
        return []
    out = []
    try:
        raw = mesh_ob.get(BAKED_FROM)
        nm_extra = mesh_ob.get(BAKED_FROM_NAME)
        if not raw:
            if nm_extra:
                out.append(('', nm_extra))
            return out
        if _looks_like_uid(raw):
            out.append((raw, nm_extra))
        else:
            # 旧格式：raw 就是曲线名 → 当作名字兜底
            out.append(('', raw))
            if nm_extra and nm_extra != raw:
                out.append(('', nm_extra))
    except Exception:
        pass
    return out


def set_baked_source(mesh_ob, curve_ob):
    """把网格的来源标记写成【UID + 名字】双份。"""
    if mesh_ob is None or curve_ob is None:
        return
    try:
        mesh_ob[BAKED_FROM] = ensure_uid(curve_ob)
        mesh_ob[BAKED_FROM_NAME] = curve_ob.name
    except Exception:
        pass


def migrate_baked_from_names():
    """把旧文件里「hc_baked_from 存名字」升级成 UID。

    v0.63.0 之前 BAKED_FROM 存的是曲线名。加载旧文件后跑一遍：
      · 曲线按现在的名字反查，给它分配 UID
      · 网格的 hc_baked_from 改写成 UID，原名字挪到 hc_baked_from_name
    这样老文件也能享受「改名不断关联」。

    返回升级的网格数量。
    """
    n = 0
    for ob in bpy.data.objects:
        if ob.type != 'MESH':
            continue
        raw = ob.get(BAKED_FROM)
        if not raw:
            continue
        # 已经是 UID（带 # 后缀且能在对象上找到同名 uid）→ 跳过
        already = any(o.get(CURVE_UID) == raw for o in bpy.data.objects)
        if already:
            if not ob.get(BAKED_FROM_NAME):
                try:
                    src = next(o for o in bpy.data.objects
                               if o.get(CURVE_UID) == raw)
                    ob[BAKED_FROM_NAME] = src.name
                except Exception:
                    pass
            continue
        # raw 是旧格式（曲线名）→ 找同名曲线
        src = bpy.data.objects.get(str(raw))
        if src is None or src.type != 'CURVE':
            continue
        try:
            ob[BAKED_FROM] = ensure_uid(src)
            ob[BAKED_FROM_NAME] = src.name
            n += 1
        except Exception:
            pass
    return n


def baked_by(mesh_ob, curve_ob):
    """这个网格是不是由该曲线烘出来的？（UID 优先，名字兜底）

    快照网格一律不算：它们只是版本副本，不能被当成可覆盖的目标。
    """
    if mesh_ob is None or curve_ob is None:
        return False
    if mesh_ob.type != 'MESH' or curve_ob.type != 'CURVE':
        return False
    if _is_snapshot_object(mesh_ob):
        return False
    for uid, nm in baked_source_uids(mesh_ob):
        if uid:
            if uid == curve_uid(curve_ob):
                return True
        elif nm and nm == curve_ob.name:
            return True     # 旧文件兜底
    return False


# Socket_N → 官方 Curve to Tube 资产里的显示名（Blender 升级后编号可能变，
# 用它做兜底查找）。实测 Blender 5.2 的编号见注释。
SOCKET_FALLBACK = {
    'Socket_2': 'Profile Resolution',     # 5.2 实测
    'Socket_3': 'Profile Object',
    'Socket_4': 'Profile Mode',
    'Socket_26': 'Profile Input',
    'Socket_36': 'Resample',
    'Socket_39': 'Caps',
}

# 可以安全地"搬到半网格上再执行"的修改器类型。
# 它们只对管型网格做再加工，不改变曲线数据的采样，因此在标完边的半网格上
# 复现，结果与直接烘焙一致（实测镜像会完整复制 use_edge_sharp / use_seam，
# 2.00x 翻倍）。顺序不是问题：这些修改器本来就排在管型修改器之后。
# 会重排/新增顶点、导致「每个轮廓点一组」无法精确成立的修改器
SUBDIV_MODIFIERS = frozenset({'SUBSURF', 'MULTIRES', 'REMESH'})

SAFE_TAIL_MODIFIERS = frozenset({
    'MIRROR', 'SOLIDIFY', 'SUBSURF', 'TRIANGULATE', 'EDGE_SPLIT',
    'WELD', 'SCREW', 'ARRAY', 'DISPLACE', 'SMOOTH',
})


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
    """在给定点索引上切换某类标记（'seam' / 'sharp'）。返回切换后的状态(True=已标记)。

    两类标记互相独立：同一个点可以既是锐边又是缝合边（Blender 的边本身就支持
    同时带这两种标记），所以切换一类不会影响另一类。
    """
    seam, sharp = get_marks(obj)
    target = seam if kind == 'seam' else sharp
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

def learn_v_to_col(me, n):
    """在【顶点布局干净】的网格上学出 V → 列号 映射。

    前提：索引法在这里可信（顶点数能被 n 整除、纵边索引差 == n）。
    返回 {round(V,4): 列号}；学不出来返回 {}。

    为什么要单独学：
      镜像修改器 merge 之后顶点布局被打乱（实测 7122 → 14224，14224 % 6 = 4），
      索引法算出的列号全是错的；而 UV 的 V 值不受影响、且与列号是固定对应
      （实测 V 降序 = 列 0,1,2,...，但 V 的具体数值不一定是 j/n，例如
      用户文件里是 1.0/0.8869/0.6608/0.4372/0.3241/0.1555）。
      在干净网格上把这份对应关系学出来，再拿去套镜像后的网格，就完全可靠。
    """
    if not me or not me.edges:
        return {}
    vmap = _uv_vertex_map(me)
    if not vmap:
        return {}
    nv = len(me.vertices)
    idx_verts = []
    for e in me.edges:
        a, b = e.vertices
        if abs(a - b) != n:
            continue
        delta = me.vertices[b].co - me.vertices[a].co
        if delta.length < 1e-6:
            continue
        idx_verts.append((e, min(a, b)))
    # 布局不干净（边数对不上、顶点数不是 n 的倍数）就放弃学习
    if not idx_verts or nv % n != 0:
        return {}
    rings = nv // n
    if len(idx_verts) != (rings - 1) * n:
        return {}
    base = min(m for _e, m in idx_verts)
    votes = {}
    for e, m in idx_verts:
        v = _edge_v(vmap, e)
        if v is None:
            continue
        col = (m - base) % n
        votes.setdefault(v, {})
        votes[v][col] = votes[v].get(col, 0) + 1
    out = {}
    for v, cnt in votes.items():
        best, hits = max(cnt.items(), key=lambda kv: kv[1])
        total = sum(cnt.values())
        # 该 V 至少有 90% 的边指向同一列，才认为学到了
        if hits >= total * 0.9:
            out[v] = best
    # 必须覆盖 n 个不同的列，否则映射不完整
    if len(set(out.values())) != n:
        return {}
    return out


def modifier_before_tube(obj):
    """排在管型修改器【之前】、且会破坏曲线类型的修改器。

    实测 Blender 5.2：Curve to Tube 是几何节点修改器，输入要求 CURVE 几何。
    若镜像（或其它输出 Mesh 的修改器）排在它前面，求值结果会退化成
    只有顶点/边的线框（0 个面），管体根本不会生成。返回这些修改器列表。
    """
    mods = list(obj.modifiers)
    c2 = c2t_modifier(obj)
    if c2 is None or c2 not in mods:
        return []
    ci = mods.index(c2)
    return [m for m in mods[:ci]
            if m.type in SAFE_TAIL_MODIFIERS and m.show_viewport]


def modifier_split(obj):
    """把修改器栈切成 (管型修改器, 之后的修改器)。

    之后的修改器（镜像/实体化等）不改动曲线数据本身，只对管型网格做再加工，
    因此可以在"标完边的半网格"上原样复现，得到与直接烘焙一致的结果。
    """
    mods = list(obj.modifiers)
    ci = None
    c2 = c2t_modifier(obj)
    if c2 is not None and c2 in mods:
        ci = mods.index(c2)
    elif getattr(obj.data, 'bevel_mode', None) == 'OBJECT' and obj.data.bevel_object:
        ci = len(mods) - 1          # 倒角是曲线数据属性，视作"最后"
    after = mods[ci + 1:] if ci is not None else []
    keep = [m for m in after
            if m.type in SAFE_TAIL_MODIFIERS and m.show_viewport]
    return mods, after, keep


def copy_modifier_settings(src_mod, dst_obj):
    """把修改器设置复制到新对象上（返回新建的修改器）。"""
    m = dst_obj.modifiers.new(src_mod.name, src_mod.type)
    for attr in ('use_axis', 'use_bisect_axis', 'use_bisect_flip_axis'):
        if hasattr(src_mod, attr) and hasattr(m, attr):
            try:
                sv = getattr(src_mod, attr)
                dv = getattr(m, attr)
                for i in range(3):
                    dv[i] = sv[i]
            except Exception:
                pass
    for attr in ('levels', 'render_levels', 'subdivision_type',
                 'use_limit_surface', 'quality', 'uv_smooth',
                 'boundary_smooth', 'use_creases', 'show_only_control_edges',
                 'use_clip', 'use_mirror_merge', 'merge_threshold',
                 'mirror_object', 'use_mirror_vertex_groups',
                 'use_mirror_u', 'use_mirror_v',
                 'offset', 'thickness', 'use_even_offset',
                 'use_quality_normals', 'use_rim'):
        if hasattr(src_mod, attr) and hasattr(m, attr):
            try:
                setattr(m, attr, getattr(src_mod, attr))
            except Exception:
                pass
    return m


def eval_to_mesh(obj):
    """求值并取出独立网格数据（不依赖 operator）。"""
    dg = bpy.context.evaluated_depsgraph_get()
    return bpy.data.meshes.new_from_object(
        obj.evaluated_get(dg), preserve_all_data_layers=True, depsgraph=dg)


def solve_by_index(me, spline_points, ring_count=None):
    """用【纯顶点索引 + 距离矩阵】求出 (spline, point) → 网格顶点列 的对应。

    为什么这个方法比 UV 好（v0.40.0 实测结论）：
      Curve to Tube 输出是【spline-major + ring-major】布局：
        第 i 条 spline 占顶点区间 [base_i, base_i + n_i * R)
        局部索引 local = idx - base_i → ring = local // n_i, point = local % n_i
      这个规律对单条和多条 spline 都成立（实测 4+2 / 3+3 / 4+3+2 全部通过），
      而且【完全不依赖 UV】。UV 在多 spline 时是坏的：每条 spline 的 V 各自
      从 0 到 1 独立计算，多 spline 的 V 会重复（实测 3+3 时 V 只剩 3 个不同值，
      两轮循环），信息本身就丢失了，无论怎么反推都分不出属于哪条 spline。

    point 顺序与轮廓点顺序可能正序也可能倒序（C&T 内部决定），这里用
    距离矩阵做 2n 种（循环偏移 × 方向）的相似变换拟合，取残差最小者。

    参数：
      spline_points: [(points2d, cyclic), ...] 轮廓各 spline 的点列
      ring_count:    环数 R；None 时用 len(me.vertices) // 总点数 推断
    返回 {(spline_i, point_j): prof_idx}；无法可靠判定时返回 None。
    """
    if not spline_points:
        return None
    lens = [len(p) for p, _c in spline_points]
    total = sum(lens)
    nv = len(me.vertices)
    if total <= 0 or nv <= 0:
        return None
    if nv % total != 0:
        return None
    R = ring_count if ring_count else nv // total
    if R < 3:
        return None

    out = {}
    base = 0
    for si, (pts, _cyc) in enumerate(spline_points):
        n_i = len(pts)
        if n_i < 1:
            base += n_i * R
            continue
        if n_i == 1:
            # 单个点：恒等映射
            out[(si, 0)] = 0
            base += R
            continue
        mid = R // 2
        start = base + mid * n_i
        if start + n_i > nv:
            return None
        ring = [me.vertices[start + j].co.copy() for j in range(n_i)]
        P = [(p[0], p[1]) for p in pts]
        D3 = [[(ring[a] - ring[b]).length for b in range(n_i)] for a in range(n_i)]
        D2 = [[math.hypot(P[a][0] - P[b][0], P[a][1] - P[b][1])
               for b in range(n_i)] for a in range(n_i)]
        best = None
        for direction in (1, -1):
            for k in range(n_i):
                perm = [(k + direction * a) % n_i for a in range(n_i)]
                num = den = 0.0
                for a in range(n_i):
                    for b in range(n_i):
                        if a == b:
                            continue
                        num += D3[a][b] * D2[perm[a]][perm[b]]
                        den += D2[perm[a]][perm[b]] ** 2
                if den <= 0:
                    continue
                sc = num / den
                err = sum((D3[a][b] - sc * D2[perm[a]][perm[b]]) ** 2
                          for a in range(n_i) for b in range(n_i) if a != b)
                if best is None or err < best[0]:
                    best = (err, perm)
        if best is None:
            return None
        err, perm = best
        norm = sum(D3[a][b] ** 2 for a in range(n_i)
                   for b in range(n_i) if a != b)
        if norm > 0 and err / norm > 1e-4:
            return None
        for j in range(n_i):
            out[(si, j)] = perm[j]
        base += n_i * R
    return out


def profile_spline_points(profile_ob):
    """轮廓按 spline 分组的点列：[(points2d, cyclic), ...]"""
    if profile_ob is None or profile_ob.type != 'CURVE'             or not profile_ob.data.splines:
        return []
    out = []
    for sp in profile_ob.data.splines:
        if sp.type == 'BEZIER':
            pts = [(bp.co.x, bp.co.y) for bp in sp.bezier_points]
        else:
            pts = [(p.co.x, p.co.y) for p in sp.points]
        out.append((pts, sp.use_cyclic_u))
    return out


def solve_v_to_prof(me, prof2d, vmap=None):
    """求出 UV 的 V 值 → 轮廓点号 的真实映射（完整 2D 形状匹配）。

    为什么需要它（v0.38.0 实测结论）：
      C&T 输出的 UV 里 V 是绕截面参数，但【V 的起点由 C&T 内部决定，不是恒定
      的 j/n】。实测：
        3 点轮廓：V 降序 → p2, p1, p0（倒序）
        4 点轮廓：V 降序 → p0, p1, p2, p3（正序）
        5/6 点轮廓：V 降序 → p0..pn（正序）
      所以任何"固定公式"（包括 col==prof_idx、n-1-col、round(V*n)）都会在
      某类轮廓上错位。唯一可靠的办法是拿实际几何去比对轮廓形状。

    做法：
      1. 按 V 分组，取每组代表顶点的 3D 位置（投影到截面平面）
      2. 与轮廓点做 2n 种（循环偏移 × 方向）的相似变换拟合（缩放 + 旋转 +
         可选反射），取残差最小者
      3. 残差归一化后仍较大时返回 None（调用方应放弃标记而不是标错）

    返回 {round(V,4): prof_idx}；无法可靠判定时返回 None。
    """
    if not prof2d:
        return None
    if vmap is None:
        vmap = _uv_vertex_map(me)
    if not vmap:
        return None
    n = len(prof2d)
    uvv = _uv_vertical_edges(me, vmap)
    if not uvv:
        return None
    groups = {}
    for e, v in uvv:
        groups.setdefault(v, []).append(e)
    if len(groups) != n:
        return None
    vs = sorted(groups, reverse=True)
    # 每组取【中间环】的顶点当代表。
    # 不能取索引最小的 —— C&T 的输出里索引最小的是端部封盖环，那些点挤在
    # 极小的范围里（实测 2e-5），拿来和轮廓形状比较必然匹配失败（踩过）。
    # 同一 V 组内的顶点按索引排序即按环号递增，取中位即可落在管体中部。
    ring = {}
    for v in vs:
        idxs = sorted({min(e.vertices) for e in groups[v]})
        ring[v] = me.vertices[idxs[len(idxs) // 2]].co.copy()

    # ---- 匹配：用【距离矩阵】而不是投影后的 2D 坐标
    # 距离矩阵对旋转、平移、截面朝向完全不敏感，是这类匹配最稳的做法。
    # 早先版本把点投影到拟合平面上再比 2D 坐标，曲线弯曲/代表点跨环时
    # 投影会失真，导致残差超标误判失败（实测踩过）。
    pts3 = [ring[v] for v in vs]
    D3 = [[(pts3[i] - pts3[j]).length for j in range(n)] for i in range(n)]
    P = [(p[0], p[1]) for p in prof2d]
    D2 = [[math.hypot(P[i][0] - P[j][0], P[i][1] - P[j][1]) for j in range(n)]
          for i in range(n)]

    best = None
    for direction in (1, -1):
        for k in range(n):
            perm = [(k + direction * i) % n for i in range(n)]
            num = den = 0.0
            for i in range(n):
                for j in range(n):
                    if i == j:
                        continue
                    num += D3[i][j] * D2[perm[i]][perm[j]]
                    den += D2[perm[i]][perm[j]] ** 2
            if den <= 0:
                continue
            s = num / den
            err = sum((D3[i][j] - s * D2[perm[i]][perm[j]]) ** 2
                      for i in range(n) for j in range(n) if i != j)
            if best is None or err < best[0]:
                best = (err, perm, s)
    if best is None:
        return None
    err, perm, scale = best
    norm = sum(D3[i][j] ** 2 for i in range(n) for j in range(n) if i != j)
    if norm <= 0:
        return None
    rel = err / norm
    # 相对残差太大说明匹配失败（正常实测在 1e-10 量级以下）
    if rel > 1e-4:
        return None
    return {vs[i]: perm[i] for i in range(n)}


def build_point_vertex_groups(me, spline_points):
    """给网格建顶点组：每个【轮廓曲线点】一个组，组内是它扫掠出的所有顶点。

    命名：spline{样条序号}_{点序号}，都从 1 开始
      第 1 条 spline 的第 1 点 → spline1_1
      第 1 条 spline 的第 2 点 → spline1_2
      第 2 条 spline 的第 1 点 → spline2_1
    （实测默认轮廓是单条 12 点闭环 → spline1_1 .. spline1_12）

    C&T 输出是 spline-major + ring-major
      （第 i 条 spline 占 [base_i, base_i + n_i*R)，point = local % n_i），
    所以按索引直接分组即可，不需要 UV。

    v0.68.0：C&T 的列序不一定与轮廓点序一致（3 点轮廓实测是倒序）。
    solve_by_index() 返回的 perm 才是「网格列 j → 轮廓点号」，建组时必须
    应用它，否则 spline1_1 实际装的是别的轮廓点的顶点（标记和顶点组错位）。

    这些组会在后续修改器求值时自动传播：实测镜像 2x、细分 4x 之后，
    每个轮廓点依然是一组完整独立的顶点。

    返回 {'names': {组号: 组名}, 'v_to_g': {顶点索引: 组号}, 'total': 组数}；
    无法确定布局时返回 {}。
    """
    if not spline_points:
        return {}
    lens = [len(p) for p, _c in spline_points]
    total = sum(lens)
    nv = len(me.vertices)
    if total <= 0 or nv <= 0 or nv % total != 0:
        return {}
    R = nv // total
    if R < 1:
        return {}

    # 组号 → 组名（按 spline 顺序编号，均从 1 开始）
    names = {}
    g = 0
    for si, n_i in enumerate(lens):
        for j in range(n_i):
            names[g] = f'spline{si + 1}_{j + 1}'
            g += 1

    # 网格列 → 轮廓点号。索引法失败（例如环数太少）时退回恒等映射，
    # 保持旧行为；成功时必须用 perm，不能再用 j。
    idx_map = None
    try:
        idx_map = solve_by_index(me, spline_points)
    except Exception:
        idx_map = None

    # 顶点 → 组号
    v_to_g = {}
    base = 0
    acc = 0
    for si, n_i in enumerate(lens):
        for r in range(R):
            for j in range(n_i):
                pj = idx_map.get((si, j), j) if idx_map else j
                v_to_g[base + r * n_i + j] = acc + pj
        base += n_i * R
        acc += n_i
    return {'names': names, 'v_to_g': v_to_g, 'total': total}


def _deform_weights_by_name(final_mesh, names):
    """从求值后的网格读 deform 权重，并把组索引换成组名。

    返回 (per_vertex, has_any)：
      per_vertex[i] = [(组名, 权重), ...]
    Blender 在 Mirror（含 use_mirror_merge）以及删除退化面之后，权重已经
    精确落在 me.vertices[*].groups 上，直接按组名搬运即可，不需要再用
    v_to_g / half_count 去猜顶点对应关系。
    """
    per_vertex = []
    has_any = False
    for v in final_mesh.vertices:
        pairs = []
        try:
            for ge in v.groups:
                nm = names.get(ge.group)
                if nm is None or ge.weight <= 0.0:
                    continue
                pairs.append((nm, ge.weight))
        except Exception:
            pass
        if pairs:
            has_any = True
        per_vertex.append(pairs)
    return per_vertex, has_any


def apply_vertex_groups(obj, info, final_mesh=None, half_count=None):
    """把 build_point_vertex_groups 的结果真正建成 obj 上的顶点组。

    v0.68.0：
      · 求值后的 final_mesh 里已经带有精确的 deform 权重（Mirror merge、
        Caps 孤立点清理之后也在）。优先按【组名】把这些权重搬到 obj 上，
        不再要求 len(vertices) 是 half_count 的整数倍。
      · 只有 final_mesh 完全没有 deform 数据时，才退回按顶点索引比例
        映射（镜像 2x 等整数倍场景）。

    细分场景不走这里（调用方已根据 SUBDIV_MODIFIERS 跳过建组）。
    """
    if not info or not info.get('names'):
        return 0
    names = info['names']
    v_to_g = dict(info['v_to_g'])

    weights_by_vertex = None
    if final_mesh is not None:
        weights_by_vertex, has_deform = _deform_weights_by_name(
            final_mesh, names)
        if not has_deform:
            weights_by_vertex = None
            if half_count and half_count > 0:
                nv = len(final_mesh.vertices)
                if nv != half_count:
                    if nv % half_count == 0:
                        # 顶点是整数倍（镜像 2x）→ 按 i % half_count 复制
                        expanded = {}
                        for i in range(nv):
                            g = v_to_g.get(i % half_count)
                            if g is not None:
                                expanded[i] = g
                        v_to_g = expanded
                    else:
                        # 没有 deform、又对不上整数倍：无法可靠映射，放弃
                        return 0

    name_set = set(names.values())
    # 先删旧组（同名冲突会变成 .001）。
    # 有精确 deform 权重时按组名重建，所以只删自己这批组，保留用户其它组。
    for g in list(obj.vertex_groups):
        if g.name in name_set:
            try:
                obj.vertex_groups.remove(g)
            except Exception:
                pass
    groups = {}
    for g_no, name in names.items():
        groups[g_no] = obj.vertex_groups.new(name=name)

    if weights_by_vertex is not None:
        # 按 (组名, 权重) 批量加入，权重可能是 merge 后的 0.5 等非 1.0 值
        by_name = {name: groups[g_no] for g_no, name in names.items()}
        buckets = {}
        for vi, pairs in enumerate(weights_by_vertex):
            for name, weight in pairs:
                vg = by_name.get(name)
                if vg is None:
                    continue
                key = (name, round(float(weight), 6))
                buckets.setdefault(key, []).append(vi)
        for (name, weight), idxs in buckets.items():
            try:
                by_name[name].add(idxs, weight, 'REPLACE')
            except Exception:
                pass
        return len(groups)

    # 按组批量加入，避免逐顶点 add 太慢
    buckets = {}
    for vi, g_no in v_to_g.items():
        buckets.setdefault(g_no, []).append(vi)
    for g_no, idxs in buckets.items():
        groups[g_no].add(idxs, 1.0, 'REPLACE')
    return len(groups)


def _mark_by_index(me, idx_map, spline_points, seam_idx, sharp_idx):
    """按 solve_by_index 的映射直接标边（索引法，支持多 spline）。

    纵向边判定：同一 spline 内、同一 point、相邻 ring 的两个顶点之间的边
    —— 即 |a - b| == n_i（n_i = 该 spline 的点数），且两者局部索引相同。
    """
    lens = [len(p) for p, _c in spline_points]
    total = sum(lens)
    nv = len(me.vertices)
    if total <= 0 or nv % total:
        return 0, 0, 0, total
    R = nv // total

    # 顶点 → (spline, point)
    v2sp = {}
    base = 0
    for si in range(len(lens)):
        n_i = lens[si]
        for r in range(R):
            for j in range(n_i):
                v2sp[base + r * n_i + j] = (si, j)
        base += n_i * R

    # 局部点号 → 全局点号（把所有 spline 的点按顺序拍平）。
    # 标记的 seam_idx/sharp_idx 是【轮廓对象上从 0 开始的全局点号】
    # （因为帧编辑器里点号是拍平后的：第 i 条 spline 的第 j 点 = sum(lens[:i]) + j）。
    # idx_map 给的是「该 spline 内的局部号」，必须换算成全局号才能比较。
    local_to_global = {}
    acc = 0
    for si, n_i in enumerate(lens):
        for j in range(n_i):
            local_to_global[(si, j)] = acc + j
        acc += n_i

    n_sharp = n_seam = 0
    hit = set()
    for e in me.edges:
        a, b = e.vertices
        sa = v2sp.get(a)
        sb = v2sp.get(b)
        if sa is None or sb is None:
            continue
        if sa[0] != sb[0] or sa[1] != sb[1]:
            continue                      # 不是同 spline 同 point → 非纵边
        if a == b:
            continue
        delta = me.vertices[b].co - me.vertices[a].co
        if delta.length < 1e-9:
            continue                      # 退化
        si, pj = sa
        local_prof = idx_map.get((si, pj))
        if local_prof is None:
            continue
        # 该 spline 内第 local_prof 个点 → 全局点号
        prof_idx = local_to_global.get((si, local_prof))
        if prof_idx is None:
            continue
        if prof_idx in sharp_idx:
            e.use_edge_sharp = True
            n_sharp += 1
            hit.add(prof_idx)
        if prof_idx in seam_idx:
            e.use_seam = True
            n_seam += 1
            hit.add(prof_idx)
    return n_sharp, n_seam, len(hit), total


def mark_longitudinal(me, polyline, seam_idx, sharp_idx, profile2d,
                      v_to_col=None, v_to_prof=None, spline_points=None):
    """给轮廓标记点对应的【纵向边列】加锐边/缝合边。

    返回 (锐边数, 缝合边数, 命中列数, 总列数)。

    列号判定（v0.31.0）：

    首选：本函数收到的 me 应当是【只应用了管型修改器的干净网格】——顶点严格
    v = i*n + j、纵边索引差 == n，索引法 100% 可信。调用方（烘焙算子）负责
    在关闭后续修改器的情况下取出这个网格，标完边之后再把镜像等修改器挂上去，
    由它们自己把标记复制到另一半（实测镜像会按 2.00x 完整复制
    use_edge_sharp / use_seam）。这是用户提的思路，比事后在镜像后的网格上
    反推列号可靠得多。

    兜底：如果传进来的网格布局不干净（顶点数不是 n 的倍数、纵边数对不上），
    说明有人在镜像后的网格上直接调用，此时退回 UV + V→列 映射方案。
    """
    n = len(profile2d or ())
    if n < 3 or not me.edges:
        return 0, 0, 0, 0

    # 清空已有锐边/缝合边（网格自带默认值）。
    # 注意：5.2 里 sharp_edge 是通用 BOOLEAN 边属性，而 use_seam 不是
    # （实测 attributes['use_seam'] 与 edge.use_seam 各存一份、互不同步），
    # 所以统一走 RNA 最稳。
    for e in me.edges:
        e.use_edge_sharp = False
        e.use_seam = False

    # ---- 首选路径：纯索引法（v0.40.0）
    # C&T 输出是 spline-major + ring-major，靠顶点索引就能定位到
    # (spline, point)，完全不依赖 UV。多 spline 轮廓也能正确处理
    # —— UV 方案在多 spline 时会因为 V 值重复而失效。
    if spline_points:
        idx_map = solve_by_index(me, spline_points)
        if idx_map is not None:
            return _mark_by_index(me, idx_map, spline_points, seam_idx, sharp_idx)

    vmap = _uv_vertex_map(me)
    uv_verts = _uv_vertical_edges(me, vmap)

    # ---- 索引法纵边
    # 判据：索引差 == n、两端 V 相同、长度不是"极短"。
    # 关于长度：C&T 的 Caps 在端部会生成极短的封盖边（实测 ~2e-5，
    # 而正常纵边与轮廓半径同量级）。这类边的索引差也可能等于 n，
    # 若不剔除会被误标成横/纵向标记（实测 3 点轮廓 + 镜像时误标 6 条）。
    # 注意 V==0 是【合法】的纵边值（3 点轮廓的第三条纵边就是 V=0）。
    lengths = []
    for e in me.edges:
        a, b = e.vertices
        if abs(a - b) != n:
            continue
        delta = me.vertices[b].co - me.vertices[a].co
        if delta.length < 1e-6:
            continue
        uva = vmap.get(a)
        uvb = vmap.get(b)
        if uva is not None and uvb is not None:
            if abs(uva[1] - uvb[1]) >= 1e-3:
                continue
        lengths.append(delta.length)
    # 极短阈值：用【网格整体尺度】的千分之一。
    # 实测封盖边 ~2e-5，而网格对角线 ~1.2，比值 ~1.6e-5，远小于 1e-3；
    # 而 merge 合并处产生的正常纵边虽然偏短，仍远大于这个阈值
    # （用中位长度百分比会误杀 merge 边的实测教训）。
    short_limit = 0.0
    if lengths:
        xs = [v.co.x for v in me.vertices]
        ys = [v.co.y for v in me.vertices]
        zs = [v.co.z for v in me.vertices]
        diag = ((max(xs) - min(xs)) ** 2 + (max(ys) - min(ys)) ** 2
                + (max(zs) - min(zs)) ** 2) ** 0.5
        short_limit = diag * 1e-3
    idx_verts = []
    for e in me.edges:
        a, b = e.vertices
        if abs(a - b) != n:
            continue
        delta = me.vertices[b].co - me.vertices[a].co
        if delta.length < max(1e-6, short_limit):
            continue
        uva = vmap.get(a)
        uvb = vmap.get(b)
        if uva is not None and uvb is not None:
            if abs(uva[1] - uvb[1]) >= 1e-3:
                continue
        idx_verts.append((e, min(a, b)))

    # ---- 布局是否干净（决定索引法可否直接使用）
    # 注意：不能要求 idx_verts 严格等于 (环数-1)*n —— Caps=True 时首尾环会被
    # 封盖结构吃掉一部分纵边（实测 hair.back：7122 顶点=1187 环，理论 7116 条，
    # 实际只有 7050 条）。只要顶点数是 n 的倍数、且纵边数量在合理范围内，
    # 索引法的 (min-base)%n 就成立。
    nv = len(me.vertices)
    clean = False
    if idx_verts and nv % n == 0:
        rings = nv // n
        expect = (rings - 1) * n
        # 镜像会把一条管拆成两段：实际纵边数约为 expect 的一半（实测 24 顶点、
        # expect=21、实际 12）。Caps 还会再吃掉端部几条。所以只要纵边数和
        # 「环数"对得上量级"」就算干净 —— 判据太严会误判成不干净，转去走
        # learn_v_to_col（镜像网格上学不出映射）→ round(V*n) 算错列。
        clean = len(idx_verts) >= expect * 0.4
        if clean:
            # 再验一次：列号应均匀覆盖 n 列（镜像/分段后仍成立）
            base0 = min(m for _e, m in idx_verts)
            cols = {(m - base0) % n for _e, m in idx_verts}
            clean = len(cols) >= max(2, n // 2)

    if not uv_verts and not idx_verts:
        return 0, 0, 0, 0

    mapping = dict(v_to_col) if v_to_col else {}

    # ---- 逐边定列
    edge_col = {}
    if clean:
        base = min(m for _e, m in idx_verts)
        for e, m in idx_verts:
            edge_col[e.index] = (m - base) % n
        # 用索引法【已确定的边】反推 V → 列号，再用它给 UV 边补漏。
        # 这一步很关键：镜像 merge 会改动部分顶点的索引差，
        # 使索引法漏掉若干真纵边（实测 15 条 UV 纵边只找到 9 条）；
        # 而这些边的 V 值与已确定边是同一套（每个 V 唯一对应一列）。
        v_col_votes = {}
        for e, m in idx_verts:
            v = _edge_v(vmap, e)
            if v is None:
                continue
            col = (m - base) % n
            d = v_col_votes.setdefault(v, {})
            d[col] = d.get(col, 0) + 1
        v2col_local = {}
        for v, votes in v_col_votes.items():
            best, cnt = max(votes.items(), key=lambda kv: kv[1])
            if cnt >= sum(votes.values()) * 0.9:
                v2col_local[v] = best
        for e, v in uv_verts:
            if e.index in edge_col:
                continue
            col = mapping.get(v)
            if col is None:
                col = v2col_local.get(v)
            if col is None:
                continue
            edge_col[e.index] = col
    else:
        # 不干净（例如直接在镜像后的网格上调用）：退回 UV + 映射
        if not mapping:
            mapping = learn_v_to_col(me, n)
        for e, v in uv_verts:
            col = mapping.get(v)
            if col is None:
                col = int(round(v * n)) % n
            edge_col[e.index] = col

    # ---- 定列：优先用 V 直接映射到轮廓点号（v0.38.0 起）
    # V 的起点由 C&T 内部决定、并不恒等于 j/n（3 点轮廓是倒序、4/5/6 点是正序），
    # 所以不能靠任何固定公式。优先用调用方在【干净网格】上学好的映射
    # （细分修改器会插值出新的 V 值，那种网格上无法直接学），
    # 否则现场用"环上实测形状 vs 轮廓形状"的距离矩阵拟合求。
    if not v_to_prof:
        v_to_prof = solve_v_to_prof(me, profile2d, vmap)
    n_sharp = n_seam = 0
    hit_cols = set()

    if v_to_prof:
        # 首选路径：按 UV 的 V 分组，每组整列一起标注。
        # 细分修改器会插值出新的 V 值（实测 6 个 → 35~72 个），这些新值不在
        # 映射表里，按"最近的已知 V"归类（同一列被细分出来的点仍属该列）。
        known_vs = sorted(v_to_prof)
        groups = {}
        for e, v in uv_verts:
            key = v
            if v not in v_to_prof:
                key = min(known_vs, key=lambda b: abs(b - v))
            groups.setdefault(key, []).append(e)
        for v, edges in groups.items():
            prof_idx = v_to_prof.get(v)
            if prof_idx is None:
                continue
            if prof_idx in sharp_idx:
                for e in edges:
                    e.use_edge_sharp = True
                    n_sharp += 1
                hit_cols.add(prof_idx)
            if prof_idx in seam_idx:
                for e in edges:
                    e.use_seam = True
                    n_seam += 1
                hit_cols.add(prof_idx)
        return n_sharp, n_seam, len(hit_cols), n

    # 兜底：UV 不可用或形状匹配失败时，退回索引法（列号当点号用）
    col_to_edge = {}
    for e in me.edges:
        if e.index in edge_col:
            col_to_edge.setdefault(edge_col[e.index], []).append(e)
    for col, edges in col_to_edge.items():
        prof_idx = col
        if prof_idx in sharp_idx:
            for e in edges:
                e.use_edge_sharp = True
                n_sharp += 1
            hit_cols.add(col)
        if prof_idx in seam_idx:
            for e in edges:
                e.use_seam = True
                n_seam += 1
            hit_cols.add(col)
    return n_sharp, n_seam, len(hit_cols), n


def _uv_vertex_map(me):
    """vertex_index -> (u, v)。没有 UV 时返回空字典。"""
    if not me.uv_layers:
        return {}
    uvl = me.uv_layers[0].data
    m = {}
    for loop in me.loops:
        vi = loop.vertex_index
        if vi not in m:
            uv = uvl[loop.index].uv
            m[vi] = (uv[0], uv[1])
    return m


def _edge_v(vmap, edge):
    """边的 V 参数（第一端点的 UV.V，4 位小数）。无 UV 返回 None。"""
    uv = vmap.get(edge.vertices[0])
    return None if uv is None else round(uv[1], 4)


def _uv_vertical_edges(me, vmap, model_dir='auto'):
    """用 UV 找纵向边：两端 V 相同、U 不同。

    不受顶点顺序 / 镜像合并影响（实测 C&T + Mirror(X) 下索引法仍可用，
    但倒角 + merge 时索引法会漏边，UV 法可以补）。

    判据：两端 V 相同（相差 < 1e-3）、U 不同（相差 > 1e-5）。

    注意【不能】用 V == 0 来排除封盖边 —— 3 点轮廓时 V=0 恰好是第三条真纵边。
    封盖退化边由 mark_longitudinal 里的"相对长度阈值"剔除（详见那里的注释）。

    model_dir 是遗留的兼容参数（当前无人传非默认值）：
      'auto'（默认）/ None = 不按方向过滤；Vector = 额外按曲线方向硬过滤。
    """
    if not vmap:
        return []
    hard_dir = None
    if model_dir is not None and model_dir != 'auto':
        hard_dir = model_dir

    out = []
    for e in me.edges:
        a, b = e.vertices
        ua = vmap.get(a)
        ub = vmap.get(b)
        if ua is None or ub is None:
            continue
        if abs(ua[1] - ub[1]) >= 1e-3:
            continue
        if abs(ua[0] - ub[0]) <= 1e-5:
            continue
        # 注意：不能靠 V==0 排除封盖边 —— 真纵边的 V 也可能正好是 0
        # （3 点轮廓时 V=0 就是第三条真纵边）。封盖边的特征是【长度极短】
        # （实测 ~2e-5，正常纵边是同量级长度），下面用相对长度阈值剔除。
        if hard_dir is not None:
            va = me.vertices[a].co
            vb = me.vertices[b].co
            delta = vb - va
            if delta.length < 1e-9:
                continue
            if abs(delta.normalized().dot(hard_dir)) < 0.7:
                continue
        out.append((e, round(ua[1], 4)))
    return out


# ---------------------------------------------------------------- Curve to Tube 参数

def c2t_modifier(obj):
    """对象上的 Curve to Tube 修改器（第一个），没有则 None。"""
    if obj is None:
        return None
    for m in obj.modifiers:
        if m.type == 'NODES' and m.node_group is not None and C2T_NAME in m.node_group.name:
            return m
    # 退路：任何 NODES 修改器（用户可能复制过节点组，名字带后缀）。
    # 必须排除 5.2 的自动平滑修改器 Smooth by Angle —— 它也是 NODES，
    # 但它不是 Curve to Tube；误判会让 _can_bake / curve_profile 得出错误结论。
    for m in obj.modifiers:
        if m.type == 'NODES' and m.node_group is not None:
            if 'smooth by angle' in m.node_group.name.lower():
                continue
            return m
    return None


def _find_socket_key(mod, key):
    """把 'Socket_3' 解析成实际可用的 socket 标识。

    Blender 的几何节点修改器用 Socket_N 作为输入标识，N 取决于节点组里
    输入的顺序 —— 如果 Blender 升级后官方 Curve to Tube 资产增删了输入，
    N 就会变。这里做一层兜底：按【显示名】找同名/近似名的 socket。
    找不到就返回 None（调用方用默认值）。
    """
    ng = getattr(mod, 'node_group', None)
    if ng is None:
        return None
    want = SOCKET_FALLBACK.get(key)
    try:
        items = list(ng.interface.items_tree)
    except Exception:
        items = []
    if want:
        for it in items:
            if getattr(it, 'item_type', '') != 'SOCKET':
                continue
            if getattr(it, 'in_out', '') != 'INPUT':
                continue
            name = (getattr(it, 'name', '') or '').strip().lower()
            if name == want.lower():
                return getattr(it, 'identifier', None)
    # 再退一步：名字包含关键词
    if want:
        for it in items:
            if getattr(it, 'item_type', '') != 'SOCKET':
                continue
            if getattr(it, 'in_out', '') != 'INPUT':
                continue
            name = (getattr(it, 'name', '') or '').lower()
            if want.lower() in name:
                return getattr(it, 'identifier', None)
    return None


def _input(mod, key, default=None):
    """读几何节点修改器的某个输入值。

    先用 Socket_N（官方资产的当前编号），失败则按显示名兜底。
    """
    try:
        return getattr(mod.properties.inputs, key).value
    except Exception:
        pass
    alt = _find_socket_key(mod, key)
    if alt:
        try:
            return getattr(mod.properties.inputs, alt).value
        except Exception:
            pass
    return default


def profile_object_of(mod):
    ob = _input(mod, 'Socket_3')
    return ob if (ob is not None and getattr(ob, 'type', None) == 'CURVE') else None


def profile_points2d(profile_ob):
    """轮廓对象的全部点（2D），按样条顺序。

    v0.39.5：改为遍历【所有】 spline。
    旧版只读 splines[0]，但 Curve to Tube 会把轮廓的所有 spline 都拿来当
    截面（实测：2 条 spline 共 6 点 → C&T 每环 6 个顶点），
    点数和实际不符会让 solve_v_to_prof 的 n 对不上而失败，标记整体失效。
    """
    if profile_ob is None or profile_ob.type != 'CURVE' or not profile_ob.data.splines:
        return []
    out = []
    for sp in profile_ob.data.splines:
        if sp.type == 'BEZIER':
            out.extend((bp.co.x, bp.co.y) for bp in sp.bezier_points)
        else:
            out.extend((p.co.x, p.co.y) for p in sp.points)
    return out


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


def curve_profile(obj):
    """曲线的轮廓来源，返回 (轮廓对象, 'TUBE'|'BEVEL'|None)。

    TUBE  → Curve to Tube 修改器的 Profile Object 输入
    BEVEL → 曲线数据的原生倒角物体（bevel_mode='OBJECT'）
    """
    if obj is None or obj.type != 'CURVE':
        return None, None
    mod = c2t_modifier(obj)
    if mod is not None:
        prof = profile_object_of(mod)
        if prof is not None:
            return prof, 'TUBE'
    cu = obj.data
    if getattr(cu, 'bevel_mode', None) == 'OBJECT' and cu.bevel_object is not None:
        return cu.bevel_object, 'BEVEL'
    return None, None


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


def remove_degenerate_faces(me):
    """删掉 C&T 端部生成的退化"塞子"面，保留边/顶点上已有的 seam/sharp 标记。

    判据（实测 Blender 5.2 + Curve to Tube Caps=True）：
      这类面 6 个顶点挤在极小的范围里 —— 面积 ~5.7e-8、最长边 ~2.5e-4，
      而正常管面是同量级半径（~1e-2）下的四边形。用【相对阈值】判定：
        面的包围盒对角线 < 网格整体对角线 * 1e-3   →  退化
      实测这 48 个面全部命中，且正常四边形一个都不会被误删。

    返回删除的面数。
    """
    import bmesh
    if not me.polygons:
        return 0
    # 网格整体尺寸（用包围盒对角线）
    xs = [v.co.x for v in me.vertices]
    ys = [v.co.y for v in me.vertices]
    zs = [v.co.z for v in me.vertices]
    diag = ((max(xs) - min(xs)) ** 2 + (max(ys) - min(ys)) ** 2
            + (max(zs) - min(zs)) ** 2) ** 0.5
    if diag <= 0:
        return 0
    limit = diag * 1e-3

    bm = bmesh.new()
    try:
        bm.from_mesh(me)
        bm.faces.ensure_lookup_table()
        bad = []
        for f in bm.faces:
            co = [v.co for v in f.verts]
            if not co:
                continue
            ex = max(c.x for c in co) - min(c.x for c in co)
            ey = max(c.y for c in co) - min(c.y for c in co)
            ez = max(c.z for c in co) - min(c.z for c in co)
            if (ex * ex + ey * ey + ez * ez) ** 0.5 < limit:
                bad.append(f)
        if not bad:
            return 0
        bmesh.ops.delete(bm, geom=bad, context='FACES_ONLY')
        # 删掉因此变成孤立点的顶点（Caps 专用的那些重复点）
        loose = [v for v in bm.verts if not v.link_faces and not v.link_edges]
        if loose:
            bmesh.ops.delete(bm, geom=loose, context='VERTS')
        bm.to_mesh(me)
        return len(bad)
    finally:
        bm.free()


class CH_OT_c2t_bake_marked(bpy.types.Operator):
    """生成/更新曲线对应的网格对象，并按轮廓点标记加锐边/缝合边"""
    bl_idname = "curve_hair.c2t_bake_marked"
    bl_label = "转为网格（按标记加边）"
    bl_description = ("把曲线烘焙成网格对象（名为 曲线名_mesh），原曲线转成隐藏；"
                      "重复执行会覆盖上一次生成的网格。轮廓上标记的点，其纵向边"
                      "设为锐边 / 缝合边")
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        ob = context.active_object
        return ob is not None and ob.type == 'CURVE'

    def execute(self, context):
        src = context.active_object
        if src is None or src.type != 'CURVE':
            return {'CANCELLED'}
        prof, kind = curve_profile(src)
        seam, sharp = get_marks(prof)
        prof2d = profile_points2d(prof)

        # ---- 0) hide_viewport=True 时 Blender 会【跳过整个修改器栈】，
        #     求值只能拿到原始曲线几何（实测：12 verts/11 polys → 4 verts/0 polys）。
        #     插件隐藏对象走的就是 hide_viewport，而默认视图模式「只看网格」
        #     恰好会隐藏所有曲线 —— 不临时打开就等于烘焙必失败。
        #     hide_set()（用户按 H）不影响求值，只有 hide_viewport 会。
        was_disabled = bool(src.hide_viewport)
        if was_disabled:
            src.hide_viewport = False
            try:
                bpy.context.view_layer.update()
            except Exception:
                pass
        try:
            res = self._bake_marked(context, src, prof, seam, sharp, prof2d)
        except Exception:
            # 失败：把临时打开的状态还原，别留下"本来隐藏的却显示着"
            if was_disabled:
                try:
                    src.hide_viewport = True
                except Exception:
                    pass
            raise
        # v0.68.0：CANCELLED 也是失败 —— 不止 Exception 分支需要还原。
        # 否则在「只看网格」模式下批量烘焙失败后，源曲线会意外留在显示状态。
        if res != {'FINISHED'} and was_disabled:
            try:
                src.hide_viewport = True
            except Exception:
                pass
        # 成功时【不还原】—— 烘焙的正常语义就是隐藏源曲线（见流程末尾），
        # 如果这里还原成 False，源曲线就会和它的网格一起显示。
        return res

    def _bake_marked(self, context, src, prof, seam, sharp, prof2d):
        """真正的烘焙流程（由 execute 调用，负责 hide_viewport 的开关）。"""
        # v0.68.0：先确认 UID 唯一。Shift+D 复制会连 hc_uid 一起复制，
        # 若等到最后 set_baked_source() 才分配，_find_prev() 已经按重复 UID
        # 找到了原曲线的网格，会把原网格劫持/覆写掉。
        ensure_uid(src)

        # ---- 1) 取出"只有管型"的干净网格：临时关掉排在管型之后的修改器
        #     （镜像/实体化等）。这样顶点布局规整，索引法定列 100% 可信。
        _mods, tail, safe_tail = modifier_split(src)
        saved = [(m, m.show_viewport) for m in tail if m.show_viewport]
        for m in tail:
            m.show_viewport = False
        try:
            bpy.context.view_layer.update()
            me = eval_to_mesh(src)
        except (RuntimeError, TypeError) as e:
            for m, v in saved:
                m.show_viewport = v
            self.report({'WARNING'}, f"生成网格失败: {e}")
            return {'CANCELLED'}
        finally:
            for m, v in saved:
                m.show_viewport = v
            try:
                bpy.context.view_layer.update()
            except Exception:
                pass

        if me is None or not me.vertices:
            if me is not None:
                try:
                    bpy.data.meshes.remove(me)
                except Exception:
                    pass
            self.report({'WARNING'}, "求值结果没有网格（检查 Curve to Tube / 倒角是否启用）")
            return {'CANCELLED'}

        # ---- 1b) 检查修改器顺序：管型修改器之前不能有镜像等网格化修改器。
        #     实测（Blender 5.2）：镜像放在 Curve to Tube 之前，镜像把曲线变成
        #     Mesh 线条输出，Curve to Tube 拿不到 CURVE 几何 → 求值结果只有
        #     顶点/边、0 个面（实测 3114 顶点 3095 边 0 面），根本不是管体。
        #     这是 Blender 几何节点的类型限制，任何烘焙方式都救不回来，
        #     所以直接拦住并说清楚，免得生成一个空网格还以为生效了。
        before = modifier_before_tube(src)
        if before:
            names = '、'.join(m.name for m in before)
            bpy.data.meshes.remove(me)
            self.report({'ERROR'},
                        f"修改器顺序有误：「{names}」排在 Curve to Tube 之前。"
                        f"它会把曲线变成网格，导致 Curve to Tube 无法生成管体。"
                        f"请把「{names}」移到 Curve to Tube 之后（拖到列表下面）再试。")
            return {'CANCELLED'}

        # ---- 1c) 求值结果必须是实体管（有面），否则多半是上游修改器把曲线毁了
        if not me.polygons:
            bpy.data.meshes.remove(me)
            self.report({'ERROR'},
                        "求值结果只有线条、没有面——Curve to Tube 没生成管体。"
                        "请检查是否有修改器排在它之前把曲线变成了网格。")
            return {'CANCELLED'}

        # ---- 1d) 在【干净半网格】上学好 V → 轮廓点 映射。
        # 后续修改器（镜像/细分等）会改动顶点布局、细分还会插值出新的 V 值，
        # 在那种网格上无法直接学。这里学一次，标记时传下去复用。
        # 按 spline 分组的轮廓点（索引法要用它，多 spline 也能处理）
        spline_pts = profile_spline_points(prof)
        learned_v2p = None
        if seam or sharp:
            try:
                learned_v2p = solve_v_to_prof(me, prof2d, _uv_vertex_map(me))
            except Exception:
                learned_v2p = None

        # ---- 2) 在干净半网格上标边
        # 优先走索引法（spline-major + ring-major，不依赖 UV，支持多 spline）；
        # 索引法不可用时才退回 UV + V 映射。
        ns = nse = hit = total = 0
        if seam or sharp:
            ns, nse, hit, total = mark_longitudinal(
                me, None, seam, sharp, prof2d,
                v_to_prof=learned_v2p, spline_points=spline_pts)
            if hit == 0 and not (learned_v2p or spline_pts):
                bpy.data.meshes.remove(me)
                self.report({'ERROR'},
                            "无法确定轮廓点与网格纵边的对应关系，"
                            "标记会不准确，已中止（未生成网格）。")
                return {'CANCELLED'}

        # ---- 2b) 为每个轮廓点建顶点组的数据表（应用在对象层，见下）
        # 索引法已经能确定「每个顶点属于哪个轮廓点」（spline-major + ring-major）。
        #
        # v0.42.0：细分修改器【不在这里求值】，而是搬到最终网格对象上保留。
        # 因为细分会在两个轮廓点交界处插值出归属不明的顶点
        # （实测 4 点本应各 28 个，实际 24/31/29/28），顶点组就被打散了。
        # 做法：这里只应用 C&T + 镜像等（切分见下），细分原样挂到网格对象上，
        # 用户随时能调层级，顶点组也保持精确。
        subdiv_mods = [m for m in safe_tail
                       if m.type in SUBDIV_MODIFIERS and m.show_viewport]
        vg_info = {}
        half_vertex_count = len(me.vertices)
        if spline_pts:
            vg_info = build_point_vertex_groups(me, spline_pts)

        # ---- 3) 把后续修改器（镜像等）真正应用掉，得到完整网格。
        #     v0.32.0：之前是把修改器"挂到网格对象上"留待实时求值，但用户要的是
        #     干净的静态网格（真正的"转为网格"），所以这里在临时对象上求值后
        #     直接烘焙成网格数据，目标对象上不留任何修改器。
        #
        #     v0.41.0：顶点组必须建在【临时对象】上再求值，修改器才会把它们
        #     传播到镜像/细分出来的新顶点上（实测镜像 2x、细分 4x 后每组依然
        #     完整独立）。建在 mesh 数据上是没用的 —— 顶点组属于对象层。
        if safe_tail:
            tmp = bpy.data.objects.new('__hc_bake_tmp', me)
            try:
                context.scene.collection.objects.link(tmp)
                tmp.matrix_world = src.matrix_world.copy()
                apply_vertex_groups(tmp, vg_info)
                for sm in safe_tail:
                    if sm.type in SUBDIV_MODIFIERS:
                        continue        # 细分不在这里求值，稍后挂到网格上
                    try:
                        copy_modifier_settings(sm, tmp)
                    except Exception:
                        pass
                bpy.context.view_layer.update()
                final = eval_to_mesh(tmp)
                if final is not None and final.vertices and final.polygons:
                    bpy.data.meshes.remove(me)
                    me = final
                elif final is not None:
                    bpy.data.meshes.remove(final)
            except Exception:
                pass
            finally:
                try:
                    bpy.data.objects.remove(tmp, do_unlink=True)
                except Exception:
                    pass
            # 求值后顶点组信息仍在 final 的 deform 数据里；
            # 组名由 apply_vertex_groups 按 vg_info['names'] 重建。
        # （无后续修改器时同样直接在当前 me 上建组）

        name = f"{src.name}_mesh"
        me.name = name

        # ---- 4) 建/复用网格对象（不带任何修改器）
        # v0.68.0：优先按 UID 找「上一次由这条曲线烘出的网格」。
        # 只有找不到时才按名字兜底，而且必须确认该对象确实是这条曲线的
        # 烘焙网格 —— 绝不能覆写用户自建的同名普通网格，也不能覆写属于
        # 另一条曲线的网格（Shift+D 复制曲线后最容易踩到）。
        old = self._find_prev(src)
        if old is None:
            cand = bpy.data.objects.get(name)
            if self._reusable_by_name(cand, src):
                old = cand
        if old is not None and old.type == 'MESH':
            old_mesh = old.data
            old.data = me
            old.matrix_world = src.matrix_world.copy()
            set_baked_source(old, src)
            # 曲线改名后复用旧网格：把网格名也跟着改，避免「曲线叫 a_renamed、
            # 网格还叫 a_mesh」这种不一致（用户看大纲会困惑）
            try:
                if old.name != name:
                    old.name = name
            except Exception:
                pass
            target = old
            if old_mesh is not None and old_mesh.users == 0:
                bpy.data.meshes.remove(old_mesh)
            reused = True
            # 清掉旧版本遗留在对象上的修改器（v0.31 会挂镜像）
            for m in list(target.modifiers):
                try:
                    target.modifiers.remove(m)
                except Exception:
                    pass
        else:
            target = bpy.data.objects.new(name, me)
            target.matrix_world = src.matrix_world.copy()
            set_baked_source(target, src)
            for c in (list(src.users_collection) or [context.scene.collection]):
                c.objects.link(target)
            reused = False

        me.update()

        # ---- 清理 C&T 端部退化面（v0.35.0）
        # Caps=True 时 Curve to Tube 会在曲线端点生成一小片"塞子"面，实测
        # 6 个顶点挤在半径 ~2e-5 的范围里（面积 ~5.7e-8，正常管面 ~1e-4 量级），
        # 且这些面横跨全部 N 列、边上没有 seam。后果：按缝合边划界（Ctrl+L
        # 勾「划界 > 缝边」）时，它们把各列在端部焊成一片，导致整根管子被全选。
        # 删掉这些退化面后，按缝边划界恢复正常。
        removed = remove_degenerate_faces(me)
        if removed:
            me.update()

        # ---- 4c) 建顶点组（必须在 remove_degenerate_faces 之后）
        # bmesh 删退化面/孤立点时会保留 surviving 顶点的 deform 权重；
        # apply_vertex_groups 按组名把这些权重搬回 target（Mirror merge 后
        # 顶点数不是 half_count 整数倍也照样完整保留）。
        # 有后续修改器：final 里已带 deform 数据；
        # 无修改器：直接按顶点索引（含 solve_by_index 的置换）建组。
        if vg_info:
            try:
                apply_vertex_groups(target, vg_info, final_mesh=me,
                                    half_count=half_vertex_count)
            except Exception:
                pass

        # ---- 4d) 把细分修改器挂到网格对象上（v0.42.0）
        # C&T 和镜像已经烘焙进网格，细分保留为可调修改器：
        # 用户可以随时改层级、随时塌陷，顶点组也不会被插值打散。
        if subdiv_mods:
            try:
                for sm in subdiv_mods:
                    copy_modifier_settings(sm, target)
            except Exception:
                pass

        # 平滑着色（shade_smooth）。锐边标记仍然生效：Blender 会按 use_edge_sharp
        # 在平滑着色下保留硬边，这正是这个功能的意义。
        if me.polygons:
            me.polygons.foreach_set('use_smooth', [True] * len(me.polygons))
            me.update()

        # 应用后续修改器后，统计以最终网格为准（镜像会把标记复制一份）
        n_sharp_final = sum(1 for e in me.edges if e.use_edge_sharp)
        n_seam_final = sum(1 for e in me.edges if e.use_seam)

        # 原曲线：视口与渲染都隐藏
        # v0.57.1：这里必须走【插件开关层】(hide_viewport)，不能用 hide_set()。
        # hide_set 写的是用户层 hide_get，而 hair_sets.capture_user_hide 会把
        # hide_get 的跃变当成「用户按了 H」，于是烘焙一次就把源曲线永久标记成
        # hc_obj_hidden —— 之后切到「只看曲线」想编辑曲线时它还是隐藏的。
        src.hide_viewport = True
        src.hide_render = True

        # 选中网格，接着编辑
        for ob in context.selected_objects:
            ob.select_set(False)
        target.hide_viewport = False
        target.hide_render = False
        target.hide_set(False)
        target.select_set(True)
        context.view_layer.objects.active = target

        # v0.62.1：登记源曲线和新网格，避免被 adopt_new_objects 当成
        # 「用户新建的」而强制显示（烘焙后源曲线本该是隐藏的）。
        try:
            from . import hair_sets as HS
            HS._remember(src, target)
            # v0.70.0：已有 HC_Root 且新网格没有父级时自动挂入
            if target.parent is None:
                HS.attach_to_char_root(target, create_root=False)
            HS.prime_user_hide()
        except Exception:
            pass

        verb = '已更新' if reused else '已生成'
        if not (seam or sharp):
            self.report({'INFO'}, f"{verb}网格「{target.name}」"
                                  f"（{len(me.vertices)} 顶点；轮廓无标记，未加边）")
        elif hit == 0:
            self.report({'WARNING'}, f"{verb}网格「{target.name}」，但没找到纵向边，"
                                     f"没能加边（{len(me.vertices)} 顶点）")
        else:
            self.report({'INFO'}, f"{verb}网格「{target.name}」："
                                  f"锐边 {n_sharp_final} 条、缝合边 {n_seam_final} 条"
                                  f"（命中 {hit}/{total} 列，{len(me.vertices)} 顶点）")
        return {'FINISHED'}

    @staticmethod
    def _find_prev(src):
        """找上一次由该曲线生成的网格（曲线或网格改过名也能找到）。

        v0.63.0：改用 UID 匹配。以前按 `hc_baked_from == src.name` 找，
        曲线一改名就找不到，再烘焙会新建一个重复网格。
        v0.68.0：跳过快照对象；快照只是版本副本，不能被当成覆盖目标。
        """
        for ob in bpy.data.objects:
            if (ob.type == 'MESH' and not _is_snapshot_object(ob)
                    and baked_by(ob, src)):
                return ob
        return None

    @staticmethod
    def _reusable_by_name(ob, src):
        """按名字兜底找旧网格时，确认它真的是这条曲线的烘焙网格。

        用户自建的同名普通网格没有 hc_baked_from，绝不能覆盖；
        属于另一条曲线的烘焙网格（Shift+D 复制后的典型情况）也不能覆盖。
        """
        if ob is None or ob.type != 'MESH' or _is_snapshot_object(ob):
            return False
        return baked_by(ob, src)


class CH_OT_bake_all_curves(bpy.types.Operator):
    """把插件管理的所有发型曲线批量烘焙成网格（轮廓曲线除外）

    逐个复用「转为网格（按标记加边）」的完整流程 —— 不另写一套烘焙逻辑，
    所以标记加边、顶点组、细分保留、覆盖旧网格等行为完全一致。
    """
    bl_idname = 'curve_hair.bake_all_curves'
    bl_label = '烘焙所有曲线'
    bl_description = ('把插件管理的所有发型曲线烘焙成网格对象'
                      '（轮廓曲线不参与）。已有网格会被覆盖更新')
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        from . import hair_sets as HS
        return bool(_bake_targets(HS))

    def execute(self, context):
        from . import hair_sets as HS

        targets = _bake_targets(HS)
        if not targets:
            self.report({'WARNING'}, '没有可烘焙的发型曲线')
            return {'CANCELLED'}

        ok = skipped = 0
        failed = []
        # 逐个烘焙：CH_OT_c2t_bake_marked 依赖 active_object 和选中状态，
        # 每轮把目标设为唯一选中 + 活动对象，烘完它会把网格设为新的活动对象，
        # 下一轮重新设置即可。
        for curve in targets:
            # v0.68.0：默认「只看网格」模式会把曲线 hide_viewport=True。
            # 隐藏对象不在 view_layer.objects 里时 select_set/active 会抛错，
            # 而 Blender 对 hide_viewport=True 的对象求值会跳过整个修改器栈。
            # 所以先确认在视图层，再临时打开 hide_viewport，整轮用 try 包住。
            try:
                bpy.context.view_layer.update()
                in_view_layer = (context.view_layer.objects.get(curve.name)
                                 is not None)
            except Exception:
                in_view_layer = True
            if not in_view_layer:
                failed.append(f'{curve.name}: 不在当前视图层')
                continue
            orig_hide = bool(curve.hide_viewport)
            if orig_hide:
                try:
                    curve.hide_viewport = False
                    bpy.context.view_layer.update()
                except Exception:
                    pass
            baked_ok = False
            try:
                try:
                    bpy.ops.object.select_all(action='DESELECT')
                except Exception:
                    pass
                curve.select_set(True)
                context.view_layer.objects.active = curve
                res = bpy.ops.curve_hair.c2t_bake_marked('EXEC_DEFAULT')
                if res == {'FINISHED'}:
                    ok += 1
                    baked_ok = True
                else:
                    skipped += 1
                    failed.append(curve.name)
            except Exception as e:
                failed.append(f'{curve.name}: {e}')
            finally:
                # 成功时显隐交给 sync_object_visibility / apply_view_mode；
                # 失败时把临时打开的 hide_viewport 还原，别改变用户视图状态。
                if not baked_ok and orig_hide:
                    try:
                        curve.hide_viewport = True
                        bpy.context.view_layer.update()
                    except Exception:
                        pass

        # 恢复视图模式要求的显隐（烘焙会把源码曲线隐藏、网格点亮）
        try:
            HS.apply_view_mode(HS.current_view_mode())
        except Exception:
            pass

        parts = [f'烘焙成功 {ok} 条']
        if skipped:
            parts.append(f'跳过 {skipped} 条')
        msg = '，'.join(parts)
        if failed:
            msg += f'｜未成功：{", ".join(failed[:5])}'
            if len(failed) > 5:
                msg += f' 等 {len(failed)} 条'
            self.report({'WARNING'}, msg)
        else:
            self.report({'INFO'}, msg)
        return {'FINISHED'}


def _bake_targets(HS):
    """所有能被烘焙的发型曲线（头发子树内、非轮廓、有管体来源）。

    只收「能生成实体管」的曲线：
      · 有 Curve to Tube 修改器，或
      · 曲线自带倒角（bevel_depth > 0 / bevel_object）
    普通无倒角曲线烘焙出来只有线条没有面，算子会报错中止，所以先筛掉。

    v0.70.0：只扫头发集合（hair 总组及其后代），不碰衣服背带等非头发曲线；
    还没有 hair 总组时兼容旧的「根集合 + 现有分组」行为。根集合里未分组的
    头发曲线（初始化样条）始终纳入。
    """
    try:
        out = []
        seen = set()

        def add(ob):
            if ob is None or ob.name in seen:
                return
            if ob.type != 'CURVE':
                return
            if HS.is_snapshot(ob):
                return              # 快照不参与烘焙
            if HS.object_type(ob) == HS.T_PROFILE:
                return
            if not _can_bake(ob):
                return
            seen.add(ob.name)
            out.append(ob)

        hair_cols = HS.hair_group_collections()
        scan_cols = hair_cols if hair_cols else HS.group_collections()
        for g in scan_cols:
            for ob in g.objects:
                add(ob)

        root = HS.root_collection(create=False)
        if root is not None:
            for ob in root.objects:
                if HS.is_char_root(ob):
                    continue
                # 根集合只收明确的头发曲线（hc_type=curve / 旧 hc_haircurve）
                if (ob.get(HS.TYPE_TAG) == HS.T_CURVE
                        or ob.get('hc_haircurve')):
                    add(ob)

        out.sort(key=lambda o: o.name)
        return out
    except Exception:
        return []


def _can_bake(ob):
    """这条曲线能烘出实体管吗？"""
    if ob is None or ob.type != 'CURVE':
        return False
    if c2t_modifier(ob) is not None:
        return True
    cu = ob.data
    try:
        if getattr(cu, 'bevel_mode', 'ROUND') == 'OBJECT':
            if cu.bevel_object is not None:
                return True
        if cu.bevel_depth and cu.bevel_depth > 0:
            return True
        # 非 OBJECT 模式下的圆角倒角也看 bevel_depth
        if getattr(cu, 'bevel_mode', '') == 'ROUND' and cu.bevel_depth > 0:
            return True
    except Exception:
        pass
    return False


# ---------------------------------------------------------------- 菜单追加项
#
# 有两个不同的菜单都会显示「转换为」，且它们互不相干：
#   1) 3D 视图头部 物体 > 转换为   → VIEW3D_MT_object_convert（一个真正的 Menu 类）
#   2) 视口右键菜单里的 转换为     → VIEW3D_MT_object_context_menu 内部调用
#      layout.operator_menu_enum("object.convert", "target")，直接把 enum 项列出来，
#      完全不经过 VIEW3D_MT_object_convert.draw()。
# 所以两边都必须挂，否则从右键菜单永远看不到（v0.27.3 修正）。

# v0.68.0：菜单绘制的诊断日志默认关闭。
# 每次绘制都同步写盘会拖慢 UI，而且普通用户不需要这个文件。
_DEBUG_MENU_LOG = False


def _draw_log(where, ob):
    """诊断用：记录菜单确实被绘制过（默认关闭，仅调试时手动打开）。"""
    if not _DEBUG_MENU_LOG:
        return
    try:
        import os
        import tempfile
        p = os.path.join(tempfile.gettempdir(), 'hc_convert_menu.log')
        with open(p, 'a', encoding='utf-8') as f:
            f.write(f'[{where}] ob={getattr(ob, "name", None)} '
                    f'type={getattr(ob, "type", None)}\n')
    except Exception:
        pass


def _draw_item(layout):
    layout.separator()
    layout.operator(CH_OT_c2t_bake_marked.bl_idname,
                    text="转为网格（按标记加边）", icon='MOD_MESHDEFORM')


def menu_convert(self, context):
    """头部 物体 > 转换为 子菜单末尾追加一项（不替换任何原生项）。

    不做对象类型过滤——过滤会让菜单项在某些情况下"凭空消失"，
    是否可点由算子 poll 决定（不满足时置灰）。
    """
    _draw_log('convert', getattr(context, 'active_object', None))
    _draw_item(self.layout)


def menu_context(self, context):
    """视口右键菜单末尾追加一项。

    右键菜单里的「转换为」是 operator_menu_enum 直出的 enum，无法把项塞进
    那个子菜单里，所以放在右键菜单末尾（原生项一个不动）。
    """
    _draw_log('context', getattr(context, 'active_object', None))
    _draw_item(self.layout)


classes = (CH_OT_marks_toggle, CH_OT_marks_clear, CH_OT_c2t_bake_marked,
           CH_OT_bake_all_curves)

# (菜单类 idname, 追加函数)
_MENU_HOOKS = (
    ('VIEW3D_MT_object_convert', menu_convert),
    ('VIEW3D_MT_object_context_menu', menu_context),
)


def _hook_menu():
    """把两个追加函数挂到对应菜单类。全部成功返回 True（幂等）。"""
    all_ok = True
    for idname, fn in _MENU_HOOKS:
        menu = getattr(bpy.types, idname, None)
        if menu is None:
            all_ok = False
            continue
        try:
            funcs = list(menu._dyn_ui_initialize())
        except Exception:
            funcs = []
        if fn not in funcs:
            try:
                menu.append(fn)
            except Exception:
                all_ok = False
    return all_ok


def _unhook_menu():
    for idname, fn in _MENU_HOOKS:
        menu = getattr(bpy.types, idname, None)
        if menu is None or not hasattr(menu, 'remove'):
            continue
        try:
            if fn in list(menu._dyn_ui_initialize()):
                menu.remove(fn)
        except Exception:
            pass


@bpy.app.handlers.persistent
def _on_load_post(*_args):
    # 无条件补挂：别的插件若重置了菜单类，这里会重新挂上（幂等）
    _hook_menu()
    # v0.63.0：把旧文件里「hc_baked_from 存名字」升级成 UID（改名不再断关联）
    try:
        n = migrate_baked_from_names()
        if n:
            print(f'[curve_hair] 已升级 {n} 个网格的来源标记为 UID')
    except Exception:
        pass


def register():
    for c in classes:
        bpy.utils.register_class(c)
    hooked = _hook_menu()
    print(f'[curve_hair] 原生「转换为」菜单追加项: {"已挂载" if hooked else "菜单类未就绪，等文件加载后挂载"}')
    if _on_load_post not in bpy.app.handlers.load_post:
        bpy.app.handlers.load_post.append(_on_load_post)


def unregister():
    # 用 while 而不是 if：热重载期间若 handler 被重复挂上，一次清干净。
    while _on_load_post in bpy.app.handlers.load_post:
        bpy.app.handlers.load_post.remove(_on_load_post)
    _unhook_menu()
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
