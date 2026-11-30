"""三类对象（轮廓曲线/发型 M/发型曲线 C）的通用管理机制。

「类型」= 一组数据约定（标记属性、根集合、默认形状），由 TYPE_SPECS 描述；
列表、选择（场景选择单一规则）、分组（根集合的子集合）、增删复制等
全部逻辑按类型参数化，三种对象共用同一套操作符与交互。
"""

import bpy

# ---------- 类型定义 ----------

TYPE_SPECS = {
    "profile": {
        "label": "轮廓曲线",
        "tag": "hc_profile",
        "root": "HC_轮廓曲线",
    },
    "hair": {          # M 类：头发网格（原点 → -Y 直线形态）
        "label": "发型",
        "tag": "hc_hair",
        "root": "HC_发型",
    },
    "haircurve": {     # C 类：发型形状曲线（NURBS）
        "label": "发型曲线",
        "tag": "hc_haircurve",
        "root": "HC_发型曲线",
    },
}

_TAB_KEY = "hc_tab"
_GROUP_ACTIVE_KEY = "hc_group_active_{t}"
_GROUP_DEL_KEY = "hc_group_del_contents_{t}"


def spec(ptype):
    return TYPE_SPECS[ptype]


def is_item(obj, ptype):
    sp = spec(ptype)
    return obj is not None and obj.get(sp["tag"], False)


def item_names(ptype):
    sp = spec(ptype)
    return [o.name for o in bpy.data.objects if o.get(sp["tag"], False)]


def get_root(context, ptype, create=True):
    name = spec(ptype)["root"]
    coll = bpy.data.collections.get(name)
    if coll is None and create:
        coll = bpy.data.collections.new(name)
        context.scene.collection.children.link(coll)
    return coll


def root_children_names(ptype):
    root = bpy.data.collections.get(spec(ptype)["root"])
    return [] if root is None else sorted(c.name for c in root.children)


def item_group_name(obj, ptype):
    """物品所属分组名 = 所在根集合直属子集合；无则未分组。"""
    root = bpy.data.collections.get(spec(ptype)["root"])
    if obj is None or root is None:
        return ""
    child_names = {c.name for c in root.children}
    for coll in obj.users_collection:
        if coll.name in child_names:
            return coll.name
    return ""


def active_group(context, ptype):
    return context.scene.get(_GROUP_ACTIVE_KEY.format(t=ptype), "ALL")


def display_rows(context, ptype):
    """列表当前显示的物品名（分组过滤 + 名称排序），UIList 与行选择共用。"""
    g = active_group(context, ptype)
    rows = []
    for name in item_names(ptype):
        obj = bpy.data.objects.get(name)
        if obj is None:
            continue
        og = item_group_name(obj, ptype)
        if g == 'ALL' or (g == 'NONE' and not og) or og == g:
            rows.append(name)
    return sorted(rows, key=str.lower)


# ---------- 镜像列表（template_list 数据源） ----------

def mirror_prop(ptype):
    return "hc_%s_items" % ptype


def index_prop(ptype):
    return "hc_%s_index" % ptype


def sync_mirror(scene, ptype):
    """把物品名同步进镜像（仅限操作符/handler 上下文调用，禁止在 draw 中）。"""
    names = item_names(ptype)
    mprop, iprop = mirror_prop(ptype), index_prop(ptype)
    mirror = getattr(scene, mprop)
    sig = "|".join(names)
    if scene.get("hc_sig_%s" % ptype) == sig and len(mirror) == len(names):
        return
    old = None
    idx = getattr(scene, iprop)
    if 0 <= idx < len(mirror):
        old = mirror[idx].name
    scene["hc_sig_%s" % ptype] = sig
    mirror.clear()
    for n in names:
        mirror.add().name = n
    setattr(scene, iprop, names.index(old) if old in names else (0 if names else -1))


def sync_all_mirrors(scene):
    for ptype in TYPE_SPECS:
        sync_mirror(scene, ptype)


def active_item(context, ptype):
    scene = context.scene
    mirror = getattr(scene, mirror_prop(ptype))
    idx = getattr(scene, index_prop(ptype))
    if 0 <= idx < len(mirror):
        return bpy.data.objects.get(mirror[idx].name)
    return None


