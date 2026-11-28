"""v0.24 轮廓帧编辑器：HairMesh 式 modal 交互，直接读写 POLY 轮廓曲线对象。

设计（交互逻辑移植自 HairMesh 的 profile_editor，GPL-3.0 兼容，credits 见仓库 README）：
- 触发入口沿用轮廓编辑面板（分割面板 + 相机俯视），面板内不再进入 Blender 原生
  Edit Mode，而是本模块的 modal + POST_PIXEL 绘制接管编辑
- 数据真源保持 bevel_object 引用的 POLY 轮廓曲线对象；支持多 spline（每个 spline
  一个帧，帧头标注序号；Tab 轮换目标）
- 帧内交互：点选（松手保持）/ Shift 扩选 / 拖动过阈才动（防手抖，阈值取
  Preferences > Input 的 Drag Threshold）/ 双击删点 / 右键加点 / X 删选中 /
  C 闭合-开放切换 / Ctrl+Z 内部撤销（每步松手提交一次 undo_push）
- 实时预览白送：编辑器只改 spline.points，bevel 求值器随 depsgraph 自动更新管型

坐标约定：轮廓点在 XY 平面（Z≈0）。帧内坐标 = x 右、y 上，单位为轮廓世界单位；
帧布局按面板像素（MARGIN 贴面板底、GAP 帧间距，随 UI scale 缩放）。
"""

import math
import time

import bpy
from gpu_extras.batch import batch_for_shader

# profiles 的辅助函数延迟导入（避免注册期的循环导入：profiles 的面板设置调起本模块）


def _view3d_region_of(area):
    for r in area.regions:
        if r.type == 'WINDOW':
            return r
    return None


def _profiles_helpers():
    from .profiles import _active_profile, _find_editor_area, _view3d_region
    return _active_profile, _find_editor_area, _view3d_region

PICK_PX = 9.0          # 拾取半径（帧内逻辑像素）
GLUE_PX = 8.0          # 拖动时吸附邻点的距离（帧内逻辑像素）
SNAP_STEP = 0.05       # Shift 吸附步长（世界单位）
FRAME_W = 238.0        # 帧宽（逻辑像素，沿用 HairMesh 原版 238x188）
FRAME_H = 188.0
MARGIN_PX = 48.0       # 帧底距面板底
GAP_PX = 14.0          # 帧间距
MIN_POINTS = 3         # 每条 spline 最少点数

# 配色（面板浅色/深色主题下都可读）
BG = (0.12, 0.13, 0.15, 0.92)
BORDER = (0.55, 0.57, 0.60, 1.0)
GRID = (0.25, 0.27, 0.30, 1.0)
AXIS = (0.42, 0.45, 0.50, 1.0)
LINE = (0.75, 0.72, 0.68, 1.0)
FILL = (0.30, 0.55, 0.50, 0.25)
PT = (0.85, 0.85, 0.85, 1.0)
HOVER = (1.0, 0.85, 0.4, 1.0)
SELECTED = (0.45, 0.95, 0.35, 1.0)
DRAG = (0.95, 0.45, 0.2, 1.0)
LABEL = (0.8, 0.8, 0.8, 1.0)
CYC_BADGE = (0.35, 0.7, 1.0, 1.0)

HEADER = "HairCurve 轮廓帧编辑器"
KEYS = (
    (('左键',), '选点/拖动'),
    (('Shift+左键',), '扩选'),
    (('拖动中 Shift',), '吸附 0.05'),
    (('右键',), '加点'),
    (('双击',), '删点'),
    (('X',), '删选中'),
    (('C',), '闭合/开放'),
    (('Tab',), '下一 spline'),
    (('Ctrl+Z',), '撤销'),
    (('Enter/Esc',), '退出'),
)

STATE = {'op': None}   # 运行中的编辑器（draw handler 读；handler 不能带 self）


# ---------------------------------------------------------------- 帧布局/坐标

def _ui_scale():
    return bpy.context.preferences.system.ui_scale * 1.0 or 1.0


