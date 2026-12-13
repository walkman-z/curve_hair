"""曲线渐变扭转（v0.71.0）。

方案 B：两个原生算子（渐变扭转 / 拉匀倾斜）+ Blender 左下角 Redo 面板
实时微调。核心权重算法是纯 Python 函数，方便无头单测。

设计要点：
- ``compute_spline_weights()`` 只认「控制点索引 + 权重」，不碰 bpy；
- 单点（首/末/中间）、区间、整条三种选点形态统一换算成 0.0 → 1.0 的进度，
  再交给 ``_apply_falloff()`` 决定衰减曲线；
- 倾斜量是【相对叠加】：在控制点已有 ``tilt`` 上 ``+= angle * weight``，
  不会破坏用户手工调过的扭转；
- 兼容 NURBS / POLY / BEZIER：Bezier 用 ``bezier_points`` +
  ``select_control_point``，其余用 ``points`` + ``select``。

算法示例（6 点 NURBS，选中末端点 5，angle=60°，span_count=4）：
    点 0/1 不动，点 2/3/4/5 分别 +15° / +30° / +45° / +60°。

Sub-panel 挂在原生 ``VIEW3D_PT_active_spline`` 下面，不覆盖原生功能。
"""

import math

import bpy

from .profiles import selected_curve_profile, curves_using_profile


# ------------------------------------------------------------------ 纯算法


def _apply_falloff(t, falloff):
    """把归一化进度 ``t`` 映射成权重；``t`` 先钳位到 [0.0, 1.0]。"""
    t = max(0.0, min(1.0, float(t)))
    if falloff == 'SMOOTH':
        return t * t * (3.0 - 2.0 * t)
    if falloff == 'EASE_IN':
        return t * t
    if falloff == 'EASE_OUT':
        return 1.0 - (1.0 - t) * (1.0 - t)
    return t                      # LINEAR（未知值也按线性处理）


def _dist(a, b):
    """两点欧氏距离；兼容 2D / 3D 坐标。"""
    return math.sqrt(sum((float(x) - float(y)) ** 2 for x, y in zip(a, b)))


def _cumulative(coords, idx_seq, anchor_idx=None):
    """按 ``idx_seq`` 顺序累计弦长。

    ``anchor_idx`` 给出时，从锚点先走到 ``idx_seq[0]`` 再沿序列前进
    （锚点自身权重固定为 0，不在序列里）。
    """
    out = []
    total = 0.0
    prev = anchor_idx
    for i in idx_seq:
        if prev is not None:
            total += _dist(coords[prev], coords[i])
        out.append(total)
        prev = i
    return out


def _segment_progress(coords, idx_seq, anchor_idx=None, spacing='INDEX'):
    """计算 ``idx_seq``（低权重端 → 高权重端）的归一化进度。

    返回长度与 ``idx_seq`` 相同的列表，元素在 [0.0, 1.0]。

    - ``anchor_idx`` 给出：锚点权重 0.0，不在 ``idx_seq`` 中。
      ``INDEX`` 用 ``(k + 1) / m``（m=4 → 0.25/0.5/0.75/1.0）；
      ``ARC_LENGTH`` 按从锚点开始的累计弦长比例。
    - ``anchor_idx is None``：序列自身从 0.0 走到 1.0。
      单个点时返回 ``[1.0]``；``INDEX`` 用 ``k / (m - 1)``；
      ``ARC_LENGTH`` 按累计弦长比例（总长 <= 1e-9 时回退 ``INDEX``）。
    """
    m = len(idx_seq)
    if m == 0:
        return []
    if anchor_idx is None:
        if m == 1:
            return [1.0]
        if spacing == 'ARC_LENGTH':
            cum = _cumulative(coords, idx_seq)
            total = cum[-1]
            if total > 1e-9:
                return [c / total for c in cum]
        return [k / (m - 1) for k in range(m)]

    if spacing == 'ARC_LENGTH':
        cum = _cumulative(coords, idx_seq, anchor_idx)
        total = cum[-1]
        if total > 1e-9:
            return [c / total for c in cum]
    return [(k + 1) / m for k in range(m)]


