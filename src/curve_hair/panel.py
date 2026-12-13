"""曲线头发面板（v0.48.0 精简版）。

只保留三个功能：
  - 编辑 shape（轮廓曲线）
  - 实例化 shape（被多条曲线共享时复制一份独享）
  - 热重载插件

其余（三 tab 类型管理、两段轮廓管型、发型创建、标记转网格等）均已移除。
分组管理走「发型集合」面板；版本控制走「版本快照」。
"""

import bpy

from .profiles import selected_curve_profile, curves_using_profile


def _op(layout, idname, **kwargs):
    """layout.operator() 在算子未注册时会返回 None（Blender 5.2 实测），
    直接往上赋属性会让整个面板绘制抛 AttributeError。调用方必须判空。"""
    return layout.operator(idname, **kwargs)


class CH_PT_profile_tools(bpy.types.Panel):
    """编辑 / 实例化当前曲线用的轮廓（shape）"""
    bl_idname = 'CH_PT_profile_tools'
    bl_label = '轮廓 Shape'
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = '角色工具'
    # v0.60.0：移到「发型集合」上面（原来是 1，排在它下面）
    bl_order = -2

    def draw(self, context):
        layout = self.layout
        src_obj, src_prof, src_kind = selected_curve_profile(context)

        # ---- 编辑 shape
        row = layout.row(align=True)
        if src_prof is not None:
            op = _op(row, "curve_hair.edit_curve_profile",
                     text=f"编辑「{src_prof.name}」", icon='MOD_CURVE')
            if op is not None:
                op.profile = src_prof.name
        else:
            row.enabled = False
            row.label(text="选中使用轮廓的曲线后可编辑", icon='INFO')

        # ---- 实例化 shape（只在被多条曲线共享时可用）
        row2 = layout.row(align=True)
        if src_prof is not None:
            n = len(curves_using_profile(src_prof))
            if n > 1:
                op = _op(row2, "curve_hair.profile_instance_for_curve",
                         text=f"实例化 Shape（被 {n} 条共享 → 独享）",
                         icon='DUPLICATE')
                if op is not None:
                    op.profile = src_prof.name
                    if src_obj is not None:
                        op.curve = src_obj.name
            else:
                row2.enabled = False
                row2.label(text=f"「{src_prof.name}」只被 1 条曲线使用",
                           icon='CHECKMARK')
        else:
            row2.enabled = False
            row2.label(text="没有可实例化的轮廓", icon='INFO')

        # ---- 热重载
        layout.separator()
        _op(layout, "curve_hair.hot_reload", text="热重载插件",
            icon='FILE_REFRESH')


classes = (CH_PT_profile_tools,)


def register():
    for c in classes:
        bpy.utils.register_class(c)


def unregister():
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
