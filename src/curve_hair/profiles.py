"""轮廓曲线数据管理与相关操作符。"""

import bpy
from mathutils import Quaternion, Vector

# 轮廓曲线对象的自定义属性标记
PROFILE_TAG = "hc_profile"
PROFILE_COLLECTION_NAME = "HC_轮廓曲线"

# 轮廓编辑面板在 WindowManager 上的 IDProperty 键（值为指针字符串）
AREA_PTR_KEY = "hc_profile_area_ptr"
WIN_PTR_KEY = "hc_profile_area_win"
VIEW_LOC_KEY = "hc_profile_view_loc"
SPLIT_FACTOR = 0.68  # 主视图占 68%，轮廓面板占右侧 32%

# 顶视正交的视口旋转量：相机轴与世界轴对齐（X右、Y上、从 +Z 往下看）= 单位旋转
_TOP_ROT = Quaternion((1.0, 0.0, 0.0, 0.0))

_timer_running = {"v": False}

# 临时调试日志（定位面板隔离问题用，随 v0.7.x 后续版本移除）
DEBUG_LOG_PATH = r"D:\DEEPSEEK\曲线头发插件\guard_debug.log"


def _dbg(msg):
    try:
        import time as _t
        with open(DEBUG_LOG_PATH, "a", encoding="utf-8") as f:
            f.write(_t.strftime("%H:%M:%S") + " " + msg + "\n")
    except Exception:
        pass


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


def _profile_names():
    return [o.name for o in bpy.data.objects if is_profile(o)]


# ---------- 当前窗口内的轮廓编辑面板（分割 area，唯一标识复用） ----------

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


def _ensure_profile_in_scene(context, prof):
    """撤销等操作可能把轮廓对象从视图层移除（对象数据块仍在）；
    必要时重新挂入轮廓集合，恢复成功返回 True。须在操作符上下文中调用。"""
    if prof is None or not is_profile(prof):
        return False
    if prof.name in context.view_layer.objects:
        return True
    try:
        coll = get_profile_collection(context)
        if prof.name not in coll.objects:
            coll.objects.link(prof)
    except RuntimeError:
        pass
    return prof.name in context.view_layer.objects


def _sync_local_view_membership(space):
    """把局部视图成员同步为「仅轮廓集合内的物体」。
    使用 5.2 的 Object.local_view_get/set(space, state)，无需选择状态杂技。"""
    if space is None or space.type != 'VIEW_3D' or space.local_view is None:
        _dbg(f"sync skip: lv={space.local_view if space else 'nospace'}")
        return
    changed = []
    for obj in bpy.context.view_layer.objects:
        want = is_profile(obj)
        try:
            cur = obj.local_view_get(space)
            if bool(cur) != want:
                obj.local_view_set(space, want)
                changed.append(f"{obj.name}:{cur}->{want}")
        except Exception as e:
            changed.append(f"{obj.name}:ERR {type(e).__name__} {e}")
    _dbg(f"sync done changed={changed}")


def _setup_profile_area_content(context, win, area, prof):
    """把分割出的 3D 面板设置为：局部视图仅含轮廓集合物体 + 顶视正交 + 编辑模式。"""
    region = _view3d_region(area)
    if region is None:
        return
    base = {"window": win, "screen": win.screen, "area": area,
            "region": region, "scene": context.scene,
            "view_layer": context.view_layer}
    with context.temp_override(**base):
        space = area.spaces.active
        try:
            bpy.ops.object.mode_set(mode='OBJECT')
        except RuntimeError:
            pass
        bpy.ops.object.select_all(action='DESELECT')
        prof.select_set(True)
        context.view_layer.objects.active = prof
        # 注意：局部视图已激活时不能再调 localview()（对唯一成员再切换=退出隔离）
        if getattr(space, "local_view", None) is None:
            bpy.ops.view3d.localview()
        _dbg(f"setup: after localview lv={space.local_view} mode={context.mode}")
        bpy.ops.object.mode_set(mode='EDIT')
        bpy.ops.view3d.view_axis(type='TOP')          # 正对轮廓 XY 平面
        bpy.ops.view3d.view_selected()                # 聚焦取景
        if space.type == 'VIEW_3D':
            space.shading.type = 'SOLID'
            space.overlay.show_floor = False
            space.overlay.show_axis_x = False
            space.overlay.show_axis_y = False
            space.show_region_ui = False              # 收起侧栏/工具栏
            space.show_region_toolbar = False
            _sync_local_view_membership(space)
            r3d = space.region_3d
            r3d.view_perspective = 'ORTHO'
            r3d.view_rotation = _TOP_ROT.copy()
            # 记录锁定视点（定时器据此维持，只留缩放自由）
            context.window_manager[VIEW_LOC_KEY] = list(r3d.view_location)
        # 曲线全选需要 edit 上下文，单独 override（不能混入对象级操作）
        try:
            with context.temp_override(object=prof, active_object=prof,
                                       edit_object=prof.data,
                                       selected_objects=[prof],
                                       selected_editable_objects=[prof]):
                bpy.ops.curve.select_all(action='SELECT')
        except RuntimeError:
            pass