def _drag_threshold(ui):
    return bpy.context.preferences.inputs.drag_threshold_mouse * ui


def _frame_world(box):
    """帧内可显示的世界单位范围（等比缩放：取宽高较紧者）。"""
    x0, y_top, w, h = box
    sc = min(w / 2.5, h / 2.4)          # 沿用 HairMesh 的取值：内容 ±1.2 留边
    return sc


def frames_layout(region_w, n, ui):
    """n 个帧并排居中，MARGIN 贴底：[(x0, y_top, w, h)]"""
    w, h = FRAME_W * ui, FRAME_H * ui
    g = GAP_PX * ui
    total = n * w + (n - 1) * g
    x = (region_w - total) / 2.0
    y_top = MARGIN_PX * ui + h
    return [(x + k * (w + g), y_top, w, h) for k in range(n)]


def world_to_frame(box, x, y):
    """世界单位 → 帧像素（y 向上）。box=(x0, y_top, w, h)。"""
    x0, y_top, w, h = box
    sc = _frame_world(box)
    cx, cy = x0 + w / 2.0, y_top - h / 2.0
    return cx + x * sc, cy + y * sc


def frame_to_world(box, fx, fy):
    x0, y_top, w, h = box
    sc = _frame_world(box)
    cx, cy = x0 + w / 2.0, y_top - h / 2.0
    return (fx - cx) / sc, (fy - cy) / sc


def region_to_frame(box, mx, my):
    """区域像素（y 向上）→ 帧像素（y 向上）。"""
    x0, y_top, w, h = box
    return mx - x0, y_top - my


def _in_frame(box, fx, fy):
    x0, y_top, w, h = box
    return 0.0 <= fx <= w and 0.0 <= fy <= h


# ---------------------------------------------------------------- 纯几何规则（core 语义，HairMesh profedit 同源）

def nearest(pts, fx, fy, ui):
    """帧像素下最近点序号；超出 PICK 半径返回 -1。pts=[(fx,fy)]帧像素。"""
    best, bd = -1, PICK_PX * ui
    for i, (px, py) in enumerate(pts):
        d = math.hypot(px - fx, py - fy)
        if d < bd:
            best, bd = i, d
    return best


def insert_at(pts, fx, fy):
    """帧像素光标 → 最近边上的插点：(插入到的索引 i，新点帧像素)。i 表示插到 pts[i] 之后。"""
    n = len(pts)
    if n < 2:
        return n - 1, (fx, fy)
    best, bd, q = n - 1, float('inf'), (fx, fy)
    for i in range(n):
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


# ---------------------------------------------------------------- spline <-> 点列

def spline_pts(sp, box):
    """spline → 帧像素点列 [(fx, fy)]（世界 XY → 帧内）。"""
    sc = _frame_world(box)
    cx, cy = box[0] + box[2] / 2.0, box[1] - box[3] / 2.0
    return [world_to_frame(box, p.co.x, p.co.y) for p in sp.points]


def write_spline(sp, world_pts, cyclic=None):
    """整列重写（HairMesh 同款：先算好点列一次性回填）。Blender 5.2 的 spline.points
    没有逐点删除 API，减点走"同曲线重建"：记录全部 spline → clear → 按原序重建，目标
    spline 换新点数。点数不减时直接回填（保 bevel 连续性，避免无谓的 datablock 重建）。"""
    n_new = len(world_pts)
    n_old = len(sp.points)
    if n_new >= n_old:
        sp.points.add(n_new - n_old)
        for i, (x, y) in enumerate(world_pts):
            sp.points[i].co = (x, y, 0.0, 1.0)
        if cyclic is not None:
            sp.use_cyclic_u = cyclic
        return
    # 减点：整曲线重建（保多 spline 顺序）。返回新 spline——旧引用悬空，调用方须重取。
    cu = sp.id_data
    all_pts = [[(p.co.x, p.co.y) for p in s.points] for s in cu.splines]
    all_cyc = [s.use_cyclic_u for s in cu.splines]
    k = next(i for i, s in enumerate(cu.splines) if s == sp)
    cu.splines.clear()
    out = None
    for i, pts in enumerate(all_pts):
        s = cu.splines.new('POLY')
        tgt = world_pts if i == k else pts
        s.points.add(len(tgt) - 1)
        for j, (x, y) in enumerate(tgt):
            s.points[j].co = (x, y, 0.0, 1.0)
        s.use_cyclic_u = cyclic if (i == k and cyclic is not None) else all_cyc[i]
        if i == k:
            out = s
    return out


