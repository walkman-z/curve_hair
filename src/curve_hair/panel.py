"""侧边栏 N 面板：轮廓曲线管理列表与入口。"""

import bpy

from .profiles import is_profile, usage_count, _active_profile, _find_editor_window


class CH_UL_profiles(bpy.types.UIList):
    bl_idname = "CH_UL_profiles"

    def filter_items(self, context, data, property):
        flt_flags = [0] * len(data)
        for i, obj in enumerate(data):
            if is_profile(obj):
                flt_flags[i] = self.bitflag_filter
        order = sorted(range(len(data)), key=lambda i: data[i].name.lower())
        return flt_flags, order

    def draw_item(self, context, layout, data, item, icon, active_data, active_propname, index):
        if self.layout_type not in {'DEFAULT', 'COMPACT'}:
            return
        row = layout.row(align=True)
        row.prop(item, "name", text="", emboss=False, icon='CURVE_BEZCURVE')
        row2 = row.row()
        row2.alignment = 'RIGHT'
        row2.enabled = False
        row2.label(text=f"{usage_count(item)} 引用")


class CH_PT_profile_panel(bpy.types.Panel):
    bl_idname = "CH_PT_profile_panel"
    bl_label = "轮廓曲线"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "曲线头发"

    def draw(self, context):
        layout = self.layout
        scene = context.scene

        col = layout.column()
        col.template_list("CH_UL_profiles", "", bpy.data.objects, "", scene, "hc_profile_index")

        # 把列表索引同步到活动轮廓（供操作符使用）
        objs = bpy.data.objects
        idx = scene.hc_profile_index
        if 0 <= idx < len(objs):
            candidate = objs[idx]
            if is_profile(candidate) and scene.hc_active_profile != candidate:
                scene.hc_active_profile = candidate

        prof = _active_profile(context)

        row = col.row(align=True)
        row.operator("curve_hair.profile_new", text="新建", icon='ADD')
        row.operator("curve_hair.profile_duplicate", text="复制", icon='DUPLICATE')
        row.operator("curve_hair.profile_delete", text="删除", icon='X')

        if prof is not None:
            col.prop(prof, "name", text="名称")
            col.label(text=f"被引用：{usage_count(prof)} 条曲线")
            row = col.row(align=True)
            row.operator("curve_hair.profile_toggle_cyclic", icon='MOD_SCREW')
            row.operator("curve_hair.profile_apply_bevel", icon='MOD_CURVE', text="应用到选中曲线倒角")
        else:
            col.label(text="未选择轮廓曲线", icon='INFO')

        col.separator()
        col.operator("curve_hair.demo_setup", icon='PLAY')
        col.separator()

        win_open = _find_editor_window(context.window_manager) is not None
        row = col.row(align=True)
        row.enabled = prof is not None
        row.operator("curve_hair.profile_edit_window",
                     text="聚焦轮廓窗口" if win_open else "打开轮廓窗口",
                     icon='WINDOW')
        sub = row.row(align=True)
        sub.enabled = win_open
        sub.operator("curve_hair.profile_close_window", text="", icon='X')


classes = (
    CH_UL_profiles,
    CH_PT_profile_panel,
)


def register():
    for c in classes:
        bpy.utils.register_class(c)


def unregister():
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
