"""主面板：顶部类型切换（轮廓曲线/发型/发型曲线）+ 各类型管理区。

三类对象共用通用机制（items.py）；profile 类型额外保留轮廓专属功能
（闭合切换/应用倒角/测试路径/聚焦轮廓面板）。
"""

import bpy

from .items import (
    TYPE_SPECS,
    item_group_name,
    root_children_names,
    active_group,
    display_rows,
    active_item,
    mirror_prop,
    index_prop,
)
from .profiles import (
    usage_count,
)
from .hair import hair_method, is_hair
from .items import item_names as _item_names

_TABS = ("profile", "hair", "haircurve")


# ---------- 动态生成每类型的 UIList / 菜单 ----------

class _ItemListMixin:
    ptype = "profile"

    def filter_items(self, context, data, property):
        col = getattr(data, property)
        disp = display_rows(context, self.ptype)
        name_to_i = {col[i].name: i for i in range(len(col))}
        order = [name_to_i[n] for n in disp if n in name_to_i]
        rest = [i for i in range(len(col)) if i not in set(order)]
        flt = [0] * len(col)
        for i in order:
            flt[i] = self.bitflag_filter_item
        return flt, order + rest

    def draw_item(self, context, layout, data, item, icon, active_data,
                  active_propname, index):
        obj = bpy.data.objects.get(item.name)
        if obj is None:
            layout.label(text=item.name, icon='ERROR')
            return
        selected = obj.select_get()
        g = item_group_name(obj, self.ptype)
        gtext = f"  「{g}」" if g else ""
        extra = ""
        if self.ptype in ("profile", "haircurve"):
            extra = f"  ({usage_count(obj)})"
        op = layout.operator("curve_hair.item_select",
                             text=f"{item.name}{gtext}{extra}",
                             depress=selected)
        op.ptype = self.ptype
        op.name = item.name


class _GroupMenuMixin:
    ptype = "profile"

    def draw(self, context):
        layout = self.layout
        g = active_group(context, self.ptype)

        def item(name, label):
            icn = 'CHECKMARK' if g == name else 'BLANK1'
            op = layout.operator("curve_hair.group_set", text=label, icon=icn)
            op.ptype = self.ptype
            op.name = name

        item('ALL', "全部")
        item('NONE', "未分组")
        layout.separator()
        for name in root_children_names(self.ptype):
            item(name, name)


class _AssignMenuMixin:
    ptype = "profile"

    def draw(self, context):
        layout = self.layout
        names = root_children_names(self.ptype)
        if not names:
            layout.label(text="（暂无分组，先点 ＋ 新增）", icon='INFO')
            return
        for name in names:
            op = layout.operator("curve_hair.item_assign_group", text=name,
                                 icon='FILE_FOLDER')
            op.ptype = self.ptype
            op.name = name


def _make_ui_classes():
    """按类型生成 UIList / 分组菜单 / 指定分组菜单类。"""
    out = {}
    for ptype in TYPE_SPECS:
        cap = ptype.capitalize()
        out["ul_" + ptype] = type(
            "CH_UL_%s" % cap, (_ItemListMixin, bpy.types.UIList),
            {"bl_idname": "CH_UL_%s" % cap, "ptype": ptype})
        out["gm_" + ptype] = type(
            "CH_MT_group_%s" % cap, (_GroupMenuMixin, bpy.types.Menu),
            {"bl_idname": "CH_MT_group_%s" % cap, "bl_label": "分组",
             "ptype": ptype})
        out["am_" + ptype] = type(
            "CH_MT_assign_%s" % cap, (_AssignMenuMixin, bpy.types.Menu),
            {"bl_idname": "CH_MT_assign_%s" % cap, "bl_label": "指定分组",
             "ptype": ptype})
    return out


_dyn = _make_ui_classes()


# ---------- 主面板 ----------

class CH_OT_tab_set(bpy.types.Operator):
    bl_idname = "curve_hair.tab_set"
    bl_label = "切换面板"

    tab: bpy.props.StringProperty()

    def execute(self, context):
        context.scene["hc_tab"] = self.tab
        return {'FINISHED'}


def _select_menu_items(layout, ptype):
    op = layout.operator("curve_hair.item_select_all", text="全选",
                         icon='CHECKBOX_HLT')
    op.ptype = ptype
    op = layout.operator("curve_hair.item_select_none", text="清空选择",
                         icon='CHECKBOX_DEHLT')
    op.ptype = ptype


