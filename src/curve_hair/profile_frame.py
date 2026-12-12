"""v0.24.6 轮廓帧编辑器——不再分割面板。

HairMesh 原版（profile_editor）从不分割视口：它把编辑用的帧直接画在当前 3D 视口上，
算子就地 modal 运行。本模块按此重做：

- 按钮（panel.py 的"编辑轮廓"）→ execute 里就地 INVOKE 本算子（同一个 area/region，
  modal 事件路由天然成立——历轮"编辑器活着却收不到鼠标事件"的根因就是分割出的
  新面板不在事件路由里）
- 帧画在视口底部居中，POST_PIXEL；不切相机、不锁视角、不动局部视图、不关 UI
- 数据真源仍是 bevel_object 引用的 POLY 轮廓曲线对象，支持多 spline（一 spline 一帧，
  Tab 轮换）
- 旧版 BEZIER/NURBS 轮廓在调起时原位转 POLY（v0.24.3c 的 ensure_poly）

交互（与 HairMesh 的 profile_editor 同语义）：
  左键点选（松手保持）/ Shift+左键扩选 / 拖动过阈才动（防手抖，取 Preferences > Input
  的 Drag Threshold）/ 拖动中 Shift 吸附 0.05 / 右键在最近边上加点 / 双击删点 /
  X 删选中 / C 闭合-开放切换 / Tab 下一 spline / Ctrl+Z 编辑器内撤销 /
  Enter/Esc 退出。

坐标：轮廓点在 XY 平面（Z≈0）。帧内 x 右、y 上，单位为轮廓世界单位；
帧布局按视口区域像素（随 UI scale）。
"""

import math
import time

import bpy

PICK_PX = 9.0
GLUE_PX = 8.0
SNAP_STEP = 0.05
FRAME_W = 238.0        # 帧宽（逻辑像素）
FRAME_H = 188.0        # 帧高
MARGIN_PX = 48.0       # 帧底距视口底
GAP_PX = 14.0          # 帧间距
MIN_POINTS = 3         # 每条 spline 最少点数

BG = (0.10, 0.10, 0.10, 0.92)
BORDER = (0.23, 0.23, 0.23, 1.0)
GRID = (0.17, 0.17, 0.17, 1.0)
AXIS = (0.29, 0.29, 0.29, 1.0)
LINE = (0.73, 0.64, 1.0, 1.0)
FILL = (0.56, 0.47, 0.88, 0.28)
PT = (0.89, 0.84, 1.0, 1.0)
HOVER = (1.0, 0.82, 0.48, 1.0)
SELECTED = (1.0, 0.60, 0.18, 1.0)
DRAG = (1.0, 0.60, 0.18, 1.0)
# 标记色：与选中(橙)/悬停(浅黄)/普通(浅紫)都不冲突
SEAM = (0.20, 0.85, 0.95, 1.0)      # 青蓝 = 缝合边
SHARP = (0.95, 0.20, 0.25, 1.0)     # 纯红 = 锐边
BOTH = (0.70, 1.0, 0.35, 1.0)       # 黄绿 = 两种都标了（异常数据兜底）
CENTRE = (0.79, 0.72, 1.0, 1.0)
# 多条 spline 叠在同一帧里时的配色（按顺序循环取）
SPLINE_COLORS = (
    (0.73, 0.64, 1.0, 1.0),     # 紫
    (0.42, 0.85, 0.62, 1.0),    # 绿
    (0.95, 0.72, 0.35, 1.0),    # 橙
    (0.40, 0.78, 0.95, 1.0),    # 蓝
    (0.92, 0.55, 0.75, 1.0),    # 粉
    (0.80, 0.90, 0.40, 1.0),    # 黄绿
)
SEL_RING = (1.0, 1.0, 1.0, 1.0)
LABEL = (0.80, 0.80, 0.80, 1.0)

# 线宽/环半径（逻辑像素，随 UI scale）
GRID_PX = 1.0
OUTLINE_PX = 1.5
RING_PX = 2.0
SEL_RING_PX = 7.5
MARK_RING_PX = 9.5          # 标记环半径（比选中环大一圈，两者可同时看清）
GLUED = (0.37, 0.82, 1.0, 1.0)

# 导航事件：中键转动 / 滚轮缩放 / 小键盘视角 —— 放行给 Blender，
# 编辑轮廓时仍能自由转 3D 视角（HairMesh ops_draw.NAV_EVENTS 同款）
NAV_EVENTS = frozenset({
    'MIDDLEMOUSE', 'WHEELUPMOUSE', 'WHEELDOWNMOUSE', 'WHEELINMOUSE', 'WHEELOUTMOUSE',
    'TRACKPADPAN', 'TRACKPADZOOM', 'MOUSEROTATE', 'MOUSESMARTZOOM',
    'NUMPAD_0', 'NUMPAD_1', 'NUMPAD_2', 'NUMPAD_3', 'NUMPAD_4', 'NUMPAD_5',
    'NUMPAD_6', 'NUMPAD_7', 'NUMPAD_8', 'NUMPAD_9', 'NUMPAD_PERIOD',
    'NUMPAD_MINUS', 'NUMPAD_PLUS', 'NUMPAD_SLASH', 'NUMPAD_ASTERIX', 'HOME', 'NDOF_MOTION',
})

# 小键盘数字键：变换输入数值时要用，其余时候放行给视图导航
_NUMPAD_NUMERIC = frozenset({
    'NUMPAD_0', 'NUMPAD_1', 'NUMPAD_2', 'NUMPAD_3', 'NUMPAD_4',
    'NUMPAD_5', 'NUMPAD_6', 'NUMPAD_7', 'NUMPAD_8', 'NUMPAD_9',
    'NUMPAD_PERIOD', 'NUMPAD_MINUS',
})

HEADER = "HairCurve 轮廓帧编辑器"
KEYS = (
    (('左键',), '选点/拖动'), (('Shift+左键',), '扩选'), (('框选',), '空白处拖动'),
    (('A',), '全选'), (('G',), '移动'), (('GX/GY',), '轴向移动'),
    (('S',), '缩放'), (('SX/SY',), '轴向缩放'), (('拖动中 Shift',), '吸附 0.05'),
    (('右键',), '加点'), (('双击',), '删点'), (('X',), '删选中'),
    (('Shift+D',), '复制选中点'), (('C',), '闭合/开放'),
    (('Tab',), '下一 spline'), (('Ctrl+Z',), '撤销'), (('Enter/Esc',), '退出'),
    (('中键拖',), '转视角'), (('滚轮',), '缩放视图'),
    (('Shift+S',), '缝合边标记'), (('R',), '锐边标记'),
    (('I',), '实例化轮廓（独享）'),
)

STATE = {'op': None}


def _redraw(context):
    """安全重绘：context / area 为空时静默跳过（后台、异常路径都会遇到）。"""
    if context is None:
        return
    try:
        area = getattr(context, 'area', None)
        if area is not None:
            area.tag_redraw()
    except Exception:
        pass


def _drop_draw_handler():
    """摘除残留的帧绘制 handler（可重复调用）。"""
    h = STATE.pop('handle', None)
    if h is None:
        return
    try:
        bpy.types.SpaceView3D.draw_handler_remove(h, 'WINDOW')
    except (ValueError, ReferenceError, RuntimeError, AttributeError):
        pass


def _op_stale(op):
    """这个 modal 实例是不是已经作废了（见 CH_OT_profile_frame_edit._stale）。

    用模块函数而不是 self._stale()：测试/异常路径里的实例可能只是个
    轻量命名空间，没有方法可调。
    """
    if getattr(op, '_closed', False):
        return True
    return bool(getattr(op, '_session', False) and STATE.get('op') is not op)


def _op_prof_alive(op):
    """op.prof 是否仍指向一个活着的对象。"""
    try:
        prof = getattr(op, 'prof', None)
        return prof is not None and prof.name in bpy.data.objects
    except (ReferenceError, AttributeError):
        return False
    except Exception:
        return False


# ---------------------------------------------------------------- 坐标与布局

def _ui_scale():
    return bpy.context.preferences.system.ui_scale or 1.0


def _drag_threshold(ui):
    return bpy.context.preferences.inputs.drag_threshold_mouse * ui


