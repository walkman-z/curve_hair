"""轮廓专属功能：轮廓编辑面板（分割相机视图）、倒角应用、测试路径等。

通用管理（列表/选择/分组/增删复制）见 items.py；面板入口见 panel.py。
"""

import bpy

from .items import active_item, is_item

# 常量（与 items.TYPE_SPECS 一致，保留供本模块直接引用）
PROFILE_TAG = "hc_profile"
PROFILE_COLLECTION_NAME = "HC_轮廓曲线"
CAMERA_NAME = "HC_轮廓相机"

AREA_PTR_KEY = "hc_profile_area_ptr"
WIN_PTR_KEY = "hc_profile_area_win"
SPLIT_FACTOR = 0.68


def is_profile(obj):
    return is_item(obj, "profile")


def usage_count(obj):
    """统计有多少曲线把该对象用作倒角轮廓。"""
    n = 0
    for c in bpy.data.curves:
        if getattr(c, "bevel_mode", None) == 'OBJECT' and c.bevel_object == obj:
            n += 1
    return n


def get_profile_collection(context):
    root = bpy.data.collections.get(PROFILE_COLLECTION_NAME)
    if root is None:
        root = bpy.data.collections.new(PROFILE_COLLECTION_NAME)
        context.scene.collection.children.link(root)
    return root


def _active_profile(context):
    return active_item(context, "profile")


def _find_editor_area(context):
    """返回 (window, area)；指针失效返回 (None, None)。"""
    wm = context.window_manager
    aptr = wm.get(AREA_PTR_KEY)
    wptr = wm.get(WIN_PTR_KEY)
    if not aptr or not wptr:
        return None, None
    for w in wm.windows:
        if str(w.as_pointer()) != wptr:
            continue
        for a in w.screen.areas:
            if a.type == 'VIEW_3D' and str(a.as_pointer()) == aptr:
                return w, a
    return None, None


def _view3d_region(area):
    for r in area.regions:
        if r.type == 'WINDOW':
            return r
    return None


def _panel_keep_names(context):
    """轮廓编辑面板应显示的轮廓：场景选中 + 当前编辑目标（保底）。"""
    keep = {o.name for o in bpy.data.objects if is_profile(o) and o.select_get()}
    prof = _active_profile(context)
    if prof is not None:
        keep.add(prof.name)
    return keep


def _sync_local_view_membership(space, keep):
    """把面板局部视图成员同步为 keep 集合内的轮廓（5.2 local_view_set API）。"""
    if space is None or space.type != 'VIEW_3D' or space.local_view is None:
        return
    for obj in bpy.context.view_layer.objects:
        want = is_profile(obj) and obj.name in keep
        try:
            if bool(obj.local_view_get(space)) != want:
                obj.local_view_set(space, want)
        except RuntimeError:
            pass


def _ensure_profile_camera(context):
    cam_obj = bpy.data.objects.get(CAMERA_NAME)
    if cam_obj is None or cam_obj.type != 'CAMERA':
        cam_data = bpy.data.cameras.new(CAMERA_NAME)
        cam_data.type = 'ORTHO'
        cam_data.clip_start = 0.1
        cam_data.clip_end = 200.0
        cam_obj = bpy.data.objects.new(CAMERA_NAME, cam_data)
        cam_obj.rotation_euler = (0.0, 0.0, 0.0)
        cam_obj.lock_rotation = (True, True, True)
        cam_obj.hide_render = True
        cam_obj.hide_viewport = True
        get_profile_collection(context).objects.link(cam_obj)
    return cam_obj


def _aim_camera_at(cam_obj, profs):
    """相机固定在世界原点正上方俯视，正交视野从原点出发包住给定轮廓。"""
    radius = 0.5
    for prof in profs:
        spline = prof.data.splines[0] if prof.data.splines else None
        if spline is None:
            continue
        if spline.type == 'BEZIER':
            pts = [(bp.co.x, bp.co.y) for bp in spline.bezier_points]
        else:
            pts = [(p.co.x, p.co.y) for p in spline.points]
        for x, y in pts:
            radius = max(radius, abs(x), abs(y))
    cam_obj.location = (0.0, 0.0, 10.0)
    cam_obj.rotation_euler = (0.0, 0.0, 0.0)
    cam_obj.data.ortho_scale = radius * 2.0 * 1.2


