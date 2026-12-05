"""发型集合大纲界面：N 面板常驻栏 + O 键弹窗（共用一套绘制）。

界面形态参照 HairMesh 的 Outliner，但做了减配：
保留：组行（展开箭头 / 眼睛 / 色板 / 名字 / 移动到此组）、顶部工具条、
      过滤框、底部统计、双击重命名、视图模式切换。
去掉：自适应折行排版引擎、转换勾选、guide 开关、曲线/墙成对行。

分组【不嵌套】，所以行渲染是两层：分组行 → 组内对象行。
"""

import json

import bpy

from . import hair_sets as HS

# ---------------------------------------------------------------- 场景属性

VIEW_MODE_KEY = 'hc_view_mode'
FILTER_KEY = 'hc_outliner_filter'
EXPAND_PREFIX = 'hc_expand_'


def _view_mode_get(self):
    return self.get(VIEW_MODE_KEY, 'BOTH')


def _view_mode_set(self, value):
    self[VIEW_MODE_KEY] = value
    HS.apply_view_mode(value)
    _redraw_all()


def _filter_get(self):
    return self.get(FILTER_KEY, '')


def _filter_set(self, value):
    self[FILTER_KEY] = value
    _redraw_all()


def _redraw_all():
    try:
        for win in bpy.context.window_manager.windows:
            for area in win.screen.areas:
                if area.type in {'VIEW_3D', 'OUTLINER'}:
                    area.tag_redraw()
    except Exception:
        pass


def is_expanded(group_name):
    return bool(bpy.context.scene.get(EXPAND_PREFIX + group_name, True))


def toggle_expanded(group_name):
    sc = bpy.context.scene
    key = EXPAND_PREFIX + group_name
    sc[key] = not bool(sc.get(key, True))


def _matches_filter(text, flt):
    return not flt or flt.lower() in text.lower()


# ---------------------------------------------------------------- 算子

class CH_OT_group_add(bpy.types.Operator):
    """新建发型分组"""
    bl_idname = 'curve_hair.group_add'
    bl_label = '新建分组'
    bl_options = {'REGISTER', 'UNDO'}

    name: bpy.props.StringProperty(name='名称', default='新分组')

    def invoke(self, context, event):
        # 默认名自动递增，避免重复点「新建分组」时静默复用同名集合
        existing = set(HS.group_names())
        if not self.name or self.name in existing:
            base = '新分组'
            i = 2
            self.name = base if base not in existing else f'{base} {i}'
            while self.name in existing:
                i += 1
                self.name = f'{base} {i}'
        return context.window_manager.invoke_props_dialog(self, width=280)

    def execute(self, context):
        name = (self.name or '').strip()
        if not name:
            self.report({'WARNING'}, '分组名不能为空')
            return {'CANCELLED'}
        if name == HS.PROFILES_COLL_NAME or name.startswith(HS.GROUP_PREFIX):
            self.report({'WARNING'}, f'「{name}」是保留名（分组前缀为 {HS.GROUP_PREFIX}）')
            return {'CANCELLED'}
        col = HS.ensure_group(name)
        if col is None:
            return {'CANCELLED'}
        HS.set_group_visible(name, True)
        self.report({'INFO'}, f'已创建分组「{name}」')
        return {'FINISHED'}


class CH_OT_groups_init(bpy.types.Operator):
    """初始化默认分组（hair_front / hair_side / hair_back / hair_detail）"""
    bl_idname = 'curve_hair.groups_init'
    bl_label = '初始化分组'
    bl_description = ('一键创建常用的四个分组：前发 / 侧发 / 后发 / 细节。'
                      '只创建还不存在的，已有的不动')
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        # 四个都齐了就不能再执行
        return bool(HS.missing_default_groups())

    def execute(self, context):
        missing = HS.missing_default_groups()
        if not missing:
            self.report({'INFO'}, '默认分组都已存在')
            return {'CANCELLED'}
        made, existed = HS.init_default_groups()
        if existed:
            self.report({'INFO'},
                        f'已创建 {len(made)} 个分组（{", ".join(made)}），'
                        f'跳过已存在的 {len(existed)} 个')
        else:
            self.report({'INFO'}, f'已创建 {len(made)} 个分组：{", ".join(made)}')
        return {'FINISHED'}