def ensure_poly(sp):
    """(v0.24.3c) 非 POLY 样条原位转换为 POLY：旧版轮廓是 BEZIER 4 点——v0.24 的帧编辑
    器读写 sp.points，BEZIER 的 points 是空集合（点在 bezier_points 里），帧会整个空白、
    一个点也点不中。转换保点位（BEZIER 取 bezier_points 的 co），cyclic 保留。
    返回转换后的 spline（未转换时原样返回）。"""
    if sp.type == 'POLY':
        return sp
    cu = sp.id_data
    k = next(i for i, s in enumerate(cu.splines) if s == sp)
    if sp.type == 'BEZIER':
        pts = [(bp.co.x, bp.co.y) for bp in sp.bezier_points]
    else:                                   # NURBS 等：抽 x,y（w 丢弃，POLY 无权重）
        pts = [(p.co.x, p.co.y) for p in sp.points]
    cyc = sp.use_cyclic_u
    # 保序转换：记录全部 → 清空 → 按原序重建，目标位换 POLY（splines 无 move API）
    all_snap = []
    for i, s in enumerate(cu.splines):
        if i == k:
            all_snap.append(('POLY', pts, cyc))
        else:
            kind = 'POLY' if s.type == 'POLY' else s.type
            pp = [(p.co.x, p.co.y) for p in (s.bezier_points if s.type == 'BEZIER' else s.points)]
            all_snap.append((kind, pp, s.use_cyclic_u))
    cu.splines.clear()
    out = None
    for kind, pp, pc in all_snap:
        s = cu.splines.new(kind)
        s.points.add(len(pp) - 1) if kind != 'BEZIER' else None
        if kind == 'BEZIER':
            s.bezier_points.add(len(pp) - 1)
            for j, (x, y) in enumerate(pp):
                s.bezier_points[j].co = (x, y, 0.0)
        else:
            for j, (x, y) in enumerate(pp):
                s.points[j].co = (x, y, 0.0, 1.0)
        s.use_cyclic_u = pc
        if out is None and kind == 'POLY':
            out = s
    return out if out is not None else (cu.splines[k] if len(cu.splines) > k else cu.splines[0])


def glue_run(pts, i):
    """点 i 两侧与 i 距离 <= GLUE 的连续段（含 i），HairMesh gluedRun 语义。"""
    n = len(pts)
    out = [i]
    k = i - 1
    while k >= 0 and math.hypot(*(a - b for a, b in zip(pts[k], pts[k + 1]))) <= GLUE_PX * _ui_scale():
        out.insert(0, k)
        k -= 1
    k = i + 1
    while k < n and math.hypot(*(a - b for a, b in zip(pts[k], pts[k - 1]))) <= GLUE_PX * _ui_scale():
        out.append(k)
        k += 1
    return out


# ---------------------------------------------------------------- 双击配对器（Blender 把 DOUBLE_CLICK 降级为 PRESS，需自行配对）

class _DoubleClick:
    def __init__(self, ui):
        self.ui = ui
        self.last = None   # [type, t, x, y, released]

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


# ---------------------------------------------------------------- 操作符

