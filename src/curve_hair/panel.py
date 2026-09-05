"""侧边栏 N 面板：轮廓曲线管理（形态键风格列表 + 右侧加减/下拉菜单）。

注意：draw() 内严格只读；镜像同步走 depsgraph 事件与一次性定时器。
"""

import bpy

from .profiles import (
    usage_count,
    _active_profile,
    _active_group,
    _find_editor_area,
    _sync_profile_mirror,
    _profile_names,
    _profile_group_name,
    _root_children_names,
)


def _delayed_sync():
    """draw 检测到镜像过期时调度：在 draw 之外完成同步并刷新界面。"""
    try:
        _sync_profile_mirror(bpy.context.scene)
        for w in bpy.context.window_manager.windows:
            for area in w.screen.areas:
                if area.type == 'VIEW_3D':
                    area.tag_redraw()
    except Exception:
        pass
    return None


class CH_UL_profiles(bpy.types.UIList):
    bl_idname = "CH_UL_profiles"

    def filter_items(self, context, data, property):
        """按分组过滤列表（分组=子集合，成员=集合归属）。
        5.2 传入的 data 是宿主 ID（Scene），集合需按属性名取出。"""
        col = getattr(data, property)
        flt = [0] * len(col)
        g = _active_group(context)
        for i, item in enumerate(col):
            obj = bpy.data.objects.get(item.name)
            if obj is None:
                continue
            og = _profile_group_name(obj)
            if g == 'ALL' or (g == 'NONE' and not og) or og == g:
                flt[i] = self.bitflag_filter_item
        order = sorted(range(len(col)), key=lambda i: col[i].name.lower())
        return flt, order

    def draw_item(self, context, layout, data, item, icon, active_data, active_propname, index):
        if self.layout_type not in {'DEFAULT', 'COMPACT'}:
            return
        obj = bpy.data.objects.get(item.name)
        row = layout.row(align=True)
        if obj is None:
            row.label(text=item.name, icon='ERROR')
            return
        # 勾选（是否进入面板视图）
        selected = bool(obj.get("hc_selected", False))
        icn = 'CHECKBOX_HLT' if selected else 'CHECKBOX_DEHLT'
        op = row.operator("curve_hair.profile_select", text="", icon=icn, emboss=False)
        op.name = item.name
        g = _profile_group_name(obj)
        gtext = f"  「{g}」" if g else ""
        row.label(text=f"{item.name}{gtext}  ({usage_count(obj)})")


class CH_MT_group_menu(bpy.types.Menu):
    bl_idname = "CH_MT_group_menu"
    bl_label = "分组"

    def draw(self, context):
        layout = self.layout
        g = _active_group(context)

        def item(name, label):
            icn = 'CHECKMARK' if g == name else 'BLANK1'
            op = layout.operator("curve_hair.group_set", text=label, icon=icn)
            op.name = name

        item('ALL', "全部")
        item('NONE', "未分组")
        layout.separator()
        for name in _root_children_names():
            item(name, name)


class CH_MT_assign_group(bpy.types.Menu):
    bl_idname = "CH_MT_assign_group"
    bl_label = "指定分组"

    def draw(self, context):
        layout = self.layout
        names = _root_children_names()
        if not names:
            layout.label(text="（暂无分组，先点 ＋ 新增）", icon='INFO')
            return
        for name in names:
            op = layout.operator("curve_hair.profile_assign_group", text=name,
                                 icon='FILE_FOLDER')
            op.name = name


class CH_MT_profile_specials(bpy.types.Menu):
    bl_idname = "CH_MT_profile_specials"
    bl_label = "轮廓特殊操作"

    def draw(self, context):
        layout = self.layout
        layout.operator("curve_hair.profile_duplicate", text="复制轮廓", icon='DUPLICATE')
        layout.operator("curve_hair.profile_select_all", text="勾选全部", icon='CHECKBOX_HLT')
        layout.operator("curve_hair.profile_select_none", text="清空勾选", icon='CHECKBOX_DEHLT')
        layout.separator()
        layout.operator("curve_hair.profile_toggle_cyclic", icon='MOD_SCREW')
        layout.operator("curve_hair.profile_apply_bevel", icon='MOD_CURVE')
        layout.separator()
        layout.operator("curve_hair.demo_setup", icon='PLAY')


class CH_PT_profile_panel(bpy.types.Panel):
    bl_idname = "CH_PT_profile_panel"
    bl_label = "轮廓曲线"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "曲线头发"

    def draw(self, context):
        layout = self.layout
        scene = context.scene
        prof = _active_profile(context)

        # 镜像过期时调度一次后台同步（draw 内禁止写数据）
        names = _profile_names()
        if scene.get("hc_profiles_sig") != "|".join(names):
            if not bpy.app.timers.is_registered(_delayed_sync):
                bpy.app.timers.register(_delayed_sync, first_interval=0.0)

        # 分组切换与操作
        col = layout.column()
        g = _active_group(context)
        glabel = {"ALL": "全部", "NONE": "未分组"}.get(g, g)
        row = col.row(align=True)
        row.menu("CH_MT_group_menu", text=f"分组: {glabel}", icon='DOWNARROW_HLT')
        row.operator("curve_hair.group_new", text="", icon='ADD')
        row = col.row(align=True)
        row.menu("CH_MT_assign_group", text="指定分组")
        row.operator("curve_hair.profile_remove_group", text="从分组移除")
        row.operator("curve_hair.group_delete", text="删除分组")

        # 形态键风格：列表 + 右侧 ＋/－/下拉
        row = layout.row()
        row.template_list("CH_UL_profiles", "", scene, "hc_profiles",
                          scene, "hc_profile_index", rows=5)
        col = row.column(align=True)
        col.operator("curve_hair.profile_new", text="", icon='ADD')
        col.operator("curve_hair.profile_delete", text="", icon='REMOVE')
        col.menu("CH_MT_profile_specials", text="", icon='DOWNARROW_HLT')

        if prof is not None:
            col = layout.column()
            col.prop(prof, "name", text="名称")
            col.label(text=f"被引用：{usage_count(prof)} 条曲线")
            row = col.row(align=True)
            row.operator("curve_hair.profile_apply_bevel",
                         icon='MOD_CURVE', text="应用到选中曲线倒角")
        else:
            layout.label(text="未选择轮廓曲线", icon='INFO')

        col = layout.column()
        col.operator("curve_hair.demo_setup", icon='PLAY')

        col.separator()
        win_open = _find_editor_area(context)[1] is not None
        row = col.row(align=True)
        row.enabled = prof is not None
        row.operator("curve_hair.profile_edit_window",
                     text="聚焦轮廓面板" if win_open else "打开轮廓面板",
                     icon='VIEW_ORTHO')
        sub = row.row(align=True)
        sub.enabled = win_open
        sub.operator("curve_hair.profile_close_window", text="", icon='X')


classes = (
    CH_UL_profiles,
    CH_MT_group_menu,
    CH_MT_assign_group,
    CH_MT_profile_specials,
    CH_PT_profile_panel,
)


def register():
    for c in classes:
        bpy.utils.register_class(c)


def unregister():
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
