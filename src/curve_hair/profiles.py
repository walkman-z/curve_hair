"""轮廓曲线数据管理与相关操作符。"""

import bpy
from mathutils import Quaternion, Vector

# 轮廓曲线对象的自定义属性标记
PROFILE_TAG = "hc_profile"
SELECTED_TAG = "hc_selected"
PROFILE_COLLECTION_NAME = "HC_轮廓曲线"
CAMERA_NAME = "HC_轮廓相机"

# 轮廓编辑面板在 WindowManager 上的 IDProperty 键（值为指针字符串）
AREA_PTR_KEY = "hc_profile_area_ptr"
WIN_PTR_KEY = "hc_profile_area_win"
SPLIT_FACTOR = 0.68  # 主视图占 68%，轮廓面板占右侧 32%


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
    """当前编辑目标：由列表激活项解析。"""
    scene = context.scene
    idx = scene.hc_profile_index
    if 0 <= idx < len(scene.hc_profiles):
        return bpy.data.objects.get(scene.hc_profiles[idx].name)
    return None


def _profile_names():
    return [o.name for o in bpy.data.objects if is_profile(o)]


def _root_children_names():
    """HC_轮廓曲线 下的分组子集合名列表（即现有分组）。"""
    root = bpy.data.collections.get(PROFILE_COLLECTION_NAME)
    return [] if root is None else sorted(c.name for c in root.children)


def _profile_group_name(obj):
    """轮廓所属分组名：= 它所在的根集合直属子集合；无则未分组。"""
    root = bpy.data.collections.get(PROFILE_COLLECTION_NAME)
    if obj is None or root is None:
        return ""
    child_names = {c.name for c in root.children}
    for coll in obj.users_collection:
        if coll.name in child_names:
            return coll.name
    return ""


def profile_display_rows(context):
    """列表当前实际显示的轮廓名（分组过滤 + 名称排序）。
    UIList 的 filter_items 与整行选择操作符共用，保证 Shift 范围与所见一致。"""
    g = _active_group(context)
    names = []
    for name in _profile_names():
        obj = bpy.data.objects.get(name)
        if obj is None:
            continue
        og = _profile_group_name(obj)
        if g == 'ALL' or (g == 'NONE' and not og) or og == g:
            names.append(name)
    return sorted(names, key=str.lower)


def _active_group(context):
    """当前选中的分组（'ALL' / 'NONE' / 分组名）。"""
    return context.scene.get("hc_group_active", "ALL")


def _move_profile_to(obj, target):
    """在根集合与分组子集合之间移动轮廓（其他集合挂载保持不变）。"""
    root = bpy.data.collections.get(PROFILE_COLLECTION_NAME)
    child_names = {c.name for c in root.children}
    for coll in list(obj.users_collection):
        if coll is root or coll.name in child_names:
            coll.objects.unlink(obj)
    if obj.name not in target.objects:
        target.objects.link(obj)


def _sync_profile_mirror(scene):
    """把轮廓对象名同步进 scene.hc_profiles 镜像（仅限操作符/handler 上下文调用，
    禁止在 draw 中调用——draw 内写 ID 数据会抛异常）。"""
    names = _profile_names()
    sig = "|".join(names)
    if scene.get("hc_profiles_sig") == sig and len(scene.hc_profiles) == len(names):
        return
    old = None
    idx = scene.hc_profile_index
    if 0 <= idx < len(scene.hc_profiles):
        old = scene.hc_profiles[idx].name
    scene["hc_profiles_sig"] = sig
    scene.hc_profiles.clear()
    for n in names:
        scene.hc_profiles.add().name = n
    scene.hc_profile_index = names.index(old) if old in names else (0 if names else -1)


class HC_ProfileItem(bpy.types.PropertyGroup):
    """轮廓列表镜像项（name = 轮廓对象名）。"""
    pass


def _selected_profiles():
    """当前选择集：带选择标记的轮廓（隐藏物体也能保持选中）。"""
    return [o for o in bpy.data.objects if is_profile(o) and o.get(SELECTED_TAG, False)]


