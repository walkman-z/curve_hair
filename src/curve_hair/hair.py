"""发型（M 类）专属功能：三种创建方式、轮廓指定、转为网格、聚焦面板。

三种发型（运行时按数据判定，无存储类型标记——无插件依赖）：
  mesh 纯网格（网格编辑生成）
  tube 曲线 + 倒角轮廓（曲线转化为管型；轮廓可换）
  gn   曲线 + 几何节点修改器（预设节点组来自内置 GN_presets.blend，
       节点组为 Stylized Hair Pro 的 .SHP_main 依赖闭包，MIT 许可随附）
tube / gn 可经「转为网格」应用修改器变为 mesh。
"""

import os

import bpy

from .items import (
    active_item,
    active_group,
    get_root,
    is_item,
    root_children_names,
    sync_mirror,
    _set_active_index,
)

HAIR_TAG = "hc_hair"
CAMERA_NAME = "HC_发型相机"
GN_ASSET = os.path.join(os.path.dirname(__file__), "assets", "GN_presets.blend")
GN_MAIN = ".SHP_main"

AREA_PTR_KEY = "hc_hair_area_ptr"
WIN_PTR_KEY = "hc_hair_area_win"
SPLIT_FACTOR = 0.68


def is_hair(obj):
    return is_item(obj, "hair")


def hair_method(obj):
    """发型创建方式（按数据判定）：mesh / tube / gn / None。"""
    if not is_hair(obj):
        return None
    if obj.type == 'MESH':
        return "mesh"
    if obj.type == 'CURVE':
        if any(m.type == 'NODES' for m in obj.modifiers):
            return "gn"
        if obj.data.bevel_mode == 'OBJECT' and obj.data.bevel_object is not None:
            return "tube"
    return None


def _make_straight_nurbs(name):
    curve = bpy.data.curves.new(name, type='CURVE')
    curve.dimensions = '3D'
    spline = curve.splines.new('NURBS')
    spline.points.add(1)
    spline.points[0].co = (0.0, 0.0, 0.0, 1.0)
    spline.points[1].co = (0.0, -1.0, 0.0, 1.0)
    spline.use_endpoint_u = True
    spline.order_u = 2
    return curve


def _make_strip_mesh(name):
    length, width, segs = 1.0, 0.36, 6
    verts, faces = [], []
    for i in range(segs + 1):
        y = -length * i / segs
        verts.append((-width / 2.0, y, 0.0))
        verts.append((width / 2.0, y, 0.0))
    for i in range(segs):
        a, b = i * 2, i * 2 + 1
        faces.append((a, b, b + 2, a + 2))
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata(verts, [], faces)
    mesh.update()
    return mesh


def _link_hair(context, obj):
    g = active_group(context, "hair")
    if g not in ('ALL', 'NONE') and g in root_children_names("hair"):
        target = bpy.data.collections.get(g)
    else:
        target = get_root(context, "hair")
    target.objects.link(obj)
    sync_mirror(context.scene, "hair")
    _set_active_index(context.scene, "hair", obj.name)
    try:
        if not bpy.app.background:
            obj.select_set(True)
            context.view_layer.objects.active = obj
    except RuntimeError:
        pass


class CH_OT_hair_new(bpy.types.Operator):
    bl_idname = "curve_hair.hair_new"
    bl_label = "新建发型"
    bl_description = ("网格：原点→-Y 直发片；管型：NURBS 直线 + 当前轮廓倒角；"
                      "几何节点：NURBS 直线 + 内置 SHP 节点组修改器")
    bl_options = {'REGISTER', 'UNDO'}

    method: bpy.props.StringProperty()  # mesh / tube / gn

    def execute(self, context):
        if self.method == "mesh":
            mesh = _make_strip_mesh("HC_发型")
            obj = bpy.data.objects.new("HC_发型", mesh)
            obj[HAIR_TAG] = True
            _link_hair(context, obj)
            bpy.ops.ed.undo_push(message="新建发型(网格)")
            return {'FINISHED'}

        if self.method == "tube":
            prof = active_item(context, "profile")
            if prof is None or prof.type != 'CURVE':
                self.report({'WARNING'}, "请先在轮廓面板选中一条轮廓曲线")
                return {'CANCELLED'}
            curve = _make_straight_nurbs("HC_发型")
            curve.bevel_mode = 'OBJECT'
            curve.bevel_object = prof
            curve.fill_mode = 'FULL'
            obj = bpy.data.objects.new("HC_发型", curve)
            obj[HAIR_TAG] = True
            _link_hair(context, obj)
            bpy.ops.ed.undo_push(message="新建发型(管型)")
            return {'FINISHED'}

        if self.method == "gn":
            ng = bpy.data.node_groups.get(GN_MAIN)
            if ng is None:
                if not os.path.isfile(GN_ASSET):
                    self.report({'WARNING'}, "未找到内置几何节点资产")
                    return {'CANCELLED'}
                directory = os.path.join(GN_ASSET, "NodeTree")
                bpy.ops.wm.append(directory=directory, filename=GN_MAIN, link=False)
                ng = bpy.data.node_groups.get(GN_MAIN)
            if ng is None:
                self.report({'WARNING'}, "几何节点组导入失败")
                return {'CANCELLED'}
            curve = _make_straight_nurbs("HC_发型")
            obj = bpy.data.objects.new("HC_发型", curve)
            obj[HAIR_TAG] = True
            mod = obj.modifiers.new(name="SHP", type='NODES')
            mod.node_group = ng
            _link_hair(context, obj)
            bpy.ops.ed.undo_push(message="新建发型(几何节点)")
            return {'FINISHED'}

        return {'CANCELLED'}