def _set_active_index(scene, ptype, name):
    mirror = getattr(scene, mirror_prop(ptype))
    for i, it in enumerate(mirror):
        if it.name == name:
            setattr(scene, index_prop(ptype), i)
            return


# ---------- 默认形状工厂 ----------

def _make_default(ptype, name):
    if ptype == "profile":
        # v0.24：轮廓统一为 POLY 多点样条（帧编辑器直接读写点坐标；多点密度代替 BEZIER 圆角）
        import math
        curve = bpy.data.curves.new(name, type='CURVE')
        curve.dimensions = '2D'
        curve.fill_mode = 'NONE'
        spline = curve.splines.new('POLY')
        spline.use_cyclic_u = True
        rx, ry = 0.5, 0.18
        n = 12
        spline.points.add(n - 1)
        for i in range(n):
            a = 2.0 * math.pi * i / n
            spline.points[i].co = (rx * math.cos(a), ry * math.sin(a), 0.0, 1.0)
        return None, curve
    if ptype == "haircurve":
        curve = bpy.data.curves.new(name, type='CURVE')
        curve.dimensions = '3D'
        spline = curve.splines.new('NURBS')
        spline.points.add(1)
        spline.points[0].co = (0.0, 0.0, 0.0, 1.0)
        spline.points[1].co = (0.0, -1.0, 0.0, 1.0)
        spline.use_endpoint_u = True          # 需求文档：活动样条线开启端点选项
        spline.order_u = 2
        return None, curve
    # hair（M 类）：默认直发片——从原点指向 -Y 的细分平面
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
    return mesh, None


# ---------- 通用操作符 ----------

class CH_OT_item_new(bpy.types.Operator):
    bl_idname = "curve_hair.item_new"
    bl_label = "新建"
    bl_description = "新建一个默认对象（进入当前分组）"
    bl_options = {'REGISTER', 'UNDO'}

    ptype: bpy.props.StringProperty()

    def execute(self, context):
        ptype = self.ptype
        sp = spec(ptype)
        base = "HC_" + {"profile": "轮廓", "hair": "发型", "haircurve": "曲线"}[ptype]
        mesh, curve = _make_default(ptype, base)
        obj = bpy.data.objects.new(base, mesh or curve)
        obj[sp["tag"]] = True
        obj.hide_render = True if ptype == "profile" else False
        g = active_group(context, ptype)
        if g not in ('ALL', 'NONE') and g in root_children_names(ptype):
            target = bpy.data.collections.get(g)
            target.objects.link(obj)
        else:
            root = get_root(context, ptype)
            root.objects.link(obj)
        sync_mirror(context.scene, ptype)
        _set_active_index(context.scene, ptype, obj.name)
        try:
            obj.select_set(True)
            context.view_layer.objects.active = obj
        except RuntimeError:
            pass
        bpy.ops.ed.undo_push(message="新建 %s" % sp["label"])
        return {'FINISHED'}


class CH_OT_item_duplicate(bpy.types.Operator):
    bl_idname = "curve_hair.item_duplicate"
    bl_label = "复制"
    bl_description = "复制当前对象（数据独立副本，留在原分组）"
    bl_options = {'REGISTER', 'UNDO'}

    ptype: bpy.props.StringProperty()

    def execute(self, context):
        ptype = self.ptype
        sp = spec(ptype)
        src = active_item(context, ptype)
        if src is None:
            self.report({'WARNING'}, "未选择对象")
            return {'CANCELLED'}
        data = src.data.copy()
        obj = bpy.data.objects.new(src.name, data)
        obj[sp["tag"]] = True
        obj.hide_render = src.hide_render
        for c in src.users_collection:
            c.objects.link(obj)
        sync_mirror(context.scene, ptype)
        _set_active_index(context.scene, ptype, obj.name)
        try:
            obj.select_set(True)
            context.view_layer.objects.active = obj
        except RuntimeError:
            pass
        bpy.ops.ed.undo_push(message="复制 %s" % sp["label"])
        return {'FINISHED'}