class CH_MT_specials_profile(bpy.types.Menu):
    bl_idname = "CH_MT_specials_Profile"
    bl_label = "轮廓特殊操作"

    def draw(self, context):
        layout = self.layout
        op = layout.operator("curve_hair.item_duplicate", text="复制当前轮廓",
                             icon='DUPLICATE')
        op.ptype = "profile"
        _select_menu_items(layout, "profile")
        layout.separator()
        layout.operator("curve_hair.profile_toggle_cyclic", icon='MOD_SCREW')
        layout.operator("curve_hair.profile_apply_bevel", icon='MOD_CURVE')
        layout.separator()
        layout.operator("curve_hair.demo_setup", icon='PLAY')


class CH_MT_specials_hair(bpy.types.Menu):
    bl_idname = "CH_MT_specials_Hair"
    bl_label = "发型特殊操作"

    def draw(self, context):
        layout = self.layout
        op = layout.operator("curve_hair.item_duplicate", text="复制当前发型",
                             icon='DUPLICATE')
        op.ptype = "hair"
        _select_menu_items(layout, "hair")


class CH_MT_specials_haircurve(bpy.types.Menu):
    bl_idname = "CH_MT_specials_Haircurve"
    bl_label = "发型曲线特殊操作"

    def draw(self, context):
        layout = self.layout
        op = layout.operator("curve_hair.item_duplicate", text="复制当前曲线",
                             icon='DUPLICATE')
        op.ptype = "haircurve"
        _select_menu_items(layout, "haircurve")
        layout.separator()
        layout.operator("curve_hair.haircurve_apply_bevel", icon='MOD_CURVE')


class CH_MT_hair_profiles(bpy.types.Menu):
    bl_idname = "CH_MT_hair_profiles"
    bl_label = "选择轮廓"

    def draw(self, context):
        layout = self.layout
        names = _item_names("profile")
        if not names:
            layout.label(text="（暂无轮廓）", icon='INFO')
            return
        for name in names:
            op = layout.operator("curve_hair.hair_set_profile", text=name,
                                 icon='CURVE_BEZCURVE')
            op.name = name


