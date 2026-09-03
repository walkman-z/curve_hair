"""轮廓曲线数据管理与相关操作符。

轮廓库 = 独立场景 HC_轮廓库（集合 HC_轮廓曲线 + 分组子集合 + 固定相机）；
主场景通过跨场景引用使用轮廓（倒角等，已实测可用）。
轮廓编辑面板 = 分割右栏：上「相机视图」+ 下「原生大纲」（复用大纲窗口）。
"""

import bpy

# 轮廓曲线对象的自定义属性标记
PROFILE_TAG = "hc_profile"
PROFILE_COLLECTION_NAME = "HC_轮廓曲线"
PROFILE_SCENE_NAME = "HC_轮廓库"
CAMERA_NAME = "HC_轮廓相机"

# 面板区域指针（WindowManager IDProperty 键，值为指针字符串）
AREA_PTR_KEY = "hc_profile_area_ptr"
OUTLINER_PTR_KEY = "hc_outliner_area_ptr"
WIN_PTR_KEY = "hc_profile_area_win"
SPLIT_FACTOR = 0.68        # 主视图占 68%，右栏占 32%
COLUMN_SPLIT = 0.55        # 右栏：上 55% 相机视图 / 下 45% 大纲


def is_profile(obj):
    return obj is not None and obj.type == 'CURVE' and obj.get(PROFILE_TAG, False)


def usage_count(obj):
    """统计有多少曲线把该对象用作倒角轮廓。"""
    n = 0
    for c in bpy.data.curves:
        if getattr(c, "bevel_mode", None) == 'OBJECT' and c.bevel_object == obj:
            n += 1
    return n


def _profile_scene():
    """轮廓库场景（不存在则创建）。"""
    sc = bpy.data.scenes.get(PROFILE_SCENE_NAME)
    if sc is None:
        sc = bpy.data.scenes.new(PROFILE_SCENE_NAME)
    return sc


def get_profile_collection(context=None):
    """轮廓根集合 HC_轮廓曲线（保证挂在轮廓库场景下；
    若发现挂在其他场景（旧版本数据）则自动迁移）。"""
    coll = bpy.data.collections.get(PROFILE_COLLECTION_NAME)
    if coll is None:
        coll = bpy.data.collections.new(PROFILE_COLLECTION_NAME)
    ps = _profile_scene()
    if coll.name not in [c.name for c in ps.collection.children]:
        ps.collection.children.link(coll)
    if context is not None and context.scene is not None \
            and context.scene.name != PROFILE_SCENE_NAME:
        cs = context.scene.collection
        if coll.name in [c.name for c in cs.children]:
            cs.children.unlink(coll)  # 旧数据迁移：从主场景移除挂载
    return coll


def _lib_view_layer():
    """轮廓库场景的视图层（选中/激活状态所在）。"""
    return _profile_scene().view_layers[0]


def _active_profile(context=None):
    """当前轮廓 = 轮廓库场景视图层中选中的轮廓。
    在大纲/相机视图中点选即切换，与主场景的选择互不干扰。"""
    vl = _lib_view_layer()
    act = vl.objects.active
    if act is not None and is_profile(act):
        return act
    for o in vl.objects.selected:
        if is_profile(o):
            return o
    return None


# ---------- 轮廓编辑面板（右栏：相机视图 + 原生大纲；唯一标识复用） ----------

def _find_editor_area(context):
    """返回 (window, view_area, outliner_area)；失效项为 None。"""
    wm = context.window_manager
    aptr = wm.get(AREA_PTR_KEY)
    optr = wm.get(OUTLINER_PTR_KEY)
    wptr = wm.get(WIN_PTR_KEY)
    if not aptr or not wptr:
        return None, None, None
    for w in wm.windows:
        if str(w.as_pointer()) != wptr:
            continue
        view = outliner = None
        for a in w.screen.areas:
            if str(a.as_pointer()) == aptr:
                view = a
            elif optr and str(a.as_pointer()) == optr:
                outliner = a
        return w, view, outliner
    return None, None, None


def _view3d_region(area):
    for r in area.regions:
        if r.type == 'WINDOW':
            return r
    return None