def fit_of(splines):
    """所有样条点的包围盒 → (中心x, 中心y, 半宽)。帧按它自动缩放，
    轮廓再小也能铺满帧、再大也不会溢出。"""
    xs, ys = [], []
    for sp in splines:
        for p in sp.points:
            xs.append(p.co.x)
            ys.append(p.co.y)
    if not xs:
        return (0.0, 0.0, 1.0)
    cx = (min(xs) + max(xs)) / 2.0
    cy = (min(ys) + max(ys)) / 2.0
    half = max(max(xs) - min(xs), max(ys) - min(ys)) / 2.0
    return (cx, cy, max(half, 1e-5))


def frames_layout(region_w, n, ui):
    """帧在视口底部居中。

    v0.39.2：不管有多少条 spline，都只用【一个】帧框 —— 它们属于同一个轮廓，
    叠在同一窗口里显示（与 Blender 曲线编辑一致：多条 spline 共用视图）。
    返回固定长度 1 的列表，调用方按 boxes[0] 统一取框。
    """
    w, h = FRAME_W * ui, FRAME_H * ui
    x = (region_w - w) / 2.0
    y_top = MARGIN_PX * ui + h
    return [(x, y_top, w, h)]


def _scale_of(box, fit):
    """世界单位 → 像素：半宽映射到帧内 0.9 个半宽（留 10% 边）"""
    return min(box[2], box[3]) * 0.45 / max(fit[2], 1e-9)


def world_to_frame(box, x, y, fit=(0.0, 0.0, 1.0)):
    x0, y0, w, h = box
    sc = _scale_of(box, fit)
    return x0 + w / 2.0 + (x - fit[0]) * sc, y0 + h / 2.0 + (y - fit[1]) * sc


def frame_to_world(box, fx, fy, fit=(0.0, 0.0, 1.0)):
    x0, y0, w, h = box
    sc = _scale_of(box, fit)
    return (fx - (x0 + w / 2.0)) / sc + fit[0], (fy - (y0 + h / 2.0)) / sc + fit[1]


def _in_frame(box, fx, fy):
    x0, y0, w, h = box
    return x0 <= fx <= x0 + w and y0 <= fy <= y0 + h


# ---------------------------------------------------------------- 纯规则（HairMesh profedit 同源）

def nearest(pts, fx, fy, ui):
    """帧像素下最近点序号；超出 PICK 半径返回 -1"""
    best, bd = -1, PICK_PX * ui
    for i, (px, py) in enumerate(pts):
        d = math.hypot(px - fx, py - fy)
        if d < bd:
            best, bd = i, d
    return best


def insert_at(pts, fx, fy, cyclic=True):
    """最近边插点：(插到 pts[i] 之后, 新点帧像素)

    cyclic=False（开放曲线）时**不**检测 pts[n-1] -> pts[0] 这条虚拟闭合边，
    否则在开口处点右键会插到"看不见的边"上，点序错乱。
    """
    n = len(pts)
    if n < 2:
        return n - 1, (fx, fy)
    best, bd, q = n - 1, float('inf'), (fx, fy)
    rng = range(n) if (cyclic and n > 2) else range(n - 1)
    for i in rng:
        ax, ay = pts[i]
        bx, by = pts[(i + 1) % n]
        if (bx, by) == (ax, ay):
            continue
        abx, aby = bx - ax, by - ay
        t = max(0.0, min(1.0, ((fx - ax) * abx + (fy - ay) * aby) / (abx * abx + aby * aby)))
        cx, cy = ax + abx * t, ay + aby * t
        d = math.hypot(fx - cx, fy - cy)
        if d < bd:
            bd, best, q = d, i, (cx, cy)
    return best, q


# ---------------------------------------------------------------- spline <-> 点

def ensure_poly(sp):
    """非 POLY 样条原位转换（旧版轮廓是 BEZIER 4 点：points 为空集合，帧会整个空白）。
    保点位、保 cyclic、保多 spline 顺序（splines 无 move API，走全清重建）。"""
    if sp.type == 'POLY':
        return sp
    cu = sp.id_data
    k = next(i for i, s in enumerate(cu.splines) if s == sp)
    snap = []
    for i, s in enumerate(cu.splines):
        if s.type == 'BEZIER':
            pts = [(bp.co.x, bp.co.y) for bp in s.bezier_points]
        else:
            pts = [(p.co.x, p.co.y) for p in s.points]
        snap.append(('POLY' if i == k else s.type, pts, s.use_cyclic_u))
    cu.splines.clear()
    out = None
    for i, (kind, pts, cyc) in enumerate(snap):
        s = cu.splines.new(kind)
        if kind == 'BEZIER':
            s.bezier_points.add(max(0, len(pts) - 1))
            for j, (x, y) in enumerate(pts):
                s.bezier_points[j].co = (x, y, 0.0)
        else:
            s.points.add(max(0, len(pts) - 1))
            for j, (x, y) in enumerate(pts):
                s.points[j].co = (x, y, 0.0, 1.0)
        s.use_cyclic_u = cyc
        if i == k:
            out = s
    return out


def spline_pts(sp, box, fit=(0.0, 0.0, 1.0)):
    return [world_to_frame(box, p.co.x, p.co.y, fit) for p in sp.points]


def write_spline(sp, world_pts, cyclic=None):
    """整列重写；减点走同曲线重建（Blender 5.2 无逐点删 API），返回新 spline。"""
    n_new = len(world_pts)
    n_old = len(sp.points)
    if n_new >= n_old:
        sp.points.add(n_new - n_old)
        for i, (x, y) in enumerate(world_pts):
            sp.points[i].co = (x, y, 0.0, 1.0)
        if cyclic is not None:
            sp.use_cyclic_u = cyclic
        return sp
    cu = sp.id_data
    k = next(i for i, s in enumerate(cu.splines) if s == sp)
    snap = []
    for i, s in enumerate(cu.splines):
        if i == k:
            snap.append((world_pts, cyclic if cyclic is not None else s.use_cyclic_u))
        else:
            snap.append(([(p.co.x, p.co.y) for p in s.points], s.use_cyclic_u))
    cu.splines.clear()
    out = None
    for i, (pts, cyc) in enumerate(snap):
        s = cu.splines.new('POLY')
        s.points.add(max(0, len(pts) - 1))
        for j, (x, y) in enumerate(pts):
            s.points[j].co = (x, y, 0.0, 1.0)
        s.use_cyclic_u = cyc
        if i == k:
            out = s
    return out


# ---------------------------------------------------------------- 双击配对（Blender 把 DOUBLE_CLICK 降级为 PRESS）

class _DoubleClick:
    def __init__(self, ui):
        self.ui = ui
        self.last = None

    def press(self, event):
        now = time.perf_counter()
        x, y = event.mouse_region_x, event.mouse_region_y
        L = self.last
        th = _drag_threshold(self.ui)
        dbl = (L is not None and L[0] == event.type and L[4]
               and abs(x - L[2]) <= th and abs(y - L[3]) <= th
               and (now - L[1]) * 1000.0 < bpy.context.preferences.inputs.mouse_double_click_time)
        self.last = None if dbl else [event.type, now, x, y, False]
        return dbl

    def release(self, event):
        if self.last is not None and self.last[0] == event.type:
            self.last[4] = True

    def other(self, event):
        if event.value == 'PRESS' and (self.last is None or event.type != self.last[0]):
            self.last = None

    def dragged(self):
        self.last = None


# ---------------------------------------------------------------- 算子

def resolve_profile(context, name=''):
    """要编辑的轮廓对象：显式名字 > 轮廓面板活动项 > 活动物体 > 选中的第一条曲线。
    允许任意 CURVE 物体（用户的轮廓不必由本插件创建/打标记）。"""
    if name:
        ob = bpy.data.objects.get(name)
        if ob is not None and ob.type == 'CURVE':
            return ob
    from .items import active_item, is_item
    prof = active_item(context, 'profile')
    if is_item(prof, 'profile') and prof.type == 'CURVE':
        return prof
    # 活动物体若是"使用轮廓的曲线"（倒角 / Curve to Tube），编辑它用的那个轮廓
    from .profiles import profile_source

    def _of(ob):
        if ob is None or ob.type != 'CURVE':
            return None
        src, _kind = profile_source(ob)
        return src if src is not None else ob

    ob = getattr(context, 'active_object', None)
    got = _of(ob)
    if got is not None:
        return got
    return next((r for r in (_of(o) for o in getattr(context, 'selected_objects', ()))
                 if r is not None), None)


