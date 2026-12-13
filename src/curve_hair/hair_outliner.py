"""发型集合大纲界面：N 面板常驻栏 + O 键弹窗（共用一套绘制）。

界面形态参照 HairMesh 的 Outliner，但做了减配：
保留：组行（展开箭头 / 眼睛 / 色板 / 名字 / 移动到此组）、顶部工具条、
      过滤框、底部统计、双击重命名、视图模式切换。
去掉：自适应折行排版引擎、转换勾选、guide 开关、曲线/墙成对行。

分组【不嵌套】，所以行渲染是两层：分组行 → 组内对象行。
"""

import bpy

from . import hair_sets as HS

# ---------------------------------------------------------------- 场景属性

VIEW_MODE_KEY = 'hc_view_mode'
FILTER_KEY = 'hc_outliner_filter'
EXPAND_PREFIX = 'hc_expand_'


def _view_mode_index(key):
    """视图模式 key → 枚举索引（EnumProperty.get 必须返回 int）。"""
    for i, (k, _lab, _desc) in enumerate(HS.VIEW_MODES):
        if k == key:
            return i
    return _view_mode_index(HS.DEFAULT_VIEW_MODE)


def _view_mode_key(value):
    """枚举索引 / 字符串 key → 视图模式 key。

    Blender 的 EnumProperty.set 回调收到的是【int 索引】（不是字符串），
    但为了容错，直接调用时传字符串也接受。
    """
    if isinstance(value, str):
        if value in HS.VIEW_MODES_KEYS:
            return value
        try:
            value = int(value)
        except Exception:
            return HS.DEFAULT_VIEW_MODE
    try:
        i = int(value)
        if 0 <= i < len(HS.VIEW_MODES):
            return HS.VIEW_MODES[i][0]
    except Exception:
        pass
    return HS.DEFAULT_VIEW_MODE


def _view_mode_get(self):
    # RNA 读取时会把这里的 int 索引转成枚举 identifier（字符串）。
    return _view_mode_index(self.get(VIEW_MODE_KEY, HS.DEFAULT_VIEW_MODE))


def _view_mode_set(self, value):
    key = _view_mode_key(value)
    self[VIEW_MODE_KEY] = key
    HS.apply_view_mode(key)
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


def set_expanded(group_name, expanded):
    """显式设置展开状态（v0.70.0：新建子集合后自动展开父分组）。"""
    bpy.context.scene[EXPAND_PREFIX + group_name] = bool(expanded)


def _matches_filter(text, flt):
    return not flt or flt.lower() in text.lower()


# ---------------------------------------------------------------- 算子

class CH_OT_group_add(bpy.types.Operator):
    """新建角色集合（可指定父分组，创建子集合）"""
    bl_idname = 'curve_hair.group_add'
    bl_label = '新建集合'
    bl_options = {'REGISTER', 'UNDO'}

    name: bpy.props.StringProperty(name='名称', default='新分组')
    parent: bpy.props.StringProperty(default='')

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
        parent = (self.parent or '').strip()
        if parent:
            if HS.get_group(parent) is None:
                self.report({'WARNING'}, f'父集合「{parent}」不存在')
                return {'CANCELLED'}
            col = HS.ensure_group(name, parent=parent)
            if col is None:
                return {'CANCELLED'}
            HS.set_group_visible(name, True)
            set_expanded(parent, True)
            self.report({'INFO'}, f'已在「{parent}」下新建子集合「{name}」')
        else:
            col = HS.ensure_group(name)
            if col is None:
                return {'CANCELLED'}
            HS.set_group_visible(name, True)
            self.report({'INFO'}, f'已创建集合「{name}」')
        _redraw_all()
        return {'FINISHED'}