def _try_select(obj, state):
    """尽量同步场景选择；隐藏物体的选择状态无法保持，自动跳过。"""
    try:
        if not (obj.hide_get() or obj.hide_viewport):
            obj.select_set(state)
    except RuntimeError:
        pass


def _selection_mirror_timer():
    """一次性镜像：可见轮廓的选择标记 := 场景选择；隐藏轮廓的标记保持冻结。
    （隐藏物体的场景选择无法保持，见 select_get 探针结论）"""
    try:
        ctx = bpy.context
        scene = ctx.scene
        vl = ctx.view_layer
        vis_sel, vis_stored, kept_hidden = set(), set(), set()
        for name in _profile_names():
            obj = bpy.data.objects.get(name)
            if obj is None:
                continue
            hidden = obj.hide_get() or obj.hide_viewport
            if hidden:
                if obj.get(SELECTED_TAG, False):
                    kept_hidden.add(name)
            else:
                try:
                    if obj.select_get():
                        vis_sel.add(name)
                except RuntimeError:
                    pass
                if obj.get(SELECTED_TAG, False):
                    vis_stored.add(name)
        if vis_sel != vis_stored:
            for name in _profile_names():
                obj = bpy.data.objects.get(name)
                if obj is None:
                    continue
                obj[SELECTED_TAG] = name in (vis_sel | kept_hidden)
            for w in ctx.window_manager.windows:
                for area in w.screen.areas:
                    if area.type == 'VIEW_3D':
                        area.tag_redraw()
    except Exception:
        pass
    return None


def _on_select_msgbus(*args):
    """场景选择变化 → 调度镜像（msgbus 回调内直接写数据不安全，转定时器）。"""
    if not bpy.app.timers.is_registered(_selection_mirror_timer):
        bpy.app.timers.register(_selection_mirror_timer, first_interval=0.0)


def _panel_keep_names(context):
    """面板应显示的轮廓集合：场景选中的轮廓 + 当前编辑目标（保底）。"""
    keep = {o.name for o in _selected_profiles()}
    prof = _active_profile(context)
    if prof is not None:
        keep.add(prof.name)
    return keep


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


# 临时调试（定位相机视角问题，随后移除）
DEBUG_LOG_PATH = r"D:\DEEPSEEK\曲线头发插件\guard_debug.log"


def _dbg(msg):
    try:
        import time as _t
        with open(DEBUG_LOG_PATH, "a", encoding="utf-8") as f:
            f.write(_t.strftime("%H:%M:%S") + " " + msg + "\n")
    except Exception:
        pass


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


# ---------- 轮廓面板固定相机（相机视角天然禁止旋转，平移/缩放自由） ----------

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
        # 注：lock_location 不锁——面板平移需驱动相机位移（位移始终为俯视平面内平移）
        cam_obj.hide_render = True
        cam_obj.hide_viewport = True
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
    cam_obj.rotation_euler = (0.0, 0.0, 0.0)  # 从原点正上方往下看，+Y 屏幕向上
    cam_obj.data.ortho_scale = radius * 2.0 * 1.2


def _sync_local_view_membership(space, keep):
    """把面板局部视图成员同步为 keep 集合内的轮廓。
    使用 5.2 的 Object.local_view_get/set(space, state)。"""
    if space is None or space.type != 'VIEW_3D' or space.local_view is None:
        return
    for obj in bpy.context.view_layer.objects:
        want = is_profile(obj) and obj.name in keep
        try:
            if bool(obj.local_view_get(space)) != want:
                obj.local_view_set(space, want)
        except RuntimeError:
            pass