class CH_OT_group_remove(bpy.types.Operator):
    """删除分组（组内对象移到根集合，不删对象）"""
    bl_idname = 'curve_hair.group_remove'
    bl_label = '删除分组'
    bl_options = {'REGISTER', 'UNDO'}

    group: bpy.props.StringProperty(default='')

    def invoke(self, context, event):
        return context.window_manager.invoke_confirm(
            self, event, title='删除分组',
            message=f'删除分组「{self.group}」？组内对象会移到根集合，不会被删除',
            confirm_text='删除')

    def execute(self, context):
        if not self.group:
            return {'CANCELLED'}
        if HS.remove_group(self.group):
            sc = context.scene
            if (EXPAND_PREFIX + self.group) in sc.keys():
                del sc[EXPAND_PREFIX + self.group]
            self.report({'INFO'}, f'已删除分组「{self.group}」')
        return {'FINISHED'}


class CH_OT_group_rename(bpy.types.Operator):
    """重命名分组"""
    bl_idname = 'curve_hair.group_rename'
    bl_label = '重命名分组'
    bl_options = {'REGISTER', 'UNDO'}

    group: bpy.props.StringProperty(default='')
    name: bpy.props.StringProperty(name='新名称', default='')

    def invoke(self, context, event):
        if not self.name:
            self.name = self.group
        return context.window_manager.invoke_props_dialog(self, width=280)

    def execute(self, context):
        old = self.group
        new = (self.name or '').strip()
        if not old or not new or old == new:
            return {'CANCELLED'}
        if new == HS.PROFILES_COLL_NAME or new.startswith(HS.GROUP_PREFIX):
            self.report({'WARNING'}, f'「{new}」是保留名')
            return {'CANCELLED'}
        col = HS.get_group(old)
        if col is None:
            return {'CANCELLED'}
        # 组内对象的归属标记跟着改（存短名）
        for ob in list(col.objects):
            ob[HS.GROUP_OF] = new
        col[HS.GROUP_TAG] = new
        col[HS.GROUP_ID] = new
        try:
            col.name = HS.coll_name(new)      # 真名带前缀
        except Exception as e:
            self.report({'WARNING'}, f'改名失败：{e}')
            return {'CANCELLED'}
        # 展开状态跟着搬
        sc = context.scene
        old_key = EXPAND_PREFIX + old
        if old_key in sc.keys():
            sc[EXPAND_PREFIX + new] = sc[old_key]
            del sc[old_key]
        self.report({'INFO'}, f'已重命名为「{new}」')
        return {'FINISHED'}


class CH_OT_group_toggle_visible(bpy.types.Operator):
    """显示/隐藏分组（组内对象一起切换）"""
    bl_idname = 'curve_hair.group_toggle_visible'
    bl_label = '切换分组显隐'
    bl_options = {'REGISTER', 'UNDO'}

    group: bpy.props.StringProperty(default='')

    def execute(self, context):
        if not self.group:
            return {'CANCELLED'}
        on = not HS.group_visible(self.group)
        n = HS.set_group_visible(self.group, on)
        self.report({'INFO'}, f'{"显示" if on else "隐藏"}分组「{self.group}」（{n} 个对象）')
        return {'FINISHED'}


class CH_OT_group_toggle_expand(bpy.types.Operator):
    """展开/折叠分组"""
    bl_idname = 'curve_hair.group_toggle_expand'
    bl_label = '展开折叠分组'

    group: bpy.props.StringProperty(default='')

    def execute(self, context):
        toggle_expanded(self.group)
        return {'FINISHED'}