def _middle_weights(coords, idx, span, spacing, falloff):
    """中间单点：向两侧对称递减，中心点权重 1.0。

    边界裁剪：``idx - span`` / ``idx + span`` 越界时把锚点贴到首/尾，
    保证首尾不会越界，也不会被意外扭转。
    """
    n = len(coords)
    left = max(0, idx - span) if span > 0 else 0
    right = min(n - 1, idx + span) if span > 0 else n - 1

    out = {}
    # 左侧：从边界锚点 → 中心（低 → 高）
    seq_l = list(range(left, idx + 1))
    for i, t in zip(seq_l, _segment_progress(coords, seq_l, None, spacing)):
        if i != idx:
            out[i] = _apply_falloff(t, falloff)
    # 右侧：从边界锚点 → 中心（反向序列同样低 → 高）
    seq_r = list(range(right, idx - 1, -1))
    for i, t in zip(seq_r, _segment_progress(coords, seq_r, None, spacing)):
        if i != idx:
            out[i] = _apply_falloff(t, falloff)
    out[idx] = _apply_falloff(1.0, falloff)
    return out


def compute_spline_weights(coords, selected_indices, span_count=4,
                           spacing='INDEX', falloff='LINEAR', reverse=False):
    """计算单条 spline 受影响控制点的权重。

    参数
    ----
    coords : [(x, y, z), ...]
        控制点坐标序列（长度 n）。
    selected_indices : iterable[int]
        选中的控制点索引（允许乱序 / 重复 / 越界，内部会排序去重裁剪）。
    span_count : int
        仅单点选中时生效：0 = 整条样条；N = 连续影响 N 个控制点。
        多点区间选中时忽略（按首尾索引之间的区间处理）。
    spacing : {'INDEX', 'ARC_LENGTH'}
        ``INDEX`` 按序号等差；``ARC_LENGTH`` 按弦长比例。
    falloff : {'LINEAR', 'SMOOTH', 'EASE_IN', 'EASE_OUT'}
        衰减曲线。
    reverse : bool
        反转高权重端（单点首/末与整条 / 区间都支持）。

    返回
    ----
    dict[int, float]
        受影响控制点索引 → 权重（0.0 .. 1.0）。
    """
    n = len(coords)
    if n <= 0:
        return {}
    sel = sorted({int(i) for i in selected_indices if 0 <= int(i) < n})
    if not sel:
        return {}
    if n == 1:
        return {0: _apply_falloff(1.0, falloff)}

    span = max(0, int(span_count))

    # ---- 单点选中：首 / 末 / 中间
    if len(sel) == 1:
        idx = sel[0]
        if idx == n - 1:
            if 0 < span < n:
                seq = list(range(n - span, n))
                ts = _segment_progress(coords, seq, n - span - 1, spacing)
                if reverse:
                    ts = list(reversed(ts))
            else:
                seq = list(range(n))
                if reverse:
                    seq = list(reversed(seq))
                ts = _segment_progress(coords, seq, None, spacing)
            return {i: _apply_falloff(t, falloff)
                    for i, t in zip(seq, ts)}

        if idx == 0:
            if 0 < span < n:
                seq = list(range(span - 1, -1, -1))
                ts = _segment_progress(coords, seq, span, spacing)
                if reverse:
                    ts = list(reversed(ts))
            else:
                seq = list(range(n - 1, -1, -1))
                if reverse:
                    seq = list(reversed(seq))
                ts = _segment_progress(coords, seq, None, spacing)
            return {i: _apply_falloff(t, falloff)
                    for i, t in zip(seq, ts)}

        return _middle_weights(coords, idx, span, spacing, falloff)

    # ---- 多点选中：只处理首尾之间的区间，区间外不受影响
    lo, hi = sel[0], sel[-1]
    seq = list(range(lo, hi + 1))
    if reverse:
        seq = list(reversed(seq))
    ts = _segment_progress(coords, seq, None, spacing)
    return {i: _apply_falloff(t, falloff) for i, t in zip(seq, ts)}


# ------------------------------------------------------------------ 曲线读写