def _on_depsgraph_update(scene, depsgraph):
    """事件驱动的镜像同步 + 局部视图成员同步（替代轮询定时器）。"""
    try:
        ctx = bpy.context
        _sync_profile_mirror(ctx.scene)
        act = ctx.view_layer.objects.active if ctx.view_layer else None
        if act is not None and is_profile(act):
            names = [it.name for it in ctx.scene.hc_profiles]
            if act.name in names:
                ctx.scene.hc_profile_index = names.index(act.name)
        win, area = _find_editor_area(ctx)
        if area is None:
            return
        space = area.spaces.active
        if space is not None and space.type == 'VIEW_3D':
            _sync_local_view_membership(space, _panel_keep_names(ctx))
    except Exception:
        pass


def _setup_profile_area_content(context, win, area, prof):
    """把分割出的 3D 面板设置为：相机视角（俯视正交、禁旋转）+
    只显示勾选/当前的轮廓 + 编辑当前轮廓。"""
    region = _view3d_region(area)
    if region is None:
        return
    keep = _panel_keep_names(context)
    keep_objs = [bpy.data.objects.get(n) for n in sorted(keep)]
    keep_objs = [o for o in keep_objs if o is not None]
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
        for o in keep_objs:
            try:
                o.select_set(True)
            except RuntimeError:
                pass
        context.view_layer.objects.active = prof
        # 进入局部视图（若未激活）；已激活时成员由同步函数维护
        if getattr(space, "local_view", None) is None:
            bpy.ops.view3d.localview()
        bpy.ops.object.mode_set(mode='EDIT')
        # 编辑目标：当前轮廓（曲线全选需要 edit 上下文，单独 override）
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
            space.overlay.show_axis_x = True           # 显示世界轴，方便与主视图对照原点
            space.overlay.show_axis_y = True
            space.show_region_ui = False               # 收起侧栏/工具栏
            space.show_region_toolbar = False
            _sync_local_view_membership(space, keep)
            cam = _ensure_profile_camera(context)
            _aim_camera_at(cam, keep_objs or [prof])
            space.camera = cam
            space.lock_camera = True                    # 平移/缩放驱动相机
            space.region_3d.view_perspective = 'CAMERA'
            space.region_3d.lock_rotation = True        # View Locks: 锁定旋转
            _aim_camera_at(cam, keep_objs or [prof])    # 绑定后再次摆正位姿
            # 把区域视图状态强制同步为相机状态：清除残留旧视角，
            # 防止首帧「视图→相机」同步把歪视角写回相机
            r3d = space.region_3d
            r3d.view_rotation = cam.rotation_euler.to_quaternion()
            r3d.view_location = Vector(cam.location)
            _dbg(f"setup done: bound={space.camera.name} "
                 f"cam_loc={tuple(round(v, 2) for v in space.camera.location)} "
                 f"cam_rot={tuple(round(v, 3) for v in space.camera.rotation_euler)} "
                 f"vp={space.region_3d.view_perspective} "
                 f"r3d_rot={tuple(round(v, 3) for v in space.region_3d.view_rotation)} "
                 f"scene_cam={context.scene.camera.name if context.scene.camera else None}")


