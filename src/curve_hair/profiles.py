"""轮廓曲线数据管理与相关操作符。"""

import bpy

# Windows 下用 ctypes 缩放轮廓编辑窗口（Blender API 的 Window 尺寸只读）
WINDOWS = __import__("sys").platform == "win32"
if WINDOWS:
    import ctypes
    import ctypes.wintypes as _wt

# 轮廓曲线对象的自定义属性标记
PROFILE_TAG = "hc_profile"
PROFILE_COLLECTION_NAME = "HC_轮廓曲线"

# 轮廓编辑窗口（在 WindowManager 上的 IDProperty 键，值为窗口指针字符串）
WIN_PTR_KEY = "hc_profile_win_ptr"
PROFILE_WIN_W, PROFILE_WIN_H = 440, 480


def is_profile(obj):
    return obj is not None and obj.type == 'CURVE' and obj.get(PROFILE_TAG, False)


def usage_count(obj):
    """统计有多少曲线把该对象用作倒角轮廓。"""
    n = 0
    for c in bpy.data.curves:
        if getattr(c, "bevel_mode", None) == 'OBJECT' and c.bevel_object == obj:
            n += 1
    return n


def get_profile_collection(context):
    coll = bpy.data.collections.get(PROFILE_COLLECTION_NAME)
    if coll is None:
        coll = bpy.data.collections.new(PROFILE_COLLECTION_NAME)
        context.scene.collection.children.link(coll)
    else:
        def _linked(c, root):
            if c == root:
                return True
            return any(_linked(ch, root) for ch in c.children)
        if not any(_linked(coll, ch) for ch in context.scene.collection.children):
            context.scene.collection.children.link(coll)
    return coll


def _active_profile(context):
    return getattr(context.scene, "hc_active_profile", None)


# ---------- 轮廓编辑窗口（唯一标识 + 复用） ----------

def _find_editor_window(wm):
    ptr = wm.get(WIN_PTR_KEY)
    if not ptr:
        return None
    for w in wm.windows:
        if str(w.as_pointer()) == ptr:
            return w
    return None


def _view3d_of(window):
    for area in window.screen.areas:
        if area.type == 'VIEW_3D':
            for region in area.regions:
                if region.type == 'WINDOW':
                    return area, region
    return None, None


def _win32_move_resize(hwnd, w, h):
    """把窗口缩到小窗尺寸并放到工作区右上角。"""
    user32 = ctypes.windll.user32
    class RECT(ctypes.Structure):
        _fields_ = [("left", ctypes.c_long), ("top", ctypes.c_long),
                    ("right", ctypes.c_long), ("bottom", ctypes.c_long)]
    rect = RECT()
    # SPI_GETWORKAREA = 0x0030（任务栏以外的工作区）
    user32.SystemParametersInfoW(0x0030, 0, ctypes.byref(rect), 0)
    x = max(rect.right - w - 16, rect.left)
    y = rect.top + 40
    user32.SetWindowPos(hwnd, 0, x, y, w, h, 0x0004)  # SWP_NOZORDER


def _enum_process_hwnds():
    user32 = ctypes.windll.user32
    pid = ctypes.windll.kernel32.GetCurrentProcessId()
    found = set()
    CBPROTO = ctypes.WINFUNCTYPE(_wt.BOOL, _wt.HWND, _wt.LPARAM)

    def _cb(hwnd, lparam):
        if user32.IsWindowVisible(hwnd):
            wpid = _wt.DWORD()
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(wpid))
            if wpid.value == pid:
                found.add(hwnd)
        return True

    cb = CBPROTO(_cb)
    user32.EnumWindows(cb, 0)
    return found


def _setup_profile_window_content(context, win, prof):
    """把窗口内容设置为：顶视正交 + 局部视图仅显示 prof + 编辑模式。"""
    area, region = _view3d_of(win)
    if area is None:
        return
    override = {"window": win, "screen": win.screen, "area": area,
                "region": region, "scene": context.scene,
                "view_layer": context.view_layer,
                "object": prof, "active_object": prof,
                "edit_object": prof.data,
                "selected_objects": [prof], "selected_editable_objects": [prof]}
    with context.temp_override(**override):
        space = area.spaces.active
        # 已在局部视图则先退出（换轮廓或重建隔离）
        try:
            if getattr(space, "local_view", None) is not None:
                bpy.ops.object.mode_set(mode='OBJECT')
                bpy.ops.view3d.localview()
        except RuntimeError:
            pass
        bpy.ops.object.mode_set(mode='OBJECT')
        bpy.ops.object.select_all(action='DESELECT')
        prof.select_set(True)
        context.view_layer.objects.active = prof
        bpy.ops.view3d.localview()                    # 只显示这条轮廓
        bpy.ops.object.mode_set(mode='EDIT')
        try:
            bpy.ops.curve.select_all(action='SELECT')
        except RuntimeError:
            pass
        bpy.ops.view3d.view_axis(type='TOP')          # 正对轮廓 XY 平面
        bpy.ops.view3d.view_selected()                # 聚焦取景
        if space.type == 'VIEW_3D':
            space.shading.type = 'SOLID'
            space.overlay.show_floor = False
            space.overlay.show_axis_x = False
            space.overlay.show_axis_y = False
            space.show_region_ui = False              # 收起侧栏/工具栏，画布最大化
            space.show_region_toolbar = False