def _sync_outliner(space):
    """大纲指向轮廓库场景并按类型过滤（只显示曲线）。"""
    space.scene = _profile_scene()
    space.display_mode = 'VIEW_LAYER'
    space.use_filter_object = True
    space.use_filter_object_mesh = False
    space.use_filter_object_armature = False
    space.use_filter_object_light = False
    space.use_filter_object_camera = False
    space.use_filter_object_empty = False
    space.use_filter_object_grease_pencil = False
    space.use_filter_object_others = False


def _setup_profile_column(context, win, view_area, outliner_area, prof):
    """配置右栏：相机视图（俯视正交相机透视）+ 大纲（轮廓库场景）。"""
    lib = _profile_scene()
    prof_coll = get_profile_collection(context)

    # 上：相机视图
    region = _view3d_region(view_area)
    if region is not None:
        base = {"window": win, "screen": win.screen, "area": view_area,
                "region": region, "scene": lib, "view_layer": lib.view_layers[0]}
        with context.temp_override(**base):
            space = view_area.spaces.active
            if space.type == 'VIEW_3D':
                space.scene = lib
                space.shading.type = 'SOLID'
                space.overlay.show_floor = False
                space.overlay.show_axis_x = True
                space.overlay.show_axis_y = True
                space.show_region_ui = False
                space.show_region_toolbar = False
                cam = _ensure_profile_camera(context)
                _aim_camera_at(cam, [prof])
                space.camera = cam
                space.region_3d.view_perspective = 'CAMERA'

    # 下：原生大纲（复用大纲窗口管理分组/轮廓树）
    if outliner_area is not None:
        oregion = None
        for r in outliner_area.regions:
            if r.type == 'WINDOW':
                oregion = r
                break
        with context.temp_override(window=win, screen=win.screen,
                                   area=outliner_area, region=oregion,
                                   scene=lib, view_layer=lib.view_layers[0]):
            space = outliner_area.spaces.active
            if space.type == 'OUTLINER':
                _sync_outliner(space)


def _ensure_profile_camera(context):
    cam_obj = bpy.data.objects.get(CAMERA_NAME)
    if cam_obj is None or cam_obj.type != 'CAMERA':
        cam_data = bpy.data.cameras.new(CAMERA_NAME)
        cam_data.type = 'ORTHO'
        cam_data.clip_start = 0.1
        cam_data.clip_end = 200.0
        cam_obj = bpy.data.objects.new(CAMERA_NAME, cam_data)
        cam_obj.rotation_euler = (0.0, 0.0, 0.0)       # 出生即正上方俯视
        cam_obj.lock_rotation = (True, True, True)     # 物体属性锁：禁旋转
        cam_obj.hide_render = True
        get_profile_collection(context).objects.link(cam_obj)
    return cam_obj


def _aim_camera_at(cam_obj, profs):
    """相机固定在世界原点正上方俯视（与主视图 numpad7 顶视同基准），
    正交视野从原点出发包住所有给定轮廓。"""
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