class CH_OT_group_color(bpy.types.Operator):
    """设置分组颜色"""
    bl_idname = 'curve_hair.group_color'
    bl_label = '分组颜色'
    bl_options = {'REGISTER', 'UNDO'}

    group: bpy.props.StringProperty(default='')
    color: bpy.props.FloatVectorProperty(
        name='颜色', subtype='COLOR', size=3, min=0.0, max=1.0,
        default=(0.5, 0.6, 1.0))

    def invoke(self, context, event):
        col = HS.get_group(self.group)
        if col is not None and col.get('hc_color'):
            self.color = tuple(col['hc_color'])
        return context.window_manager.invoke_props_dialog(self, width=240)

    def execute(self, context):
        col = HS.get_group(self.group)
        if col is None:
            return {'CANCELLED'}
        col['hc_color'] = list(self.color)
        return {'FINISHED'}


class CH_OT_move_to_group(bpy.types.Operator):
    """把选中对象收进指定分组（曲线的轮廓和网格一起处理）"""
    bl_idname = 'curve_hair.move_to_group'
    bl_label = '收纳到分组'
    bl_description = ('把选中的曲线/网格收进该分组。选中曲线时，'
                      '它用的轮廓会进「HC 轮廓」集合，由它烘焙的网格跟同组')
    bl_options = {'REGISTER', 'UNDO'}

    group: bpy.props.StringProperty(default='')

    def execute(self, context):
        if not self.group:
            return {'CANCELLED'}
        objs = [o for o in context.selected_objects
                if o.type in {'CURVE', 'MESH'}]
        if not objs:
            self.report({'WARNING'}, '先选中要收纳的曲线或网格')
            return {'CANCELLED'}

        # v0.51.0：走 migrate_object，而不是只搬对象本身。
        # 之前用 move_object_to_group 只移动选中的那个对象，
        # 曲线的轮廓和烘焙网格都不会跟过来（用户反馈的问题）。
        nc = nm = np_ = 0
        skipped = 0
        for ob in objs:
            if HS.object_type(ob) == HS.T_PROFILE:
                skipped += 1
                continue        # 轮廓不归分组
            r = HS.migrate_object(ob, self.group)
            if r is None:
                skipped += 1
                continue
            nc += 1 if r.get('curve') else 0
            nm += 1 if r.get('mesh') else 0
            np_ += 1 if r.get('profile') else 0

        parts = []
        if nc:
            parts.append(f'{nc} 条曲线')
        if nm:
            parts.append(f'{nm} 个网格')
        if np_:
            parts.append(f'{np_} 个轮廓')
        if parts:
            msg = f'已收纳 {"、".join(parts)} →「{self.group}」'
            if skipped:
                msg += f'（跳过 {skipped} 个）'
            self.report({'INFO'}, msg)
        else:
            self.report({'WARNING'}, '没有可收纳的对象')
        return {'FINISHED'}


class CH_OT_move_to_profiles(bpy.types.Operator):
    """把选中对象标记为轮廓并移入轮廓集合"""
    bl_idname = 'curve_hair.move_to_profiles'
    bl_label = '收进轮廓集合'
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        objs = [o for o in context.selected_objects if o.type == 'CURVE']
        if not objs:
            self.report({'WARNING'}, '先选中轮廓曲线')
            return {'CANCELLED'}
        n = 0
        for ob in objs:
            if HS.move_object_to_profiles(ob):
                n += 1
        self.report({'INFO'}, f'已把 {n} 条曲线收进「{HS.PROFILES_COLL_NAME}」')
        return {'FINISHED'}


