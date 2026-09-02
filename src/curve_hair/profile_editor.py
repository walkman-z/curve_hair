"""轮廓曲线 2D 编辑器：视口内浮动 HUD 面板（modal operator + GPU 绘制）。

编辑对象：2D 曲线（XY 平面）的第一个样条线，支持 BEZIER / POLY。
交互：
  左键点控制点并拖动 = 移动点；拖贝塞尔手柄 = 编辑手柄（该点转为自由手柄）
  双击线段 = 插入点；DEL / Delete = 删除选中点
  滚轮 = 缩放；中键拖动 = 平移画布；拖动标题栏 = 移动面板
  按钮：闭合/开放、镜像预览、适配视图、完成；Esc 或右键 = 完成退出

健壮性约定：modal 与 draw 全部兜底异常——任何错误都安全回收绘制句柄，
绝不残留无法关闭的 HUD（v0.1.x 的事故教训）。
"""

import blf
import bpy
import gpu
import math
import time
import traceback
from gpu_extras.batch import batch_for_shader
from mathutils import Vector

C_BG_PANEL = (0.075, 0.078, 0.086, 0.97)
C_BG_TITLE = (0.11, 0.12, 0.14, 1.0)
C_BG_CANVAS = (0.055, 0.058, 0.066, 1.0)
C_BTN = (0.16, 0.17, 0.20, 1.0)
C_BTN_HOVER = (0.24, 0.26, 0.30, 1.0)
C_BTN_TEXT = (0.88, 0.89, 0.92, 1.0)
C_TITLE_TEXT = (0.95, 0.95, 0.97, 1.0)
C_HINT_TEXT = (0.62, 0.64, 0.68, 1.0)
C_GRID = (1.0, 1.0, 1.0, 0.05)
C_AXIS_X = (0.85, 0.35, 0.35, 0.55)
C_AXIS_Y = (0.35, 0.65, 0.85, 0.55)
C_CURVE = (0.95, 0.95, 0.98, 1.0)
C_MIRROR = (0.45, 0.65, 1.0, 0.35)
C_HANDLE_LINE = (1.0, 1.0, 1.0, 0.30)
C_HANDLE = (0.55, 0.80, 1.0, 0.75)
C_HANDLE_HOT = (0.35, 0.95, 1.0, 1.0)
C_POINT = (1.0, 0.80, 0.25, 1.0)
C_POINT_SEL = (1.0, 0.45, 0.15, 1.0)
C_POINT_RING = (1.0, 1.0, 1.0, 0.9)

PANEL_W, PANEL_H = 560, 470
TITLE_H, TOOLBAR_H, HINT_H = 30, 34, 22
PAD = 8


def _shader():
    return gpu.shader.from_builtin('UNIFORM_COLOR')


def _quad(x0, y0, x1, y1, color):
    s = _shader()
    batch = batch_for_shader(s, 'TRIS', {
        "pos": [(x0, y0), (x1, y0), (x1, y1), (x0, y0), (x1, y1), (x0, y1)],
    })
    s.uniform_float("color", color)
    batch.draw(s)


def _line_strip(pts, color, width=1.0):
    if len(pts) < 2:
        return
    s = _shader()
    batch = batch_for_shader(s, 'LINE_STRIP', {"pos": pts})
    gpu.state.line_width_set(width)
    s.uniform_float("color", color)
    batch.draw(s)
    gpu.state.line_width_set(1.0)


def _lines(segs, color, width=1.0):
    if not segs:
        return
    s = _shader()
    batch = batch_for_shader(s, 'LINES', {"pos": segs})
    gpu.state.line_width_set(width)
    s.uniform_float("color", color)
    batch.draw(s)
    gpu.state.line_width_set(1.0)


def _circle(cx, cy, r, color, segs=16):
    pts = [(cx, cy)]
    for i in range(segs + 1):
        a = 2.0 * math.pi * i / segs
        pts.append((cx + r * math.cos(a), cy + r * math.sin(a)))
    s = _shader()
    batch = batch_for_shader(s, 'TRI_FAN', {"pos": pts})
    s.uniform_float("color", color)
    batch.draw(s)