def _spline_points(spline):
    """返回 spline 的控制点集合：Bezier 用 bezier_points，其余用 points。"""
    if spline.type == 'BEZIER':
        return spline.bezier_points
    return spline.points


def _selected_attr(spline):
    """选中态属性名（Bezier 与 NURBS/POLY 不同）。"""
    return 'select_control_point' if spline.type == 'BEZIER' else 'select'


def _point_co(p):
    co = p.co
    return (co.x, co.y, co.z)


def _spline_inputs(spline):
    """返回 (控制点集合, 坐标列表, 选中索引列表)。"""
    pts = _spline_points(spline)
    attr = _selected_attr(spline)
    coords = [_point_co(p) for p in pts]
    sel = [i for i, p in enumerate(pts) if getattr(p, attr)]
    return pts, coords, sel


# ------------------------------------------------------------------ 两个应用函数


def apply_gradual_tilt(curve_obj, angle=math.radians(60.0), span_count=4,
                       spacing='INDEX', falloff='LINEAR', reverse=False):
    """在选中控制点已有 ``tilt`` 上叠加渐变增量。

    返回 ``(splines_count, points_count)``：实际被修改的样条数与控制点数。
    """
    if curve_obj is None or getattr(curve_obj, 'type', '') != 'CURVE':
        return 0, 0
    data = getattr(curve_obj, 'data', None)
    if data is None:
        return 0, 0

    sp_cnt = 0
    pt_cnt = 0
    for spline in data.splines:
        pts, coords, sel = _spline_inputs(spline)
        if not sel:
            continue
        weights = compute_spline_weights(
            coords, sel, span_count=span_count, spacing=spacing,
            falloff=falloff, reverse=reverse)
        if not weights:
            continue
        touched = 0
        for i, w in weights.items():
            if w <= 0.0:
                continue
            pts[i].tilt += angle * w
            touched += 1
        if touched:
            sp_cnt += 1
            pt_cnt += touched
    if pt_cnt > 0 and hasattr(data, 'update_tag'):
        data.update_tag()
    return sp_cnt, pt_cnt


def apply_smooth_tilt(curve_obj, spacing='INDEX', falloff='LINEAR'):
    """把首尾的 ``tilt`` 在区间内按衰减曲线拉匀。

    - 选中 >= 2 个点：取首尾选中点作为区间；
    - 仅选中 1 个点且样条有 >= 3 个点：取整条样条首尾；
    - 不改区间外的控制点。

    返回 ``(splines_count, points_count)``。
    """
    if curve_obj is None or getattr(curve_obj, 'type', '') != 'CURVE':
        return 0, 0
    data = getattr(curve_obj, 'data', None)
    if data is None:
        return 0, 0

    sp_cnt = 0
    pt_cnt = 0
    for spline in data.splines:
        pts, coords, sel = _spline_inputs(spline)
        n = len(pts)
        if not sel or n < 2:
            continue
        if len(sel) >= 2:
            lo, hi = sel[0], sel[-1]
        elif n >= 3:
            lo, hi = 0, n - 1
        else:
            continue
        if hi <= lo:
            continue

        t0 = pts[lo].tilt
        t1 = pts[hi].tilt
        idx_seq = list(range(lo, hi + 1))
        ts = _segment_progress(coords, idx_seq, None, spacing)
        for i, t in zip(idx_seq, ts):
            pts[i].tilt = t0 + (t1 - t0) * _apply_falloff(t, falloff)
        sp_cnt += 1
        pt_cnt += len(idx_seq)
    if pt_cnt > 0 and hasattr(data, 'update_tag'):
        data.update_tag()
    return sp_cnt, pt_cnt


# ------------------------------------------------------------------ 场景属性

TILT_ANGLE_KEY = 'hc_tilt_angle'
TILT_SPAN_KEY = 'hc_tilt_span_count'
TILT_SPACING_KEY = 'hc_tilt_spacing'
TILT_FALLOFF_KEY = 'hc_tilt_falloff'
TILT_REVERSE_KEY = 'hc_tilt_reverse'