class CH_OT_migrate_selected(bpy.types.Operator):
    """收纳：把选中的曲线和网格收进分组（曲线的轮廓另进轮廓集合）"""
    bl_idname = 'curve_hair.migrate_selected'
    bl_label = '迁移选中曲线到分组'
    bl_options = {'REGISTER', 'UNDO'}

    group: bpy.props.StringProperty(default='')
    # v0.51.0：在 invoke 时把选中的对象名记下来。
    # 弹窗关闭后 context.selected_objects 可能已丢失（尤其 EXEC 路径），
    # execute 里重新取会得到空列表 → 报「没有可收纳的对象」。
    targets: bpy.props.StringProperty(default='')

    def invoke(self, context, event):
        objs = HS.migratable_objects(context)
        if not objs:
            self.report({'WARNING'}, '先选中要收纳的曲线或网格')
            return {'CANCELLED'}
        self.targets = json.dumps([o.name for o in objs])
        return context.window_manager.invoke_props_dialog(self, width=340)

    def _targets(self, context):
        """要收纳的对象：优先用 invoke 时记下的名字。"""
        names = []
        if self.targets:
            try:
                names = json.loads(self.targets)
            except Exception:
                names = []
        if not names:
            names = [o.name for o in HS.migratable_objects(context)]
        return [bpy.data.objects[n] for n in names
                if n in bpy.data.objects
                and bpy.data.objects[n].type in {'CURVE', 'MESH'}]

    def draw(self, context):
        layout = self.layout
        objs = self._targets(context)
        n_curve = sum(1 for o in objs if o.type == 'CURVE')
        n_mesh = sum(1 for o in objs if o.type == 'MESH')
        row = layout.row()
        if n_curve:
            row.label(text=f'{n_curve} 条曲线', icon='CURVE_DATA')
        if n_mesh:
            row.label(text=f'{n_mesh} 个网格', icon='MESH_DATA')
        if n_curve:
            layout.label(text='（曲线的轮廓会进轮廓集合，烘焙网格会跟同组）',
                         icon='INFO')
        layout.separator()
        layout.prop(self, 'group', text='目标分组')

    def execute(self, context):
        name = (self.group or '').strip()
        if not name:
            self.report({'WARNING'}, '请指定目标分组')
            return {'CANCELLED'}
        HS.ensure_group(name)
        objs = self._targets(context)
        if not objs:
            self.report({'WARNING'}, '没有可收纳的对象（选中丢失，请重新选择）')
            return {'CANCELLED'}
        results = {}
        for ob in objs:
            r = HS.migrate_object(ob, name)
            if r:
                results[ob.name] = r
        if not results:
            self.report({'WARNING'}, '没有可收纳的对象')
            return {'CANCELLED'}
        nc = sum(1 for r in results.values() if r['curve'])
        nm = sum(1 for r in results.values() if r['mesh'])
        np_ = sum(1 for r in results.values() if r['profile'])
        parts = []
        if nc:
            parts.append(f'{nc} 条曲线')
        if nm:
            parts.append(f'{nm} 个网格')
        if np_:
            parts.append(f'{np_} 个轮廓')
        self.report({'INFO'},
                    f'已收纳 {"、".join(parts)} →「{name}」')
        return {'FINISHED'}


class CH_OT_view_mode(bpy.types.Operator):
    """切换视图模式：全部 / 只看网格 / 只看曲线"""
    bl_idname = 'curve_hair.view_mode'
    bl_label = '视图模式'
    bl_options = {'REGISTER', 'UNDO'}

    mode: bpy.props.EnumProperty(items=HS.VIEW_MODES, default='BOTH')

    def execute(self, context):
        context.scene[VIEW_MODE_KEY] = self.mode
        HS.apply_view_mode(self.mode)
        label = dict((k, lab) for k, lab, _d in HS.VIEW_MODES)[self.mode]
        self.report({'INFO'}, f'视图模式：{label}')
        return {'FINISHED'}


# ---------------------------------------------------------------- 绘制

def _draw_group_row(layout, context, col, flt):
    """一个分组行：箭头 | 眼睛 | 色板 | 名字 | 移动到此组 | 删除"""
    name = col.get(HS.GROUP_TAG) or HS.short_name(col)   # 短名（不含前缀）
    if not _matches_filter(name, flt):
        return False

    row = layout.row(align=True)
    # 展开箭头
    exp = is_expanded(name)
    op = row.operator('curve_hair.group_toggle_expand', text='',
                      icon='DISCLOSURE_TRI_DOWN' if exp else 'DISCLOSURE_TRI_RIGHT',
                      emboss=False)
    op.group = name

    # 眼睛
    vis = HS.group_visible(name)
    op = row.operator('curve_hair.group_toggle_visible', text='',
                      icon='HIDE_OFF' if vis else 'HIDE_ON', emboss=False)
    op.group = name

    # 色板
    color = tuple(col.get('hc_color', (0.5, 0.6, 1.0)))
    op = row.operator('curve_hair.group_color', text='', icon='COLOR')
    op.group = name
    op.color = color

    # 名字（双击重命名走右键菜单里的入口）
    sub = row.row(align=True)
    sub.alignment = 'LEFT'
    sub.active = vis
    sub.label(text=name, icon='OUTLINER_COLLECTION')

    # 移动到此组
    op = row.operator('curve_hair.move_to_group', text='', icon='IMPORT')
    op.group = name
    # 删除
    op = row.operator('curve_hair.group_remove', text='', icon='X')
    op.group = name
    return True