class CH_OT_groups_init(bpy.types.Operator):
    """初始化角色集合树（body / head / cloth / item / 骨骼 / hair 及头发子组）"""
    bl_idname = 'curve_hair.groups_init'
    bl_label = '初始化角色集合'
    bl_description = ('一键创建角色根空物体 HC_Root 与角色集合树：'
                      'body / head / cloth / item / 骨骼 / hair'
                      '（hair 下含前发 / 侧发 / 后发 / 细节 / 内层 五个子组）。'
                      '只创建还不存在的，已有的不动')
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        # 默认分组都齐了就不能再执行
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
        # 撞重名时直接拒绝 —— 否则会出现两个同名分组
        if HS.get_group(new) is not None:
            self.report({'WARNING'}, f'分组「{new}」已存在')
            return {'CANCELLED'}

        # 先把集合真名改掉；失败时什么都不动（不留下半改状态）
        try:
            col.name = HS.coll_name(new)      # 真名带前缀
        except Exception as e:
            self.report({'WARNING'}, f'改名失败：{e}')
            return {'CANCELLED'}

        # 真名改成功后再更新标记
        col[HS.GROUP_TAG] = new
        # hc_group_id 是【稳定 id】，改名绝不覆盖它
        if HS.GROUP_ID not in col.keys():
            col[HS.GROUP_ID] = new
        # 组内对象的归属标记跟着改（存短名）
        for ob in list(col.objects):
            ob[HS.GROUP_OF] = new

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


class CH_OT_group_toggle_solo(bpy.types.Operator):
    """切换分组的五角星 Solo（累加：不会自动关闭其它组）"""
    bl_idname = 'curve_hair.group_toggle_solo'
    bl_label = '独显集合'

    group: bpy.props.StringProperty(default='')

    def execute(self, context):
        if not self.group:
            return {'CANCELLED'}
        HS.set_group_solo(self.group, not HS.group_solo(self.group))
        _redraw_all()
        return {'FINISHED'}


class CH_OT_group_clear_solo(bpy.types.Operator):
    """清除所有分组的 Solo，恢复各组原本的眼睛开关"""
    bl_idname = 'curve_hair.group_clear_solo'
    bl_label = '取消全部独显'

    def execute(self, context):
        HS.clear_all_solo()
        _redraw_all()
        return {'FINISHED'}


def _group_subtree_objects(col):
    """分组自身及所有后代子分组里的对象（去重、按类型/名字排序）。"""
    if col is None:
        return []
    colls = [col] + HS.descendant_group_colls(col)
    seen = set()
    out = []
    for c in colls:
        for ob in c.objects:
            try:
                pid = ob.as_pointer()
            except Exception:
                pid = id(ob)
            if pid in seen:
                continue
            seen.add(pid)
            out.append(ob)
    out.sort(key=lambda o: (HS.object_type(o) or '', o.name))
    return out


class CH_OT_group_select_objects(bpy.types.Operator):
    """一键选中分组（含后代子组）里的可见对象；再点一次取消选中"""
    bl_idname = 'curve_hair.group_select_objects'
    bl_label = '选中集合对象'

    group: bpy.props.StringProperty(default='')

    def execute(self, context):
        col = HS.get_group(self.group) if self.group else None
        if col is None:
            return {'CANCELLED'}
        vl = context.view_layer
        try:
            view_names = set(vl.objects.keys())
        except Exception:
            view_names = set()

        targets = []
        for ob in _group_subtree_objects(col):
            if HS.is_snapshot(ob) or HS.is_char_root(ob):
                continue
            if HS.object_type(ob) == HS.T_PROFILE:
                continue
            # 不在视图层 / 被隐藏的对象安全跳过（不崩、不改选区）
            try:
                if ob.name not in view_names:
                    continue
                if ob.hide_viewport or ob.hide_get():
                    continue
            except Exception:
                continue
            targets.append(ob)

        if not targets:
            self.report({'WARNING'}, f'集合「{self.group}」里没有可选中的可见对象')
            return {'CANCELLED'}

        if context.mode != 'OBJECT':
            try:
                bpy.ops.object.mode_set(mode='OBJECT')
            except Exception:
                pass

        # 已全部选中 → 取消选中
        all_selected = True
        for ob in targets:
            try:
                if not ob.select_get():
                    all_selected = False
                    break
            except Exception:
                all_selected = False
                break

        if all_selected:
            for ob in targets:
                try:
                    ob.select_set(False)
                except Exception:
                    pass
            self.report({'INFO'}, f'已取消选中「{self.group}」的 {len(targets)} 个对象')
        else:
            for ob in targets:
                try:
                    ob.select_set(True)
                except Exception:
                    pass
            try:
                vl.objects.active = targets[0]
            except Exception:
                pass
            self.report({'INFO'}, f'已选中「{self.group}」的 {len(targets)} 个对象')
        _redraw_all()
        return {'FINISHED'}