_SCENE_PROP_KEYS = (
    TILT_ANGLE_KEY, TILT_SPAN_KEY, TILT_SPACING_KEY,
    TILT_FALLOFF_KEY, TILT_REVERSE_KEY,
)

_SPACING_ITEMS = [
    ('INDEX', '按点数均匀', '按控制点序号等差分配'),
    ('ARC_LENGTH', '按弧长均匀', '按控制点间距弧长比例分配'),
]

_FALLOFF_ITEMS = [
    ('LINEAR', '线性', '均匀线性渐变'),
    ('SMOOTH', '平滑', '首尾平滑过渡'),
    ('EASE_IN', '缓入', '靠近末端变化更急'),
    ('EASE_OUT', '缓出', '靠近起始变化更快'),
]


def _ensure_scene_props():
    """幂等挂载 N 面板的渐变扭转参数到 bpy.types.Scene（热重载保留已有值）。"""
    sc = bpy.types.Scene
    if not hasattr(sc, TILT_ANGLE_KEY):
        setattr(sc, TILT_ANGLE_KEY, bpy.props.FloatProperty(
            name='扭转角度', subtype='ANGLE', unit='ROTATION',
            default=math.radians(60.0),
            soft_min=math.radians(-360.0), soft_max=math.radians(360.0),
            step=500, precision=1,
            description='末端控制点相对起始端的最大扭转角度（正负控制方向）'))
    if not hasattr(sc, TILT_SPAN_KEY):
        setattr(sc, TILT_SPAN_KEY, bpy.props.IntProperty(
            name='影响点数', default=4, min=0, soft_max=32,
            description='仅选单个控制点时生效：0 = 整条样条，'
                        'N = 连续影响 N 个控制点（如 4 点扭 60° = 15°/30°/45°/60°）'))
    if not hasattr(sc, TILT_SPACING_KEY):
        setattr(sc, TILT_SPACING_KEY, bpy.props.EnumProperty(
            name='分布方式', items=_SPACING_ITEMS, default='INDEX'))
    if not hasattr(sc, TILT_FALLOFF_KEY):
        setattr(sc, TILT_FALLOFF_KEY, bpy.props.EnumProperty(
            name='衰减曲线', items=_FALLOFF_ITEMS, default='LINEAR'))
    if not hasattr(sc, TILT_REVERSE_KEY):
        setattr(sc, TILT_REVERSE_KEY, bpy.props.BoolProperty(
            name='反转方向', default=False,
            description='把高权重端换到另一侧'))


# ------------------------------------------------------------------ 算子