def _setup_profile_area_content(context, win, area, prof):
    """把分割出的 3D 面板设置为：局部视图仅含选中轮廓 + 固定相机俯视 + 编辑模式。"""
    region = _view3d_region(area)
    if region is None:
        return
    keep = _panel_keep_names(context)
    keep_objs = [bpy.data.objects.get(n) for n in sorted(keep)]
    keep_objs = [o for o in keep_objs if o is not None]
    with context.temp_override(window=win, screen=win.screen, area=area,
                               region=region, scene=context.scene,
                               view_layer=context.view_layer):
        space = area.spaces.active
        try:
            bpy.ops.object.mode_set(mode='OBJECT')
        except RuntimeError:
            pass
        bpy.ops.object.select_all(action='DESELECT')
        for o in keep_objs:
            try:
                o.select_set(True)
            except RuntimeError:
                pass
        context.view_layer.objects.active = prof
        if getattr(space, "local_view", None) is None:
            bpy.ops.view3d.localview()

        if space.type == 'VIEW_3D':
            space.shading.type = 'SOLID'
            space.overlay.show_floor = False
            space.overlay.show_axis_x = True
            space.overlay.show_axis_y = True
            space.show_region_ui = False
            space.show_region_toolbar = False
            _sync_local_view_membership(space, keep)
            cam = _ensure_profile_camera(context)
            space.camera = cam
            space.region_3d.view_perspective = 'CAMERA'
            _aim_camera_at(cam, keep_objs or [prof])
            # v0.24：帧编辑器接管面板交互。timer 延后一帧调起——分割当帧 region 尚未
            # 布局（width=0），等 Blender 完成首个绘制后事件坐标/帧布局才正确。
            # 回调里必须用 bpy.context 重取：本函数的 context 在 operator 结束后失效，
            # 闭包捕获它会导致调起静默失败（面板呈现原生 OBJECT 模式，即"旧面板"）。
            area_ptr = str(area.as_pointer())
            win_ptr = str(win.as_pointer())

            def _start_frame_edit():
                bpy.app.timers.unregister(_start_frame_edit)
                ctx = bpy.context                      # 重取（旧 context 已失效）
                _wm = ctx.window_manager
                if _wm.get(AREA_PTR_KEY) != area_ptr or _wm.get(WIN_PTR_KEY) != win_ptr:
                    return None                     # 面板已关/刷新：放弃
                w2 = next((w for w in _wm.windows if str(w.as_pointer()) == win_ptr), None)
                a2 = next((a for a in (w2.screen.areas if w2 else [])
                           if str(a.as_pointer()) == area_ptr), None)
                if w2 is None or a2 is None:
                    return None
                reg2 = _view3d_region(a2)
                if reg2 is None:
                    return None
                try:
                    with ctx.temp_override(window=w2, area=a2, region=reg2,
                                           scene=ctx.scene, view_layer=ctx.view_layer):
                        bpy.ops.curve_hair.profile_frame_edit('INVOKE_DEFAULT')
                except RuntimeError:
                    pass
                return None
            if not bpy.app.timers.is_registered(_start_frame_edit):
                bpy.app.timers.register(_start_frame_edit, first_interval=0.0)


class CH_OT_profile_edit_window(bpy.types.Operator):
    bl_idname = "curve_hair.profile_edit_window"
    bl_label = "打开轮廓编辑面板"
    bl_description = ("在当前窗口分割出一个轮廓编辑面板（固定相机俯视、只显示选中轮廓、"
                      "可平移缩放不可旋转）；已打开时按当前选择刷新并重新取景")
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return is_profile(_active_profile(context)) and context.area is not None \
            and context.area.type == 'VIEW_3D'

    def execute(self, context):
        prof = _active_profile(context)
        wm = context.window_manager
        win, area = _find_editor_area(context)

        if win is not None and area is not None:
            _setup_profile_area_content(context, win, area, prof)
            area.tag_redraw()
            self.report({'INFO'}, "轮廓编辑面板已刷新")
            return {'FINISHED'}

        cur_area = context.area
        region = _view3d_region(cur_area)
        before = {a.as_pointer() for a in context.screen.areas}
        with context.temp_override(area=cur_area, region=region,
                                   window=context.window, screen=context.screen):
            try:
                bpy.ops.screen.area_split(direction='VERTICAL', factor=SPLIT_FACTOR)
            except RuntimeError:
                self.report({'WARNING'}, "无法分割视图区域")
                return {'CANCELLED'}
        new_areas = [a for a in context.screen.areas
                     if a.type == 'VIEW_3D' and a.as_pointer() not in before]
        if not new_areas:
            self.report({'WARNING'}, "未找到分割出的新面板")
            return {'CANCELLED'}
        area = new_areas[0]
        wm[AREA_PTR_KEY] = str(area.as_pointer())
        wm[WIN_PTR_KEY] = str(context.window.as_pointer())

        _setup_profile_area_content(context, context.window, area, prof)
        cur_area.tag_redraw()
        area.tag_redraw()
        self.report({'INFO'}, f"轮廓编辑面板已打开（编辑目标：{prof.name}）")
        return {'FINISHED'}