# ---------- 面板维持定时器：视角锁定（顶视正交、只留缩放）+ 集合过滤自愈 ----------

def _profile_guard_timer():
    try:
        context = bpy.context
        win, area = _find_editor_area(context)
        if area is None:
            _timer_running["v"] = False
            return None  # 面板已不存在，停止定时器
        prof = getattr(context.scene, "hc_active_profile", None)
        space = area.spaces.active

        if space is not None and space.type == 'VIEW_3D':
            r3d = space.region_3d
            # 1) 视角锁定：顶视正交、视点固定，缩放距离不干预
            if r3d.view_perspective != 'ORTHO':
                r3d.view_perspective = 'ORTHO'
            try:
                if r3d.view_rotation.rotation_difference(_TOP_ROT).angle > 1e-3:
                    r3d.view_rotation = _TOP_ROT.copy()
            except Exception:
                r3d.view_rotation = _TOP_ROT.copy()
            loc = context.window_manager.get(VIEW_LOC_KEY)
            if loc and (r3d.view_location - Vector(loc)).length > 1e-5:
                r3d.view_location = Vector(loc)

            # 2) 局部视图成员自愈：面板内只保留轮廓集合的物体；
            #    局部视图丢失（撤销等）时用当前轮廓重建
            if space.local_view is None:
                _dbg("tick: lv is None -> rebuild")
                if prof is not None and is_profile(prof) \
                        and _ensure_profile_in_scene(context, prof):
                    try:
                        with context.temp_override(window=win, screen=win.screen,
                                                   area=area, region=region,
                                                   scene=context.scene,
                                                   view_layer=context.view_layer):
                            bpy.ops.object.select_all(action='DESELECT')
                            prof.select_set(True)
                            context.view_layer.objects.active = prof
                            bpy.ops.view3d.localview()
                            bpy.ops.object.mode_set(mode='EDIT')
                            area.tag_redraw()
                    except RuntimeError:
                        pass
            else:
                _sync_local_view_membership(space)
    except Exception:
        _timer_running["v"] = False
        return None  # 异常即停，避免无限刷错
    return 0.25


def _ensure_guard_timer():
    if not _timer_running["v"]:
        _timer_running["v"] = True
        bpy.app.timers.register(_profile_guard_timer, first_interval=0.25)


def _stop_guard_timer():
    _timer_running["v"] = False
    if bpy.app.timers.is_registered(_profile_guard_timer):
        try:
            bpy.app.timers.unregister(_profile_guard_timer)
        except Exception:
            pass


class CH_OT_profile_edit_window(bpy.types.Operator):
    bl_idname = "curve_hair.profile_edit_window"
    bl_label = "打开轮廓编辑面板"
    bl_description = ("在当前窗口分割出一个轮廓编辑面板（顶视正交、只显示轮廓集合、"
                      "原生曲线编辑工具）；已打开时切换到当前选中的轮廓并重新聚焦")
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return is_profile(_active_profile(context)) and context.area is not None \
            and context.area.type == 'VIEW_3D'

    def execute(self, context):
        prof = _active_profile(context)
        if not _ensure_profile_in_scene(context, prof):
            self.report({'WARNING'}, "当前轮廓已失效（可能被撤销/删除），请重新选择轮廓")
            return {'CANCELLED'}
        wm = context.window_manager
        win, area = _find_editor_area(context)

        if win is not None and area is not None:
            # 复用既有面板：换内容 + 重新聚焦
            _setup_profile_area_content(context, win, area, prof)
            _ensure_guard_timer()
            area.tag_redraw()
            self.report({'INFO'}, f"轮廓编辑面板已切换到「{prof.name}」")
            return {'FINISHED'}

        # 分割当前 3D 视图：右侧 32% 作为轮廓面板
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
        _ensure_guard_timer()
        cur_area.tag_redraw()
        area.tag_redraw()
        self.report({'INFO'}, f"轮廓编辑面板已打开：「{prof.name}」")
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
        _stop_guard_timer()
        region = _view3d_region(area)

        # 合并前恢复现场：退出编辑模式、清选择、还原叠加层/集合过滤，
        # 使任意一侧存活时显示状态都正常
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
                        bpy.ops.view3d.localview()          # 退出局部视图（空选）
                    else:
                        bpy.ops.object.mode_set(mode='OBJECT')
        except RuntimeError:
            pass

        # 找与轮廓面板共享左边缘的相邻面板作为存活方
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
                # 5.2：area_join 已无 cursor，改为 source_xy（被吞）+ target_xy（存活）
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


class CH_OT_profile_select(bpy.types.Operator):
    bl_idname = "curve_hair.profile_select"
    bl_label = "选择轮廓曲线"
    bl_description = "选中该轮廓曲线为当前操作对象"

    name: bpy.props.StringProperty()

    def execute(self, context):
        obj = bpy.data.objects.get(self.name)
        if not is_profile(obj):
            return {'CANCELLED'}
        context.scene.hc_active_profile = obj
        return {'FINISHED'}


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
    CH_OT_profile_select,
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


def unregister():
    _stop_guard_timer()
    del bpy.types.Scene.hc_active_profile
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