class CH_OT_group_actions_menu(bpy.types.Operator):
    """集合行的「更多」菜单：新建子集合 / 改色 / 重命名 / 删除"""
    bl_idname = 'curve_hair.group_actions_menu'
    bl_label = '集合操作'

    group: bpy.props.StringProperty(default='')

    def invoke(self, context, event):
        g = (self.group or '').strip()
        if not g or HS.get_group(g) is None:
            return {'CANCELLED'}
        try:
            color = HS.group_color(g)
        except Exception:
            color = HS.DEFAULT_GROUP_COLOR

        def draw_menu(popup, _context):
            # Blender popup_menu 传入的是 UIPopupMenu，控件必须画在 popup.layout 上
            ml = getattr(popup, 'layout', popup)
            # 全部走 _op() 判空：热重载缺算子时菜单也不能崩
            op = _op(ml, 'curve_hair.group_add',
                     text='新建子集合', icon='ADD')
            if op is not None:
                op.parent = g
            op = _op(ml, 'curve_hair.group_color',
                     text='修改颜色', icon='COLOR')
            if op is not None:
                op.group = g
                op.color = color
            op = _op(ml, 'curve_hair.group_rename',
                     text='重命名', icon='GREASEPENCIL')
            if op is not None:
                op.group = g
            op = _op(ml, 'curve_hair.group_remove',
                     text='删除集合（保留对象）', icon='TRASH')
            if op is not None:
                op.group = g

        context.window_manager.popup_menu(
            draw_menu, title=f'集合：{g}', icon='OUTLINER_COLLECTION')
        return {'FINISHED'}


class CH_OT_group_color(bpy.types.Operator):
    """设置分组颜色（会自动开启「分组着色」并切到实体/物体着色）"""
    bl_idname = 'curve_hair.group_color'
    bl_label = '分组颜色'
    bl_description = ('设置这个分组的颜色。改完会自动开启「分组着色」：'
                      '按颜色写入组内对象的显示色，并把实体模式切到「物体」')
    bl_options = {'REGISTER', 'UNDO'}

    group: bpy.props.StringProperty(default='')
    color: bpy.props.FloatVectorProperty(
        name='颜色', subtype='COLOR', size=3, min=0.0, max=1.0,
        default=(0.5, 0.6, 1.0))

    def invoke(self, context, event):
        # 统一走 HS.group_color() —— 异常长度的 hc_color 不会让面板崩
        if HS.get_group(self.group) is not None:
            self.color = HS.group_color(self.group)
        return context.window_manager.invoke_props_dialog(self, width=240)

    def execute(self, context):
        if not HS.set_group_color(self.group, self.color):
            return {'CANCELLED'}
        _redraw_all()
        return {'FINISHED'}


class CH_OT_color_tint_toggle(bpy.types.Operator):
    """切换「实体模式按分组上色」

    打开：把各分组颜色写进组内对象的 ob.color，并把实体模式着色
          切到「物体」（否则看不到颜色）。
    关闭：只把着色切回「材质」，ob.color 的值保留。
    """
    bl_idname = 'curve_hair.color_tint_toggle'
    bl_label = '分组着色'
    bl_description = ('实体模式下按分组给曲线/网格上不同颜色。'
                      '打开会把分组颜色写入对象颜色并切换实体着色模式')
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        on = not HS.color_tint_enabled()
        n = HS.set_color_tint(on)
        _redraw_all()
        if on:
            self.report({'INFO'},
                        f'已开启分组着色（{n} 个对象）；实体模式已切到「物体」')
        else:
            self.report({'INFO'}, '已关闭分组着色（实体模式切回「材质」）')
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
                if o.type in {'CURVE', 'MESH', 'ARMATURE'}]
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