class CH_OT_profile_frame_edit(bpy.types.Operator):
    """在轮廓编辑面板内以 HairMesh 式帧交互编辑轮廓：点选/拖动/加点/删点/闭合切换/多 spline 轮换"""
    bl_idname = "curve_hair.profile_frame_edit"
    bl_label = "轮廓帧编辑"
    bl_options = {'REGISTER'}

    @classmethod
    def poll(cls, context):
        _active, _find, _reg = _profiles_helpers()
        from .items import is_item
        prof = _active(context)
        if not (is_item(prof, "profile") and prof.type == 'CURVE'):
            return False
        return _find(context)[1] is not None

    # ---- 帮助

    def _splines(self):
        return list(self.prof.data.splines)

    # ---- modal 状态

    def _snapshot(self):
        """撤销快照：全部 spline 的点列 + cyclic。"""
        return [(k, [(p.co.x, p.co.y) for p in sp.points], sp.use_cyclic_u)
                for k, sp in enumerate(self._splines())]

    def _restore(self, snap):
        for k, pts, cyc in snap:
            sps = self._splines()
            if k < len(sps):
                write_spline(sps[k], pts, cyclic=cyc)
        self.sel = [(k, i) for k, i in self.sel if k < len(self._splines())]
        self._after_change(context=None, commit=True)

    def _commit(self, context):
        """松手提交：一步 undo_push（无 HaloMesh 项目文本，用 Blender 原生步）。"""
        if context is not None:
            try:
                bpy.ops.ed.undo_push(message="轮廓帧编辑")
            except RuntimeError:
                pass
        if context is not None and context.area is not None:
            context.area.tag_redraw()

    def _after_change(self, context, commit=False):
        self.changed = True
        if commit:
            self._commit(context)

    # ---- invoke / 事件机

    def invoke(self, context, event):
        _active, _find, _reg = _profiles_helpers()
        prof = _active(context)
        win, area = _find(context)
        region = _reg(area)
        if prof is None or area is None or region is None:
            self.report({'WARNING'}, "未找到轮廓编辑面板或轮廓对象")
            return {'CANCELLED'}
        # v0.24.3c：旧版 BEZIER/NURBS 轮廓原位转 POLY（帧编辑器只读写 points）
        cu = prof.data
        for i in range(len(cu.splines)):
            ensure_poly(cu.splines[i])
        prev = STATE.get('op')
        if prev is not None and prev is not self:
            # 上一个帧编辑器还活着（面板刷新/重开）：先让它干净退出，避免双 modal
            try:
                prev._end(context)
            except Exception:
                pass
        self._area_ptr = str(area.as_pointer())
        self._win_ptr = str(win.as_pointer())
        self.prof = prof
        self.ui = _ui_scale()
        self.clicks = _DoubleClick(self.ui)
        self.sel = []            # [(spline k, 点 i)]，按拾取顺序
        self.hover = None
        self.drag = None         # (k, 点 i, 已动)
        self.drag_start = None
        self.press_xy = None
        self.moving = False
        self.changed = False
        self.hist = []
        self.active_k = 0
        STATE['op'] = self
        STATE['handle'] = bpy.types.SpaceView3D.draw_handler_add(
            _draw_frames, (), 'WINDOW', 'POST_PIXEL')
        context.window_manager.modal_handler_add(self)
        _status(context, HEADER, KEYS)
        self.report({'INFO'}, "帧编辑器已接管（Enter/Esc 退出）")
        context.area.tag_redraw()
        return {'RUNNING_MODAL'}

    def _panel_region(self, context):
        """锁定面板的当前 region（面板重排后 region 对象会换，按指针重找）。"""
        area = next((a for w in context.window_manager.windows if str(w.as_pointer()) == self._win_ptr
                     for a in w.screen.areas if str(a.as_pointer()) == self._area_ptr), None)
        return (area, _view3d_region_of(area)) if area is not None else (None, None)

    def modal(self, context, event):
        try:
            area, region = self._panel_region(context)
            if area is not None and region is not None:
                with context.temp_override(area=area, region=region):
                    return self._modal(context, event)
            return self._modal(context, event)
        except Exception:
            self._end(context)
            raise

    def _boxes(self, context):
        n = len(self._splines())
        return frames_layout(context.region.width, max(1, n), self.ui)

    def _hit(self, context, event):
        """(帧 k, 帧像素 fx, fy) 或 None。"""
        for k, box in enumerate(self._boxes(context)):
            fx, fy = region_to_frame(box, event.mouse_region_x, event.mouse_region_y)
            if _in_frame(box, fx, fy):
                return k, fx, fy
        return None

    def _modal(self, context, event):
        t, v = event.type, event.value
        if t not in {'LEFTMOUSE', 'MOUSEMOVE', 'INBETWEEN_MOUSEMOVE'}:
            self.clicks.other(event)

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
                box = self._boxes(context)[k]
                fx, fy = region_to_frame(box, event.mouse_region_x, event.mouse_region_y)
                wx, wy = frame_to_world(box, fx, fy)
                if event.shift:
                    wx = round(wx / SNAP_STEP) * SNAP_STEP
                    wy = round(wy / SNAP_STEP) * SNAP_STEP
                sp = self._splines()[k]
                ax, ay = self._grp0.get(i, (wx, wy))
                dx, dy = wx - ax, wy - ay
                # 拖动整组：每点 = 按下时位置 + 同一偏移
                for ii, (ox, oy) in self._grp0.items():
                    sp.points[ii].co = (ox + dx, oy + dy, 0.0, 1.0)
                self._after_change(context, commit=False)
            else:
                h = self._hit(context, event)
                if h is not None:
                    k, fx, fy = h
                    pts = spline_pts(self._splines()[k], self._boxes(context)[k])
                    self.hover = (k, nearest(pts, fx, fy, self.ui))
                else:
                    self.hover = None
            if context.area is not None:
                context.area.tag_redraw()
            return {'RUNNING_MODAL'}

        if t == 'TAB' and v == 'PRESS' and self.drag is None:
            n = len(self._splines())
            if n:
                self.active_k = (self.active_k + 1) % n
            context.area.tag_redraw()
            return {'RUNNING_MODAL'}

        if t == 'C' and v == 'PRESS' and self.drag is None:
            self.hist.append(self._snapshot())
            sps = self._splines()
            if sps:
                sps[self.active_k].use_cyclic_u = not sps[self.active_k].use_cyclic_u
            self._after_change(context, commit=True)
            return {'RUNNING_MODAL'}

        if t in {'Z', 'FRAME_EDITOR_UNDO'} and v == 'PRESS' and event.ctrl and self.drag is None:
            if self.hist:
                snap = self.hist.pop()
                self._restore(snap)
                context.area.tag_redraw()
            else:
                self.report({'INFO'}, "没有可撤销的帧编辑步骤")
            return {'RUNNING_MODAL'}

        if t in {'X', 'DEL'} and v == 'PRESS' and self.drag is None:
            sps = self._splines()
            targets = [(k, i) for k, i in self.sel if k < len(sps) and i < len(sps[k].points)]
            if not targets and self.hover is not None and self.hover[1] >= 0:
                targets = [self.hover]
            per_k = {}
            for k, i in targets:
                per_k.setdefault(k, set()).add(i)
            if not per_k:
                return {'RUNNING_MODAL'}
            self.hist.append(self._snapshot())
            for k, ids in per_k.items():
                if len(sps[k].points) - len(ids) < MIN_POINTS:
                    self.report({'WARNING'}, "轮廓每条样条至少保留 3 个点")
                    continue
                world = [(p.co.x, p.co.y) for j, p in enumerate(sps[k].points) if j not in ids]
                cyc = sps[k].use_cyclic_u
                write_spline(sps[k], world, cyclic=cyc)
            self.sel = []
            self._after_change(context, commit=True)
            return {'RUNNING_MODAL'}

        if t == 'LEFTMOUSE' and v in {'PRESS', 'DOUBLE_CLICK'}:
            dbl = self.clicks.press(event)
            h = self._hit(context, event)
            if h is None:
                # 框外点击：取消选择，不退出（误点代价太大；Enter/Esc 退出）
                if self.sel:
                    self.sel = []
                    context.area.tag_redraw()
                return {'RUNNING_MODAL'}
            k, fx, fy = h
            self.active_k = k
            pts = spline_pts(self._splines()[k], self._boxes(context)[k])
            i = nearest(pts, fx, fy, self.ui)
            if dbl and i >= 0:
                sps = self._splines()
                if len(sps[k].points) <= MIN_POINTS:
                    self.report({'WARNING'}, "轮廓每条样条至少保留 3 个点")
                    return {'RUNNING_MODAL'}
                self.hist.append(self._snapshot())
                world = [(p.co.x, p.co.y) for j, p in enumerate(sps[k].points) if j != i]
                cyc = sps[k].use_cyclic_u
                write_spline(sps[k], world, cyclic=cyc)
                self.sel = [(kk, ii) for kk, ii in self.sel if not (kk == k and ii == i)]
                self._after_change(context, commit=True)
                return {'RUNNING_MODAL'}
            if i >= 0:
                if not event.shift and (k, i) not in self.sel:
                    self.sel = []
                if event.shift and (k, i) in self.sel:
                    self.sel = [q for q in self.sel if q != (k, i)]
                elif (k, i) not in self.sel:
                    self.sel.append((k, i))
                box = self._boxes(context)[k]
                self.drag = (k, i)
                self.press_xy = (event.mouse_region_x, event.mouse_region_y)
                self.moving = False
                sp = self._splines()[k]
                # 组快照：选中点按下时位置（移动 = 快照 + 偏移，锚点取 i）
                self._grp0 = {ii: (sp.points[ii].co.x, sp.points[ii].co.y)
                              for kk, ii in self.sel if kk == k}
            else:
                if not event.shift:
                    self.sel = []
            context.area.tag_redraw()
            return {'RUNNING_MODAL'}

        if t == 'LEFTMOUSE' and v == 'RELEASE':
            self.clicks.release(event)
            if self.drag is not None:
                self.drag = None
                self.moving = False
                if self.changed:
                    self._after_change(context, commit=True)
                    self.changed = False
            context.area.tag_redraw()
            return {'RUNNING_MODAL'}

        if t == 'RIGHTMOUSE' and v == 'PRESS' and self.drag is None:
            h = self._hit(context, event)
            if h is None:
                return {'RUNNING_MODAL'}       # 框外右键：忽略（Enter/Esc 退出）
            k, fx, fy = h
            self.active_k = k
            sps = self._splines()
            pts = spline_pts(sps[k], self._boxes(context)[k])
            at, q = insert_at(pts, fx, fy)
            wx, wy = frame_to_world(self._boxes(context)[k], *q)
            if event.shift:
                wx = round(wx / SNAP_STEP) * SNAP_STEP
                wy = round(wy / SNAP_STEP) * SNAP_STEP
            self.hist.append(self._snapshot())
            world = [(p.co.x, p.co.y) for p in sps[k].points]
            world.insert(at + 1, (wx, wy))
            cyc = sps[k].use_cyclic_u
            write_spline(sps[k], world, cyclic=cyc)
            self._after_change(context, commit=True)
            return {'RUNNING_MODAL'}

        if t in {'RET', 'ESC'} and v == 'PRESS' and self.drag is None:
            return self._finish(context)

        return {'PASS_THROUGH'}

    def _finish(self, context):
        self._end(context)
        return {'FINISHED'}

    def _end(self, context):
        STATE['op'] = None
        h = STATE.pop('handle', None)
        if h is not None:
            try:
                bpy.types.SpaceView3D.draw_handler_remove(h, 'WINDOW')
            except ValueError:
                pass
        if context is not None and context.area is not None:
            context.area.tag_redraw()
        _status(context, None, None)