class CH_OT_profile_frame_edit(bpy.types.Operator):
    """在当前 3D 视口上以帧交互编辑选中的轮廓：点选/拖动/加点/删点/闭合切换/多 spline 轮换。
    HairMesh 式：帧画在视口底部，不分割面板、不改相机"""
    bl_idname = "curve_hair.profile_frame_edit"
    bl_label = "编辑轮廓"
    bl_options = {'REGISTER'}

    profile: bpy.props.StringProperty(
        name='Profile', default='',
        description='要编辑的轮廓对象名；留空则取轮廓面板的活动项或活动曲线')

    target_curve: bpy.props.StringProperty(
        name='Target Curve', default='',
        description='正在为之编辑轮廓的曲线名（实例化轮廓时用；留空则取选中曲线）')

    @classmethod
    def poll(cls, context):
        return (context.area is not None and context.area.type == 'VIEW_3D'
                and resolve_profile(context) is not None)

    # ---- 状态

    def _splines(self):
        return list(self.prof.data.splines)

    def _boxes(self, context):
        n = max(1, len(self._splines()))
        region = getattr(context, 'region', None)
        if region is None:
            # 无 region 的上下文（timer/异常路径）：用最近一次记录的宽度
            return frames_layout(self._last_w or 800, n, self.ui)
        self._last_w = region.width
        return frames_layout(region.width, n, self.ui)

    def _refit(self):
        """点集变了（加点/删点/撤销）后重算缩放，保证轮廓始终铺满帧"""
        self.fit = fit_of(self._splines())

    def _any_outside(self, context):
        """是否有顶点落在帧框之外（松手时用来决定要不要重新取景）"""
        box = self._boxes(context)[0]
        x0, y0, w, h = box
        for sp in self._splines():
            for (px, py) in spline_pts(sp, box, self.fit):
                if not (x0 - 1 <= px <= x0 + w + 1 and y0 - 1 <= py <= y0 + h + 1):
                    return True
        return False

    def _marks_ok_for_remap(self):
        """标记按【第 0 条 spline 的点索引】存，所以只有当前轮廓对象是真正的
        轮廓（不是 tube2 的临时编辑对象）时才有意义。

        注意：这里**不能**看 self.active_k —— 用户可能在编辑第 1 条 spline 时
        删除第 0 条 spline 的点（多 spline 框选），那也必须重映射。
        调用方负责只对 k == 0 的点调用。
        """
        if self.prof is None:
            return False
        # tube2 的内置轮廓编辑器用临时对象，标记存储在别处
        try:
            if self.prof.get('hc2_editor_for'):
                return False
        except Exception:
            return False
        return True

    def _remap_marks_insert(self, at_index):
        """在第 at_index 个点之后插入了一个点 → 标记索引重映射。"""
        if at_index < 0 or not self._marks_ok_for_remap():
            return
        from . import marks as MK
        MK.remap_after_insert(self.prof, at_index)

    def _remap_marks_delete(self, deleted):
        """删除了若干点 → 标记索引重映射（去掉被删的，其后前移）。"""
        if not deleted or not self._marks_ok_for_remap():
            return
        from . import marks as MK
        MK.remap_after_delete(self.prof, deleted)

    def _remove_spline(self, k):
        """删掉第 k 条 spline（Blender 5.2 没有逐条删除 API，走全清重建）。"""
        cu = self.prof.data
        snap = []
        for i, sp in enumerate(cu.splines):
            if i == k:
                continue
            snap.append(([(p.co.x, p.co.y) for p in sp.points], sp.use_cyclic_u))
        cu.splines.clear()
        for pts, cyc in snap:
            s2 = cu.splines.new('POLY')
            s2.points.add(max(0, len(pts) - 1))
            for j, (x, y) in enumerate(pts):
                s2.points[j].co = (x, y, 0.0, 1.0)
            s2.use_cyclic_u = cyc
        self.sel = [(kk, i) for kk, i in self.sel if kk != k]
        self.sel = [(kk - 1 if kk > k else kk, i) for kk, i in self.sel]
        if self.active_k >= len(cu.splines):
            self.active_k = max(0, len(cu.splines) - 1)

    def _duplicate_selected(self, context):
        """Shift+D：把选中的控制点复制成【一条新的独立 spline】。

        实测 Blender 5.2 曲线编辑的 Shift+D 行为（curve.duplicate）：
          原 spline 一点不动，选中的点被复制成一条新 spline
          （实测：6 点 spline 选 2 点复制 → 仍是 6 点 + 新增 2 点 spline）。
        新 spline 成为选区，并立即进入移动状态（鼠标一动就拖动）。

        标记：原 spline 的点号不变，所以原标记保持；新 spline 的点位于
        第 0 条 spline 之后，标记存储只覆盖第 0 条 spline，
        所以新 spline 不参与标记（与"标记只作用于主轮廓"的现有约定一致）。
        """
        sps = self._splines()
        k = self.active_k
        if k >= len(sps):
            return False
        sp = sps[k]
        sel_idx = sorted({i for kk, i in self.sel if kk == k})
        if not sel_idx:
            self.report({'INFO'},
                        "先选中要复制的控制点（A 全选 / 框选 / Shift+左键）")
            return False

        self.hist.append(self._snapshot())
        pts = [(sp.points[i].co.x, sp.points[i].co.y) for i in sel_idx]

        # 建一条新 spline（追加在末尾，行为同 curve.duplicate）
        cu = self.prof.data
        new_sp = cu.splines.new('POLY')
        new_sp.points.add(max(0, len(pts) - 1))
        for j, (x, y) in enumerate(pts):
            new_sp.points[j].co = (x, y, 0.0, 1.0)
        # 复制闭合状态（与 Blender 一致：复制的点集若为整条则保留闭合）
        new_sp.use_cyclic_u = bool(sp.use_cyclic_u and len(sel_idx) == len(sp.points))

        new_k = len(cu.splines) - 1
        self.active_k = new_k
        self.sel = [(new_k, j) for j in range(len(pts))]
        self.changed = True
        self._refit()
        self._commit(context)
        # 立即进入移动状态，和 Blender 一致
        self._xform_begin(context, 'MOVE')
        return True

    def _snapshot(self):
        return [(k, [(p.co.x, p.co.y) for p in sp.points], sp.use_cyclic_u)
                for k, sp in enumerate(self._splines())]

    def _apply_snapshot(self, snap):
        """把快照写回曲线。

        v0.39.5：以前只覆盖【已存在】的 spline，如果快照里的 spline 比当前多
        （例如删掉一条 spline 后撤销），多出来的那几条会被静默丢掉。
        现在按快照的条数重建：数目或多点时走全清重建。
        """
        if not snap:
            return
        cu = self.prof.data
        need_rebuild = len(snap) != len(cu.splines)
        if not need_rebuild:
            for k, pts, _cyc in snap:
                if len(pts) != len(cu.splines[k].points):
                    need_rebuild = True
                    break
        if need_rebuild:
            cu.splines.clear()
            for pts, cyc in [(p, c) for _k, p, c in snap]:
                sp = cu.splines.new('POLY')
                sp.points.add(max(0, len(pts) - 1))
                for j, (x, y) in enumerate(pts):
                    sp.points[j].co = (x, y, 0.0, 1.0)
                sp.use_cyclic_u = cyc
        else:
            for k, pts, cyc in snap:
                write_spline(cu.splines[k], pts, cyclic=cyc)
        self._refit()

    def _restore_raw(self, snap):
        self._apply_snapshot(snap)

    def _restore(self, snap, context):
        self._apply_snapshot(snap)
        n_sp = len(self._splines())
        self.sel = [(k, i) for k, i in self.sel
                    if k < n_sp and i < len(self._splines()[k].points)]
        if self.active_k >= n_sp:
            self.active_k = max(0, n_sp - 1)
        self._commit(context)

    def _commit(self, context):
        """会话内编辑：只重绘，不压 Blender 的 undo 步。
        v0.24.11：撤销按【整次编辑会话】计——Enter/Esc 结束时压一步，
        所以确认后一次 Ctrl+Z 就能回到编辑前。会话内部的 Ctrl+Z 走
        self.hist（自己的快照栈），两者互不干扰。"""
        _redraw(context)
        self.dirty = True

    def _push_undo(self, context):
        try:
            bpy.ops.ed.undo_push(message="轮廓帧编辑")
        except (RuntimeError, Exception):
            pass

    # ---- 事件

    def invoke(self, context, event):
        prof = resolve_profile(context, self.profile)
        if prof is None:
            self.report({'WARNING'}, "请先选中一条轮廓")
            return {'CANCELLED'}
        if context.area is None or context.area.type != 'VIEW_3D':
            self.report({'WARNING'}, "请在 3D 视口中使用")
            return {'CANCELLED'}
        # 从 N 面板/弹窗的按钮点起时，context.region 是侧栏（UI）区域，
        # 鼠标事件的 mouse_region_* 相对它——帧判定会全错。HairMesh 同款处理：
        # 把 modal 起在 3D 视口的 WINDOW 区域上。
        region = getattr(context, 'region', None)
        if region is None or region.type != 'WINDOW':
            win = next((w for w in context.window_manager.windows
                        if w.screen == context.screen), None) or context.window
            wr = next((r for r in context.area.regions if r.type == 'WINDOW'), None)
            if wr is not None:
                with context.temp_override(window=win, area=context.area, region=wr):
                    return self._start(context, prof)
                # (unreachable)
        return self._start(context, prof)

    def _start(self, context, prof):
        # 旧版 BEZIER/NURBS → POLY
        cu = prof.data
        for i in range(len(cu.splines)):
            ensure_poly(cu.splines[i])
        self.prof = prof
        # 空轮廓（0 条 spline）没有可编辑的东西：直接取消，
        # 否则会起一个看不见任何点的 modal 把视口输入全部吃掉。
        if not self._splines():
            self._closed = True
            self.report({'WARNING'}, "轮廓里没有样条，请先添加控制点")
            return {'CANCELLED'}
        prev = STATE.get('op')
        if prev is not None and prev is not self:
            try:
                prev._end(None)
            except Exception:
                pass
        self._closed = False
        self._session = True
        self.target_curve = getattr(self, 'target_curve', '') or ''
        self.ui = _ui_scale()
        self.clicks = _DoubleClick(self.ui)
        self.sel = []
        self.hover = None
        self.drag = None
        self._grp0 = {}
        self.press_xy = None
        self.moving = False
        self.changed = False
        self.hist = []
        self.dirty = False
        self.snap0 = self._snapshot()      # 会话起点（异常取消时还原 / 整次撤销的基准）
        self.active_k = 0
        self._last_w = getattr(getattr(context, 'region', None), 'width', 0) or 0
        self.fit = fit_of(self._splines())
        # G/S 变换状态：{'mode': 'MOVE'|'SCALE', 'axis': None|'X'|'Y',
        #               'start': (mx,my), 'orig': {(k,i): (x,y)},
        #               'pivot': (x,y), 'numeric': str}
        self.xform = None
        self.marquee = None       # 框选起点（视口像素）
        self._marquee_append = False
        self._marquee_cur = None
        STATE['op'] = self
        STATE['handle'] = bpy.types.SpaceView3D.draw_handler_add(
            _draw_frames, (), 'WINDOW', 'POST_PIXEL')
        context.window_manager.modal_handler_add(self)
        _status(context, HEADER, KEYS)
        _redraw(context)
        return {'RUNNING_MODAL'}

    # ---- 会话有效性（幽灵 modal 防护）

    def _stale(self):
        """这个 modal 实例是不是已经作废了？

        外部（例如新会话的 _start、面板的关闭按钮、unregister）可能直接调用
        _end() 结束一个实例，但 Blender 仍会把事件派发给它。旧实例必须立刻
        返回 FINISHED，否则它会在视口里继续拦截鼠标（幽灵模态）。
        """
        return _op_stale(self)

    def _prof_alive(self):
        """self.prof 是否仍指向一个活着的对象（对象被删后访问 .name 抛
        ReferenceError，旧代码会从这里一直刷屏报错）。"""
        return _op_prof_alive(self)

    def modal(self, context, event):
        if _op_stale(self):
            return {'FINISHED'}
        try:
            return self._modal(context, event)
        except Exception:
            self._end(context, commit=False)
            raise

    def cancel(self, context):
        """Blender 取消路径（例如切窗口/区域被销毁）：还原到会话起点。"""
        try:
            self._end(context, commit=False)
        except Exception:
            pass
        return {'CANCELLED'}

    # ---- G/S 变换（移动 / 缩放，支持轴向约束与数值输入）

    def _sel_points(self):
        """当前选中的点 [(k, i), ...]；没有选中时返回空。"""
        sps = self._splines()
        return [(k, i) for k, i in self.sel
                if k < len(sps) and i < len(sps[k].points)]

    def _xform_pivot(self, sel):
        """缩放中心：选中点的包围盒中心。"""
        sps = self._splines()
        xs = [sps[k].points[i].co.x for k, i in sel]
        ys = [sps[k].points[i].co.y for k, i in sel]
        return (sum(xs) / len(xs), sum(ys) / len(ys))

    def _xform_begin(self, context, mode, axis=None):
        sel = self._sel_points()
        if not sel:
            self.report({'INFO'}, "先选中控制点（A 全选 / Shift+左键 扩选）")
            return False
        sps = self._splines()
        self.hist.append(self._snapshot())
        self.xform = {
            'mode': mode,
            'axis': axis,
            'start': None,          # 第一次 MOUSEMOVE 时取
            'pivot': self._xform_pivot(sel) if mode == 'SCALE' else None,
            'orig': {(k, i): (sps[k].points[i].co.x, sps[k].points[i].co.y)
                     for k, i in sel},
            'numeric': '',
        }
        self.changed = True
        _status(context, f"{'移动' if mode == 'MOVE' else '缩放'}"
                         f"{' ' + axis if axis else ''}：移动鼠标，"
                         f"或输入数值后回车；右键/Esc 取消",
                KEYS)
        _redraw(context)
        return True

    def _xform_apply(self, context, event):
        """按当前鼠标/数值更新点位置。"""
        xf = self.xform
        if xf is None:
            return
        sps = self._splines()
        mode, axis, orig = xf['mode'], xf['axis'], xf['orig']
        boxes = self._boxes(context)
        if not boxes:
            return
        box = boxes[0]

        if xf['start'] is None:
            xf['start'] = (event.mouse_region_x, event.mouse_region_y)
            return
        # 鼠标位移（世界坐标）
        w0x, w0y = frame_to_world(box, *xf['start'], self.fit)
        w1x, w1y = frame_to_world(box, event.mouse_region_x,
                                  event.mouse_region_y, self.fit)
        dx, dy = w1x - w0x, w1y - w0y

        num = xf.get('numeric') or ''
        is_num = bool(num)

        if mode == 'MOVE':
            if is_num:
                try:
                    val = float(num)
                except ValueError:
                    return
                dx = val if axis == 'X' else 0.0
                dy = val if axis == 'Y' else 0.0
                if axis is None:
                    # 无轴向约束时数值输入按 X 处理（Blender 也是如此）
                    dx, dy = val, 0.0
            if axis == 'X':
                dy = 0.0
            elif axis == 'Y':
                dx = 0.0
            if event.shift and not is_num:
                dx = round(dx / SNAP_STEP) * SNAP_STEP
                dy = round(dy / SNAP_STEP) * SNAP_STEP
            for (k, i), (ox, oy) in orig.items():
                if k < len(sps) and i < len(sps[k].points):
                    sps[k].points[i].co = (ox + dx, oy + dy, 0.0, 1.0)
        else:   # SCALE
            px, py = xf['pivot']
            if is_num:
                try:
                    f = float(num)
                except ValueError:
                    return
            else:
                # 用"鼠标到中心的距离"的比值做倍率
                ax, ay = frame_to_world(box, *xf['start'], self.fit)
                bx, by = frame_to_world(box, event.mouse_region_x,
                                        event.mouse_region_y, self.fit)
                d0 = math.hypot(ax - px, ay - py)
                d1 = math.hypot(bx - px, by - py)
                if d0 < 1e-9:
                    return
                f = d1 / d0
            fx = fy = f
            if axis == 'X':
                fy = 1.0
            elif axis == 'Y':
                fx = 1.0
            for (k, i), (ox, oy) in orig.items():
                if k < len(sps) and i < len(sps[k].points):
                    nx = px + (ox - px) * fx
                    ny = py + (oy - py) * fy
                    sps[k].points[i].co = (nx, ny, 0.0, 1.0)
        _redraw(context)

    def _xform_end(self, context, confirm=True):
        xf = self.xform
        if xf is None:
            return
        if not confirm:
            # 取消：还原到变换开始前
            sps = self._splines()
            for (k, i), (ox, oy) in xf['orig'].items():
                if k < len(sps) and i < len(sps[k].points):
                    sps[k].points[i].co = (ox, oy, 0.0, 1.0)
        else:
            # 确认变换：坐标可能真的改了 → 记脏，退出时压一步 undo
            self.dirty = True
            if self._any_outside(context):
                self._refit()
                self.changed = False
        self.xform = None
        _status(context, HEADER, KEYS)
        _redraw(context)

    def _marquee_commit(self, context, event):
        """框选结束：把矩形内（视口像素）的控制点加入选中集。"""
        box_pts = self.marquee
        append = self._marquee_append
        self.marquee = None
        self._marquee_append = False
        self._marquee_cur = None
        if box_pts is None:
            return
        x0, y0 = box_pts
        x1, y1 = event.mouse_region_x, event.mouse_region_y
        lx, rx = min(x0, x1), max(x0, x1)
        ly, ry = min(y0, y1), max(y0, y1)
        picked = []
        box = self._boxes(context)[0]
        for k, sp in enumerate(self._splines()):
            for i, (px, py) in enumerate(spline_pts(sp, box, self.fit)):
                if lx <= px <= rx and ly <= py <= ry:
                    picked.append((k, i))
        if append:
            for q in picked:
                if q not in self.sel:
                    self.sel.append(q)
        else:
            self.sel = picked
        self.report({'INFO'}, f"框选 {len(picked)} 个点（共选中 {len(self.sel)}）")
        _redraw(context)

    def _hit(self, context, event, loose=False):
        """光标命中的 spline 索引 + 帧框。

        v0.39.2 起所有 spline 共用【同一个】帧框，所以返回值第一项是
        「最近的那条 spline 的索引」，不再是框索引。

        loose=False（选点/拖动）：必须离某个顶点足够近才算命中，
            否则返回 None，让调用方走"空白处框选"。
        loose=True（右键加点）：只要光标在帧框内就算命中，返回最近的 spline
            —— 加点本来就该挂在最近的边上，不要求点中顶点。
        """
        mx, my = event.mouse_region_x, event.mouse_region_y
        box = self._boxes(context)[0]
        sps = self._splines()
        if not sps:
            return None, None
        inside = _in_frame(box, mx, my)

        if loose:
            if not inside:
                return None, None
            # 帧内 → 优先挂到【活动 spline】上（用户正在编辑的那条），
            # 除非光标明显更靠近另一条。这与 Blender 的直觉一致：
            # 新复制出来的 spline 是活动的，接着右键加点应该加在它上面。
            act = self.active_k if 0 <= self.active_k < len(sps) else 0
            best_k, best_d = act, None
            for (px, py) in spline_pts(sps[act], box, self.fit):
                d = math.hypot(px - mx, py - my)
                if best_d is None or d < best_d:
                    best_d = d
            # 找全局最近的一条；只有比活动 spline 近很多（1/3 以内）才切换
            for k, sp in enumerate(sps):
                if k == act:
                    continue
                for (px, py) in spline_pts(sp, box, self.fit):
                    d = math.hypot(px - mx, py - my)
                    if best_d is not None and d < best_d * 0.33:
                        best_k, best_d = k, d
            return best_k, box

        # 严格模式：必须靠近某个顶点
        limit = PICK_PX * self.ui * (2.0 if inside else 1.0)
        best_k, best_d = None, limit
        for k, sp in enumerate(sps):
            for (px, py) in spline_pts(sp, box, self.fit):
                d = math.hypot(px - mx, py - my)
                if d < best_d:
                    best_k, best_d = k, d
        if best_k is None:
            return None, None
        return best_k, box

    def _modal(self, context, event):
        # ---- 幽灵 modal / 失效对象防护（必须最先做）
        if _op_stale(self):
            return {'FINISHED'}
        if not _op_prof_alive(self):
            # 轮廓对象已被删除（撤销 / 用户删对象）：摘 handler 后安静退出，
            # 否则每次事件都在 _splines() 上抛 ReferenceError 刷屏。
            try:
                self._end(context, commit=False)
            except Exception:
                _drop_draw_handler()
            return {'FINISHED'}
        t, v = event.type, event.value
        if t in NAV_EVENTS:
            # G/S 变换进行中：小键盘数字要用于数值输入，不能放行给视图导航
            # （否则 GX 后敲小键盘 0.1 无效 —— 实测踩过）
            if self.xform is not None and t in _NUMPAD_NUMERIC:
                pass          # 落到下面 xform 分支处理
            else:
                # 视角导航交给 Blender（中键旋转、滚轮缩放、小键盘视角）
                if self.drag is not None and t == 'MIDDLEMOUSE':
                    self.drag = None; self.moving = False    # 拖动中点中键：先结束拖动，避免错位
                    self.clicks.dragged()
                return {'PASS_THROUGH'}
        if t not in {'LEFTMOUSE', 'MOUSEMOVE', 'INBETWEEN_MOUSEMOVE'}:
            self.clicks.other(event)

        # ---- G/S 变换进行中：优先处理（鼠标/数值/确认/取消）
        if self.xform is not None:
            xf = self.xform
            if t in {'MOUSEMOVE', 'INBETWEEN_MOUSEMOVE'}:
                self._xform_apply(context, event)
                return {'RUNNING_MODAL'}
            if t in {'RIGHTMOUSE', 'ESC'} and v == 'PRESS':
                self._xform_end(context, confirm=False)
                return {'RUNNING_MODAL'}
            if t in {'RET', 'NUMPAD_ENTER'} and v == 'PRESS':
                self._xform_end(context, confirm=True)
                return {'RUNNING_MODAL'}
            if t == 'LEFTMOUSE' and v == 'PRESS':
                self._xform_end(context, confirm=True)
                return {'RUNNING_MODAL'}
            # 轴向约束切换：GX/GY/SX/SY
            if v == 'PRESS' and t in {'X', 'Y'}:
                xf['axis'] = None if xf['axis'] == t else t
                _status(context, f"{'移动' if xf['mode'] == 'MOVE' else '缩放'}"
                                 f"{' ' + xf['axis'] if xf['axis'] else '（自由）'}："
                                 f"移动鼠标或输入数值；右键/Esc 取消", KEYS)
                self._xform_apply(context, event)
                return {'RUNNING_MODAL'}
            # 数值输入
            num_key = None
            if v == 'PRESS':
                if t in {'ZERO', 'ONE', 'TWO', 'THREE', 'FOUR',
                         'FIVE', 'SIX', 'SEVEN', 'EIGHT', 'NINE'}:
                    num_key = {'ZERO': '0', 'ONE': '1', 'TWO': '2', 'THREE': '3',
                               'FOUR': '4', 'FIVE': '5', 'SIX': '6', 'SEVEN': '7',
                               'EIGHT': '8', 'NINE': '9'}[t]
                elif t in {'NUMPAD_0', 'NUMPAD_1', 'NUMPAD_2', 'NUMPAD_3', 'NUMPAD_4',
                           'NUMPAD_5', 'NUMPAD_6', 'NUMPAD_7', 'NUMPAD_8', 'NUMPAD_9'}:
                    num_key = t[-1]
                elif t in {'PERIOD', 'NUMPAD_PERIOD'}:
                    num_key = '.'
                elif t == 'MINUS':
                    num_key = '-'
                elif t == 'NUMPAD_MINUS':
                    # 小键盘负号：切换正负（Blender 语义），不是再追加一个 '-'
                    cur = xf.get('numeric') or ''
                    xf['numeric'] = cur[1:] if cur.startswith('-') else '-' + cur
                    self._xform_apply(context, event)
                    return {'RUNNING_MODAL'}
            if num_key is not None:
                xf['numeric'] = (xf.get('numeric') or '') + num_key
                self._xform_apply(context, event)
                return {'RUNNING_MODAL'}
            if t == 'BACK_SPACE' and v == 'PRESS':
                xf['numeric'] = (xf.get('numeric') or '')[:-1]
                self._xform_apply(context, event)
                return {'RUNNING_MODAL'}
            return {'RUNNING_MODAL'}

        # ---- 框选进行中
        if self.marquee is not None:
            if t in {'MOUSEMOVE', 'INBETWEEN_MOUSEMOVE'}:
                self._marquee_cur = (event.mouse_region_x, event.mouse_region_y)
                _redraw(context)
                return {'RUNNING_MODAL'}
            if t == 'LEFTMOUSE' and v == 'RELEASE':
                self._marquee_commit(context, event)
                return {'RUNNING_MODAL'}
            if t in {'RIGHTMOUSE', 'ESC'} and v == 'PRESS':
                self.marquee = None
                self._marquee_cur = None
                self._marquee_append = False
                _redraw(context)
                return {'RUNNING_MODAL'}

        if t == 'MOUSEMOVE':
            if self.drag is not None:
                k, i = self.drag
                if not self.moving:
                    th = _drag_threshold(self.ui)
                    if abs(event.mouse_region_x - self.press_xy[0]) <= th and \
                       abs(event.mouse_region_y - self.press_xy[1]) <= th:
                        return {'RUNNING_MODAL'}
                    self.moving = True
                    self.clicks.dragged()
                box = self._boxes(context)[0]
                wx, wy = frame_to_world(box, event.mouse_region_x, event.mouse_region_y, self.fit)
                if event.shift:
                    wx = round(wx / SNAP_STEP) * SNAP_STEP
                    wy = round(wy / SNAP_STEP) * SNAP_STEP
                sp = self._splines()[k]
                ax, ay = self._grp0.get(i, (wx, wy))
                dx, dy = wx - ax, wy - ay
                for ii, (ox, oy) in self._grp0.items():
                    sp.points[ii].co = (ox + dx, oy + dy, 0.0, 1.0)
                self.changed = True
            else:
                h, box = self._hit(context, event)
                if h is not None:
                    k = h
                    pts = spline_pts(self._splines()[k], box, self.fit)
                    i = nearest(pts, event.mouse_region_x, event.mouse_region_y, self.ui)
                    self.hover = (k, i) if i >= 0 else None
                else:
                    self.hover = None
            _redraw(context)
            return {'RUNNING_MODAL'}

        if t == 'LEFTMOUSE' and v in {'PRESS', 'DOUBLE_CLICK'}:
            dbl = self.clicks.press(event)
            h, box = self._hit(context, event)
            if h is None:
                # 空白处按下 → 开始框选（Shift = 追加）
                self.marquee = (event.mouse_region_x, event.mouse_region_y)
                self._marquee_cur = (event.mouse_region_x, event.mouse_region_y)
                self._marquee_append = bool(event.shift)
                if not event.shift and self.sel:
                    self.sel = []
                _redraw(context)
                return {'RUNNING_MODAL'}
            k = h
            self.active_k = k
            pts = spline_pts(self._splines()[k], box, self.fit)
            i = nearest(pts, event.mouse_region_x, event.mouse_region_y, self.ui)
            if dbl and i >= 0:
                sps = self._splines()
                remain = len(sps[k].points) - 1
                if k == 0 and remain < MIN_POINTS:
                    self.report({'WARNING'},
                                f"主轮廓至少保留 {MIN_POINTS} 个点")
                    return {'RUNNING_MODAL'}
                if remain < 1:
                    # 删空一条次级 spline 也要能 Ctrl+Z 撤回
                    self.hist.append(self._snapshot())
                    self._remove_spline(k)
                    self.changed = True
                    self._refit()
                    self._commit(context)
                    return {'RUNNING_MODAL'}
                self.hist.append(self._snapshot())
                world = [(p.co.x, p.co.y) for j, p in enumerate(sps[k].points) if j != i]
                write_spline(sps[k], world, cyclic=sps[k].use_cyclic_u)
                # 标记只按第 0 条 spline 的点索引存 → 只有删主轮廓的点才重映射
                if k == 0:
                    self._remap_marks_delete([i])
                # 选中集同步：去掉被删点，同 spline 后方的点索引前移 1
                self.sel = [(kk, (j - 1) if (kk == k and j > i) else j)
                            for kk, j in self.sel if (kk, j) != (k, i)]
                self.changed = True
                self._refit()
                self._commit(context)
                return {'RUNNING_MODAL'}
            if i >= 0:
                if not event.shift and (k, i) not in self.sel:
                    self.sel = []
                if event.shift and (k, i) in self.sel:
                    self.sel = [q for q in self.sel if q != (k, i)]
                elif (k, i) not in self.sel:
                    self.sel.append((k, i))
                self.hist.append(self._snapshot())   # v0.24.10: 拖动前压快照（Ctrl+Z 可撤销）
                self.drag = (k, i)
                self.press_xy = (event.mouse_region_x, event.mouse_region_y)
                self.moving = False
                sp = self._splines()[k]
                self._grp0 = {ii: (sp.points[ii].co.x, sp.points[ii].co.y)
                              for kk, ii in self.sel if kk == k}
            else:
                if not event.shift:
                    self.sel = []
            _redraw(context)
            return {'RUNNING_MODAL'}

        if t == 'LEFTMOUSE' and v == 'RELEASE':
            self.clicks.release(event)
            if self.drag is not None:
                moved = self.moving
                self.drag = None
                self.moving = False
                if moved:
                    # 拖拽真的改过坐标 → 记脏，退出时压一步 undo
                    self.dirty = True
                # 有顶点跑出帧外 → 松手时重新取景，把全部点收进视野
                if self.changed and self._any_outside(context):
                    self._refit()
                    self.changed = False
            _redraw(context)
            return {'RUNNING_MODAL'}

        if t == 'RIGHTMOUSE' and v == 'PRESS' and self.drag is None:
            # 加点：只要在帧内就命中，挂到最近的 spline 上（不要求点中顶点）
            h, box = self._hit(context, event, loose=True)
            if h is None:
                return {'RUNNING_MODAL'}
            k = h
            self.active_k = k
            sps = self._splines()
            pts = spline_pts(sps[k], box, self.fit)
            at, q = insert_at(pts, event.mouse_region_x, event.mouse_region_y,
                              cyclic=sps[k].use_cyclic_u)
            wx, wy = frame_to_world(box, *q, self.fit)
            if event.shift:
                wx = round(wx / SNAP_STEP) * SNAP_STEP
                wy = round(wy / SNAP_STEP) * SNAP_STEP
            self.hist.append(self._snapshot())
            world = [(p.co.x, p.co.y) for p in sps[k].points]
            world.insert(at + 1, (wx, wy))
            write_spline(sps[k], world, cyclic=sps[k].use_cyclic_u)
            # 标记是按第 0 条 spline 的点索引存的，插点后其后索引都要 +1
            if k == 0:
                self._remap_marks_insert(at)
            self.changed = True
            self._refit()
            self._commit(context)
            return {'RUNNING_MODAL'}

        if t == 'X' and v == 'PRESS' and self.drag is None:
            sps = self._splines()
            targets = [(k, i) for k, i in self.sel
                       if k < len(sps) and i < len(sps[k].points)]
            if not targets and self.hover is not None and self.hover[1] >= 0:
                targets = [self.hover]
            if not targets:
                self.report({'INFO'}, "先点一个点选中")
                return {'RUNNING_MODAL'}
            self.hist.append(self._snapshot())
            per_k = {}
            for k, i in targets:
                per_k.setdefault(k, set()).add(i)
            # 降序遍历：删 spline（全清重建）会让更高 k 的索引失效，
            # 从大往小删才能保证后面用的 k 仍然有效。
            for k, ids in sorted(per_k.items(), reverse=True):
                # 每轮重取：_remove_spline() / write_spline() 会 cu.splines.clear()，
                # 之前拿到的 sps 引用全部失效（旧代码在这里抛 ReferenceError）。
                sps = self._splines()
                if k >= len(sps):
                    continue
                remain = len(sps[k].points) - len(ids)
                # 主轮廓（第 0 条）是实际参与扫掠的那条，必须 >=3 点；
                # 其余 spline（例如 Shift+D 复制出来的 1-2 点）允许删到 0，
                # 删空则整条移除。旧版一律要求 3 点，导致复制的少点 spline
                # 永远删不掉（用户反馈的问题）。
                if k == 0 and remain < MIN_POINTS:
                    self.report({'WARNING'},
                                f"主轮廓至少保留 {MIN_POINTS} 个点（当前只剩 {remain}）")
                    continue
                if remain < 1:
                    self._remove_spline(k)
                    continue
                world = [(p.co.x, p.co.y) for j, p in enumerate(sps[k].points)
                         if j not in ids]
                write_spline(sps[k], world, cyclic=sps[k].use_cyclic_u)
                # 标记只覆盖第 0 条 spline：删别的 spline 的点绝不能动标记
                if k == 0:
                    self._remap_marks_delete(sorted(ids))
            self.sel = []
            self.changed = True
            self._refit()
            self._commit(context)
            return {'RUNNING_MODAL'}

        if t == 'C' and v == 'PRESS' and self.drag is None:
            self.hist.append(self._snapshot())
            sps = self._splines()
            if sps:
                k = self.active_k if 0 <= self.active_k < len(sps) else 0
                sps[k].use_cyclic_u = not sps[k].use_cyclic_u
            self._commit(context)
            return {'RUNNING_MODAL'}

        if t == 'A' and v == 'PRESS' and self.drag is None and not event.ctrl:
            # 全选当前 spline 的全部控制点（Ctrl+A 留给 Blender）
            sps = self._splines()
            if self.active_k < len(sps):
                self.sel = [(self.active_k, i) for i in range(len(sps[self.active_k].points))]
            else:
                self.sel = []
            self.report({'INFO'}, f"已全选 {len(self.sel)} 个控制点")
            _redraw(context)
            return {'RUNNING_MODAL'}

        if t == 'D' and v == 'PRESS' and self.drag is None and event.shift:
            # Shift+D：复制选中控制点（新点成为选区并进入移动，同 Blender）
            self._duplicate_selected(context)
            return {'RUNNING_MODAL'}

        if t == 'G' and v == 'PRESS' and self.drag is None and not event.ctrl:
            # 移动：G 自由 / GX、GY 轴向（按 X/Y 在变换中切换约束）
            self._xform_begin(context, 'MOVE')
            return {'RUNNING_MODAL'}

        if t == 'S' and v == 'PRESS' and self.drag is None and not event.shift \
                and not event.ctrl:
            # 缩放：S 自由 / SX、SY 轴向
            self._xform_begin(context, 'SCALE')
            return {'RUNNING_MODAL'}

        if t in {'S', 'R'} and v == 'PRESS' and self.drag is None and event.shift:
            # Shift+S = 缝合边标记；R = 锐边标记
            from . import marks as MK
            idx = [i for kk, i in self.sel if kk == 0]
            # 悬停点只在【主 spline】上才允许直接标边；
            # 悬停次级 spline 时按 R 不能把标记错加到第 0 条 spline 上。
            if not idx and self.hover is not None and self.hover[0] == 0 \
                    and self.hover[1] >= 0:
                idx = [self.hover[1]]
            if not idx:
                self.report({'INFO'}, "先点选轮廓点再按 Shift+S（缝合边）/ R（锐边）")
                return {'RUNNING_MODAL'}
            MK.toggle_mark(self.prof, idx, 'seam' if t == 'S' else 'sharp')
            self.dirty = True
            _redraw(context)
            return {'RUNNING_MODAL'}

        if t == 'R' and v == 'PRESS' and self.drag is None and not event.shift:
            from . import marks as MK
            idx = [i for kk, i in self.sel if kk == 0]
            if not idx and self.hover is not None and self.hover[0] == 0 \
                    and self.hover[1] >= 0:
                idx = [self.hover[1]]
            if not idx:
                self.report({'INFO'}, "先点选轮廓点再按 Shift+S（缝合边）/ R（锐边）")
                return {'RUNNING_MODAL'}
            MK.toggle_mark(self.prof, idx, 'sharp')
            self.dirty = True
            _redraw(context)
            return {'RUNNING_MODAL'}

        if t == 'I' and v == 'PRESS' and self.drag is None:
            # 该轮廓被多条曲线共享时，复制一份给当前曲线独享
            bpy.ops.curve_hair.profile_instance_for_curve(
                profile=self.prof.name,
                curve=getattr(self, 'target_curve', '') or '')
            return {'RUNNING_MODAL'}

        if t == 'TAB' and v == 'PRESS' and self.drag is None:
            n = len(self._splines())
            if n:
                self.active_k = (self.active_k + 1) % n
            _redraw(context)
            return {'RUNNING_MODAL'}

        if t == 'Z' and v == 'PRESS' and event.ctrl and self.drag is None:
            if self.hist:
                self._restore(self.hist.pop(), context)
            else:
                self.report({'INFO'}, "没有可撤销的帧编辑步骤")
            return {'RUNNING_MODAL'}

        if t in {'RET', 'ESC'} and v == 'PRESS' and self.drag is None:
            self._end(context)
            return {'FINISHED'}

        return {'RUNNING_MODAL'}

    def _end(self, context, commit=True):
        """结束会话：commit=True 且有改动 → 压【一步】undo（整次编辑一次撤销）；
        commit=False（异常）→ 还原到会话起点。
        结束时调用 STATE['on_end'] 钩子（内置轮廓用它"写回 + 删临时对象"）。

        v0.69.x：外部（新会话 _start / 关闭按钮 / unregister / cancel）可能
        直接结束一个仍在 Blender 事件路由里的实例。这里打 _closed 标记让那个
        旧实例立刻失效，并且只有「自己仍是当前会话」时才动全局 STATE / handler，
        避免旧实例误清掉新实例的状态（幽灵模态 + 状态串味）。
        """
        self._closed = True
        current = STATE.get('op') is self
        # 顺序很重要：先跑 on_end 钩子（内置轮廓会"写回 + 删临时对象"，
        # 这会改动真实数据结构），再压 undo —— 否则撤销会回到"hook 还没执行"
        # 的状态，丢掉 hook 的改动（v0.38.0 修正）。
        if current:
            hook = STATE.pop('on_end', None)
            if hook is not None:
                try:
                    hook(context, commit)
                except Exception:
                    pass
        if commit and getattr(self, 'dirty', False) and current:
            self._push_undo(context)
        elif not commit:
            try:
                self._restore_raw(getattr(self, 'snap0', None))
            except Exception:
                pass
        if current:
            STATE['op'] = None
            _drop_draw_handler()
        _redraw(context)
        _status(context, None, None)