class CH_OT_profile_close_window(bpy.types.Operator):
    bl_idname = "curve_hair.profile_close_window"
    bl_label = "关闭轮廓编辑面板"
    bl_description = "关闭轮廓编辑面板（合并回相邻视图）"

    @classmethod
    def poll(cls, context):
        return _find_editor_area(context)[1] is not None

    def execute(self, context):
        win, area = _find_editor_area(context)
        if area is None:
            return {'CANCELLED'}
        wm = context.window_manager
        region = _view3d_region(area)

        try:
            with context.temp_override(window=win, screen=win.screen, area=area,
                                       region=region, scene=context.scene,
                                       view_layer=context.view_layer):
                space = area.spaces.active
                if space.type == 'VIEW_3D':
                    space.overlay.show_floor = True
                    space.overlay.show_axis_x = True
                    space.overlay.show_axis_y = True
                    space.show_region_ui = True
                    space.show_region_toolbar = True
                    if space.local_view is not None:
                        bpy.ops.object.mode_set(mode='OBJECT')
                        bpy.ops.object.select_all(action='DESELECT')
                        bpy.ops.view3d.localview()
                    else:
                        bpy.ops.object.mode_set(mode='OBJECT')
                    if space.region_3d.view_perspective == 'CAMERA':
                        space.region_3d.view_perspective = 'PERSP'
        except RuntimeError:
            pass

        target = None
        for other in win.screen.areas:
            if other == area:
                continue
            if (abs((other.x + other.width) - area.x) <= 2
                    and other.y < area.y + area.height
                    and other.y + other.height > area.y):
                target = other
                break
        source_xy = (int(area.x + area.width / 2), int(area.y + area.height / 2))
        if target is not None:
            target_xy = (int(target.x + target.width / 2),
                         int(target.y + target.height / 2))
        else:
            target_xy = (max(area.x - 8, 0), int(area.y + area.height / 2))

        ok = False
        try:
            with context.temp_override(window=win, screen=win.screen):
                bpy.ops.screen.area_join(source_xy=source_xy, target_xy=target_xy)
            ok = True
        except RuntimeError:
            pass
        wm[AREA_PTR_KEY] = ""
        wm[WIN_PTR_KEY] = ""
        if context.area is not None:
            context.area.tag_redraw()
        if not ok:
            self.report({'WARNING'}, "自动合并失败，可手动拖拽合并面板")
            return {'CANCELLED'}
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


class CH_OT_haircurve_apply_bevel(bpy.types.Operator):
    bl_idname = "curve_hair.haircurve_apply_bevel"
    bl_label = "应用轮廓倒角"
    bl_description = "把轮廓面板当前轮廓设为选中的发型曲线的倒角轮廓"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        prof = active_item(context, "profile")
        if not is_profile(prof):
            return False
        return any(is_item(o, "haircurve") and o.select_get()
                   for o in bpy.data.objects)

    def execute(self, context):
        prof = _active_profile(context)
        count = 0
        for obj in bpy.data.objects:
            if not (is_item(obj, "haircurve") and obj.select_get()):
                continue
            c = obj.data
            c.dimensions = '3D'
            c.fill_mode = 'FULL'
            c.bevel_mode = 'OBJECT'
            c.bevel_object = prof
            count += 1
        self.report({'INFO'}, f"已将轮廓应用到 {count} 条发型曲线")
        bpy.ops.ed.undo_push(message="发型曲线应用倒角")
        return {'FINISHED'}


class CH_OT_demo_setup(bpy.types.Operator):
    bl_idname = "curve_hair.demo_setup"
    bl_label = "创建测试路径"
    bl_description = "创建一条 S 形测试路径曲线，并应用当前轮廓为其倒角"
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
    CH_OT_profile_edit_window,
    CH_OT_profile_close_window,
    CH_OT_profile_toggle_cyclic,
    CH_OT_profile_apply_bevel,
    CH_OT_haircurve_apply_bevel,
    CH_OT_demo_setup,
)


def register():
    for c in classes:
        bpy.utils.register_class(c)


def unregister():
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
