"""轮廓曲线数据管理与相关操作符。

分组 = HC_轮廓曲线 集合下的子集合；面板绘制该集合的树形结构。
"""

import bpy

# 轮廓曲线对象的自定义属性标记
PROFILE_TAG = "hc_profile"
SELECTED_TAG = "hc_selected"
PROFILE_COLLECTION_NAME = "HC_轮廓曲线"
CAMERA_NAME = "HC_轮廓相机"

# 面板状态（Scene IDProperty 键）
AREA_PTR_KEY = "hc_profile_area_ptr"
WIN_PTR_KEY = "hc_profile_area_win"
GROUP_TARGET_KEY = "hc_group_target"
COLLAPSED_KEY = "hc_collapsed"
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
    """根集合：HC_轮廓曲线（保证挂在当前场景下）。"""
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


def _group_target(context):
    return context.scene.get(GROUP_TARGET_KEY, "")


def _collapsed_set(context):
    raw = context.scene.get(COLLAPSED_KEY, "")
    return set(s for s in str(raw).split("|") if s)


def _toggle_collapsed(context, name):
    scene = context.scene
    collapsed = _collapsed_set(context)
    if name in collapsed:
        collapsed.discard(name)
    else:
        collapsed.add(name)
    scene[COLLAPSED_KEY] = "|".join(sorted(collapsed))


def _target_collection(context):
    """当前分组目标集合（未指定时返回根集合）。"""
    root = get_profile_collection(context)
    name = _group_target(context)
    if name:
        sub = bpy.data.collections.get(name)
        if sub is not None:
            return sub
    return root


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
    cam_obj.rotation_euler = (0.0, 0.0, 0.0)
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


def _panel_keep_names(context):
    """轮廓编辑面板应显示的轮廓：勾选的 + 当前编辑目标（保底）。"""
    keep = {o.name for o in bpy.data.objects
            if is_profile(o) and o.get(SELECTED_TAG, False)}
    prof = _active_profile(context)
    if prof is not None:
        keep.add(prof.name)
    return keep


def _on_depsgraph_update(scene, depsgraph):
    """事件驱动：面板打开时同步局部视图成员（物体增删/勾选变化自动刷新）。"""
    try:
        win, area = _find_editor_area(bpy.context)
        if area is None:
            return
        space = area.spaces.active
        if space is not None and space.type == 'VIEW_3D':
            _sync_local_view_membership(space, _panel_keep_names(bpy.context))
    except Exception:
        pass