def _changed_set():
    """相对最新快照有变动的对象名集合（失败时返回空集）。"""
    try:
        from . import snapshots as SN
        return SN.changed_names()
    except Exception:
        return set()


def _draw_object_row(layout, context, ob, group_name, changed=frozenset()):
    """组内对象行：类型图标 + 名字 + 眼睛 + 显隐切换。

    相对最新快照有变动的对象，名字后面标一个 ● 提示。
    """
    row = layout.row(align=True)
    row.label(text='', icon='BLANK1')       # 缩进
    kind = HS.object_type(ob)
    icon = {'curve': 'CURVE_DATA', 'mesh': 'MESH_DATA',
            'profile': 'MOD_CURVE'}.get(kind, 'OBJECT_DATA')
    hidden = ob.hide_viewport or ob.hide_render
    is_changed = ob.name in changed
    if is_changed:
        icon = 'GREASEPENCIL'               # 有改动：用不同图标
    sub = row.row(align=True)
    sub.alignment = 'LEFT'
    sub.active = not hidden
    label = ob.name + ('  ●' if is_changed else '')
    op = sub.operator('curve_hair.select_object', text=label, icon=icon,
                      emboss=False)
    op.name = ob.name
    # 眼睛
    op = row.operator('curve_hair.object_toggle_visible', text='',
                      icon='HIDE_OFF' if not hidden else 'HIDE_ON', emboss=False)
    op.name = ob.name


class CH_OT_select_object(bpy.types.Operator):
    """选中该对象"""
    bl_idname = 'curve_hair.select_object'
    bl_label = '选中对象'

    name: bpy.props.StringProperty(default='')

    def execute(self, context):
        ob = bpy.data.objects.get(self.name)
        if ob is None:
            return {'CANCELLED'}
        if not context.mode == 'OBJECT':
            try:
                bpy.ops.object.mode_set(mode='OBJECT')
            except Exception:
                pass
        for o in context.selected_objects:
            o.select_set(False)
        ob.select_set(True)
        context.view_layer.objects.active = ob
        return {'FINISHED'}


class CH_OT_object_toggle_visible(bpy.types.Operator):
    """切换对象显隐"""
    bl_idname = 'curve_hair.object_toggle_visible'
    bl_label = '切换对象显隐'
    bl_options = {'REGISTER', 'UNDO'}

    name: bpy.props.StringProperty(default='')

    def execute(self, context):
        ob = bpy.data.objects.get(self.name)
        if ob is None:
            return {'CANCELLED'}
        on = bool(ob.hide_viewport or ob.hide_render)
        try:
            ob.hide_viewport = not on
            ob.hide_render = not on
        except Exception:
            pass
        return {'FINISHED'}


