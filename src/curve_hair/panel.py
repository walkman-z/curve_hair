"""侧边栏 N 面板：轮廓库操作入口。

树形管理（分组/重命名/多选/拖拽归类）全部复用原生大纲；
当前轮廓 = 轮廓库场景中选中的轮廓（在大纲或相机视图中点选）。
"""

import bpy

from .profiles import (
    usage_count,
    _active_profile,
    _find_editor_area,
)


class CH_MT_profile_specials(bpy.types.Menu):
    bl_idname = "CH_MT_profile_specials"
    bl_label = "轮廓特殊操作"

    def draw(self, context):
        layout = self.layout
        layout.operator("curve_hair.profile_duplicate", text="复制当前轮廓", icon='DUPLICATE')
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

        row = layout.row(align=True)
        row.operator("curve_hair.profile_new", text="", icon='ADD')
        row.operator("curve_hair.group_new", text="", icon='COLLECTION_NEW')
        row.operator("curve_hair.profile_delete", text="", icon='REMOVE')
        row.menu("CH_MT_profile_specials", text="", icon='DOWNARROW_HLT')

        if prof is not None:
            col = layout.column()
            col.prop(prof, "name", text="名称")
            col.label(text=f"被引用：{usage_count(prof)} 条曲线")
            row = col.row(align=True)
            row.operator("curve_hair.profile_apply_bevel",
                         icon='MOD_CURVE', text="应用到选中曲线倒角")
        else:
            layout.label(text="在轮廓面板的大纲中点选轮廓", icon='INFO')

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