def _setup_profile_area_content(context, win, area, prof):
    """把分割出的 3D 面板设置为：轮廓相机视角（俯视正交、禁旋转）+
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
            # 绑定固定相机：先绑相机/切相机透视，再摆位姿
            # （顺序反了会把该区域遗留的旧视角经「相机跟随视图」同步进相机）
            cam = _ensure_profile_camera(context)
            space.camera = cam
            space.region_3d.view_perspective = 'CAMERA'
            _aim_camera_at(cam, keep_objs or [prof])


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
            _setup_profile_area_content(context, win, area, prof)
            area.tag_redraw()
            self.report({'INFO'}, "轮廓编辑面板已按勾选刷新")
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

        # 合并前恢复现场：退出编辑模式、清选择、退出局部视图、还原显示设置，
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


class CH_OT_profile_activate(bpy.types.Operator):
    bl_idname = "curve_hair.profile_activate"
    bl_label = "设为编辑目标"
    bl_description = "选中该轮廓曲线为当前编辑目标"

    name: bpy.props.StringProperty()

    def execute(self, context):
        obj = bpy.data.objects.get(self.name)
        if not is_profile(obj):
            return {'CANCELLED'}
        context.scene.hc_active_profile = obj
        return {'FINISHED'}


class CH_OT_profile_select(bpy.types.Operator):
    bl_idname = "curve_hair.profile_select"
    bl_label = "勾选轮廓曲线"
    bl_description = ("切换该轮廓是否显示在轮廓编辑面板中。"
                      "Shift+点击=从上次点击处范围勾选；Ctrl+点击=切换单条")

    name: bpy.props.StringProperty()

    def execute(self, context):
        return self._toggle_one(context)

    def invoke(self, context, event):
        scene = context.scene
        names = _profile_names()
        if self.name not in names:
            return {'CANCELLED'}
        idx = names.index(self.name)

        if event.shift:
            last = scene.get("hc_last_row", -1)
            if isinstance(last, int) and 0 <= last < len(names):
                a, b = sorted((last, idx))
                for i in range(a, b + 1):
                    o = bpy.data.objects.get(names[i])
                    if is_profile(o):
                        o[SELECTED_TAG] = True
            else:
                self._toggle_one(context)
        else:
            self._toggle_one(context)
        scene["hc_last_row"] = idx

        win, area = _find_editor_area(context)
        if area is not None:
            space = area.spaces.active
            if space is not None and space.type == 'VIEW_3D':
                _sync_local_view_membership(space, _panel_keep_names(context))
            area.tag_redraw()
        return {'FINISHED'}

    def _toggle_one(self, context):
        obj = bpy.data.objects.get(self.name)
        if not is_profile(obj):
            return {'CANCELLED'}
        obj[SELECTED_TAG] = not obj.get(SELECTED_TAG, False)
        return {'FINISHED'}


class CH_OT_profile_select_all(bpy.types.Operator):
    bl_idname = "curve_hair.profile_select_all"
    bl_label = "勾选全部"
    bl_description = "勾选全部轮廓曲线（面板全部显示）"

    def execute(self, context):
        for name in _profile_names():
            obj = bpy.data.objects.get(name)
            if obj is not None:
                obj[SELECTED_TAG] = True
        return {'FINISHED'}


class CH_OT_profile_select_none(bpy.types.Operator):
    bl_idname = "curve_hair.profile_select_none"
    bl_label = "清空勾选"
    bl_description = "取消全部勾选（面板将只显示当前编辑目标的轮廓）"

    def execute(self, context):
        for name in _profile_names():
            obj = bpy.data.objects.get(name)
            if obj is not None:
                obj[SELECTED_TAG] = False
        return {'FINISHED'}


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
        context.scene[GROUP_TARGET_KEY] = name
        bpy.ops.ed.undo_push(message=f"新建分组 {name}")
        return {'FINISHED'}


class CH_OT_group_delete(bpy.types.Operator):
    bl_idname = "curve_hair.group_delete"
    bl_label = "删除空分组"
    bl_description = "删除选中的分组（仅当分组为空时）"

    name: bpy.props.StringProperty()

    def execute(self, context):
        name = self.name
        coll = bpy.data.collections.get(name)
        root = get_profile_collection(context)
        if coll is None or coll not in list(root.children):
            self.report({'WARNING'}, "分组不存在")
            return {'CANCELLED'}
        if coll.objects or coll.children:
            self.report({'WARNING'}, "分组非空，无法删除")
            return {'CANCELLED'}
        bpy.data.collections.remove(coll)
        if context.scene.get(GROUP_TARGET_KEY, "") == name:
            context.scene[GROUP_TARGET_KEY] = ""
        bpy.ops.ed.undo_push(message=f"删除空分组 {name}")
        return {'FINISHED'}


class CH_OT_profile_move_to_group(bpy.types.Operator):
    bl_idname = "curve_hair.profile_move_to_group"
    bl_label = "移动当前轮廓到选中分组"
    bl_description = "把当前编辑目标的轮廓移动到选中的分组（选中根集合则移到根层级）"

    @classmethod
    def poll(cls, context):
        return is_profile(_active_profile(context))

    def execute(self, context):
        prof = _active_profile(context)
        target_name = _group_target(context)
        if target_name:
            target = bpy.data.collections.get(target_name)
            if target is None:
                self.report({'WARNING'}, "目标分组不存在")
                return {'CANCELLED'}
        else:
            target = get_profile_collection(context)
        if prof.name in target.objects:
            return {'CANCELLED'}
        for c in prof.users_collection:
            c.objects.unlink(prof)
        target.objects.link(prof)
        bpy.ops.ed.undo_push(message=f"移动轮廓到 {target.name}")
        return {'FINISHED'}


class CH_OT_group_set_target(bpy.types.Operator):
    bl_idname = "curve_hair.group_set_target"
    bl_label = "选中分组"
    bl_description = "选中该分组（作为新建/移动轮廓的目标位置）"

    name: bpy.props.StringProperty()

    def execute(self, context):
        context.scene[GROUP_TARGET_KEY] = self.name
        return {'FINISHED'}


class CH_OT_group_toggle_collapse(bpy.types.Operator):
    bl_idname = "curve_hair.group_toggle_collapse"
    bl_label = "折叠/展开分组"
    bl_description = "折叠或展开该分组的轮廓显示"

    name: bpy.props.StringProperty()

    def execute(self, context):
        _toggle_collapsed(context, self.name)
        return {'FINISHED'}


class CH_OT_profile_new(bpy.types.Operator):
    bl_idname = "curve_hair.profile_new"
    bl_label = "新建轮廓曲线"
    bl_description = ("新建一条默认扁平四边形轮廓曲线（2D，POLY 4 点闭合）。"
                      "新轮廓进入选中的分组（未选分组则进根层级）")
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        curve = _make_default_profile("HC_轮廓")
        obj = bpy.data.objects.new(curve.name, curve)
        obj[PROFILE_TAG] = True
        obj[SELECTED_TAG] = True
        obj.hide_render = True
        _target_collection(context).objects.link(obj)
        context.scene.hc_active_profile = obj
        bpy.ops.ed.undo_push(message="新建轮廓曲线")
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
        obj[SELECTED_TAG] = True
        obj.hide_render = True
        for c in src.users_collection:
            c.objects.link(obj)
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
    CH_OT_profile_activate,
    CH_OT_profile_select,
    CH_OT_profile_select_all,
    CH_OT_profile_select_none,
    CH_OT_group_new,
    CH_OT_group_delete,
    CH_OT_profile_move_to_group,
    CH_OT_group_set_target,
    CH_OT_group_toggle_collapse,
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
    if _on_depsgraph_update not in bpy.app.handlers.depsgraph_update_post:
        bpy.app.handlers.depsgraph_update_post.append(_on_depsgraph_update)


def unregister():
    if _on_depsgraph_update in bpy.app.handlers.depsgraph_update_post:
        bpy.app.handlers.depsgraph_update_post.remove(_on_depsgraph_update)
    del bpy.types.Scene.hc_active_profile
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