# ---------------------------------------------------------------- 状态栏

def _status(context, text, keys):
    """状态栏：标题 + 键位提示；None 清除。"""
    try:
        ws = context.workspace
    except AttributeError:
        return
    if text is None:
        ws.status_text_set(None)
        return
    tail = '    |    '.join(f'{"/".join(k)} {what}' for k, what in keys)
    try:
        ws.status_text_set(f'{text}    |    {tail}')
    except Exception:
        pass


# ---------------------------------------------------------------- GPU 绘制（POST_PIXEL）

def _dot(sh, bfs, x, y, r, col, n=12):
    sh.uniform_float('color', col)
    pos = [(x, y)] + [(x + r * math.cos(2 * math.pi * j / n), y + r * math.sin(2 * math.pi * j / n)) for j in range(n + 1)]
    bfs(sh, 'TRI_FAN', {'pos': pos}).draw(sh)


def _ring_pts(x, y, r, n=24):
    return [(x + r * math.cos(2 * math.pi * j / n), y + r * math.sin(2 * math.pi * j / n)) for j in range(n + 1)]


def _polyline(sh, bfs, pts, col, width=1.0):
    if len(pts) < 2:
        return
    sh.uniform_float('color', col)
    try:
        sh.uniform_float('lineWidth', width)
        sh.uniform_float('viewportSize', (bpy.context.region.width, bpy.context.region.height))
        sh.uniform_bool('lineSmooth', True)
    except Exception:
        pass
    bfs(sh, 'LINE_STRIP', {'pos': pts}).draw(sh)