class CH_OT_hair_set_profile(bpy.types.Operator):
    bl_idname = "curve_hair.hair_set_profile"
    bl_label = "指定轮廓"
    bl_description = "把选中的全部管型发型的倒角轮廓换为该轮廓"

    name: bpy.props.StringProperty()

    def execute(self, context):
        prof = bpy.data.objects.get(self.name)
        if prof is None:
            return {'CANCELLED'}
        count = 0
        for obj in bpy.data.objects:
            if is_hair(obj) and hair_method(obj) == "tube" and obj.select_get():
                obj.data.bevel_object = prof
                count += 1
        self.report({'INFO'}, f"已为 {count} 个管型发型更换轮廓")
        bpy.ops.ed.undo_push(message="发型更换轮廓")
        return {'FINISHED'}


class CH_OT_hair_convert_mesh(bpy.types.Operator):
    bl_idname = "curve_hair.hair_convert_mesh"
    bl_label = "转为网格"
    bl_description = "应用修改器，把当前管型/几何节点发型转化为纯网格发型"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        obj = active_item(context, "hair")
        return is_hair(obj) and hair_method(obj) in ("tube", "gn")

    def execute(self, context):
        obj = active_item(context, "hair")
        try:
            with context.temp_override(object=obj, active_object=obj,
                                       selected_objects=[obj]):
                bpy.ops.object.convert(target='MESH')
        except RuntimeError as e:
            self.report({'WARNING'}, f"转换失败: {e}")
            return {'CANCELLED'}
        bpy.ops.ed.undo_push(message="发型转为网格")
        return {'FINISHED'}


# ---------- 发型聚焦面板（管型发型曲线编辑；可与轮廓面板同时打开） ----------

def _find_hair_area(context):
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


def _keep_names(context):
    keep = {o.name for o in bpy.data.objects if is_hair(o) and o.select_get()}
    obj = active_item(context, "hair")
    if obj is not None:
        keep.add(obj.name)
    return keep


def sync_hair_panel(context):
    """面板打开时同步局部视图成员（由 depsgraph 事件调用）。"""
    win, area = _find_hair_area(context)
    if area is None:
        return
    space = area.spaces.active
    if space is None or space.type != 'VIEW_3D' or space.local_view is None:
        return
    keep = _keep_names(context)
    for obj in context.view_layer.objects:
        want = is_hair(obj) and obj.name in keep
        try:
            if bool(obj.local_view_get(space)) != want:
                obj.local_view_set(space, want)
        except RuntimeError:
            pass


def _ensure_camera(context):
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
        get_root(context, "hair").objects.link(cam_obj)
    return cam_obj


def _aim_camera(cam_obj, objs):
    radius = 0.5
    for obj in objs:
        for pt in obj.bound_box:
            radius = max(radius, abs(pt[0]), abs(pt[1]))
    cam_obj.location = (0.0, 0.0, 10.0)
    cam_obj.rotation_euler = (0.0, 0.0, 0.0)
    cam_obj.data.ortho_scale = radius * 2.0 * 1.4


def _setup_area(context, win, area, prof):
    region = _view3d_region(area)
    if region is None:
        return
    keep = _keep_names(context)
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
        bpy.ops.object.mode_set(mode='EDIT')
        try:
            with context.temp_override(object=prof, active_object=prof,
                                       edit_object=prof.data,
                                       selected_objects=[prof],
                                       selected_editable_objects=[prof]):
                bpy.ops.curve.select_all(action='SELECT')
        except RuntimeError:
            pass
        if space.type == 'VIEW_3D':
            space.shading.type = 'SOLID'
            space.overlay.show_floor = False
            space.overlay.show_axis_x = True
            space.overlay.show_axis_y = True
            space.show_region_ui = False
            space.show_region_toolbar = False
            sync_hair_panel(context)
            cam = _ensure_camera(context)
            space.camera = cam
            space.region_3d.view_perspective = 'CAMERA'
            _aim_camera(cam, keep_objs or [prof])


class CH_OT_hair_focus_panel(bpy.types.Operator):
    bl_idname = "curve_hair.hair_focus_panel"
    bl_label = "打开发型聚焦面板"
    bl_description = ("在当前窗口分割发型聚焦面板（固定相机俯视、只显示选中发型、"
                      "编辑管型曲线）；可与轮廓聚焦面板同时打开")
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        obj = active_item(context, "hair")
        return is_hair(obj) and hair_method(obj) == "tube" \
            and context.area is not None and context.area.type == 'VIEW_3D'

    def execute(self, context):
        prof = active_item(context, "hair")
        wm = context.window_manager
        win, area = _find_hair_area(context)
        if win is not None and area is not None:
            _setup_area(context, win, area, prof)
            area.tag_redraw()
            self.report({'INFO'}, "发型聚焦面板已刷新")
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
        _setup_area(context, context.window, area, prof)
        cur_area.tag_redraw()
        area.tag_redraw()
        self.report({'INFO'}, f"发型聚焦面板已打开（{prof.name}）")
        return {'FINISHED'}


class CH_OT_hair_focus_close(bpy.types.Operator):
    bl_idname = "curve_hair.hair_focus_close"
    bl_label = "关闭发型聚焦面板"
    bl_description = "关闭发型聚焦面板（合并回相邻视图）"

    @classmethod
    def poll(cls, context):
        return _find_hair_area(context)[1] is not None

    def execute(self, context):
        win, area = _find_hair_area(context)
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


classes = (
    CH_OT_hair_new,
    CH_OT_hair_set_profile,
    CH_OT_hair_convert_mesh,
    CH_OT_hair_focus_panel,
    CH_OT_hair_focus_close,
)


def register():
    for c in classes:
        bpy.utils.register_class(c)


def unregister():
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