class CH_PT_main(bpy.types.Panel):
    bl_idname = "CH_PT_main"
    bl_label = "曲线头发"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "曲线头发"

    def draw(self, context):
        layout = self.layout
        scene = context.scene
        tab = scene.get("hc_tab", "profile")

        # 顶部类型切换（UVPackMaster 风格）
        row = layout.row(align=True)
        for t in _TABS:
            op = row.operator("curve_hair.tab_set", text=TYPE_SPECS[t]["label"],
                              depress=(tab == t))
            op.tab = t

        getattr(self, "_draw_" + tab)(context, layout)

        # v0.37.0：热重载（改完代码不用重启 Blender）
        layout.separator()
        layout.operator("curve_hair.hot_reload", text="热重载插件", icon='FILE_REFRESH')

    # ---- 通用区（分组 + 列表） ----

    def _draw_common(self, context, layout, ptype, with_add=True):
        scene = context.scene

        g = active_group(context, ptype)
        glabel = {"ALL": "全部", "NONE": "未分组"}.get(g, g)
        row = layout.row(align=True)
        row.menu("CH_MT_group_%s" % ptype.capitalize(),
                 text=f"分组: {glabel}", icon='DOWNARROW_HLT')
        op = row.operator("curve_hair.group_new", text="", icon='ADD')
        op.ptype = ptype
        row = layout.row(align=True)
        row.menu("CH_MT_assign_%s" % ptype.capitalize(), text="指定分组")
        op = row.operator("curve_hair.item_remove_group", text="从分组移除")
        op.ptype = ptype
        op = row.operator("curve_hair.group_delete", text="删除分组")
        op.ptype = ptype

        row = layout.row()
        row.template_list("CH_UL_%s" % ptype.capitalize(), "",
                          scene, mirror_prop(ptype),
                          scene, index_prop(ptype), rows=5)
        col = row.column(align=True)
        if with_add:
            op = col.operator("curve_hair.item_new", text="", icon='ADD')
            op.ptype = ptype
        op = col.operator("curve_hair.item_delete", text="", icon='REMOVE')
        op.ptype = ptype
        col.menu("CH_MT_specials_%s" % ptype.capitalize(), text="",
                 icon='DOWNARROW_HLT')

        obj = active_item(context, ptype)
        if obj is not None:
            col = layout.column()
            col.prop(obj, "name", text="名称")
            if ptype in ("profile", "haircurve"):
                col.label(text=f"被引用：{usage_count(obj)} 条曲线")

    # ---- 各类型专属区 ----

    def _draw_profile(self, context, layout):
        self._draw_common(context, layout, "profile")
        obj = active_item(context, "profile")
        if obj is not None:
            row = layout.row(align=True)
            row.operator("curve_hair.profile_apply_bevel",
                         icon='MOD_CURVE', text="应用到选中曲线倒角")
        col = layout.column()
        col.operator("curve_hair.demo_setup", icon='PLAY')
        col.separator()
        # ---- 两段轮廓管型（v0.25）----
        from . import tube2 as T2
        box = layout.box()
        box.label(text="两段轮廓管型（根部→梢部）", icon='MOD_THICKNESS')
        act = context.active_object
        if act is not None and act.type == 'CURVE' and not T2.is_tube2(act):
            op = box.operator("curve_hair.hair2_add", text="添加到选中曲线", icon='ADD')
            op.root = obj.name if obj is not None else ''
            op.tip = obj.name if obj is not None else ''
            box.label(text="头尾默认同一轮廓，改成不同即可渐变", icon='INFO')
        elif act is not None and T2.is_tube2(act):
            pr = T2.params(act)
            col2 = box.column(align=True)
            # 根部/梢部：内置轮廓可直接编辑（无需外部物体）
            r = col2.row(align=True)
            r.label(text=f"根：{pr[T2.P_ROOT] or '内置'}")
            if pr[T2.P_ROOT]:
                r.operator("curve_hair.edit_curve_profile", text="", icon='CURVE_DATA').profile = pr[T2.P_ROOT]
            else:
                op = r.operator("curve_hair.hair2_edit_builtin", text="", icon='CURVE_DATA')
                op.which = 'ROOT'
            r = col2.row(align=True)
            r.label(text=f"梢：{pr[T2.P_TIP] or '内置'}")
            if pr[T2.P_TIP]:
                r.operator("curve_hair.edit_curve_profile", text="", icon='CURVE_DATA').profile = pr[T2.P_TIP]
            else:
                op = r.operator("curve_hair.hair2_edit_builtin", text="", icon='CURVE_DATA')
                op.which = 'TIP'
            col2.operator("curve_hair.hair2_apply_builtin",
                          text="应用内置轮廓改动", icon='CHECKMARK').which = 'ROOT'
            col2.label(text="所有 spline 共用这两个轮廓", icon='INFO')
            box.prop(act, f'["{T2.P_SCALE}"]', text="Scale")
            box.prop(act, f'["{T2.P_RINGS}"]', text="Profile Resolution")
            box.prop(act, f'["{T2.P_SMOOTH}"]', text="Shade Smooth")
            box.prop(act, f'["{T2.P_RESAMPLE}"]', text="Resample")
            if act.get(T2.P_RESAMPLE, True):
                row = box.row(align=True)
                row.prop(act, f'["{T2.P_RS_MODE}"]', text="")
                if act.get(T2.P_RS_MODE) == 'COUNT':
                    row.prop(act, f'["{T2.P_RS_COUNT}"]', text="Count")
                else:
                    row.prop(act, f'["{T2.P_RS_LENGTH}"]', text="Length")
            box.prop(act, f'["{T2.P_RADIUS}"]', text="Consider Curve Radius")
            box.prop(act, f'["{T2.P_TWIST}"]', text="Twist")
            row = box.row(align=True)
            row.operator("curve_hair.hair2_rebuild", text="重建", icon='FILE_REFRESH')
            row.operator("curve_hair.hair2_bake", text="烘焙为网格", icon='MESH_DATA')

        # ---- 轮廓点标记 → 转网格自动加锐边/缝合边 ----
        from . import marks as MK
        if obj is not None and obj.type == 'CURVE':
            box2 = layout.box()
            box2.label(text="轮廓点标记（转网格时加到纵边）", icon='EDGESEL')
            seam, sharp = MK.get_marks(obj)
            row2 = box2.row(align=True)
            row2.label(text=f"缝合边标记 {len(seam)} 点 ｜ 锐边标记 {len(sharp)} 点")
            row2.operator("curve_hair.marks_clear", text="", icon='X').profile = obj.name
            box2.label(text="在帧编辑器里点选点后按 S（缝合边）/ R（锐边）", icon='INFO')

        from . import profile_frame
        from .profiles import selected_curve_profile
        running = profile_frame.STATE.get('op') is not None
        src_obj, src_prof, src_kind = selected_curve_profile(context)
        row = col.row(align=True)
        row.enabled = obj is not None or running
        row.operator("curve_hair.profile_edit_window",
                     text="结束轮廓编辑" if running else "编辑轮廓（帧编辑器）",
                     icon='CANCEL' if running else 'CURVE_DATA')
        sub = row.row(align=True)
        sub.enabled = running
        sub.operator("curve_hair.profile_close_window", text="", icon='X')
        # v0.24.7：选中曲线使用的轮廓 → 一键编辑（倒角物体 / Curve to Tube 两种来源）
        row2 = col.row(align=True)
        if src_prof is not None:
            label = f"编辑「{src_prof.name}」（{'倒角' if src_kind == 'BEVEL' else '管型'}）"
            op2 = row2.operator("curve_hair.edit_curve_profile", text=label, icon='MOD_CURVE')
            op2.profile = src_prof.name
        else:
            row2.enabled = False
            row2.label(text="选中使用轮廓的曲线可一键编辑其轮廓", icon='INFO')
        # v0.34.0：该轮廓被多条曲线共享时，复制一份给当前曲线独享
        row3 = col.row(align=True)
        if src_prof is not None:
            from .profiles import curves_using_profile
            n_users = len(curves_using_profile(src_prof))
            if n_users > 1:
                op3 = row3.operator("curve_hair.profile_instance_for_curve",
                                    text=f"实例化轮廓（被 {n_users} 条曲线共享 → 独享）",
                                    icon='DUPLICATE')
                op3.profile = src_prof.name
                if src_obj is not None:
                    op3.curve = src_obj.name
            else:
                row3.enabled = False
                row3.label(text=f"「{src_prof.name}」只被 1 条曲线使用，无需实例化",
                           icon='CHECKMARK')
        else:
            row3.enabled = False
            row3.label(text="轮廓只被一条曲线使用时无需实例化", icon='INFO')

    def _draw_hair(self, context, layout):
        # 三种创建方式
        row = layout.row(align=True)
        op = row.operator("curve_hair.hair_new", text="网格", icon='MESH_DATA')
        op.method = "mesh"
        op = row.operator("curve_hair.hair_new", text="管型", icon='CURVE_DATA')
        op.method = "tube"
        op = row.operator("curve_hair.hair_new", text="几何节点", icon='NODETREE')
        op.method = "gn"

        self._draw_common(context, layout, "hair", with_add=False)

        obj = active_item(context, "hair")
        if obj is None or not is_hair(obj):
            return
        method = hair_method(obj)
        if method == "tube":
            # 轮廓下拉（可随时更换）
            row = layout.row(align=True)
            prof = obj.data.bevel_object
            row.menu("CH_MT_hair_profiles",
                     text=f"轮廓: {prof.name if prof else '无'}",
                     icon='MOD_CURVE')
        if method in ("tube", "gn"):
            row = layout.row(align=True)
            row.operator("curve_hair.hair_convert_mesh", icon='MESH_DATA')
        if method == "tube":
            col = layout.column()
            col.separator()
            win_open = context.window_manager.get("hc_hair_area_ptr") not in (None, "")
            row = col.row(align=True)
            row.operator("curve_hair.hair_focus_panel",
                         text="聚焦发型面板" if win_open else "打开发型聚焦",
                         icon='VIEW_ORTHO')
            sub = row.row(align=True)
            sub.enabled = win_open
            sub.operator("curve_hair.hair_focus_close", text="", icon='X')

    def _draw_haircurve(self, context, layout):
        self._draw_common(context, layout, "haircurve")
        obj = active_item(context, "haircurve")
        if obj is not None:
            row = layout.row(align=True)
            row.operator("curve_hair.haircurve_apply_bevel",
                         icon='MOD_CURVE', text="应用轮廓倒角（当前轮廓）")
        # 曲线有轮廓来源（Curve to Tube 修改器 / 原生倒角物体）：按标记生成网格
        from . import marks as MK
        act = context.active_object
        if act is not None and act.type == 'CURVE':
            prof, kind = MK.curve_profile(act)
            if kind is not None:
                box = layout.box()
                box.label(text="按轮廓标记生成网格对象", icon='MESH_DATA')
                seam, sharp = MK.get_marks(prof)
                box.label(text=f"轮廓「{prof.name}」（{'管型' if kind == 'TUBE' else '倒角'}）："
                               f"缝合 {len(seam)} 点 / 锐边 {len(sharp)} 点")
                box.operator("curve_hair.c2t_bake_marked",
                             text="转为网格（加锐边/缝合边）", icon='MOD_MESHDEFORM')
                box.label(text=f"生成「{act.name}_mesh」，原曲线自动隐藏；再次执行会覆盖",
                          icon='INFO')


classes = (
    CH_OT_tab_set,
    CH_MT_hair_profiles,
    CH_PT_main,
    CH_MT_specials_profile,
    CH_MT_specials_hair,
    CH_MT_specials_haircurve,
) + tuple(_dyn.values())


def register():
    for c in classes:
        bpy.utils.register_class(c)


def unregister():
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