# ---------------------------------------------------------------- 状态栏

def _status(context, text, keys):
    try:
        ws = context.workspace
    except AttributeError:
        return
    try:
        if text is None:
            ws.status_text_set(None)
        else:
            tail = '    |    '.join(f'{" / ".join(k)} {what}' for k, what in keys)
            ws.status_text_set(f'{text}    |    {tail}')
    except Exception:
        pass


# ---------------------------------------------------------------- 绘制

def _dot(sh, bfs, x, y, r, col, n=12):
    # _polyline() 会把 POLYLINE_UNIFORM_COLOR 绑上去；每次用 UNIFORM_COLOR 画点
    # 之前必须重新 bind，否则 uniform_float 写在别的 program 上（颜色/形状错乱）。
    sh.bind()
    sh.uniform_float('color', col)
    pos = [(x, y)] + [(x + r * math.cos(2 * math.pi * j / n),
                       y + r * math.sin(2 * math.pi * j / n)) for j in range(n + 1)]
    bfs(sh, 'TRI_FAN', {'pos': pos}).draw(sh)


def _ring(x, y, r, n=24):
    return [(x + r * math.cos(2 * math.pi * j / n),
             y + r * math.sin(2 * math.pi * j / n)) for j in range(n + 1)]


def _polyline(region, pts, rgba, width, mode='LINE_STRIP', smooth=True):
    """抗锯齿折线（HairMesh draw.polyline2d 同款）：POLYLINE_UNIFORM_COLOR 可设线宽，
    smooth 开着才有抗锯齿；沿像素的直线关掉 smooth 免得发虚。"""
    import gpu
    from gpu_extras.batch import batch_for_shader
    if len(pts) < 2:
        return
    sh = gpu.shader.from_builtin('POLYLINE_UNIFORM_COLOR')
    sh.bind()
    sh.uniform_float('viewportSize', (region.width, region.height))
    sh.uniform_float('lineWidth', max(1.0, width))
    sh.uniform_bool('lineSmooth', smooth)
    sh.uniform_float('color', rgba)
    batch_for_shader(sh, mode, {'pos': [(p[0], p[1], 0.0) for p in pts]}).draw(sh)


