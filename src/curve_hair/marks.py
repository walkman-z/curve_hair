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

def mark_longitudinal(me, polyline, seam_idx, sharp_idx, profile2d):
    """给轮廓标记点对应的【纵向边列】加锐边/缝合边。

    两条判据并用（v0.29.0 起）：

    1) 索引法（主）：实测（Blender 5.2）
       - Curve to Tube：顶点严格 v = i*n + j（i=环号, j=轮廓点号, n=轮廓点数），
         j 与轮廓点号【反序】：j = n - 1 - 轮廓点号；封盖复用环顶点、不加点。
       - 原生倒角 + 封盖：把首尾环的顶点整份复制一份当盖子，排在主体前面，
         所以主体区有起始偏移 base，且封盖复制点之间是零长度边。
       纵向边顶点索引差恰好为 n（横向边差 1 或 n-1）。
         列号 = (min(a,b) - base) % n，点号 = n - 1 - 列号

    2) UV 法（补漏）：Curve to Tube / 倒角都会输出 UV，
       U 沿曲线、V 绕截面。纵向边两端 V 相同、U 不同；横向边相反。
       实测 V = j/n（j=0 显示为 1.0），故 列号 = round(V * n) % n。
       镜像修改器合并/裁切顶点后，索引差不再成立（实测 24 顶点合并成 15，
       索引法漏掉 3 条纵边），但 UV 依旧完整，用它补齐。

    polyline 参数保留但不再使用（早期几何推断方案遗留）。
    返回 (锐边数, 缝合边数, 命中列数, 总列数)。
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

    co = [v.co for v in me.vertices]        # 缓存，避免逐边取属性

    # ---- 判据 1：索引差 == n，且不是封盖复制点之间的零长度边
    idx_verts = []
    for e in me.edges:
        a, b = e.vertices
        if abs(a - b) != n:
            continue
        if (co[a] - co[b]).length < 1e-6:
            continue
        idx_verts.append((e, min(a, b)))

    # ---- 判据 2：UV 纵向边（两端 V 相同、U 不同）
    vmap = _uv_vertex_map(me)
    uv_verts = _uv_vertical_edges(me, vmap)
    if not idx_verts and not uv_verts:
        return 0, 0, 0, 0

    # ---- 建立 V → 列号 对照表，以索引法为准（它能精确处理不均匀的 V）
    v_to_col = {}
    if idx_verts:
        base = min(m for _e, m in idx_verts)
        for e, m in idx_verts:
            v = _edge_v(vmap, e)
            if v is None:
                continue
            col = (m - base) % n
            cnt = v_to_col.setdefault(v, {})
            cnt[col] = cnt.get(col, 0) + 1
        v_to_col = {v: max(c, key=c.get) for v, c in v_to_col.items()}

    # ---- 合并两组边：edge.index -> 列号
    edge_col = {}
    if idx_verts:
        base = min(m for _e, m in idx_verts)
        for e, m in idx_verts:
            edge_col[e.index] = (m - base) % n
    uv_only = 0
    if uv_verts:
        # 安全阀：只有 UV 法与索引法在重叠部分完全吻合时，才采信 UV 补漏。
        # 倒角封盖的复制顶点 UV 是退化的（同一 V 出现在多处），那种情况下
        # UV 法会把非纵边也算进来——此时宁可不补，也不能标错。
        trusted = True
        if idx_verts:
            # 用学习到的 V→列 映射来校验（不能用 round(v*n)，V 不一定均匀）
            agree = total_overlap = 0
            for e, v in uv_verts:
                if e.index not in edge_col:
                    continue
                total_overlap += 1
                if v_to_col.get(v) == edge_col[e.index]:
                    agree += 1
            trusted = total_overlap > 0 and agree == total_overlap
        else:
            # 没有索引法结果作对照时，用"每列边数应大致相等"来判可信：
            # 退化 UV 会让某些列异常膨胀。
            per_col = {}
            for _e, v in uv_verts:
                c = round(v * n) % n
                per_col[c] = per_col.get(c, 0) + 1
            if per_col:
                lo, hi = min(per_col.values()), max(per_col.values())
                trusted = hi <= max(2, lo * 2)
        if trusted:
            for e, v in uv_verts:
                if e.index in edge_col:
                    continue                    # 索引法已覆盖，以它为准
                col = v_to_col.get(v)
                if col is None:
                    # 索引法没给出该 V 的列：按 V = j/n 的规律推算（仅均匀分布时成立）
                    col = int(round(v * n)) % n
                edge_col[e.index] = col
                uv_only += 1

    col_to_edge = {}
    for e in me.edges:
        if e.index in edge_col:
            col_to_edge.setdefault(edge_col[e.index], []).append(e)

    n_sharp = n_seam = 0
    hit_cols = set()
    for col, edges in col_to_edge.items():
        prof_idx = n - 1 - col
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
        if ua[1] <= 1e-6:
            continue                      # V=0 → 倒角封盖边，不是纵边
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

        # 取求值结果（= 所有修改器/倒角已应用），做成独立网格数据；原对象不动
        dg = context.evaluated_depsgraph_get()
        try:
            me = bpy.data.meshes.new_from_object(
                src.evaluated_get(dg), preserve_all_data_layers=True, depsgraph=dg)
        except (RuntimeError, TypeError) as e:
            self.report({'WARNING'}, f"生成网格失败: {e}")
            return {'CANCELLED'}
        if me is None or not me.vertices:
            self.report({'WARNING'}, "求值结果没有网格（检查 Curve to Tube / 倒角是否启用）")
            return {'CANCELLED'}

        ns = nse = hit = total = 0
        if seam or sharp:
            ns, nse, hit, total = mark_longitudinal(me, None, seam, sharp, prof2d)

        name = f"{src.name}_mesh"
        me.name = name

        # 覆盖上一次生成的网格（按对象名，其次按本插件打的来源标记找）
        old = bpy.data.objects.get(name)
        if old is None:
            old = self._find_prev(src)
        if old is not None and old.type == 'MESH':
            old_mesh = old.data
            old.data = me                 # 换数据，保留对象名/矩阵/集合/动画
            old.matrix_world = src.matrix_world.copy()
            old[BAKED_FROM] = src.name
            target = old
            if old_mesh is not None and old_mesh.users == 0:
                bpy.data.meshes.remove(old_mesh)
            reused = True
        else:
            target = bpy.data.objects.new(name, me)
            target.matrix_world = src.matrix_world.copy()
            target[BAKED_FROM] = src.name
            for c in (list(src.users_collection) or [context.scene.collection]):
                c.objects.link(target)
            reused = False

        me.update()

        # 平滑着色（shade_smooth）。锐边标记仍然生效：Blender 会按 use_edge_sharp
        # 在平滑着色下保留硬边，这正是这个功能的意义。
        if me.polygons:
            me.polygons.foreach_set('use_smooth', [True] * len(me.polygons))
            me.update()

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
                                  f"锐边 {ns} 条、缝合边 {nse} 条"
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
