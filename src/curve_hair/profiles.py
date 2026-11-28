"""轮廓专属功能：帧编辑器入口、闭合切换、倒角应用、测试路径等。

v0.24.6：轮廓编辑改为在当前 3D 视口就地 modal（profile_frame），不再分割面板、
不再建相机/局部视图——分割出的新面板收不到 modal 鼠标事件（Blender 的事件路由
只在调用算子的那个 area 内）。

通用管理（列表/选择/分组/增删复制）见 items.py；面板入口见 panel.py。
"""

import bpy

from .items import active_item, is_item

# 常量（与 items.TYPE_SPECS 一致，保留供本模块直接引用）
PROFILE_TAG = "hc_profile"
PROFILE_COLLECTION_NAME = "HC_轮廓曲线"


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


class CH_OT_profile_edit_window(bpy.types.Operator):
    """就地调起轮廓帧编辑器：帧画在当前 3D 视口底部，不分割面板、不改相机
    （v0.24.6：分割出的新面板收不到 modal 鼠标事件——事件路由只在调用算子的那个 area）"""
    bl_idname = "curve_hair.profile_edit_window"
    bl_label = "编辑轮廓"
    bl_description = "在当前 3D 视口上以帧交互编辑选中的轮廓（点选/拖动/加点/删点/闭合/多 spline）"

    @classmethod
    def poll(cls, context):
        return is_profile(_active_profile(context)) and context.area is not None             and context.area.type == 'VIEW_3D'

    def execute(self, context):
        prof = _active_profile(context)
        if prof is None:
            self.report({'WARNING'}, "请先选中一条轮廓")
            return {'CANCELLED'}
        # 就地 modal：同一个 area/region，事件路由天然成立。
        # 嵌套调用的模态独立运行；外层 execute 必须返回 FINISHED
        # （返回 RUNNING_MODAL 是非法值，Blender 会取消整个模态）。
        try:
            bpy.ops.curve_hair.profile_frame_edit('INVOKE_DEFAULT')
        except RuntimeError as e:
            self.report({'WARNING'}, f"无法启动轮廓编辑器: {e}")
            return {'CANCELLED'}
        return {'FINISHED'}


class CH_OT_profile_close_window(bpy.types.Operator):
    """结束正在运行的轮廓帧编辑器（同一作用的旧入口保留）"""
    bl_idname = "curve_hair.profile_close_window"
    bl_label = "关闭轮廓编辑器"
    bl_description = "结束轮廓帧编辑器（Enter / Esc 同效）"

    @classmethod
    def poll(cls, context):
        from . import profile_frame
        return profile_frame.STATE.get('op') is not None

    def execute(self, context):
        from . import profile_frame
        op = profile_frame.STATE.get('op')
        if op is None:
            return {'CANCELLED'}
        op._end(context)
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