class CH_OT_view_mode(bpy.types.Operator):
    """切换视图模式：全部 / 只看网格 / 只看曲线"""
    bl_idname = 'curve_hair.view_mode'
    bl_label = '视图模式'
    bl_options = {'REGISTER', 'UNDO'}

    mode: bpy.props.EnumProperty(items=HS.VIEW_MODES,
                                 default=HS.DEFAULT_VIEW_MODE)

    def execute(self, context):
        # 必须【直接调】apply_view_mode —— 不能依赖写 scene[key] 触发 setter。
        # 实测（Blender 5.2）：ID 属性写入 scene['x'] = v 走的是 IDProperty，
        # 【不会】触发 bpy.props 注册的 set()。这里如果只写 key 再指望
        # _view_mode_set，显隐就完全不动（v0.59.0 的 bug，用户报「切换不起作用」）。
        HS.apply_view_mode(self.mode)
        # v0.61.0：细分/着色区的内容跟着模式变（网格↔曲线、全隐藏时隐藏），
        # 所以切完必须重绘，否则面板还是上一模式的样子。
        _redraw_all()
        label = dict((k, lab) for k, lab, _d in HS.VIEW_MODES)[self.mode]
        self.report({'INFO'}, f'视图模式：{label}')
        return {'FINISHED'}


# ---------------------------------------------------------------- 绘制

def _draw_group_row(layout, context, col, depth=0, grp_objs=(),
                    active_ob=None, sel_set=(), solo_on=False):
    """一个分组行（多层树）：缩进 | 箭头 | 眼睛 | 五角星 | 选中指示 | 名字 | 收纳 | 更多

    控件数量严格受控，避免把窄 N 面板挤爆；低频操作（改色 / 新建子集合 /
    重命名 / 删除）全部收进行尾「更多」弹出菜单。
    """
    name = col.get(HS.GROUP_TAG) or HS.short_name(col)   # 短名（不含前缀）

    row = layout.row(align=True)
    # 1) 树形缩进（每层一个空白图标，保持列对齐）
    for _ in range(depth):
        row.label(text='', icon='BLANK1')

    has_kids = (bool(col.objects)
                or any(c.get(HS.GROUP_TAG) for c in col.children))

    # 2) 展开箭头（没有子项时用空白占位）
    if has_kids:
        exp = is_expanded(name)
        op = _op(row, 'curve_hair.group_toggle_expand', text='',
                 icon=('DISCLOSURE_TRI_DOWN' if exp
                       else 'DISCLOSURE_TRI_RIGHT'),
                 emboss=False)
        if op is not None:
            op.group = name
    else:
        row.label(text='', icon='BLANK1')

    # 3) 眼睛（Solo 生效时，非独显组弱化显示，让用户一眼看出被谁压住）
    vis = HS.group_visible(name)
    eff = HS.group_effective_visible(name)
    eye = row.row(align=True)
    eye.active = not (solo_on and not eff)
    op = _op(eye, 'curve_hair.group_toggle_visible', text='',
             icon='HIDE_OFF' if vis else 'HIDE_ON', emboss=False)
    if op is not None:
        op.group = name

    # 4) 五角星 Solo（累加语义，参考 rig_creator）
    is_solo = HS.group_solo(name)
    op = _op(row, 'curve_hair.group_toggle_solo', text='',
             icon='SOLO_ON' if is_solo else 'SOLO_OFF',
             emboss=is_solo, depress=is_solo)
    if op is not None:
        op.group = name

    # 5) 选中指示 & 一键选组（三态：本组活动 / 部分选中 / 未命中）
    grp = set(grp_objs)
    has_active = active_ob is not None and active_ob in grp
    hit_cnt = sum(1 for ob in sel_set if ob in grp)
    all_here = bool(sel_set) and all(ob in grp for ob in sel_set)
    if has_active or all_here:
        ind_icon = 'RESTRICT_SELECT_OFF'
        ind_depress = True
    elif hit_cnt > 0:
        ind_icon = 'INDIRECT_ONLY_ON'
        ind_depress = False
    else:
        ind_icon = 'RESTRICT_SELECT_ON'
        ind_depress = False
    op = _op(row, 'curve_hair.group_select_objects', text='',
             icon=ind_icon, emboss=ind_depress, depress=ind_depress)
    if op is not None:
        op.group = name

    # 6) 名字：活动对象在本组（含子组）时用醒目集合色图标，折叠也一眼定位
    sub = row.row(align=True)
    sub.alignment = 'LEFT'
    sub.active = eff
    sub.label(text=name,
              icon='COLLECTION_COLOR_04' if has_active
              else 'OUTLINER_COLLECTION')

    # 7) 收纳到此组
    op = _op(row, 'curve_hair.move_to_group', text='', icon='IMPORT')
    if op is not None:
        op.group = name

    # 8) 行尾「更多」菜单（不再把色板/删除塞在行内挤宽度）
    op = _op(row, 'curve_hair.group_actions_menu', text='',
             icon='DOWNARROW_HLT', emboss=False)
    if op is not None:
        op.group = name
    return True