class CH_OT_profile_edit_window(bpy.types.Operator):
    bl_idname = "curve_hair.profile_edit_window"
    bl_label = "打开轮廓编辑面板"
    bl_description = ("在当前窗口分割出轮廓编辑面板：上=相机俯视图，下=原生大纲"
                      "（仅轮廓库内容，支持拖拽分组/重命名/多选）；"
                      "已打开时按当前轮廓刷新并重新取景")
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return is_profile(_active_profile(context)) and context.area is not None \
            and context.area.type == 'VIEW_3D'

    def execute(self, context):
        prof = _active_profile(context)
        wm = context.window_manager
        win, view_area, outliner_area = _find_editor_area(context)

        if win is not None and view_area is not None:
            _setup_profile_column(context, win, view_area, outliner_area, prof)
            view_area.tag_redraw()
            if outliner_area is not None:
                outliner_area.tag_redraw()
            self.report({'INFO'}, f"轮廓编辑面板已切换到「{prof.name}」")
            return {'FINISHED'}

        # 分割主视图：右侧 32% 为轮廓栏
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
        col_area = next((a for a in context.screen.areas
                         if a.type == 'VIEW_3D' and a.as_pointer() not in before), None)
        if col_area is None:
            self.report({'WARNING'}, "未找到分割出的新面板")
            return {'CANCELLED'}

        # 轮廓栏再横向分割：上 55% 相机视图 / 下 45% 大纲
        col_region = _view3d_region(col_area)
        before_col = {a.as_pointer() for a in context.screen.areas}
        with context.temp_override(area=col_area, region=col_region,
                                   window=context.window, screen=context.screen):
            try:
                bpy.ops.screen.area_split(direction='HORIZONTAL', factor=COLUMN_SPLIT)
            except RuntimeError:
                self.report({'WARNING'}, "无法分割轮廓栏")
                return {'CANCELLED'}
        new_areas = [a for a in context.screen.areas if a.as_pointer() not in before_col]
        outliner_area = next((a for a in new_areas if a.type == 'VIEW_3D'), None)
        if outliner_area is None:
            self.report({'WARNING'}, "未找到大纲区域")
            return {'CANCELLED'}
        outliner_area.type = 'OUTLINER'                # 区域类型切换为大纲

        wm[AREA_PTR_KEY] = str(col_area.as_pointer())
        wm[OUTLINER_PTR_KEY] = str(outliner_area.as_pointer())
        wm[WIN_PTR_KEY] = str(context.window.as_pointer())

        _setup_profile_column(context, context.window, col_area, outliner_area, prof)
        cur_area.tag_redraw()
        col_area.tag_redraw()
        self.report({'INFO'}, f"轮廓编辑面板已打开（编辑目标：{prof.name}）")
        return {'FINISHED'}


class CH_OT_profile_close_window(bpy.types.Operator):
    bl_idname = "curve_hair.profile_close_window"
    bl_label = "关闭轮廓编辑面板"
    bl_description = "关闭轮廓编辑面板（大纲并入相机视图，再合并回主视图）"

    @classmethod
    def poll(cls, context):
        return _find_editor_area(context)[1] is not None

    def execute(self, context):
        wm = context.window_manager
        win, view_area, outliner_area = _find_editor_area(context)
        if view_area is None:
            return {'CANCELLED'}
        main_area = None
        for other in win.screen.areas:
            if other in (view_area, outliner_area):
                continue
            if other.type == 'VIEW_3D':
                main_area = other
                break

        # 恢复相机视图区的显示设置
        region = _view3d_region(view_area)
        try:
            lib = _profile_scene()
            with context.temp_override(window=win, screen=win.screen, area=view_area,
                                       region=region, scene=lib,
                                       view_layer=lib.view_layers[0]):
                space = view_area.spaces.active
                if space.type == 'VIEW_3D':
                    space.overlay.show_floor = True
                    space.overlay.show_axis_x = True
                    space.overlay.show_axis_y = True
                    space.show_region_ui = True
                    space.show_region_toolbar = True
                    if space.region_3d.view_perspective == 'CAMERA':
                        space.region_3d.view_perspective = 'PERSP'
        except RuntimeError:
            pass

        # 第一步：大纲并入相机视图
        if outliner_area is not None:
            sx = (int(outliner_area.x + outliner_area.width / 2),
                  int(outliner_area.y + outliner_area.height / 2))
            tx = (int(view_area.x + view_area.width / 2),
                  int(view_area.y + view_area.height / 2))
            try:
                with context.temp_override(window=win, screen=win.screen):
                    bpy.ops.screen.area_join(source_xy=sx, target_xy=tx)
            except RuntimeError:
                self.report({'WARNING'}, "自动合并失败，可手动拖拽合并面板")
                return {'CANCELLED'}

        # 相机视图切回主场景
        try:
            region = _view3d_region(view_area)
            main_scene = context.scene
            with context.temp_override(window=win, screen=win.screen, area=view_area,
                                       region=region, scene=main_scene,
                                       view_layer=context.view_layer):
                space = view_area.spaces.active
                if space.type == 'VIEW_3D':
                    space.scene = main_scene
        except RuntimeError:
            pass

        # 第二步：右栏并入主视图
        if main_area is not None:
            sx = (int(view_area.x + view_area.width / 2),
                  int(view_area.y + view_area.height / 2))
            tx = (int(main_area.x + main_area.width / 2),
                  int(main_area.y + main_area.height / 2))
            try:
                with context.temp_override(window=win, screen=win.screen):
                    bpy.ops.screen.area_join(source_xy=sx, target_xy=tx)
            except RuntimeError:
                self.report({'WARNING'}, "自动合并失败，可手动拖拽合并面板")
                return {'CANCELLED'}

        wm[AREA_PTR_KEY] = ""
        wm[OUTLINER_PTR_KEY] = ""
        wm[WIN_PTR_KEY] = ""
        if context.area is not None:
            context.area.tag_redraw()
        return {'FINISHED'}