def _draw_frames():
    """帧绘制：HairMesh profile_editor 同款（抗锯齿折线 + 紫色系 + 中心标记）"""
    op = STATE.get('op')
    if op is None:
        return
    # 轮廓对象可能已被删除 / 撤销掉：此时访问 op.prof.name 会抛
    # ReferenceError（旧代码在 draw handler 里直接崩，一帧刷一次报错）。
    # 这里安全校验，失效就摘掉 handler 安静退出。
    try:
        prof = getattr(op, 'prof', None)
        alive = prof is not None and prof.name in bpy.data.objects
    except (ReferenceError, AttributeError):
        alive = False
    except Exception:
        alive = False
    if not alive:
        _drop_draw_handler()
        return
    ctx = bpy.context
    region = getattr(ctx, 'region', None)
    if region is None:
        return

    import gpu
    from gpu_extras.batch import batch_for_shader
    sps = op._splines()
    if not sps:
        return
    import blf
    ui = op.ui
    lw = ui                                  # 线宽随 UI 缩放
    sh = gpu.shader.from_builtin('UNIFORM_COLOR')
    # v0.39.2：所有 spline 叠在【同一个】帧框里（它们属于同一个轮廓）
    box = frames_layout(region.width, 1, ui)[0]
    fit = op.fit
    x0, y0, w, h = box
    rect = [(x0, y0), (x0 + w, y0), (x0 + w, y0 + h), (x0, y0 + h)]

    # ---- 底：背景 / 边框 / 网格 / 中心点（只画一次）
    try:
        gpu.state.blend_set('ALPHA')
        sh.bind()
        sh.uniform_float('color', BG)
        batch_for_shader(sh, 'TRI_FAN', {'pos': rect}).draw(sh)
        _polyline(region, [*rect, rect[0]], BORDER, GRID_PX * lw, smooth=False)
        for f in (-1.0, -0.5, 0.0, 0.5, 1.0):
            gx, _ = world_to_frame(box, fit[0] + f * fit[2], fit[1], fit)
            _, gy = world_to_frame(box, fit[0], fit[1] + f * fit[2], fit)
            _polyline(region, [(gx, y0), (gx, y0 + h)],
                      AXIS if abs(f) < 1e-9 else GRID, GRID_PX * lw, 'LINES',
                      smooth=False)
            _polyline(region, [(x0, gy), (x0 + w, gy)],
                      AXIS if abs(f) < 1e-9 else GRID, GRID_PX * lw, 'LINES',
                      smooth=False)
        cx, cy = world_to_frame(box, fit[0], fit[1], fit)
        _dot(sh, batch_for_shader, cx, cy, 2.5 * lw, CENTRE)
    except Exception:
        pass

    # ---- 各 spline 叠加绘制在同一个框里
    from . import marks as MK
    _sm, _sp = MK.get_marks(op.prof)
    all_marks = [(_sm, _sp) if k == 0 else (set(), set())
                 for k in range(len(sps))]
    for k, sp in enumerate(sps):
        try:
            gpu.state.blend_set('ALPHA')
            pts = spline_pts(sp, box, fit)
            # 多 spline 时用不同色调区分（单 spline 时用默认紫色）
            if len(sps) > 1:
                line_col = SPLINE_COLORS[k % len(SPLINE_COLORS)]
                fill_col = (line_col[0], line_col[1], line_col[2], 0.18)
            else:
                line_col, fill_col = LINE, FILL
            if len(pts) >= 3:
                try:
                    from mathutils.geometry import tessellate_polygon
                    tris = tessellate_polygon([[(p[0], p[1], 0.0) for p in pts]])
                    sh.bind()
                    sh.uniform_float('color', fill_col)
                    batch_for_shader(sh, 'TRIS',
                                     {'pos': [pts[i] for tr in tris for i in tr]}).draw(sh)
                except Exception:
                    pass
                loop = [*pts, pts[0]] if sp.use_cyclic_u else pts
                _polyline(region, loop, line_col, OUTLINE_PX * lw)
            elif len(pts) >= 2:
                _polyline(region, pts, line_col, OUTLINE_PX * lw)
            elif len(pts) == 1:
                _dot(sh, batch_for_shader, pts[0][0], pts[0][1], 3.0 * lw, line_col)

            # 顶点 + 标记（标记只作用于第 0 条 spline）
            seam_i, sharp_i = all_marks[k]
            for i, (px, py) in enumerate(pts):
                on_sel = (k, i) in op.sel
                on_hover = op.hover == (k, i)
                on_drag = (op.drag is not None and op.drag[0] == k
                           and op.drag[1] == i)
                if on_sel:
                    _polyline(region, _ring(px, py, SEL_RING_PX * lw), SEL_RING,
                              RING_PX * lw)
                col = (DRAG if on_drag else SELECTED if on_sel
                       else HOVER if on_hover else PT)
                is_seam = i in seam_i
                is_sharp = i in sharp_i
                if is_seam and is_sharp:
                    col = BOTH
                elif is_seam:
                    col = SEAM
                elif is_sharp:
                    col = SHARP
                _dot(sh, batch_for_shader, px, py,
                     (5.5 if (on_drag or on_hover or on_sel) else 4.5) * lw, col)
                if is_seam:
                    _polyline(region, _ring(px, py, MARK_RING_PX * lw), SEAM,
                              RING_PX * lw)
                if is_sharp:
                    r = MARK_RING_PX * lw
                    _polyline(region, [(px - r, py - r), (px + r, py - r),
                                       (px + r, py + r), (px - r, py + r),
                                       (px - r, py - r)], SHARP, RING_PX * lw)
        except Exception:
            pass

    # ---- 帧头标签（一条 spline 一行，从下往上排）
    try:
        blf.size(0, int(11 * ui))
        for k, sp in enumerate(sps):
            if len(sps) > 1:
                c = SPLINE_COLORS[k % len(SPLINE_COLORS)]
                blf.color(0, c[0], c[1], c[2], 1.0)
            else:
                blf.color(0, *LABEL)
            mark = f"Spline {k + 1} · {'闭合' if sp.use_cyclic_u else '开放'}"
            if k == op.active_k:
                mark = '▶ ' + mark
            blf.position(0, x0, y0 + h + 6 * ui + k * 13 * ui, 0)
            blf.draw(0, mark)
    except Exception:
        pass

    # ---- 框选矩形（起点 op.marquee，当前点 op._marquee_cur，都是 region 坐标）
    try:
        if op.marquee is not None and getattr(op, '_marquee_cur', None) is not None:
            import gpu as _gpu
            from gpu_extras.batch import batch_for_shader as _bfs
            sh2 = _gpu.shader.from_builtin('UNIFORM_COLOR')
            sh2.bind()
            _gpu.state.blend_set('ALPHA')
            x0, y0 = op.marquee
            x1, y1 = op._marquee_cur
            lx, rx = min(x0, x1), max(x0, x1)
            ly, ry = min(y0, y1), max(y0, y1)
            rect = [(lx, ly), (rx, ly), (rx, ry), (lx, ry)]
            sh2.uniform_float('color', (0.55, 0.75, 1.0, 0.10))
            _bfs(sh2, 'TRI_FAN', {'pos': rect}).draw(sh2)
            _polyline(region, [*rect, rect[0]], (0.55, 0.75, 1.0, 0.95),
                      1.2, smooth=False)
    except Exception:
        pass

    try:
        gpu.state.blend_set('NONE')
    except Exception:
        pass


classes = (CH_OT_profile_frame_edit,)


def register():
    for c in classes:
        bpy.utils.register_class(c)


def unregister():
    # 先结束仍然活着的会话（还原数据 / 移除 draw handler / 清状态栏），
    # 再注销类 —— 否则 handler 里的 Python 函数会在类注销后继续被调用。
    op = STATE.get('op')
    if op is not None:
        end = getattr(op, '_end', None)
        if end is not None:
            try:
                end(None, commit=False)
            except Exception:
                pass
    STATE['op'] = None
    STATE.pop('on_end', None)
    _drop_draw_handler()
    try:
        bpy.context.workspace.status_text_set(None)
    except Exception:
        pass
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