class CH_OT_curve_gradual_tilt(bpy.types.Operator):
    """给选中控制点叠加渐变扭转（相对当前 tilt）"""
    bl_idname = 'curve_hair.curve_gradual_tilt'
    bl_label = '渐变扭转'
    bl_description = ('沿活动样条从选中的一端向另一端渐变叠加扭转；'
                      '选单个点时用「影响点数」控制渐变长度，'
                      '可在左下角面板拖动滑条实时预览')
    bl_options = {'REGISTER', 'UNDO'}

    angle: bpy.props.FloatProperty(
        name='扭转角度', subtype='ANGLE', unit='ROTATION',
        default=math.radians(60.0),
        soft_min=math.radians(-360.0), soft_max=math.radians(360.0),
        step=500, precision=1,
        description='末端控制点相对起始端的最大扭转角度')

    span_count: bpy.props.IntProperty(
        name='影响点数', default=4, min=0, soft_max=32,
        description='仅选单个控制点时生效：0 = 整条样条，'
                    'N = 连续影响 N 个控制点（如 4 点扭 60° = 15°/30°/45°/60°）')

    spacing: bpy.props.EnumProperty(
        name='分布方式', items=_SPACING_ITEMS, default='INDEX')

    falloff: bpy.props.EnumProperty(
        name='衰减曲线', items=_FALLOFF_ITEMS, default='LINEAR')

    reverse: bpy.props.BoolProperty(
        name='反转方向', default=False,
        description='把高权重端换到另一侧')

    @classmethod
    def poll(cls, context):
        ob = getattr(context, 'active_object', None)
        return (getattr(context, 'mode', '') == 'EDIT_CURVE'
                and ob is not None and getattr(ob, 'type', '') == 'CURVE')

    def execute(self, context):
        objs = [o for o in (getattr(context, 'objects_in_mode', None) or ())
                if getattr(o, 'type', '') == 'CURVE']
        if not objs:
            act = getattr(context, 'active_object', None)
            if act is not None and getattr(act, 'type', '') == 'CURVE':
                objs = [act]

        sp_cnt = 0
        pt_cnt = 0
        for ob in objs:
            s, p = apply_gradual_tilt(
                ob, angle=self.angle, span_count=self.span_count,
                spacing=self.spacing, falloff=self.falloff,
                reverse=self.reverse)
            sp_cnt += s
            pt_cnt += p

        if pt_cnt <= 0:
            self.report({'WARNING'}, '请先选中至少一个控制点')
            return {'CANCELLED'}
        # 若用户在左下角 Redo 面板微调了数值，同步回 N 面板保持一致
        sc = getattr(context, 'scene', None)
        if sc is not None:
            try:
                if hasattr(sc, TILT_ANGLE_KEY):
                    setattr(sc, TILT_ANGLE_KEY, self.angle)
                if hasattr(sc, TILT_SPAN_KEY):
                    setattr(sc, TILT_SPAN_KEY, self.span_count)
                if hasattr(sc, TILT_SPACING_KEY):
                    setattr(sc, TILT_SPACING_KEY, self.spacing)
                if hasattr(sc, TILT_FALLOFF_KEY):
                    setattr(sc, TILT_FALLOFF_KEY, self.falloff)
                if hasattr(sc, TILT_REVERSE_KEY):
                    setattr(sc, TILT_REVERSE_KEY, self.reverse)
            except Exception:
                pass
        self.report({'INFO'},
                    f'渐变扭转 {math.degrees(self.angle):.1f}°：'
                    f'{sp_cnt} 条样条，{pt_cnt} 个控制点')
        return {'FINISHED'}


class CH_OT_curve_smooth_tilt(bpy.types.Operator):
    """把首尾的 tilt 在选中区间内拉匀"""
    bl_idname = 'curve_hair.curve_smooth_tilt'
    bl_label = '拉匀倾斜'
    bl_description = ('按选中区间的首尾 tilt 重新均匀插值；'
                      '只选 1 个点时作用于整条样条')
    bl_options = {'REGISTER', 'UNDO'}

    spacing: bpy.props.EnumProperty(
        name='分布方式', items=_SPACING_ITEMS, default='INDEX')

    falloff: bpy.props.EnumProperty(
        name='衰减曲线', items=_FALLOFF_ITEMS, default='LINEAR')

    @classmethod
    def poll(cls, context):
        ob = getattr(context, 'active_object', None)
        return (getattr(context, 'mode', '') == 'EDIT_CURVE'
                and ob is not None and getattr(ob, 'type', '') == 'CURVE')

    def execute(self, context):
        objs = [o for o in (getattr(context, 'objects_in_mode', None) or ())
                if getattr(o, 'type', '') == 'CURVE']
        if not objs:
            act = getattr(context, 'active_object', None)
            if act is not None and getattr(act, 'type', '') == 'CURVE':
                objs = [act]

        sp_cnt = 0
        pt_cnt = 0
        for ob in objs:
            s, p = apply_smooth_tilt(
                ob, spacing=self.spacing, falloff=self.falloff)
            sp_cnt += s
            pt_cnt += p

        if pt_cnt <= 0:
            self.report({'WARNING'}, '请先选中至少一个控制点')
            return {'CANCELLED'}
        self.report({'INFO'},
                    f'拉匀倾斜：{sp_cnt} 条样条，{pt_cnt} 个控制点')
        return {'FINISHED'}


# ------------------------------------------------------------------ 子面板


def _op(layout, idname, **kwargs):
    """layout.operator() 在算子未注册时会返回 None（Blender 5.2 实测），
    直接往上赋属性会让整个面板绘制抛 AttributeError。调用方必须判空。"""
    return layout.operator(idname, **kwargs)