def _draw_frames():
    import gpu
    op = STATE.get('op')
    ctx = bpy.context
    if op is None or ctx.area is None or getattr(ctx, 'region', None) is None:
        return
    if op.prof is None or op.prof.name not in bpy.data.objects:
        op._finish(ctx)
        return
    sh = gpu.shader.from_builtin('UNIFORM_COLOR')
    lsh = gpu.shader.from_builtin('POLYLINE_UNIFORM_COLOR')
    ui = op.ui
    sps = op._splines()
    if not sps:
        return
    boxes = frames_layout(ctx.region.width, len(sps), ui)
    try:
        gpu.state.blend_set('ALPHA')
        import blf
        for k, box in enumerate(boxes):
            sp = sps[k]
            x0, y_top, w, h = box
            rect = [(x0, y_top - h), (x0 + w, y_top - h), (x0 + w, y_top), (x0, y_top)]
            sh.uniform_float('color', BG)
            batch_for_shader(sh, 'TRI_FAN', {'pos': rect}).draw(sh)
            _polyline(lsh, batch_for_shader, [*rect, rect[0]], BORDER, 1.0)
            # 网格（每 0.25 世界单位）
            for g in (-1.0, -0.5, 0.0, 0.5, 1.0):
                gx, _ = world_to_frame(box, g, 0.0)
                _, gy = world_to_frame(box, 0.0, g)
                col = AXIS if abs(g) < 1e-9 else GRID
                _polyline(lsh, batch_for_shader, [(gx, y_top - h), (gx, y_top)], col, 1.0)
                _polyline(lsh, batch_for_shader, [(x0, gy), (x0 + w, gy)], col, 1.0)
            pts = spline_pts(sp, box)
            if len(pts) >= 3 and sp.use_cyclic_u:
                try:
                    from mathutils.geometry import tessellate_polygon
                    tris = tessellate_polygon([[(p[0], p[1], 0.0) for p in pts]])
                    sh.uniform_float('color', FILL)
                    batch_for_shader(sh, 'TRIS', {'pos': [pts[i] for t in tris for i in t]}).draw(sh)
                except Exception:
                    pass
                _polyline(lsh, batch_for_shader, [*pts, pts[0]], LINE, 1.5)
            else:
                _polyline(lsh, batch_for_shader, pts, LINE, 1.5)
            for i, (px, py) in enumerate(pts):
                on_sel = (k, i) in op.sel
                on_hover = op.hover is not None and op.hover == (k, i)
                on_drag = op.drag is not None and op.drag[0] == k and op.drag[1] == i
                r = (5.5 if (on_drag or on_hover or on_sel) else 4.5) * ui
                if on_sel:
                    _polyline(lsh, batch_for_shader, _ring_pts(px, py, 8.5 * ui), SELECTED, 1.5)
                _dot(sh, batch_for_shader, px, py, r,
                     DRAG if on_drag else SELECTED if on_sel else HOVER if on_hover else PT)
            # 帧头标注
            blf.size(0, int(11 * ui))
            blf.color(0, *LABEL)
            cyc = '闭合' if sp.use_cyclic_u else '开放'
            mark = f"Spline {k + 1} · {cyc}"
            if k == op.active_k:
                mark = '▶ ' + mark
            blf.position(0, x0, y_top + 6 * ui, 0)
            blf.draw(0, mark)
        gpu.state.blend_set('NONE')
    except Exception:
        gpu.state.blend_set('NONE')