def _draw_object_row(layout, context, ob, group_name, depth=1,
                     active_ob=None, sel_set=()):
    """组内对象行：缩进 + 类型图标 + 名字 + 眼睛。

    v0.56.0：用户按 H 的结果会被 capture_user_hide 并入 hc_obj_hidden，
    所以眼睛图标直接反映 desired_visible() 即可 —— H 和对象行眼睛
    现在是同一个开关，不会再出现「视口里看不见但眼睛显示可见」。
    v0.70.0：活动/选中对象高亮，骨架使用 ARMATURE_DATA 图标。
    """
    row = layout.row(align=True)
    for _ in range(max(0, depth)):
        row.label(text='', icon='BLANK1')       # 缩进
    kind = HS.object_type(ob)
    icon = {
        'curve': 'CURVE_DATA',
        'mesh': 'MESH_DATA',
        'ind_mesh': 'MESH_DATA',
        'armature': 'ARMATURE_DATA',
        'profile': 'MOD_CURVE',
    }.get(kind, 'OBJECT_DATA')

    # 刚采纳的对象强制可见：眼睛必须显示「睁开」，否则一点就消失
    want = HS.eye_visible(ob, group_name)   # 插件开关判定（含 H 捕获）
    selected = ob is active_ob or ob in sel_set

    sub = row.row(align=True)
    sub.alignment = 'LEFT'
    sub.active = want
    op = _op(sub, 'curve_hair.select_object', text=ob.name, icon=icon,
             emboss=selected, depress=selected)
    if op is not None:
        op.name = ob.name

    # 眼睛：和 desired_visible 同源
    op = _op(row, 'curve_hair.object_toggle_visible', text='',
             icon='HIDE_OFF' if want else 'HIDE_ON', emboss=False)
    if op is not None:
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
        # 集合被 exclude 时，对象不属于 view_layer.objects —— 设 active 会抛
        # RuntimeError（视图层不包含对象）。先判归属，别让面板崩。
        try:
            in_view_layer = ob.name in context.view_layer.objects
        except Exception:
            in_view_layer = False
        if not in_view_layer:
            self.report({'WARNING'},
                        f'「{ob.name}」所在的集合被排除了，无法选中')
            return {'CANCELLED'}
        if not context.mode == 'OBJECT':
            try:
                bpy.ops.object.mode_set(mode='OBJECT')
            except Exception:
                pass
        # list()：避免边遍历边改选区
        for o in list(context.selected_objects):
            try:
                o.select_set(False)
            except Exception:
                pass
        try:
            ob.select_set(True)
            context.view_layer.objects.active = ob
        except Exception as e:
            self.report({'WARNING'}, f'无法选中「{ob.name}」：{e}')
            return {'CANCELLED'}
        return {'FINISHED'}


class CH_OT_object_toggle_visible(bpy.types.Operator):
    """切换单个对象的显隐（对象级开关）

    v0.56.0：和 3D 视图的 H / Alt+H 是同一个开关 —— 都落到 hc_obj_hidden。
    H 键的结果由 hair_sets.capture_user_hide 捕获并入。
    """
    bl_idname = 'curve_hair.object_toggle_visible'
    bl_label = '切换对象显隐'
    bl_options = {'REGISTER', 'UNDO'}

    name: bpy.props.StringProperty(default='')

    def execute(self, context):
        ob = bpy.data.objects.get(self.name)
        if ob is None:
            return {'CANCELLED'}
        HS.set_object_hidden(ob, HS.eye_visible(ob))
        return {'FINISHED'}


