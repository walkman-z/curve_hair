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
BAKED_FROM = 'hc_baked_from'    # 网格对象上：来源曲线名（用于覆盖上一次结果）
MARK_MOD_TAG = 'hc_mark_mod'    # 我们复制到网格对象上的后续修改器
C2T_NAME = 'Curve to Tube'

# 可以安全地"搬到半网格上再执行"的修改器类型。
# 它们只对管型网格做再加工，不改变曲线数据的采样，因此在标完边的半网格上
# 复现，结果与直接烘焙一致（实测镜像会完整复制 use_edge_sharp / use_seam，
# 2.00x 翻倍）。顺序不是问题：这些修改器本来就排在管型修改器之后。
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
    for attr in ('use_clip', 'use_mirror_merge', 'merge_threshold',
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


def detect_col_to_prof(me, n, profile2d, base=0):
    """用几何自检求出 列号 → 轮廓点号 的真实映射。

    做法（不依赖任何索引顺序假设）：
      1. 取中间一个环的 n 个顶点（col = 0..n-1）
      2. 环上顶点两两距离矩阵 D3
      3. 轮廓点两两距离矩阵 D2
      4. 枚举 2n 种 循环偏移×方向，拟合全局缩放，D3[i][j] ≈ s·D2[perm[i]][perm[j]]

    注意 perm 的语义：D3 下标是【列号】，D2 下标是【轮廓点号】，
    所以 perm[col] == prof_idx，即 perm 本身就是 col → prof 映射。
    （v0.33.0 一开始把它的逆用错了，导致标记又反了一次。）

    距离矩阵对旋转/平移/镜像不变，故能唯一确定对应关系。
    返回 {col: prof_idx}；样本不足或轮廓高度对称时返回 None，调用方退回默认。
    """
    if not profile2d or len(profile2d) != n:
        return None
    idx = []
    for e in me.edges:
        a, b = e.vertices
        if abs(a - b) != n:
            continue
        if (me.vertices[a].co - me.vertices[b].co).length < 1e-6:
            continue
        idx.append((e, min(a, b)))
    if not idx:
        return None
    base = min(m for _e, m in idx)
    ring_no = sorted({(m - base) // n for _e, m in idx})
    if not ring_no:
        return None
    mid = ring_no[len(ring_no) // 2]
    start = base + mid * n
    if start + n > len(me.vertices):
        return None
    ring = [me.vertices[start + c].co.copy() for c in range(n)]

    def d3(i, j):
        return (ring[i] - ring[j]).length

    def d2(i, j):
        p, q = profile2d[i], profile2d[j]
        return ((p[0] - q[0]) ** 2 + (p[1] - q[1]) ** 2) ** 0.5

    D3 = [[d3(i, j) for j in range(n)] for i in range(n)]
    D2 = [[d2(i, j) for j in range(n)] for i in range(n)]

    cands = []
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
            cands.append((err, perm, s))
    if not cands:
        return None
    cands.sort(key=lambda t: t[0])
    best_err, best_perm, _s = cands[0]
    # 轮廓高度对称时（近似正多边形），正反序残差一样小，不做判断
    if len(cands) > 1 and cands[1][0] <= best_err * 1e3 + 1e-18:
        return None
    # perm[col] = prof_idx
    return {i: best_perm[i] for i in range(n)}


def mark_longitudinal(me, polyline, seam_idx, sharp_idx, profile2d, v_to_col=None):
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

    col_to_edge = {}
    for e in me.edges:
        if e.index in edge_col:
            col_to_edge.setdefault(edge_col[e.index], []).append(e)

    n_sharp = n_seam = 0
    hit_cols = set()
    # 列号 → 轮廓点号：优先用几何自检（轮廓不对称时能唯一确定），
    # 失败则退回默认正序 col == prof_idx（v0.33.0 实测结论）。
    col_to_prof = detect_col_to_prof(me, n, profile2d) or {i: i for i in range(n)}
    for col, edges in col_to_edge.items():
        prof_idx = col_to_prof.get(col, col)
        # 两类标记独立判断，同一个点可以同时是锐边和缝合边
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

    关于排除倒角封盖边（v0.30.0 修正）：
      倒角 use_fill_caps 会生成一片"盖子"三角面，它们的顶点 UV 是
      (U=0/0.5/1.0, V=0.0)，即 V 恒为 0。实测这些边正好 6 条，全部落在
      V=0 上，而真实纵边的 V 都 > 0（实测 0.333 / 0.667 / 1.0）。
      所以判据加一条：V 必须 > 0，封盖边自然被排除，不需要猜曲线主方向。
      （早期用"边必须沿曲线主方向"过滤，方向靠 _dominant_dir 猜，曲线走向
      不规则时会猜错，把 180 条真纵边全部挡掉——所以那个做法已废弃。）

    model_dir 保留为兼容参数：None = 完全不过滤；Vector = 额外硬过滤方向。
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


def _dominant_dir(me):
    """网格沿曲线的主方向：用最长的若干条边的平均方向估计。

    不能用全部边平均——横向边数量多且方向互相抵消，会污染结果（实测镜像后
    会偏成斜向，导致纵边被误判为非纵边）。纵向边通常是最长的一批，取长的。
    """
    edges = []
    for e in me.edges:
        a, b = e.vertices
        delta = me.vertices[b].co - me.vertices[a].co
        ln = delta.length
        if ln < 1e-6:
            continue
        edges.append((ln, delta / ln))
    if not edges:
        return None
    # 取最长的 20%（至少 3 条）作为"主方向样本"
    edges.sort(key=lambda t: -t[0])
    take = max(3, len(edges) // 5)
    acc = None
    for _ln, n in edges[:take]:
        if acc is None:
            acc = n.copy()
        elif acc.dot(n) > 0:
            acc += n
        else:
            acc -= n
    if acc is None or acc.length < 1e-6:
        return None
    return acc.normalized()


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
            for m in before:
                try:
                    m.show_viewport = False
                except Exception:
                    pass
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

        # ---- 2) 在干净半网格上标边
        ns = nse = hit = total = 0
        if seam or sharp:
            ns, nse, hit, total = mark_longitudinal(me, None, seam, sharp, prof2d)

        # ---- 3) 把后续修改器（镜像等）真正应用掉，得到完整网格。
        #     v0.32.0：之前是把修改器"挂到网格对象上"留待实时求值，但用户要的是
        #     干净的静态网格（真正的"转为网格"），所以这里在临时对象上求值后
        #     直接烘焙成网格数据，目标对象上不留任何修改器。
        if safe_tail:
            tmp = bpy.data.objects.new('__hc_bake_tmp', me)
            try:
                context.scene.collection.objects.link(tmp)
                tmp.matrix_world = src.matrix_world.copy()
                for sm in safe_tail:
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

        name = f"{src.name}_mesh"
        me.name = name

        # ---- 4) 建/复用网格对象（不带任何修改器）
        old = bpy.data.objects.get(name)
        if old is None:
            old = self._find_prev(src)
        if old is not None and old.type == 'MESH':
            old_mesh = old.data
            old.data = me
            old.matrix_world = src.matrix_world.copy()
            old[BAKED_FROM] = src.name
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
            target[BAKED_FROM] = src.name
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

        # 平滑着色（shade_smooth）。锐边标记仍然生效：Blender 会按 use_edge_sharp
        # 在平滑着色下保留硬边，这正是这个功能的意义。
        if me.polygons:
            me.polygons.foreach_set('use_smooth', [True] * len(me.polygons))
            me.update()

        # 应用后续修改器后，统计以最终网格为准（镜像会把标记复制一份）
        n_sharp_final = sum(1 for e in me.edges if e.use_edge_sharp)
        n_seam_final = sum(1 for e in me.edges if e.use_seam)

        # 原曲线：视口与渲染都隐藏
        src.hide_set(True)
        src.hide_render = True

        # 选中网格，接着编辑
        for ob in context.selected_objects:
            ob.select_set(False)
        target.hide_set(False)
        target.select_set(True)
        context.view_layer.objects.active = target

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
        """找上一次由该曲线生成、但已被重命名的网格对象。"""
        for ob in bpy.data.objects:
            if ob.type == 'MESH' and ob.get(BAKED_FROM) == src.name:
                return ob
        return None


# ---------------------------------------------------------------- 菜单追加项
#
# 有两个不同的菜单都会显示「转换为」，且它们互不相干：
#   1) 3D 视图头部 物体 > 转换为   → VIEW3D_MT_object_convert（一个真正的 Menu 类）
#   2) 视口右键菜单里的 转换为     → VIEW3D_MT_object_context_menu 内部调用
#      layout.operator_menu_enum("object.convert", "target")，直接把 enum 项列出来，
#      完全不经过 VIEW3D_MT_object_convert.draw()。
# 所以两边都必须挂，否则从右键菜单永远看不到（v0.27.3 修正）。

def _draw_log(where, ob):
    """诊断用：记录菜单确实被绘制过（写到系统临时目录，很小）。"""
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


classes = (CH_OT_marks_toggle, CH_OT_marks_clear, CH_OT_c2t_bake_marked)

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


def _on_load_post(*_args):
    # 无条件补挂：别的插件若重置了菜单类，这里会重新挂上（幂等）
    _hook_menu()


def register():
    for c in classes:
        bpy.utils.register_class(c)
    hooked = _hook_menu()
    print(f'[curve_hair] 原生「转换为」菜单追加项: {"已挂载" if hooked else "菜单类未就绪，等文件加载后挂载"}')
    if _on_load_post not in bpy.app.handlers.load_post:
        bpy.app.handlers.load_post.append(_on_load_post)


def unregister():
    if _on_load_post in bpy.app.handlers.load_post:
        bpy.app.handlers.load_post.remove(_on_load_post)
    _unhook_menu()
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