classes = (
    CH_OT_profile_frame_edit,
)


def _auto_start():
    """常驻 POST_PIXEL 探针：面板就绪（指针有效 + 相机视角锁定 + region 布局）且没有
    编辑器在跑 → 只【标记】待调起。绝不在 draw handler 里调 bpy.ops（Blender 禁止：
    draw 栈内跑 operator 会崩溃或静默失败）——由 _start_timer 在主循环安全点执行。"""
    if STATE.get('op') is not None:
        return
    try:
        ctx = bpy.context
        wm = ctx.window_manager
        aptr = wm.get('hc_profile_area_ptr')
        wptr = wm.get('hc_profile_area_win')
        if not aptr or not wptr:
            return
        w = next((w for w in wm.windows if str(w.as_pointer()) == wptr), None)
        area = next((a for a in (w.screen.areas if w else [])
                     if str(a.as_pointer()) == aptr), None)
        if area is None or area.type != 'VIEW_3D':
            return
        space = area.spaces.active
        if space is None or space.type != 'VIEW_3D' or space.region_3d is None:
            return
        if space.region_3d.view_perspective != 'CAMERA':
            return                      # 面板设置未到相机锁定一步：不抢跑
        reg = _view3d_region_of(area)
        if reg is None or reg.width <= 0:
            return                      # 布局未就绪
        from .items import active_item, is_item
        prof = active_item(ctx, 'profile')
        if not (is_item(prof, 'profile') and prof.type == 'CURVE'):
            return
        want = (wptr, aptr)
        if STATE.get('want') != want:
            STATE['want'] = want
            if not bpy.app.timers.is_registered(_start_timer):
                bpy.app.timers.register(_start_timer, first_interval=0.05, persistent=True)
    except Exception:
        pass                            # 探针永不抛