def _op(layout, idname, **kw):
    """安全地建一个布局算子项。

    ``layout.operator()`` 在该 idname 未注册时返回 **None**，直接往上赋属性
    会抛 AttributeError 并让整个面板绘制中断（实测踩过）。
    这里统一兜底：算子缺失时返回 None，调用方按需跳过。
    """
    try:
        return layout.operator(idname, **kw)
    except Exception:
        return None


def draw_mesh_tools(layout, context):
    """细分 / 着色管理区。

    v0.61.0：作用对象跟着【当前视图模式】走，不再是固定的网格：
      MESH  → 管受管网格的细分 + 显示着色
      CURVE → 管受管曲线的细分（曲线没有面级平滑，不显示着色）
      HIDEALL → 整个区不显示
    """
    from . import mesh_tools as MT

    mode = HS.current_view_mode()
    if mode == 'HIDEALL':
        return          # 全隐藏模式不提供细分/着色功能

    targets = MT.subdiv_targets(mode)
    is_curve = (mode == 'CURVE')
    kind_label = '曲线' if is_curve else '网格'
    kind_icon = 'CURVE_DATA' if is_curve else 'MESH_DATA'

    box = layout.box()
    row = box.row(align=True)
    # 明确提示只影响头发集合（body 等其它集合不参与）
    row.label(text=f'头发细分 / 着色 · {kind_label}管理（{len(targets)} 个）',
              icon=kind_icon)
    if not targets:
        col = box.column(align=True)
        col.active = False
        col.label(text=f'还没有受管{kind_label}', icon='INFO')
        return

    # ---- 细分（0/1/2/3 四档。0 = 移除细分修改器）
    has_subdiv = [ob for ob in targets if MT.find_subdiv(ob) is not None]
    row = box.row(align=True)
    row.label(text=f'细分：{len(has_subdiv)}/{len(targets)}',
              icon='MOD_SUBSURF')
    row = box.row(align=True)

    # 当前档位：所有对象层级一致时才点亮，否则一个都不点亮
    cur_level = None
    if len(has_subdiv) == len(targets) and has_subdiv:
        lvs = {MT.subdiv_info(ob)[1] for ob in has_subdiv}
        if len(lvs) == 1:
            cur_level = lvs.pop()
    elif not has_subdiv:
        cur_level = 0

    for lv in (0, 1, 2, 3):
        op = _op(row, 'curve_hair.mesh_subdiv', text=str(lv),
                 depress=(cur_level == lv))
        if op is None:
            continue
        op.levels = lv
        op.render_levels = max(lv, 1)

    # ---- 着色（只有网格才有面级平滑；曲线不显示这一块）
    if not MT.shade_available(mode):
        return

    cur = MT.common_shade_state()
    row = box.row(align=True)
    row.label(text='着色', icon='SHADING_SOLID')
    row = box.row(align=True)
    for m, lab, icon in (
        ('SMOOTH', '平滑', 'MOD_SMOOTH'),
        ('FLAT', '平直', 'MOD_LATTICE'),
        ('AUTO', '自动', 'SHADING_SOLID'),
    ):
        op = _op(row, 'curve_hair.mesh_shade', text=lab,
                 icon=icon, depress=(cur == m))
        if op is None:
            continue
        op.mode = m
        ang = MT.auto_smooth_angle(targets[0])
        op.angle = 30.0 if ang is None else ang