class CH_OT_item_delete(bpy.types.Operator):
    bl_idname = "curve_hair.item_delete"
    bl_label = "删除"
    bl_description = "删除当前对象及其数据"
    bl_options = {'REGISTER', 'UNDO'}

    ptype: bpy.props.StringProperty()

    def execute(self, context):
        ptype = self.ptype
        obj = active_item(context, ptype)
        if obj is None:
            return {'CANCELLED'}
        name = obj.name
        bpy.data.objects.remove(obj, do_unlink=True)
        sync_mirror(context.scene, ptype)
        bpy.ops.ed.undo_push(message="删除 %s" % name)
        return {'FINISHED'}


class CH_OT_item_select(bpy.types.Operator):
    bl_idname = "curve_hair.item_select"
    bl_label = "选择"
    bl_description = ("点击=单选并设为场景活动物体；Ctrl+点击=增/删；"
                      "Shift+点击=范围选择（面板高亮=场景选择，与大纲一致）")

    ptype: bpy.props.StringProperty()
    name: bpy.props.StringProperty()

    def execute(self, context):
        self._apply(context, 'SINGLE')
        return {'FINISHED'}

    def invoke(self, context, event):
        if event.ctrl:
            self._apply(context, 'TOGGLE')
        elif event.shift:
            self._apply(context, 'RANGE')
        else:
            self._apply(context, 'SINGLE')
        return {'FINISHED'}

    def _apply(self, context, mode):
        scene = context.scene
        ptype = self.ptype
        obj = bpy.data.objects.get(self.name)
        if not is_item(obj, ptype):
            return
        rows = display_rows(context, ptype)
        if self.name not in rows:
            return
        idx = rows.index(self.name)
        names = item_names(ptype)

        vl = context.view_layer
        if mode == 'TOGGLE':
            obj.select_set(not obj.select_get())
        elif mode == 'RANGE':
            last = scene.get("hc_anchor_%s" % ptype, -1)
            if not isinstance(last, int) or not (0 <= last < len(rows)):
                last = idx
            a, b = sorted((last, idx))
            for n in rows[a:b + 1]:
                o = bpy.data.objects.get(n)
                if o is not None:
                    o.select_set(True)
        else:  # SINGLE
            for n in names:
                o = bpy.data.objects.get(n)
                if o is not None:
                    o.select_set(n == self.name)
        try:
            vl.objects.active = obj
        except RuntimeError:
            pass
        scene["hc_anchor_%s" % ptype] = idx
        _set_active_index(scene, ptype, self.name)


class CH_OT_item_select_all(bpy.types.Operator):
    bl_idname = "curve_hair.item_select_all"
    bl_label = "全选"
    bl_options = {'REGISTER', 'UNDO'}

    ptype: bpy.props.StringProperty()

    def execute(self, context):
        for name in item_names(self.ptype):
            obj = bpy.data.objects.get(name)
            if obj is not None:
                obj.select_set(True)
        return {'FINISHED'}


class CH_OT_item_select_none(bpy.types.Operator):
    bl_idname = "curve_hair.item_select_none"
    bl_label = "清空选择"
    bl_options = {'REGISTER', 'UNDO'}

    ptype: bpy.props.StringProperty()

    def execute(self, context):
        for name in item_names(self.ptype):
            obj = bpy.data.objects.get(name)
            if obj is not None:
                obj.select_set(False)
        return {'FINISHED'}


# ---------- 分组（根集合的子集合） ----------

class CH_OT_group_new(bpy.types.Operator):
    bl_idname = "curve_hair.group_new"
    bl_label = "新增分组"
    bl_description = "在根集合下新建分组（子集合）并切换为当前分组"
    bl_options = {'REGISTER', 'UNDO'}

    ptype: bpy.props.StringProperty()
    name: bpy.props.StringProperty(name="分组名", default="新分组")

    def invoke(self, context, event):
        return context.window_manager.invoke_props_dialog(self)

    def execute(self, context):
        ptype = self.ptype
        name = self.name.strip()
        if not name:
            self.report({'WARNING'}, "分组名不能为空")
            return {'CANCELLED'}
        if name == spec(ptype)["root"]:
            self.report({'WARNING'}, "该名称被保留")
            return {'CANCELLED'}
        if bpy.data.collections.get(name):
            self.report({'WARNING'}, f"分组「{name}」已存在")
            return {'CANCELLED'}
        coll = bpy.data.collections.new(name)
        get_root(context, ptype).children.link(coll)
        context.scene[_GROUP_ACTIVE_KEY.format(t=ptype)] = name
        bpy.ops.ed.undo_push(message=f"新增分组 {name}")
        return {'FINISHED'}


