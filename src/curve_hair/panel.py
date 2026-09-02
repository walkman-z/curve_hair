"""侧边栏 N 面板：轮廓曲线管理列表与入口。

注意：draw() 内严格只读——Blender 禁止在绘制上下文写 ID 数据
（包括 id["key"] 与 CollectionProperty 写入），所有写入都放在操作符里。
"""

import bpy

from .profiles import (
    is_profile,
    usage_count,
    _active_profile,
    _find_editor_area,
    _profile_names,
)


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

        # 轮廓列表（只读绘制：●=已勾选进入面板视图，点击行=设为编辑目标并切换勾选）
        col = layout.column(align=True)
        for name in _profile_names():
            obj = bpy.data.objects.get(name)
            if obj is None:
                continue
            active = scene.hc_active_profile == obj
            selected = bool(obj.get("hc_selected", False))
            mark = "●" if selected else "○"
            row = col.row(align=True)
            op = row.operator("curve_hair.profile_select",
                              text=f"{mark} {name}  ({usage_count(obj)} 引用)",
                              depress=active)
            op.name = name

        row = col.row(align=True)
        row.operator("curve_hair.profile_select_all", text="全选")
        row.operator("curve_hair.profile_select_none", text="清空")

        row = col.row(align=True)
        row.operator("curve_hair.profile_new", text="新建", icon='ADD')
        row.operator("curve_hair.profile_duplicate", text="复制", icon='DUPLICATE')
        row.operator("curve_hair.profile_delete", text="删除", icon='X')

        if prof is not None:
            col = layout.column()
            col.prop(prof, "name", text="名称")
            row = col.row(align=True)
            row.operator("curve_hair.profile_toggle_cyclic", icon='MOD_SCREW')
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
    CH_PT_profile_panel,
)


def register():
    for c in classes:
        bpy.utils.register_class(c)


def unregister():
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