class CH_OT_profile_edit_window(bpy.types.Operator):
    bl_idname = "curve_hair.profile_edit_window"
    bl_label = "打开轮廓编辑窗口"
    bl_description = ("打开小轮廓编辑窗口（顶视正交、只显示当前轮廓、原生编辑工具）；"
                      "已打开时切换到当前选中的轮廓并重新聚焦")
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return is_profile(_active_profile(context))

    def execute(self, context):
        prof = _active_profile(context)
        wm = context.window_manager
        win = _find_editor_window(wm)

        if win is not None:
            # 复用既有窗口：换内容 + 重新聚焦
            _setup_profile_window_content(context, win, prof)
            win.screen.tag_redraw()
            self.report({'INFO'}, f"轮廓编辑窗口已切换到「{prof.name}」")
            return {'FINISHED'}

        # 新建窗口
        before_ptrs = {w.as_pointer() for w in wm.windows}
        hwnds_before = _enum_process_hwnds() if WINDOWS else None
        try:
            bpy.ops.wm.window_new_main()
        except RuntimeError:
            self.report({'WARNING'}, "无法创建新窗口")
            return {'CANCELLED'}
        new_wins = [w for w in wm.windows if w.as_pointer() not in before_ptrs]
        if not new_wins:
            self.report({'WARNING'}, "未找到新建的窗口")
            return {'CANCELLED'}
        win = new_wins[0]
        wm[WIN_PTR_KEY] = str(win.as_pointer())

        # Windows：把窗口缩成小窗（Blender API 尺寸只读，只能借道 Win32）
        if WINDOWS and hwnds_before is not None:
            try:
                new_hwnds = _enum_process_hwnds() - hwnds_before
                if len(new_hwnds) == 1:
                    _win32_move_resize(new_hwnds.pop(), PROFILE_WIN_W, PROFILE_WIN_H)
            except Exception as e:
                self.report({'INFO'}, f"窗口已打开（尺寸调整失败: {e}）")

        _setup_profile_window_content(context, win, prof)
        self.report({'INFO'}, f"轮廓编辑窗口已打开：「{prof.name}」")
        return {'FINISHED'}


class CH_OT_profile_close_window(bpy.types.Operator):
    bl_idname = "curve_hair.profile_close_window"
    bl_label = "关闭轮廓编辑窗口"
    bl_description = "关闭轮廓编辑小窗口"

    @classmethod
    def poll(cls, context):
        return _find_editor_window(context.window_manager) is not None

    def execute(self, context):
        wm = context.window_manager
        win = _find_editor_window(wm)
        if win is None:
            return {'CANCELLED'}
        with context.temp_override(window=win, screen=win.screen):
            bpy.ops.wm.window_close()
        wm[WIN_PTR_KEY] = ""
        return {'FINISHED'}


# ---------- 轮廓曲线基础操作 ----------

def _make_default_profile(name):
    """默认轮廓：扁平椭圆（动漫发片截面），贝塞尔 4 点闭合 2D 曲线。"""
    curve = bpy.data.curves.new(name, type='CURVE')
    curve.dimensions = '2D'
    curve.fill_mode = 'NONE'
    curve.resolution_u = 12
    spline = curve.splines.new('BEZIER')
    spline.use_cyclic_u = True
    rx, ry = 0.5, 0.18
    pts = [(rx, 0.0), (0.0, ry), (-rx, 0.0), (0.0, -ry)]
    spline.bezier_points.add(len(pts) - 1)
    for bp, (x, y) in zip(spline.bezier_points, pts):
        bp.co = (x, y, 0.0)
        bp.handle_left_type = 'AUTO'
        bp.handle_right_type = 'AUTO'
    return curve


class CH_OT_profile_new(bpy.types.Operator):
    bl_idname = "curve_hair.profile_new"
    bl_label = "新建轮廓曲线"
    bl_description = "新建一条默认扁平椭圆轮廓曲线（2D，XY 平面）"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        curve = _make_default_profile("HC_轮廓")
        obj = bpy.data.objects.new(curve.name, curve)
        obj[PROFILE_TAG] = True
        obj.hide_render = True
        get_profile_collection(context).objects.link(obj)
        context.scene.hc_active_profile = obj
        try:
            context.scene.hc_profile_index = list(bpy.data.objects).index(obj)
        except ValueError:
            pass
        bpy.ops.ed.undo_push(message="新建轮廓曲线")
        return {'FINISHED'}