class CH_OT_group_set(bpy.types.Operator):
    bl_idname = "curve_hair.group_set"
    bl_label = "切换分组"
    ptype: bpy.props.StringProperty()
    name: bpy.props.StringProperty()

    def execute(self, context):
        context.scene[_GROUP_ACTIVE_KEY.format(t=self.ptype)] = self.name
        return {'FINISHED'}


class CH_OT_group_delete(bpy.types.Operator):
    bl_idname = "curve_hair.group_delete"
    bl_label = "删除分组"
    bl_description = ("删除当前分组：默认把组内物体移回根集合；"
                      "勾选复选框则连同组内物体一起删除（默认关闭，记忆上次选择）")
    bl_options = {'REGISTER', 'UNDO'}

    ptype: bpy.props.StringProperty()
    delete_contents: bpy.props.BoolProperty(name="删除分组内所有物体", default=False)

    def invoke(self, context, event):
        g = active_group(context, self.ptype)
        if g in ('ALL', 'NONE'):
            self.report({'WARNING'}, "请先在下拉中选择要删除的分组")
            return {'CANCELLED'}
        self.delete_contents = bool(context.scene.get(
            _GROUP_DEL_KEY.format(t=self.ptype), False))
        return context.window_manager.invoke_props_dialog(self)

    def draw(self, context):
        layout = self.layout
        g = active_group(context, self.ptype)
        box = layout.box()
        box.label(text=f"删除分组「{g}」", icon='TRASH')
        layout.prop(self, "delete_contents")

    def execute(self, context):
        ptype = self.ptype
        g = active_group(context, ptype)
        root = get_root(context, ptype)
        coll = bpy.data.collections.get(g)
        if coll is None or g not in root_children_names(ptype):
            self.report({'WARNING'}, f"分组「{g}」不存在")
            return {'CANCELLED'}
        if self.delete_contents:
            for obj in list(coll.objects):
                if is_item(obj, ptype):
                    bpy.data.objects.remove(obj, do_unlink=True)
        else:
            for obj in list(coll.objects):
                _move_item_to(obj, root, ptype)
        for child in list(coll.children):
            root.children.link(child)
            coll.children.unlink(child)
        bpy.data.collections.remove(coll)
        context.scene[_GROUP_DEL_KEY.format(t=ptype)] = self.delete_contents
        context.scene[_GROUP_ACTIVE_KEY.format(t=ptype)] = "ALL"
        sync_mirror(context.scene, ptype)
        bpy.ops.ed.undo_push(message=f"删除分组 {g}")
        return {'FINISHED'}


def _move_item_to(obj, target, ptype):
    """在根集合与分组子集合之间移动物品（其他集合挂载保持不变）。"""
    root = bpy.data.collections.get(spec(ptype)["root"])
    child_names = {c.name for c in root.children}
    for coll in list(obj.users_collection):
        if coll is root or coll.name in child_names:
            coll.objects.unlink(obj)
    if obj.name not in target.objects:
        target.objects.link(obj)


def _selected_items(ptype):
    return [o for o in bpy.data.objects if is_item(o, ptype) and o.select_get()]


class CH_OT_item_assign_group(bpy.types.Operator):
    bl_idname = "curve_hair.item_assign_group"
    bl_label = "指定分组"
    bl_description = "从弹出的分组列表中选择目标分组，把选中的全部对象移动过去"
    bl_options = {'REGISTER', 'UNDO'}

    ptype: bpy.props.StringProperty()
    name: bpy.props.StringProperty()

    @classmethod
    def poll(cls, context):
        return True

    def execute(self, context):
        ptype = self.ptype
        target = bpy.data.collections.get(self.name)
        if target is None or self.name not in root_children_names(ptype):
            self.report({'WARNING'}, f"分组「{self.name}」不存在")
            return {'CANCELLED'}
        moved = 0
        for obj in _selected_items(ptype):
            _move_item_to(obj, target, ptype)
            moved += 1
        self.report({'INFO'}, f"已把 {moved} 个对象移入「{self.name}」")
        bpy.ops.ed.undo_push(message=f"指定分组 {self.name}")
        return {'FINISHED'}