def draw_outliner(layout, context):
    """大纲主体：Solo 提示 → 工具条 → 视图模式 → 多层树 → 轮廓集合 → 统计。"""
    sc = context.scene
    flt = sc.get(FILTER_KEY, '')

    # ---- 只读采集一次当前选择状态（每次重绘只遍历一次 selections）
    active_ob = getattr(context, 'active_object', None)
    try:
        sel_set = set(getattr(context, 'selected_objects', ()) or ())
    except Exception:
        sel_set = set()
    solo_list = HS.solo_groups()
    solo_on = bool(solo_list)

    # ---- 顶部 Solo 状态提示条（累加独显时可一键全部取消）
    if solo_on:
        row = layout.row(align=True)
        row.alert = True
        row.label(text=f'独显中：{len(solo_list)} 个集合', icon='SOLO_ON')
        _op(row, 'curve_hair.group_clear_solo', text='全部取消', icon='X')

    # ---- 视图模式（v0.57.0：全部 → 全部隐藏；独立网格在两种模式都显示）
    box = layout.box()
    box.label(text='视图', icon='RESTRICT_VIEW_OFF')
    row = box.row(align=True)
    cur = HS.current_view_mode()
    for k, lab, _d in HS.VIEW_MODES:
        op = _op(row, 'curve_hair.view_mode', text=lab, depress=(cur == k))
        if op is not None:
            op.mode = k

    # ---- 分组着色开关（v0.65.2：以前是个只有图标的按钮，用户找不到）
    tint_on = HS.color_tint_enabled()
    r = box.row(align=True)
    _op(r, 'curve_hair.color_tint_toggle',
        text='分组着色：开' if tint_on else '分组着色：关',
        icon='CHECKBOX_HLT' if tint_on else 'CHECKBOX_DEHLT',
        depress=tint_on)

    # ---- 工具条（全部走 _op 判空：算子未注册时不崩面板）
    row = layout.row(align=True)
    _op(row, 'curve_hair.create_initial_hair', text='初始化样条',
        icon='CURVE_DATA')
    _op(row, 'curve_hair.group_add', text='新建集合', icon='ADD')
    _op(row, 'curve_hair.move_to_profiles', text='', icon='MOD_CURVE')
    _op(row, 'curve_hair.bake_all_curves', text='', icon='MOD_MESHDEFORM')
    # v0.52.0：去掉「收纳选中」按钮 —— 收纳统一走组行的收纳图标
    # （选中对象后点目标分组行右侧的 IMPORT 图标）

    # 还没有默认分组时，提供一个一键初始化入口
    if HS.missing_default_groups():
        row2 = layout.row(align=True)
        _op(row2, 'curve_hair.groups_init', text='初始化角色集合',
            icon='PRESET')

    # ---- 过滤
    r = layout.row(align=True)
    r.prop(sc, FILTER_KEY, text='', icon='VIEWZOOM')

    # ---- 头发细分 / 着色（只作用于头发集合）
    draw_mesh_tools(layout, context)

    # ---- 多层分组树：先把 iter_group_tree() 的扁平 DFS 组织成父子表
    items = HS.iter_group_tree()
    groups = [it['col'] for it in items]
    by_name = {it['name']: it for it in items}
    children = {}
    for it in items:
        parent = it.get('parent')
        pname = (parent.get(HS.GROUP_TAG)
                 if parent is not None and parent.get(HS.GROUP_TAG)
                 else '')
        children.setdefault(pname or '', []).append(it)
    objs_by_name = {
        it['name']: sorted(it['col'].objects,
                           key=lambda o: (HS.object_type(o) or '', o.name))
        for it in items
    }

    _subtree_cache = {}

    def subtree_objs(name):
        if name in _subtree_cache:
            return _subtree_cache[name]
        out = set(objs_by_name.get(name, ()))
        for child in children.get(name, ()):
            out |= subtree_objs(child['name'])
        _subtree_cache[name] = out
        return out

    _hit_cache = {}

    def subtree_hit(name):
        """自身名命中 OR 直接对象名命中 OR 任意后代节点命中。"""
        if name in _hit_cache:
            return _hit_cache[name]
        res = _matches_filter(name, flt)
        if not res:
            res = any(_matches_filter(ob.name, flt)
                      for ob in objs_by_name.get(name, ()))
        if not res:
            res = any(subtree_hit(ch['name'])
                      for ch in children.get(name, ()))
        _hit_cache[name] = res
        return res

    drawn = [0]

    def draw_node(it):
        name = it['name']
        gcol = it['col']
        depth = it['depth']
        objs = objs_by_name.get(name, [])
        grp_objs = subtree_objs(name)

        if flt:
            if not subtree_hit(name):
                return
            name_hit = _matches_filter(name, flt)
            show_objs = objs if name_hit else [
                ob for ob in objs if _matches_filter(ob.name, flt)]
            _draw_group_row(col, context, gcol, depth=depth,
                            grp_objs=grp_objs, active_ob=active_ob,
                            sel_set=sel_set, solo_on=solo_on)
            drawn[0] += 1
            for ob in show_objs:
                _draw_object_row(col, context, ob, name, depth=depth + 1,
                                 active_ob=active_ob, sel_set=sel_set)
            # 过滤时忽略折叠，保证深层对象一定能搜出来
            for child in children.get(name, ()):
                draw_node(child)
            return

        _draw_group_row(col, context, gcol, depth=depth,
                        grp_objs=grp_objs, active_ob=active_ob,
                        sel_set=sel_set, solo_on=solo_on)
        drawn[0] += 1
        if not is_expanded(name):
            return
        for ob in objs:
            _draw_object_row(col, context, ob, name, depth=depth + 1,
                             active_ob=active_ob, sel_set=sel_set)
        for child in children.get(name, ()):
            draw_node(child)

    col = layout.column(align=True)
    for top in children.get('', ()):
        draw_node(top)

    if not groups:
        layout.label(text='还没有集合，点「新建集合」或「初始化角色集合」开始',
                     icon='INFO')
    elif flt and drawn[0] == 0:
        layout.label(text='没有匹配的集合或对象', icon='INFO')

    # ---- 轮廓集合（统一一个，永不显示）
    pc = HS.profiles_collection(create=False)
    if pc is not None and len(pc.objects):
        layout.separator()
        row = layout.row(align=True)
        row.label(text=f'{HS.PROFILES_COLL_NAME}（永不显示）', icon='MOD_CURVE')
        row.label(text=f'{len(pc.objects)} 个')

    # ---- 底部统计
    layout.separator()
    n_curve = n_mesh = n_alone = 0
    for g in groups:
        for ob in g.objects:
            t = HS.object_type(ob)
            if t == HS.T_CURVE:
                n_curve += 1
            elif t == HS.T_MESH:
                n_mesh += 1
                if HS.is_standalone_mesh(ob):
                    n_alone += 1
    f = layout.row()
    f.active = False
    txt = f'{len(groups)} 个分组 · {n_curve} 条曲线 · {n_mesh} 个网格'
    if n_alone:
        txt += f'（独立 {n_alone}）'
    f.label(text=txt)