class CH_PT_active_spline_tools(bpy.types.Panel):
    """挂在原生「活动样条线」下面的曲线头发工具"""
    bl_idname = 'CH_PT_active_spline_tools'
    bl_label = '曲线头发工具'
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = 'Item'
    bl_parent_id = 'VIEW3D_PT_active_spline'

    @classmethod
    def poll(cls, context):
        ob = getattr(context, 'active_object', None)
        return (getattr(context, 'mode', '') == 'EDIT_CURVE'
                and ob is not None and getattr(ob, 'type', '') == 'CURVE')

    def draw(self, context):
        layout = self.layout
        sc = getattr(context, 'scene', None)

        # ---- 参数区：直接在 N 面板设置扭转角度 / 影响点数 / 分布 / 衰减 / 反转
        if sc is not None and hasattr(sc, TILT_ANGLE_KEY):
            col = layout.column(align=True)
            col.prop(sc, TILT_ANGLE_KEY, text='扭转角度')
            col.prop(sc, TILT_SPAN_KEY, text='影响点数')
            row_opt = layout.row(align=True)
            row_opt.prop(sc, TILT_SPACING_KEY, text='')
            row_opt.prop(sc, TILT_FALLOFF_KEY, text='')
            layout.prop(sc, TILT_REVERSE_KEY, text='反转方向')

        # ---- 扭转执行按钮：将面板参数直接带入算子（点击后仍可在左下角 Redo 微调）
        row = layout.row(align=True)
        op_g = _op(row, 'curve_hair.curve_gradual_tilt',
                   text='渐变扭转', icon='MOD_SIMPLEDEFORM')
        if op_g is not None and sc is not None and hasattr(sc, TILT_ANGLE_KEY):
            op_g.angle = getattr(sc, TILT_ANGLE_KEY)
            op_g.span_count = getattr(sc, TILT_SPAN_KEY)
            op_g.spacing = getattr(sc, TILT_SPACING_KEY)
            op_g.falloff = getattr(sc, TILT_FALLOFF_KEY)
            op_g.reverse = getattr(sc, TILT_REVERSE_KEY)

        op_s = _op(row, 'curve_hair.curve_smooth_tilt',
                   text='拉匀倾斜', icon='SMOOTHCURVE')
        if op_s is not None and sc is not None and hasattr(sc, TILT_SPACING_KEY):
            op_s.spacing = getattr(sc, TILT_SPACING_KEY)
            op_s.falloff = getattr(sc, TILT_FALLOFF_KEY)

        # ---- 轮廓区：在曲线编辑模式下也能直接编辑它绑定的轮廓
        layout.separator()
        src_obj, src_prof, _kind = selected_curve_profile(context)
        row2 = layout.row(align=True)
        if src_prof is not None:
            op = _op(row2, 'curve_hair.edit_curve_profile',
                     text=f'编辑「{src_prof.name}」', icon='MOD_CURVE')
            if op is not None:
                op.profile = src_prof.name

            n = len(curves_using_profile(src_prof))
            if n > 1:
                row3 = layout.row(align=True)
                op = _op(row3, 'curve_hair.profile_instance_for_curve',
                         text=f'实例化 Shape（被 {n} 条共享）',
                         icon='DUPLICATE')
                if op is not None:
                    op.profile = src_prof.name
                    if src_obj is not None:
                        op.curve = src_obj.name
        else:
            row2.enabled = False
            row2.label(text='当前曲线未绑定轮廓', icon='INFO')


classes = (
    CH_OT_curve_gradual_tilt,
    CH_OT_curve_smooth_tilt,
    CH_PT_active_spline_tools,
)


def register():
    for c in classes:
        bpy.utils.register_class(c)
    _ensure_scene_props()


def unregister(wheel_reload=False):
    for c in reversed(classes):
        try:
            bpy.utils.unregister_class(c)
        except Exception:
            pass
    if not wheel_reload:
        for key in _SCENE_PROP_KEYS:
            try:
                if hasattr(bpy.types.Scene, key):
                    delattr(bpy.types.Scene, key)
            except Exception:
                pass
