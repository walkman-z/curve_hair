"""侧边栏 N 面板：轮廓曲线管理（HC_轮廓曲线 集合树形结构 + 分组管理）。

注意：draw() 内严格只读；所有写入都在操作符中完成。
"""

import bpy

from .profiles import (
    is_profile,
    usage_count,
    _active_profile,
    _collapsed_set,
    _find_editor_area,
    _group_target,
)


def _profiles_of(coll):
    return sorted((o for o in coll.objects if is_profile(o)), key=lambda o: o.name)


def _child_groups(coll):
    return sorted(coll.children, key=lambda c: c.name)


class CH_UL_profile_tree:
    """集合树绘制辅助（在面板 draw 中调用）。"""

    def __init__(self, context):
        self.context = context
        self.active = _active_profile(context)
        self.target = _group_target(context)
        self.collapsed = _collapsed_set(context)

    def draw(self, layout, coll, depth):
        # 当前层级直属轮廓（根层级顶格，分组内轮廓缩进一级）
        for obj in _profiles_of(coll):
            self._draw_profile(layout, obj, depth)
        # 分组（子集合）
        for child in _child_groups(coll):
            self._draw_group(layout, child, depth)
            if child.name not in self.collapsed:
                self.draw(layout, child, depth + 1)

    def _pad(self, row, depth):
        if depth:
            row.label(text="    " * depth)

    def _draw_profile(self, layout, obj, depth):
        row = layout.row(align=True)
        self._pad(row, depth)
        selected = bool(obj.get("hc_selected", False))
        icn = 'CHECKBOX_HLT' if selected else 'CHECKBOX_DEHLT'
        op = row.operator("curve_hair.profile_select", text="", icon=icn, emboss=False)
        op.name = obj.name
        active = self.active == obj
        act = row.operator("curve_hair.profile_activate",
                           text=f"{obj.name}  ({usage_count(obj)})",
                           depress=active, emboss=False)
        act.name = obj.name

    def _draw_group(self, layout, coll, depth):
        collapsed = coll.name in self.collapsed
        empty = not (coll.objects or coll.children)
        row = layout.row(align=True)
        self._pad(row, depth)
        op = row.operator("curve_hair.group_toggle_collapse", text="",
                          icon=('DISCLOSURE_TRI_RIGHT' if collapsed
                                else 'DISCLOSURE_TRI_DOWN'), emboss=False)
        op.name = coll.name
        tgt = row.operator("curve_hair.group_set_target", text=coll.name,
                           depress=(self.target == coll.name), emboss=False)
        tgt.name = coll.name
        if empty:
            dop = row.operator("curve_hair.group_delete", text="",
                               icon='X', emboss=False)
            dop.name = coll.name


class CH_MT_profile_specials(bpy.types.Menu):
    bl_idname = "CH_MT_profile_specials"
    bl_label = "轮廓特殊操作"

    def draw(self, context):
        layout = self.layout
        layout.operator("curve_hair.profile_duplicate", text="复制当前轮廓", icon='DUPLICATE')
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
        prof = _active_profile(context)

        # 顶部按钮行：＋轮廓 ＋分组 －删除当前 ▼特殊
        row = layout.row(align=True)
        row.operator("curve_hair.profile_new", text="", icon='ADD')
        row.operator("curve_hair.group_new", text="", icon='COLLECTION_NEW')
        row.operator("curve_hair.profile_delete", text="", icon='REMOVE')
        row.menu("CH_MT_profile_specials", text="", icon='DOWNARROW_HLT')

        # 集合树（HC_轮廓曲线 及其分组/轮廓）
        box = layout.box()
        tree = CH_UL_profile_tree(context)
        root = bpy.data.collections.get("HC_轮廓曲线")
        if root is not None:
            tree.draw(box, root, 0)
        else:
            box.label(text="尚未创建轮廓（点 ＋ 新建）", icon='INFO')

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
    CH_MT_profile_specials,
    CH_PT_profile_panel,
)


def register():
    for c in classes:
        bpy.utils.register_class(c)


def unregister():
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