class CH_OT_profile_edit_window(bpy.types.Operator):
    bl_idname = "curve_hair.profile_edit_window"
    bl_label = "打开轮廓编辑面板"
    bl_description = ("在当前窗口分割出一个轮廓编辑面板（固定相机俯视、只显示勾选的轮廓、"
                      "可平移缩放不可旋转）；已打开时按当前勾选刷新并重新取景")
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
            # 复用既有面板：按勾选刷新 + 重新取景
            _setup_profile_area_content(context, win, area, prof)
            area.tag_redraw()
            self.report({'INFO'}, "轮廓编辑面板已按勾选刷新")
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

        # 合并前恢复现场：退出编辑模式、清选择、退出局部视图、还原显示设置，
        # 使任意一侧存活时显示状态都正常
        try:
            with context.temp_override(window=win, screen=win.screen, area=area,
                                       region=region, scene=context.scene,
                                       view_layer=context.view_layer):
                space = area.spaces.active
                if space.type == 'VIEW_3D':
                    space.overlay.show_floor = True         # 还原主视图默认叠加层
                    space.overlay.show_axis_x = True
                    space.overlay.show_axis_y = True
                    space.show_region_ui = True
                    space.show_region_toolbar = True
                    space.region_3d.lock_rotation = False   # 解除视角旋转锁
                    if space.local_view is not None:
                        bpy.ops.object.mode_set(mode='OBJECT')
                        bpy.ops.object.select_all(action='DESELECT')
                        bpy.ops.view3d.localview()          # 退出局部视图（空选）
                    else:
                        bpy.ops.object.mode_set(mode='OBJECT')
                    if space.region_3d.view_perspective == 'CAMERA':
                        space.region_3d.view_perspective = 'PERSP'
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
    bl_label = "选择轮廓"
    bl_description = ("点击=单选并设为场景活动物体；Ctrl+点击=从选择集中增/删；"
                      "Shift+点击=从上次点击处范围选择")

    name: bpy.props.StringProperty()

    def execute(self, context):
        # 无事件上下文（脚本/后台调用）时退化为单选
        self._apply(context, mode='SINGLE')
        return {'FINISHED'}

    def invoke(self, context, event):
        if event.ctrl:
            self._apply(context, mode='TOGGLE')
        elif event.shift:
            self._apply(context, mode='RANGE')
        else:
            self._apply(context, mode='SINGLE')
        return {'FINISHED'}

    def _apply(self, context, mode):
        scene = context.scene
        obj = bpy.data.objects.get(self.name)
        if not is_profile(obj):
            return
        rows = profile_display_rows(context)
        if self.name not in rows:
            return
        idx = rows.index(self.name)

        if mode == 'TOGGLE':
            obj[SELECTED_TAG] = not obj.get(SELECTED_TAG, False)
        elif mode == 'RANGE':
            last = scene.get("hc_sel_anchor", -1)
            if not isinstance(last, int) or not (0 <= last < len(rows)):
                last = idx
            a, b = sorted((last, idx))
            for n in rows[a:b + 1]:
                o = bpy.data.objects.get(n)
                if o is not None:
                    o[SELECTED_TAG] = True
        else:  # SINGLE：仅选中该轮廓（其他轮廓取消选中）
            for n in _profile_names():
                o = bpy.data.objects.get(n)
                if o is not None:
                    o[SELECTED_TAG] = (n == self.name)
        # 可见物体尽力同步场景选择并切换活动物体；隐藏物体自动跳过
        try:
            vl = context.view_layer
            for n in _profile_names():
                o = bpy.data.objects.get(n)
                if o is not None:
                    _try_select(o, o.get(SELECTED_TAG, False))
            vl.objects.active = obj
        except RuntimeError:
            pass
        scene["hc_sel_anchor"] = idx

        # 同步编辑目标（镜像列表索引）
        for i, it in enumerate(scene.hc_profiles):
            if it.name == self.name:
                scene.hc_profile_index = i
                break

        # 面板若已打开，立即同步局部视图成员
        win, area = _find_editor_area(context)
        if area is not None:
            space = area.spaces.active
            if space is not None and space.type == 'VIEW_3D':
                _sync_local_view_membership(space, _panel_keep_names(context))
            area.tag_redraw()


class CH_OT_profile_select_all(bpy.types.Operator):
    bl_idname = "curve_hair.profile_select_all"
    bl_label = "全选"
    bl_description = "勾选全部轮廓曲线（面板全部显示）"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        for name in _profile_names():
            obj = bpy.data.objects.get(name)
            if obj is not None:
                obj[SELECTED_TAG] = True
                _try_select(obj, True)
        return {'FINISHED'}