def draw_outliner(layout, context):
    """大纲主体：工具条 → 视图模式 → 分组行（含组内对象）→ 轮廓集合 → 迁移按钮。"""
    sc = context.scene
    flt = sc.get(FILTER_KEY, '')

    # ---- 视图模式
    box = layout.box()
    box.label(text='视图', icon='RESTRICT_VIEW_OFF')
    row = box.row(align=True)
    cur = sc.get(VIEW_MODE_KEY, 'BOTH')
    for k, lab, _d in HS.VIEW_MODES:
        op = row.operator('curve_hair.view_mode', text=lab, depress=(cur == k))
        op.mode = k

    # ---- 工具条
    row = layout.row(align=True)
    row.operator('curve_hair.group_add', text='新建分组', icon='ADD')
    op = row.operator('curve_hair.migrate_selected', text='收纳选中', icon='IMPORT')
    op.group = ''
    row.operator('curve_hair.move_to_profiles', text='', icon='MOD_CURVE')

    # 还没有默认分组时，提供一个一键初始化入口
    if HS.missing_default_groups():
        row2 = layout.row(align=True)
        row2.operator('curve_hair.groups_init', text='初始化分组',
                      icon='PRESET')

    # ---- 过滤
    layout.prop(sc, f'["{FILTER_KEY}"]', text='', icon='VIEWZOOM') \
        if False else None
    r = layout.row(align=True)
    r.prop(sc, FILTER_KEY, text='', icon='VIEWZOOM')

    # ---- 分组列表
    groups = HS.group_collections()
    changed = _changed_set()
    shown = 0
    col = layout.column(align=True)
    for g in groups:
        if not _draw_group_row(col, context, g, flt):
            continue
        shown += 1
        if not is_expanded(g.name):
            continue
        objs = sorted(g.objects, key=lambda o: (HS.object_type(o) or '', o.name))
        for ob in objs:
            if _matches_filter(ob.name, flt):
                _draw_object_row(col, context, ob, g.name, changed)

    if not groups:
        layout.label(text='还没有分组，点「新建分组」开始', icon='INFO')

    # ---- 轮廓集合（统一一个，永不显示）
    pc = HS.profiles_collection(create=False)
    if pc is not None and len(pc.objects):
        layout.separator()
        row = layout.row(align=True)
        row.label(text=f'{HS.PROFILES_COLL_NAME}（永不显示）', icon='MOD_CURVE')
        row.label(text=f'{len(pc.objects)} 个')

    # ---- 底部统计
    layout.separator()
    n_curve = n_mesh = 0
    for g in groups:
        for ob in g.objects:
            t = HS.object_type(ob)
            if t == HS.T_CURVE:
                n_curve += 1
            elif t == HS.T_MESH:
                n_mesh += 1
    f = layout.row()
    f.active = False
    f.label(text=f'{len(groups)} 个分组 · {n_curve} 条曲线 · {n_mesh} 个网格')


# ---------------------------------------------------------------- 面板

class CH_PT_sets(bpy.types.Panel):
    """发型集合大纲（N 面板常驻）"""
    bl_idname = 'CH_PT_sets'
    bl_label = '发型集合'
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = '曲线头发'
    bl_order = -1

    def draw(self, context):
        draw_outliner(self.layout, context)


class CH_OT_outliner_popup(bpy.types.Operator):
    """打开发型集合大纲（弹窗）"""
    bl_idname = 'curve_hair.outliner_popup'
    bl_label = '发型集合大纲'
    bl_description = '打开发型集合大纲：分组管理、显隐、迁移'

    @classmethod
    def poll(cls, context):
        return context.area is not None and context.area.type == 'VIEW_3D'

    def invoke(self, context, event):
        return context.window_manager.invoke_popup(self, width=380)

    def draw(self, context):
        draw_outliner(self.layout, context)

    def execute(self, context):
        return {'FINISHED'}


classes = (
    CH_OT_group_add,
    CH_OT_groups_init,
    CH_OT_group_remove,
    CH_OT_group_rename,
    CH_OT_group_toggle_visible,
    CH_OT_group_toggle_expand,
    CH_OT_group_color,
    CH_OT_move_to_group,
    CH_OT_move_to_profiles,
    CH_OT_migrate_selected,
    CH_OT_view_mode,
    CH_OT_select_object,
    CH_OT_object_toggle_visible,
    CH_OT_outliner_popup,
    CH_PT_sets,
)


def register():
    sc = bpy.types.Scene
    setattr(sc, VIEW_MODE_KEY, bpy.props.EnumProperty(
        name='视图模式', items=HS.VIEW_MODES, default='BOTH',
        get=_view_mode_get, set=_view_mode_set))
    setattr(sc, FILTER_KEY, bpy.props.StringProperty(
        name='过滤', default='', get=_filter_get, set=_filter_set))
    for c in classes:
        bpy.utils.register_class(c)


def unregister():
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
    sc = bpy.types.Scene
    for key in (VIEW_MODE_KEY, FILTER_KEY):
        try:
            delattr(sc, key)
        except Exception:
            pass