class CH_OT_item_remove_group(bpy.types.Operator):
    bl_idname = "curve_hair.item_remove_group"
    bl_label = "从分组移除"
    bl_description = "把选中的全部对象移回根集合（不删除任何对象）"
    bl_options = {'REGISTER', 'UNDO'}

    ptype: bpy.props.StringProperty()

    @classmethod
    def poll(cls, context):
        return True

    def execute(self, context):
        ptype = self.ptype
        root = get_root(context, ptype)
        moved = 0
        for obj in _selected_items(ptype):
            if item_group_name(obj, ptype):
                _move_item_to(obj, root, ptype)
                moved += 1
        self.report({'INFO'}, f"已把 {moved} 个对象移回根集合")
        bpy.ops.ed.undo_push(message="从分组移除")
        return {'FINISHED'}


# ---------- depsgraph：镜像同步 + 活动物体→编辑目标（各类型） ----------

def on_depsgraph_update(scene, depsgraph):
    try:
        ctx = bpy.context
        sync_all_mirrors(ctx.scene)
        act = ctx.view_layer.objects.active if ctx.view_layer else None
        if act is not None:
            for ptype in TYPE_SPECS:
                if is_item(act, ptype):
                    _set_active_index(ctx.scene, ptype, act.name)
                    break
        # v0.24.6：轮廓帧编辑器不再分割面板/局部视图，无需同步（发型聚焦面板照旧）
        from . import hair
        hair.sync_hair_panel(ctx)
    except Exception:
        pass


classes = (
    CH_OT_item_new,
    CH_OT_item_duplicate,
    CH_OT_item_delete,
    CH_OT_item_select,
    CH_OT_item_select_all,
    CH_OT_item_select_none,
    CH_OT_group_new,
    CH_OT_group_set,
    CH_OT_group_delete,
    CH_OT_item_assign_group,
    CH_OT_item_remove_group,
)


class HC_ItemMirror(bpy.types.PropertyGroup):
    pass


def register():
    for c in classes:
        bpy.utils.register_class(c)
    # 热重载时 HC_ItemMirror 已注册、且被 Scene 的 CollectionProperty 引用，
    # 重复注册会让引用失效（Blender 会崩），所以只在缺失时注册/挂属性。
    if not getattr(bpy.types, '_hc_mirror_registered', False):
        bpy.utils.register_class(HC_ItemMirror)
        bpy.types._hc_mirror_registered = True
    for ptype in TYPE_SPECS:
        key = mirror_prop(ptype)
        if not hasattr(bpy.types.Scene, key):
            setattr(bpy.types.Scene, key,
                    bpy.props.CollectionProperty(type=HC_ItemMirror))
        ikey = index_prop(ptype)
        if not hasattr(bpy.types.Scene, ikey):
            setattr(bpy.types.Scene, ikey, bpy.props.IntProperty(default=-1))
    if on_depsgraph_update not in bpy.app.handlers.depsgraph_update_post:
        bpy.app.handlers.depsgraph_update_post.append(on_depsgraph_update)


def unregister(wheel_reload=False):
    """注销本模块。

    wheel_reload=True（热重载）时必须保留 Scene 上的 CollectionProperty
    以及它引用的 HC_ItemMirror —— 注销会让 Blender 崩溃，而且会话里的
    选择/分组数据也会丢。只有真正禁用插件时才彻底清掉。
    """
    if on_depsgraph_update in bpy.app.handlers.depsgraph_update_post:
        bpy.app.handlers.depsgraph_update_post.remove(on_depsgraph_update)
    if not wheel_reload:
        for ptype in TYPE_SPECS:
            try:
                delattr(bpy.types.Scene, mirror_prop(ptype))
                delattr(bpy.types.Scene, index_prop(ptype))
            except Exception:
                pass
        if getattr(bpy.types, '_hc_mirror_registered', False):
            try:
                bpy.utils.unregister_class(HC_ItemMirror)
            except Exception:
                pass
            bpy.types._hc_mirror_registered = False
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