def _start_timer():
    """主循环安全点执行调起（不在 draw 栈内，调 ops 合法）。"""
    want = STATE.get('want')
    if STATE.get('op') is not None or want is None:
        STATE.pop('want', None)
        return None                     # 已在跑/无需求：停表
    try:
        ctx = bpy.context
        wm = ctx.window_manager
        wptr, aptr = want
        w = next((w for w in wm.windows if str(w.as_pointer()) == wptr), None)
        area = next((a for a in (w.screen.areas if w else [])
                     if str(a.as_pointer()) == aptr), None)
        if w is None or area is None:
            STATE.pop('want', None)
            return None                 # 面板没了：停表
        reg = _view3d_region_of(area)
        if reg is not None and reg.width > 0:
            try:
                with ctx.temp_override(window=w, area=area, region=reg,
                                       scene=ctx.scene, view_layer=ctx.view_layer):
                    bpy.ops.curve_hair.profile_frame_edit('INVOKE_DEFAULT')
            except RuntimeError:
                pass                    # （窗口事件先起了一个：下一帧探针不再标记）
    except Exception:
        pass
    STATE.pop('want', None)
    return None                         # 单次执行即停；探针会按需再标记


def register():
    for c in classes:
        bpy.utils.register_class(c)
    STATE['auto'] = bpy.types.SpaceView3D.draw_handler_add(
        _auto_start, (), 'WINDOW', 'POST_PIXEL')


def unregister():
    op = STATE.get('op')
    if op is not None:
        STATE['op'] = None
    h = STATE.pop('handle', None)
    if h is not None:
        try:
            bpy.types.SpaceView3D.draw_handler_remove(h, 'WINDOW')
        except ValueError:
            pass
    h = STATE.pop('auto', None)
    if h is not None:
        try:
            bpy.types.SpaceView3D.draw_handler_remove(h, 'WINDOW')
        except ValueError:
            pass
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