class CH_OT_profile_select_none(bpy.types.Operator):
    bl_idname = "curve_hair.profile_select_none"
    bl_label = "清空"
    bl_description = "取消全部勾选（面板将只显示当前编辑目标的轮廓）"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        for name in _profile_names():
            obj = bpy.data.objects.get(name)
            if obj is not None:
                obj[SELECTED_TAG] = False
                _try_select(obj, False)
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
        g = _active_group(context)
        if g not in ('ALL', 'NONE') and g in _root_children_names():
            target = bpy.data.collections.get(g)
            target.objects.link(obj)
        else:
            get_profile_collection(context).objects.link(obj)
        _sync_profile_mirror(context.scene)
        for i, it in enumerate(context.scene.hc_profiles):
            if it.name == obj.name:
                context.scene.hc_profile_index = i
                break
        obj[SELECTED_TAG] = True
        try:
            if not bpy.app.background:
                obj.select_set(True)
                context.view_layer.objects.active = obj
        except RuntimeError:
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
        for c in src.users_collection:
            c.objects.link(obj)
        obj[SELECTED_TAG] = True
        _sync_profile_mirror(context.scene)
        for i, it in enumerate(context.scene.hc_profiles):
            if it.name == obj.name:
                context.scene.hc_profile_index = i
                break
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


class CH_OT_group_new(bpy.types.Operator):
    bl_idname = "curve_hair.group_new"
    bl_label = "新增分组"
    bl_description = "在 HC_轮廓曲线 集合下新建分组（子集合）并切换为当前分组"
    bl_options = {'REGISTER', 'UNDO'}

    name: bpy.props.StringProperty(name="分组名", default="新分组")

    def invoke(self, context, event):
        return context.window_manager.invoke_props_dialog(self)

    def execute(self, context):
        name = self.name.strip()
        if not name:
            self.report({'WARNING'}, "分组名不能为空")
            return {'CANCELLED'}
        if name in ("HC_轮廓曲线",):
            self.report({'WARNING'}, "该名称被保留")
            return {'CANCELLED'}
        if bpy.data.collections.get(name):
            self.report({'WARNING'}, f"分组「{name}」已存在")
            return {'CANCELLED'}
        coll = bpy.data.collections.new(name)
        get_profile_collection(context).children.link(coll)
        context.scene["hc_group_active"] = name
        bpy.ops.ed.undo_push(message=f"新增分组 {name}")
        return {'FINISHED'}


class CH_OT_group_set(bpy.types.Operator):
    bl_idname = "curve_hair.group_set"
    bl_label = "切换分组"
    bl_description = "把该分组切换为当前分组（列表按其过滤）"

    name: bpy.props.StringProperty()

    def execute(self, context):
        context.scene["hc_group_active"] = self.name
        return {'FINISHED'}


class CH_OT_group_delete(bpy.types.Operator):
    bl_idname = "curve_hair.group_delete"
    bl_label = "删除分组"
    bl_description = ("删除当前分组：默认把组内物体移回根集合；"
                      "勾选复选框则连同组内物体一起删除（默认关闭，记忆上次选择）")
    bl_options = {'REGISTER', 'UNDO'}

    delete_contents: bpy.props.BoolProperty(
        name="删除分组内所有物体", default=False)

    def invoke(self, context, event):
        g = _active_group(context)
        if g in ('ALL', 'NONE'):
            self.report({'WARNING'}, "请先在下拉中选择要删除的分组")
            return {'CANCELLED'}
        # 记忆用户上次选择
        self.delete_contents = bool(context.scene.get("hc_group_del_contents", False))
        return context.window_manager.invoke_props_dialog(self)

    def draw(self, context):
        layout = self.layout
        g = _active_group(context)
        box = layout.box()
        box.label(text=f"删除分组「{g}」", icon='TRASH')
        layout.prop(self, "delete_contents")

    def execute(self, context):
        g = _active_group(context)
        root = get_profile_collection(context)
        coll = bpy.data.collections.get(g)
        if coll is None or g not in _root_children_names():
            self.report({'WARNING'}, f"分组「{g}」不存在")
            return {'CANCELLED'}
        if self.delete_contents:
            for obj in list(coll.objects):
                if is_profile(obj):
                    bpy.data.objects.remove(obj, do_unlink=True)
        else:
            for obj in list(coll.objects):
                _move_profile_to(obj, root)
        # 子集合上提，避免连带丢失
        for child in list(coll.children):
            root.children.link(child)
            coll.children.unlink(child)
        bpy.data.collections.remove(coll)
        context.scene["hc_group_del_contents"] = self.delete_contents  # 记忆
        context.scene["hc_group_active"] = "ALL"
        bpy.ops.ed.undo_push(message=f"删除分组 {g}")
        return {'FINISHED'}


