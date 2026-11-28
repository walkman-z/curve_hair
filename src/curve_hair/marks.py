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

    实测（Blender 5.2）：
      - Curve to Tube：顶点严格 v = i*n + j（i=环号, j=轮廓点号, n=轮廓点数），
        且 j 与轮廓点号【反序】：j = n - 1 - 轮廓点号；封盖复用环顶点、不加点。
      - 原生倒角 + 封盖：会把首尾环的顶点【整份复制】一份当盖子，排在主体前面，
        所以主体区有个起始偏移 base，且封盖复制点之间的边长度为零。
    两种情况都能用同一条判据：
      纵向边的顶点索引差恰好为 n（横向边差 1 或 n-1）。
    于是：
      base   = 所有纵边里较小的那个端点索引的最小值
      列号   = (min(a, b) - base) % n
      轮廓点号 = n - 1 - 列号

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

    # 找纵边：索引差恰好 n，且不是封盖复制点之间的零长度边
    verts = []
    for e in me.edges:
        a, b = e.vertices
        if abs(a - b) != n:
            continue
        if (me.vertices[a].co - me.vertices[b].co).length < 1e-6:
            continue
        verts.append((e, min(a, b)))
    if not verts:
        return 0, 0, 0, 0
    base = min(m for _e, m in verts)

    n_sharp = n_seam = 0
    hit_cols = set()
    for e, m in verts:
        col = (m - base) % n
        prof_idx = n - 1 - col
        # 两类标记独立判断，同一个点可以同时是锐边和缝合边
        if prof_idx in sharp_idx:
            e.use_edge_sharp = True
            n_sharp += 1
            hit_cols.add(col)
        if prof_idx in seam_idx:
            e.use_seam = True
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