# ---------- 轮廓曲线基础操作 ----------

def _make_default_profile(name):
    """默认轮廓：扁平四边形（动漫发片截面），POLY 4 点闭合 2D 曲线。"""
    curve = bpy.data.curves.new(name, type='CURVE')
    curve.dimensions = '2D'
    curve.fill_mode = 'NONE'
    spline = curve.splines.new('POLY')
    spline.use_cyclic_u = True
    rx, ry = 0.5, 0.18
    pts = [(rx, 0.0), (0.0, ry), (-rx, 0.0), (0.0, -ry)]
    spline.points.add(len(pts) - 1)
    for p, (x, y) in zip(spline.points, pts):
        p.co = (x, y, 0.0, 1.0)
    return curve


class CH_OT_group_new(bpy.types.Operator):
    bl_idname = "curve_hair.group_new"
    bl_label = "新建分组"
    bl_description = "在 HC_轮廓曲线 集合下新建一个分组（子集合）"
    bl_options = {'REGISTER', 'UNDO'}

    name: bpy.props.StringProperty(name="分组名", default="新分组")

    def execute(self, context):
        name = self.name.strip()
        if not name:
            self.report({'WARNING'}, "分组名不能为空")
            return {'CANCELLED'}
        if bpy.data.collections.get(name):
            self.report({'WARNING'}, f"集合「{name}」已存在")
            return {'CANCELLED'}
        coll = bpy.data.collections.new(name)
        get_profile_collection(context).children.link(coll)
        bpy.ops.ed.undo_push(message=f"新建分组 {name}")
        return {'FINISHED'}


def _open_profile_panel(context):
    """创建轮廓后自动打开/刷新轮廓面板（仅限 3D 视图上下文；后台模式跳过）。"""
    if context.area is None or context.area.type != 'VIEW_3D':
        return
    try:
        bpy.ops.curve_hair.profile_edit_window()
    except Exception:
        pass


class CH_OT_profile_new(bpy.types.Operator):
    bl_idname = "curve_hair.profile_new"
    bl_label = "新建轮廓曲线"
    bl_description = "新建一条默认扁平四边形轮廓曲线（2D，POLY 4 点闭合），存入轮廓库场景"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        curve = _make_default_profile("HC_轮廓")
        obj = bpy.data.objects.new(curve.name, curve)
        obj[PROFILE_TAG] = True
        obj.hide_render = True
        get_profile_collection(context).objects.link(obj)
        _lib_view_layer().objects.active = obj
        bpy.ops.ed.undo_push(message="新建轮廓曲线")
        _open_profile_panel(context)
        return {'FINISHED'}


class CH_OT_profile_duplicate(bpy.types.Operator):
    bl_idname = "curve_hair.profile_duplicate"
    bl_label = "复制轮廓曲线"
    bl_description = "复制当前轮廓曲线（网格数据独立副本），放入同一分组"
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
        for c in src.users_collection:
            c.objects.link(obj)
        _lib_view_layer().objects.active = obj
        bpy.ops.ed.undo_push(message="复制轮廓曲线")
        _open_profile_panel(context)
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
    bl_description = "把当前轮廓设为所有选中曲线对象的倒角轮廓（跨场景引用，Object Bevel）"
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
    bl_description = "在当前场景创建一条 S 形测试路径曲线，并应用当前轮廓为其倒角"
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
    CH_OT_group_new,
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


def unregister():
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