class CH_OT_profile_assign_group(bpy.types.Operator):
    bl_idname = "curve_hair.profile_assign_group"
    bl_label = "指定分组"
    bl_description = "从弹出的分组列表中选择目标分组，把选中的全部轮廓移动过去"
    bl_options = {'REGISTER', 'UNDO'}

    name: bpy.props.StringProperty()

    @classmethod
    def poll(cls, context):
        return bool(_selected_profiles())

    def execute(self, context):
        target = bpy.data.collections.get(self.name)
        if target is None or self.name not in _root_children_names():
            self.report({'WARNING'}, f"分组「{self.name}」不存在")
            return {'CANCELLED'}
        moved = 0
        for prof in _selected_profiles():
            _move_profile_to(prof, target)
            moved += 1
        self.report({'INFO'}, f"已把 {moved} 条轮廓移入「{self.name}」")
        bpy.ops.ed.undo_push(message=f"指定分组 {self.name}")
        return {'FINISHED'}


class CH_OT_profile_remove_group(bpy.types.Operator):
    bl_idname = "curve_hair.profile_remove_group"
    bl_label = "从分组移除"
    bl_description = "把选中的全部轮廓移回根集合（脱离其分组，不删除任何对象）"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return any(_profile_group_name(o) for o in _selected_profiles())

    def execute(self, context):
        root = get_profile_collection(context)
        moved = 0
        for prof in _selected_profiles():
            if _profile_group_name(prof):
                _move_profile_to(prof, root)
                moved += 1
        self.report({'INFO'}, f"已把 {moved} 条轮廓移回根集合")
        bpy.ops.ed.undo_push(message="从分组移除")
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
    CH_OT_group_new,
    CH_OT_group_delete,
    CH_OT_group_set,
    CH_OT_profile_assign_group,
    CH_OT_profile_remove_group,
    CH_OT_profile_select,
    CH_OT_profile_select_all,
    CH_OT_profile_select_none,
    CH_OT_profile_new,
    CH_OT_profile_duplicate,
    CH_OT_profile_delete,
    CH_OT_profile_toggle_cyclic,
    CH_OT_profile_apply_bevel,
    CH_OT_demo_setup,
    CH_OT_profile_edit_window,
    CH_OT_profile_close_window,
)


_msgbus_owner = object()


def register():
    for c in classes:
        bpy.utils.register_class(c)
    bpy.utils.register_class(HC_ProfileItem)
    bpy.msgbus.subscribe_rna(key=(bpy.types.Object, "select"),
                             owner=_msgbus_owner, args=(),
                             notify=_on_select_msgbus)
    bpy.types.Scene.hc_profile_index = bpy.props.IntProperty(default=-1)
    bpy.types.Scene.hc_profiles = bpy.props.CollectionProperty(type=HC_ProfileItem)
    if _on_depsgraph_update not in bpy.app.handlers.depsgraph_update_post:
        bpy.app.handlers.depsgraph_update_post.append(_on_depsgraph_update)


def unregister():
    try:
        bpy.msgbus.unsubscribe_by_owner(_msgbus_owner)
    except Exception:
        pass
    if _on_depsgraph_update in bpy.app.handlers.depsgraph_update_post:
        bpy.app.handlers.depsgraph_update_post.remove(_on_depsgraph_update)
    del bpy.types.Scene.hc_profiles
    del bpy.types.Scene.hc_profile_index
    bpy.utils.unregister_class(HC_ProfileItem)
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