# ---------------------------------------------------------------- 面板

class CH_PT_sets(bpy.types.Panel):
    """角色集合大纲（N 面板常驻）"""
    bl_idname = 'CH_PT_sets'
    bl_label = '角色集合'
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = '角色工具'
    # v0.60.0：排到「轮廓 Shape」下面、且保持顺序稳定
    bl_order = 0

    def draw(self, context):
        draw_outliner(self.layout, context)


class CH_OT_outliner_popup(bpy.types.Operator):
    """打开角色集合大纲（弹窗）"""
    bl_idname = 'curve_hair.outliner_popup'
    bl_label = '角色集合大纲'
    bl_description = '打开角色集合大纲：分组管理、显隐、独显、迁移'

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
    CH_OT_group_toggle_solo,
    CH_OT_group_clear_solo,
    CH_OT_group_select_objects,
    CH_OT_group_actions_menu,
    CH_OT_group_color,
    CH_OT_color_tint_toggle,
    CH_OT_move_to_group,
    CH_OT_move_to_profiles,
    CH_OT_view_mode,
    CH_OT_select_object,
    CH_OT_object_toggle_visible,
    CH_OT_outliner_popup,
    CH_PT_sets,
)


def register():
    sc = bpy.types.Scene
    # 幂等挂载：热重载会重复执行 register()，重复 setattr 会覆盖 RNA 定义
    if not hasattr(sc, VIEW_MODE_KEY):
        setattr(sc, VIEW_MODE_KEY, bpy.props.EnumProperty(
            name='视图模式', items=HS.VIEW_MODES,
            default=HS.DEFAULT_VIEW_MODE,
            get=_view_mode_get, set=_view_mode_set))
    if not hasattr(sc, FILTER_KEY):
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