class CH_OT_profile_duplicate(bpy.types.Operator):
    bl_idname = "curve_hair.profile_duplicate"
    bl_label = "复制轮廓曲线"
    bl_description = "复制当前轮廓曲线（网格数据独立副本）"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return is_profile(_active_profile(context))

    def execute(self, context):
        src = _active_profile(context)
        new_curve = src.data.copy()
        obj = bpy.data.objects.new(new_curve.name, new_curve)
        obj[PROFILE_TAG] = True
        obj.hide_render = True
        get_profile_collection(context).objects.link(obj)
        context.scene.hc_active_profile = obj
        bpy.ops.ed.undo_push(message="复制轮廓曲线")
        return {'FINISHED'}


class CH_OT_profile_delete(bpy.types.Operator):
    bl_idname = "curve_hair.profile_delete"
    bl_label = "删除轮廓曲线"
    bl_description = "删除当前轮廓曲线对象及其数据（引用它的曲线将失去倒角轮廓）"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return is_profile(_active_profile(context))

    def execute(self, context):
        obj = _active_profile(context)
        name = obj.name
        bpy.data.objects.remove(obj, do_unlink=True)
        context.scene.hc_active_profile = None
        bpy.ops.ed.undo_push(message=f"删除轮廓曲线 {name}")
        return {'FINISHED'}


class CH_OT_profile_toggle_cyclic(bpy.types.Operator):
    bl_idname = "curve_hair.profile_toggle_cyclic"
    bl_label = "闭合/开放"
    bl_description = "切换轮廓曲线的闭合状态"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return is_profile(_active_profile(context))

    def execute(self, context):
        obj = _active_profile(context)
        for spline in obj.data.splines:
            spline.use_cyclic_u = not spline.use_cyclic_u
        bpy.ops.ed.undo_push(message="切换轮廓闭合")
        return {'FINISHED'}


class CH_OT_profile_apply_bevel(bpy.types.Operator):
    bl_idname = "curve_hair.profile_apply_bevel"
    bl_label = "应用到选中曲线的倒角"
    bl_description = "把当前轮廓设为所有选中曲线对象的倒角轮廓（Object Bevel）"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        if not is_profile(_active_profile(context)):
            return False
        return any(o.type == 'CURVE' for o in context.selected_objects)

    def execute(self, context):
        prof = _active_profile(context)
        count = 0
        for obj in context.selected_objects:
            if obj.type != 'CURVE' or obj.data == prof.data:
                continue
            c = obj.data
            c.dimensions = '3D'
            c.fill_mode = 'FULL'
            c.bevel_mode = 'OBJECT'
            c.bevel_object = prof
            count += 1
        self.report({'INFO'}, f"已将轮廓应用到 {count} 条曲线")
        bpy.ops.ed.undo_push(message="应用倒角轮廓")
        return {'FINISHED'}


class CH_OT_demo_setup(bpy.types.Operator):
    bl_idname = "curve_hair.demo_setup"
    bl_label = "创建测试路径"
    bl_description = "创建一条 S 形测试路径曲线，并应用当前轮廓为其倒角（用于验证编辑效果）"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return is_profile(_active_profile(context))

    def execute(self, context):
        prof = _active_profile(context)
        curve = bpy.data.curves.new("测试路径", type='CURVE')
        curve.dimensions = '3D'
        curve.resolution_u = 16
        spline = curve.splines.new('BEZIER')
        spline.bezier_points.add(3)
        coords = [(0.0, 0.0, 0.0), (1.2, 0.9, 0.7), (2.4, -0.6, 1.4), (3.6, 0.5, 2.0)]
        for bp, co in zip(spline.bezier_points, coords):
            bp.co = co
            bp.handle_left_type = 'AUTO'
            bp.handle_right_type = 'AUTO'
        obj = bpy.data.objects.new(curve.name, curve)
        context.scene.collection.objects.link(obj)
        curve.bevel_mode = 'OBJECT'
        curve.bevel_object = prof
        for o in context.selected_objects:
            o.select_set(False)
        obj.select_set(True)
        context.view_layer.objects.active = obj
        bpy.ops.ed.undo_push(message="创建测试路径")
        return {'FINISHED'}


classes = (
    CH_OT_profile_new,
    CH_OT_profile_duplicate,
    CH_OT_profile_delete,
    CH_OT_profile_toggle_cyclic,
    CH_OT_profile_apply_bevel,
    CH_OT_demo_setup,
    CH_OT_profile_edit_window,
    CH_OT_profile_close_window,
)


def register():
    for c in classes:
        bpy.utils.register_class(c)
    bpy.types.Scene.hc_active_profile = bpy.props.PointerProperty(
        type=bpy.types.Object,
        poll=lambda self, obj: is_profile(obj),
        name="活动轮廓",
    )
    bpy.types.Scene.hc_profile_index = bpy.props.IntProperty(default=-1)


def unregister():
    del bpy.types.Scene.hc_profile_index
    del bpy.types.Scene.hc_active_profile
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