def _text(x, y, s, size=12, color=C_BTN_TEXT):
    blf.size(0, int(size))
    blf.color(0, *color)
    blf.position(0, x, y, 0)
    blf.draw(0, s)


def _text_w(s, size=12):
    blf.size(0, int(size))
    return blf.dimensions(0, s)


def _bezier_seg(p0, p1, p2, p3, t):
    u = 1.0 - t
    a = u * u * u
    b = 3.0 * u * u * t
    c = 3.0 * u * t * t
    d = t * t * t
    return (a * p0[0] + b * p1[0] + c * p2[0] + d * p3[0],
            a * p0[1] + b * p1[1] + c * p2[1] + d * p3[1])


class CH_OT_profile_editor(bpy.types.Operator):
    bl_idname = "curve_hair.profile_editor"
    bl_label = "轮廓曲线编辑器"
    bl_description = "打开 2D 轮廓曲线编辑器（视口内浮动窗口，Esc 完成）"
    bl_options = {'REGISTER'}

    _handle = None  # draw handler（类属性，保证任何路径都能回收）

    # ---------- 有效性 ----------

    def _obj_valid(self):
        try:
            _ = self._obj.name
            return self._obj.data.splines and self._obj.data.splines[0] is not None
        except ReferenceError:
            return False

    # ---------- 样条线数据访问 ----------

    def _is_bezier(self):
        spline = self._spline
        return spline is not None and spline.type == 'BEZIER'

    def _control_points(self):
        """控制点坐标列表 [(x, y), ...]。"""
        spline = self._spline
        if spline is None:
            return []
        if spline.type == 'BEZIER':
            return [(bp.co.x, bp.co.y) for bp in spline.bezier_points]
        return [(p.co.x, p.co.y) for p in spline.points]

    def _handles_2d(self):
        """[(点索引, 'L'/'R', (x, y)), ...]，仅 BEZIER。"""
        spline = self._spline
        if spline is None or spline.type != 'BEZIER':
            return []
        out = []
        for i, bp in enumerate(spline.bezier_points):
            out.append((i, 'L', (bp.handle_left.x, bp.handle_left.y)))
            out.append((i, 'R', (bp.handle_right.x, bp.handle_right.y)))
        return out

    def _sample_points(self, res=10):
        """曲线求值后的显示折线（曲线局部 XY）。"""
        spline = self._spline
        pts = self._control_points()
        if spline is None or len(pts) < 2:
            return pts
        if spline.type == 'BEZIER':
            bps = spline.bezier_points
            n = len(bps)
            cyclic = spline.use_cyclic_u
            out = []
            segs = n if cyclic else n - 1
            for s in range(segs):
                bp0 = bps[s]
                bp1 = bps[(s + 1) % n]
                p0 = (bp0.co.x, bp0.co.y)
                p1 = (bp0.co.x + bp0.handle_right.x, bp0.co.y + bp0.handle_right.y)
                p2 = (bp1.co.x + bp1.handle_left.x, bp1.co.y + bp1.handle_left.y)
                p3 = (bp1.co.x, bp1.co.y)
                for k in range(res):
                    out.append(_bezier_seg(p0, p1, p2, p3, k / res))
            if not cyclic:
                bp = bps[-1]
                out.append((bp.co.x, bp.co.y))
            return out
        return pts + ([pts[0]] if spline.use_cyclic_u else [])

    def _write_point(self, index, co):
        spline = self._spline
        if spline is None:
            return
        if spline.type == 'BEZIER':
            bp = spline.bezier_points[index]
            bp.co = (co[0], co[1], 0.0)
            if bp.handle_left_type == 'AUTO':
                bp.handle_left_type = 'FREE'
                bp.handle_left_type = 'AUTO'
            if bp.handle_right_type == 'AUTO':
                bp.handle_right_type = 'FREE'
                bp.handle_right_type = 'AUTO'
        else:
            p = spline.points[index]
            p.co = (co[0], co[1], 0.0, 1.0)

    def _write_handle(self, index, side, co):
        """拖动手柄：写入位置并把该点两侧手柄转为自由（FREE）。"""
        bp = self._spline.bezier_points[index]
        if side == 'L':
            bp.handle_left = (co[0], co[1], 0.0)
        else:
            bp.handle_right = (co[0], co[1], 0.0)
        bp.handle_left_type = 'FREE'
        bp.handle_right_type = 'FREE'

    def _rebuild(self, items):
        """用 items 重建样条线控制点（bezier item=(co,hl,hr,tl,tr)；poly item=(co,)）。"""
        spline = self._spline
        if spline is None:
            return
        if spline.type == 'BEZIER':
            n_old = len(spline.bezier_points)
            spline.bezier_points.add(len(items) - n_old)
            for bp, (co, hl, hr, tl, tr) in zip(spline.bezier_points, items):
                bp.co = co
                bp.handle_left = hl
                bp.handle_right = hr
                bp.handle_left_type = tl
                bp.handle_right_type = tr
        else:
            n_old = len(spline.points)
            spline.points.add(len(items) - n_old)
            for p, (co,) in zip(spline.points, items):
                p.co = (co[0], co[1], 0.0, 1.0)

    def _insert_point(self, seg_index, co):
        spline = self._spline
        new_co = Vector((co[0], co[1], 0.0))
        if spline.type == 'BEZIER':
            items = [(bp.co.copy(), bp.handle_left.copy(), bp.handle_right.copy(),
                      bp.handle_left_type, bp.handle_right_type)
                     for bp in spline.bezier_points]
            pos = (seg_index + 1) % len(items)
            items.insert(pos, (new_co.copy(), new_co.copy(), new_co.copy(), 'AUTO', 'AUTO'))
        else:
            items = [(p.co.copy(),) for p in spline.points]
            pos = (seg_index + 1) % len(items)
            items.insert(pos, (Vector((co[0], co[1], 0.0, 1.0)),))
        self._rebuild(items)
        self._spline = self._obj.data.splines[0]  # 重建后刷新引用
        return pos

    def _delete_point(self, index):
        spline = self._spline
        n = len(self._control_points())
        if n <= 2:
            return -1
        if spline.type == 'BEZIER':
            items = [(bp.co.copy(), bp.handle_left.copy(), bp.handle_right.copy(),
                      bp.handle_left_type, bp.handle_right_type)
                     for i, bp in enumerate(spline.bezier_points) if i != index]
        else:
            items = [(p.co.copy(),) for i, p in enumerate(spline.points) if i != index]
        self._rebuild(items)
        self._spline = self._obj.data.splines[0]
        return min(index, len(items) - 1)

    # ---------- 坐标映射 ----------

    def _to_screen(self, wx, wy):
        cx, cy = self._canvas[:2]
        return (cx + self._pan[0] + wx * self._zoom,
                cy + self._pan[1] + wy * self._zoom)

    def _to_world(self, sx, sy):
        cx, cy = self._canvas[:2]
        return ((sx - cx - self._pan[0]) / self._zoom,
                (sy - cy - self._pan[1]) / self._zoom)

    def _fit(self):
        pts = self._control_points()
        cx, cy, cw, ch = self._canvas
        if not pts:
            self._zoom = 100.0
            self._pan = [cw / 2.0, ch / 2.0]
            return
        xs = [p[0] for p in pts]
        ys = [p[1] for p in pts]
        x0, x1 = min(xs), max(xs)
        y0, y1 = min(ys), max(ys)
        bw = max(x1 - x0, 1e-4)
        bh = max(y1 - y0, 1e-4)
        self._zoom = max(min((cw - 80.0) / bw, (ch - 80.0) / bh), 1.0)
        self._pan = [cw / 2.0 - (x0 + x1) / 2.0 * self._zoom,
                     ch / 2.0 - (y0 + y1) / 2.0 * self._zoom]

    # ---------- 绘制 ----------

    def _draw_button(self, rect, label, hover, action):
        x0, y0, x1, y1 = rect
        _quad(x0, y0, x1, y1, C_BTN_HOVER if hover else C_BTN)
        tw, _th = _text_w(label, 12)
        _text((x0 + x1 - tw) / 2.0, (y0 + y1) / 2.0 - 4.5, label, 12, C_BTN_TEXT)
        self._buttons.append((rect, action))

    def _draw(self):
        try:
            self._draw_inner()
        except Exception:
            # 绘制异常绝不刷屏、绝不导致句柄泄漏：静默跳过本帧，只打印一次
            if not getattr(self, "_draw_err_printed", False):
                traceback.print_exc()
                self._draw_err_printed = True

    def _draw_inner(self):
        context = bpy.context
        if context.area != self._area:
            return
        region = context.region
        if region is None or region.type != 'WINDOW':
            return
        if not self._obj_valid():
            return
        self._buttons = []

        if self._panel is None:
            w = min(PANEL_W, region.width - 40)
            h = min(PANEL_H, region.height - 40)
            self._panel = [(region.width - w) / 2.0, (region.height - h) / 2.0, w, h]
        px, py, pw, ph = self._panel
        self._canvas = (px + PAD, py + TITLE_H + TOOLBAR_H + PAD,
                        pw - PAD * 2, ph - TITLE_H - TOOLBAR_H - HINT_H - PAD * 2)
        if self._fit_pending:
            self._fit()
            self._fit_pending = False
        cx, cy, cw, ch = self._canvas

        gpu.state.blend_set('ALPHA')

        _quad(px, py, px + pw, py + ph, C_BG_PANEL)
        _quad(px, py + ph - TITLE_H, px + pw, py + ph, C_BG_TITLE)
        _quad(px, py, px + pw, py + HINT_H, C_BG_TITLE)
        _quad(cx, cy, cx + cw, cy + ch, C_BG_CANVAS)

        _text(px + 10, py + ph - TITLE_H / 2.0 - 4.5,
              f"轮廓编辑器 — {self._obj.name}", 13, C_TITLE_TEXT)

        # 工具栏按钮（自右向左排）
        bx = px + pw - PAD
        by = py + ph - TITLE_H - TOOLBAR_H + 4
        bh = TOOLBAR_H - 8
        for label, action in (
            ("闭合/开放", 'cyclic'),
            ("镜像预览", 'mirror'),
            ("适配视图", 'fit'),
            ("完成", 'close'),
        ):
            if action == 'mirror' and self._mirror:
                label = "镜像预览 ●"
            tw, _ = _text_w(label, 12)
            rect = (bx - tw - 18, by, bx, by + bh)
            mx, my = self._mouse
            hover = rect[0] <= mx <= rect[2] and rect[1] <= my <= rect[3]
            self._draw_button(rect, label, hover, action)
            bx = rect[0] - 6

        # 网格
        step = 10.0
        while step * self._zoom < 28.0:
            step *= 2.0
        while step * self._zoom > 120.0:
            step /= 2.0
        gx0, gy0 = self._to_world(cx, cy)
        gx1, gy1 = self._to_world(cx + cw, cy + ch)
        vsegs = []
        for k in range(math.floor(gx0 / step), math.ceil(gx1 / step) + 1):
            sx = self._to_screen(k * step, 0.0)[0]
            if cx <= sx <= cx + cw:
                vsegs.append((sx, cy, sx, cy + ch))
        hsegs = []
        for k in range(math.floor(gy0 / step), math.ceil(gy1 / step) + 1):
            sy = self._to_screen(0.0, k * step)[1]
            if cy <= sy <= cy + ch:
                hsegs.append((cx, sy, cx + cw, sy))
        _lines(vsegs, C_GRID)
        _lines(hsegs, C_GRID)
        ax = self._to_screen(0.0, 0.0)
        if cy <= ax[1] <= cy + ch:
            _lines([(cx, ax[1], cx + cw, ax[1])], C_AXIS_X, 1.5)
        if cx <= ax[0] <= cx + cw:
            _lines([(ax[0], cy, ax[0], cy + ch)], C_AXIS_Y, 1.5)

        eval_pts = [self._to_screen(*p) for p in self._sample_points()]

        if self._mirror:
            mir = [(2 * ax[0] - sx, sy) for (sx, sy) in eval_pts]
            _line_strip(mir, C_MIRROR, 1.5)

        _line_strip(eval_pts, C_CURVE, 2.0)

        # 贝塞尔手柄（线 + 点）
        if self._is_bezier():
            for i, side, (hwx, hwy) in self._handles_2d():
                sx, sy = self._to_screen(hwx, hwy)
                pxs, pys = self._to_screen(*self._control_points()[i])
                _lines([(pxs, pys, sx, sy)], C_HANDLE_LINE)
                hot = self._hover == ('handle', i, side) or self._drag_handle == (i, side)
                sel = self._sel == i
                _circle(sx, sy, 4.0 if hot else 3.0,
                        C_HANDLE_HOT if (hot or sel) else C_HANDLE)

        # 控制点
        for i, (wx, wy) in enumerate(self._control_points()):
            sx, sy = self._to_screen(wx, wy)
            if not (cx - 10 <= sx <= cx + cw + 10 and cy - 10 <= sy <= cy + ch + 10):
                continue
            r = 5.0
            if i == self._sel:
                _circle(sx, sy, r + 3.0, C_POINT_RING)
                _circle(sx, sy, r, C_POINT_SEL)
            elif self._hover == ('pt', i):
                _circle(sx, sy, r + 2.0, C_POINT_RING)
                _circle(sx, sy, r, C_POINT)
            else:
                _circle(sx, sy, r, C_POINT)

        _text(cx, py + HINT_H / 2.0 - 4.0,
              "拖点/手柄=移动  双击线段=加点  DEL=删点  滚轮=缩放  中键拖=平移  Esc/右键=完成",
              11, C_HINT_TEXT)

        gpu.state.blend_set('NONE')

    # ---------- 命中检测 ----------

    def _hit_geometry(self, sx, sy):
        """优先级：手柄 > 控制点。返回 ('handle', i, side) / ('pt', i) / None。"""
        best_h, best_hd = None, 9.0
        for i, side, (hwx, hwy) in self._handles_2d():
            px, py = self._to_screen(hwx, hwy)
            d = math.hypot(px - sx, py - sy)
            if d < best_hd:
                best_h, best_hd = ('handle', i, side), d
        if best_h is not None:
            return best_h
        best_p, best_pd = None, 12.0
        for i, (wx, wy) in enumerate(self._control_points()):
            px, py = self._to_screen(wx, wy)
            d = math.hypot(px - sx, py - sy)
            if d < best_pd:
                best_p, best_pd = ('pt', i), d
        return best_p

    def _segment_at(self, sx, sy):
        """返回 (控制段索引, 世界坐标) 或 None。"""
        eval_pts = self._sample_points()
        spline = self._spline
        step = 10 if spline.type == 'BEZIER' else 1
        best = None
        best_d = 8.0
        n_ctrl = len(self._control_points())
        idx = 0
        for i in range(len(eval_pts) - 1):
            if (i + 1) % step == 0:
                idx += 1
            ax, ay = eval_pts[i]
            bx, by = eval_pts[i + 1]
            abx, aby = bx - ax, by - ay
            ab2 = abx * abx + aby * aby
            if ab2 < 1e-9:
                continue
            t = max(0.0, min(1.0, ((sx - ax) * abx + (sy - ay) * aby) / ab2))
            px, py = ax + t * abx, ay + t * aby
            d = math.hypot(px - sx, py - sy)
            if d < best_d:
                ctrl_seg = min(idx, n_ctrl - 1) if n_ctrl > 1 else 0
                best = (ctrl_seg, self._to_world(px, py))
                best_d = d
        return best

    def _hit_button(self, sx, sy):
        for rect, action in self._buttons:
            if rect[0] <= sx <= rect[2] and rect[1] <= sy <= rect[3]:
                return action
        return None

    def _in_rect(self, sx, sy, rect):
        return rect[0] <= sx <= rect[2] and rect[1] <= sy <= rect[3]

    def _title_rect(self):
        px, py, pw, ph = self._panel
        return (px, py + ph - TITLE_H, px + pw, py + ph)

    # ---------- modal ----------

    def invoke(self, context, event):
        obj = context.scene.hc_active_profile
        if obj is None or obj.type != 'CURVE':
            self.report({'WARNING'}, "请先在列表中选择一条轮廓曲线")
            return {'CANCELLED'}
        if not obj.data.splines:
            self.report({'WARNING'}, "轮廓曲线没有样条线")
            return {'CANCELLED'}
        self._obj = obj
        self._spline = obj.data.splines[0]
        self._area = context.area
        # 从 N 面板调用时 context.region 是 UI 区域，绘制与鼠标换算必须用 WINDOW 区域
        self._region = next(r for r in context.area.regions if r.type == 'WINDOW')
        self._panel = None
        self._canvas = (0, 0, 10, 10)
        self._fit_pending = True
        self._pan = [0.0, 0.0]
        self._zoom = 100.0
        self._sel = -1
        self._hover = None
        self._mouse = (-1.0, -1.0)
        self._mouse_prev = (-1.0, -1.0)
        self._mirror = False
        self._buttons = []
        self._drag_point = False
        self._drag_handle = None  # (点索引, 'L'/'R')
        self._drag_panel = False
        self._drag_pan = False
        self._last_click_t = 0.0
        self._last_click_pos = (0.0, 0.0)
        self._draw_err_printed = False

        cls = type(self)
        if cls._handle is not None:  # 防御：上次未回收则先移除
            try:
                bpy.types.SpaceView3D.draw_handler_remove(cls._handle, 'WINDOW')
            except Exception:
                pass
        cls._handle = bpy.types.SpaceView3D.draw_handler_add(
            self._draw, (), 'WINDOW', 'POST_PIXEL')
        context.window_manager.modal_handler_add(self)
        self._area.tag_redraw()
        return {'RUNNING_MODAL'}

    def _finish(self, context):
        cls = type(self)
        if cls._handle is not None:
            try:
                bpy.types.SpaceView3D.draw_handler_remove(cls._handle, 'WINDOW')
            except Exception:
                pass
            cls._handle = None
        if getattr(self, "_area", None) is not None:
            self._area.tag_redraw()
        return {'FINISHED'}

    def modal(self, context, event):
        try:
            return self._modal_inner(context, event)
        except Exception:
            # modal 出错必须回收绘制句柄，否则 HUD 永久残留（v0.1.1 事故）
            traceback.print_exc()
            return self._finish(context)

    def _modal_inner(self, context, event):
        if type(self)._handle is None:
            return {'FINISHED'}
        if not self._obj_valid():
            return self._finish(context)
        region = self._region
        sx = event.mouse_x - region.x
        sy = event.mouse_y - region.y
        self._mouse = (sx, sy)

        if event.type == 'MOUSEMOVE':
            dx = sx - self._mouse_prev[0]
            dy = sy - self._mouse_prev[1]
            if self._drag_point and self._sel >= 0:
                self._write_point(self._sel, self._to_world(sx, sy))
            elif self._drag_handle is not None:
                i, side = self._drag_handle
                self._write_handle(i, side, self._to_world(sx, sy))
            elif self._drag_panel:
                self._panel[0] += dx
                self._panel[1] += dy
            elif self._drag_pan:
                self._pan[0] += dx
                self._pan[1] += dy
            else:
                self._hover = self._hit_geometry(sx, sy)
            self._mouse_prev = (sx, sy)
            self._area.tag_redraw()

        elif event.type == 'LEFTMOUSE':
            if event.value == 'PRESS':
                self._mouse_prev = (sx, sy)
                action = self._hit_button(sx, sy)
                if action == 'close':
                    return self._finish(context)
                elif action == 'fit':
                    self._fit()
                elif action == 'mirror':
                    self._mirror = not self._mirror
                elif action == 'cyclic':
                    spline = self._spline
                    if spline is not None:
                        spline.use_cyclic_u = not spline.use_cyclic_u
                elif self._in_rect(sx, sy, self._title_rect()):
                    self._drag_panel = True
                else:
                    hit = self._hit_geometry(sx, sy)
                    if hit is not None and hit[0] == 'pt':
                        self._sel = hit[1]
                        self._drag_point = True
                    elif hit is not None and hit[0] == 'handle':
                        self._sel = hit[1]
                        self._drag_handle = (hit[1], hit[2])
                    elif self._in_rect(sx, sy, self._canvas):
                        now = time.time()
                        if (now - self._last_click_t < 0.35
                                and math.hypot(sx - self._last_click_pos[0],
                                               sy - self._last_click_pos[1]) < 6.0):
                            seg = self._segment_at(sx, sy)
                            if seg is not None:
                                self._sel = self._insert_point(seg[0], seg[1])
                                bpy.ops.ed.undo_push(message="轮廓插入点")
                            self._last_click_t = 0.0
                        else:
                            self._sel = -1
                            self._last_click_t = now
                            self._last_click_pos = (sx, sy)
                self._area.tag_redraw()
            elif event.value == 'RELEASE':
                if self._drag_point:
                    bpy.ops.ed.undo_push(message="轮廓移动点")
                if self._drag_handle is not None:
                    bpy.ops.ed.undo_push(message="轮廓调整手柄")
                self._drag_point = False
                self._drag_handle = None
                self._drag_panel = False

        elif event.type == 'MIDDLEMOUSE':
            if event.value == 'PRESS':
                self._drag_pan = True
                self._mouse_prev = (sx, sy)
            elif event.value == 'RELEASE':
                self._drag_pan = False

        elif event.type == 'WHEELUPMOUSE' and self._in_rect(sx, sy, self._canvas):
            wx, wy = self._to_world(sx, sy)
            self._zoom *= 1.15
            self._pan[0] = sx - self._canvas[0] - wx * self._zoom
            self._pan[1] = sy - self._canvas[1] - wy * self._zoom
            self._area.tag_redraw()

        elif event.type == 'WHEELDOWNMOUSE' and self._in_rect(sx, sy, self._canvas):
            wx, wy = self._to_world(sx, sy)
            self._zoom /= 1.15
            self._pan[0] = sx - self._canvas[0] - wx * self._zoom
            self._pan[1] = sy - self._canvas[1] - wy * self._zoom
            self._area.tag_redraw()

        elif event.type == 'DEL' and event.value == 'PRESS':
            if self._sel >= 0:
                self._sel = self._delete_point(self._sel)
                if self._sel >= 0:
                    bpy.ops.ed.undo_push(message="轮廓删除点")
                self._area.tag_redraw()

        elif event.type in {'RIGHTMOUSE', 'ESC'} and event.value == 'PRESS':
            return self._finish(context)

        elif event.type == 'WINDOW_DEACTIVATE':
            return self._finish(context)

        return {'RUNNING_MODAL'}


classes = (
    CH_OT_profile_editor,
)


def register():
    for c in classes:
        bpy.utils.register_class(c)


def unregister():
    # 防御：插件注销时若编辑器还开着，回收绘制句柄
    cls = CH_OT_profile_editor
    if cls._handle is not None:
        try:
            bpy.types.SpaceView3D.draw_handler_remove(cls._handle, 'WINDOW')
        except Exception:
            pass
        cls._handle = None
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
