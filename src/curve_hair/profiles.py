"""轮廓专属功能：帧编辑器入口、闭合切换、倒角应用、测试路径等。

v0.24.6：轮廓编辑改为在当前 3D 视口就地 modal（profile_frame），不再分割面板、
不再建相机/局部视图——分割出的新面板收不到 modal 鼠标事件（Blender 的事件路由
只在调用算子的那个 area 内）。

通用管理（列表/选择/分组/增删复制）见 items.py；面板入口见 panel.py。
"""

import bpy

from .items import active_item, is_item

# 常量（与 items.TYPE_SPECS 一致，保留供本模块直接引用）
PROFILE_TAG = "hc_profile"
PROFILE_COLLECTION_NAME = "HC_轮廓曲线"


def is_profile(obj):
    return is_item(obj, "profile")


def usage_count(obj):
    """统计有多少曲线把该对象用作倒角轮廓。"""
    n = 0
    for c in bpy.data.curves:
        if getattr(c, "bevel_mode", None) == 'OBJECT' and c.bevel_object == obj:
            n += 1
    return n


def get_profile_collection(context):
    root = bpy.data.collections.get(PROFILE_COLLECTION_NAME)
    if root is None:
        root = bpy.data.collections.new(PROFILE_COLLECTION_NAME)
        context.scene.collection.children.link(root)
    return root


def _active_profile(context):
    return active_item(context, "profile")


class CH_OT_profile_edit_window(bpy.types.Operator):
    """就地调起轮廓帧编辑器：帧画在当前 3D 视口底部，不分割面板、不改相机
    （v0.24.6：分割出的新面板收不到 modal 鼠标事件——事件路由只在调用算子的那个 area）"""
    bl_idname = "curve_hair.profile_edit_window"
    bl_label = "编辑轮廓"
    bl_description = "在当前 3D 视口上以帧交互编辑选中的轮廓（点选/拖动/加点/删点/闭合/多 spline）"

    @classmethod
    def poll(cls, context):
        return is_profile(_active_profile(context)) and context.area is not None             and context.area.type == 'VIEW_3D'

    def execute(self, context):
        prof = _active_profile(context)
        if prof is None:
            self.report({'WARNING'}, "请先选中一条轮廓")
            return {'CANCELLED'}
        # 就地 modal：同一个 area/region，事件路由天然成立。
        # 嵌套调用的模态独立运行；外层 execute 必须返回 FINISHED
        # （返回 RUNNING_MODAL 是非法值，Blender 会取消整个模态）。
        try:
            bpy.ops.curve_hair.profile_frame_edit('INVOKE_DEFAULT')
        except RuntimeError as e:
            self.report({'WARNING'}, f"无法启动轮廓编辑器: {e}")
            return {'CANCELLED'}
        return {'FINISHED'}


class CH_OT_profile_close_window(bpy.types.Operator):
    """结束正在运行的轮廓帧编辑器（同一作用的旧入口保留）"""
    bl_idname = "curve_hair.profile_close_window"
    bl_label = "关闭轮廓编辑器"
    bl_description = "结束轮廓帧编辑器（Enter / Esc 同效）"

    @classmethod
    def poll(cls, context):
        from . import profile_frame
        return profile_frame.STATE.get('op') is not None

    def execute(self, context):
        from . import profile_frame
        op = profile_frame.STATE.get('op')
        if op is None:
            return {'CANCELLED'}
        op._end(context)
        return {'FINISHED'}


class CH_OT_profile_toggle_cyclic(bpy.types.Operator):
    bl_idname = "curve_hair.profile_toggle_cyclic"
    bl_label = "闭合/开放"
    bl_description = "切换轮廓曲线的闭合状态"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return is_profile(_active_profile(context))

    def execute(self, context):
        obj = _active_profile(context)
        for spline in obj.data.splines:
            spline.use_cyclic_u = not spline.use_cyclic_u
        bpy.ops.ed.undo_push(message="切换轮廓闭合")
        return {'FINISHED'}


class CH_OT_profile_apply_bevel(bpy.types.Operator):
    bl_idname = "curve_hair.profile_apply_bevel"
    bl_label = "应用到选中曲线的倒角"
    bl_description = "把当前轮廓设为所有选中曲线对象的倒角轮廓（Object Bevel）"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        if not is_profile(_active_profile(context)):
            return False
        return any(o.type == 'CURVE' for o in context.selected_objects)

    def execute(self, context):
        prof = _active_profile(context)
        count = 0
        for obj in context.selected_objects:
            if obj.type != 'CURVE' or obj.data == prof.data:
                continue
            c = obj.data
            c.dimensions = '3D'
            c.fill_mode = 'FULL'
            c.bevel_mode = 'OBJECT'
            c.bevel_object = prof
            count += 1
        self.report({'INFO'}, f"已将轮廓应用到 {count} 条曲线")
        bpy.ops.ed.undo_push(message="应用倒角轮廓")
        return {'FINISHED'}


class CH_OT_haircurve_apply_bevel(bpy.types.Operator):
    bl_idname = "curve_hair.haircurve_apply_bevel"
    bl_label = "应用轮廓倒角"
    bl_description = "把轮廓面板当前轮廓设为选中的发型曲线的倒角轮廓"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        prof = active_item(context, "profile")
        if not is_profile(prof):
            return False
        # 用 context.selected_objects：已排除集合里的对象调 select_get() 会崩
        return any(is_item(o, "haircurve")
                   for o in getattr(context, 'selected_objects', ()))

    def execute(self, context):
        prof = _active_profile(context)
        count = 0
        for obj in getattr(context, 'selected_objects', ()):
            if not is_item(obj, "haircurve"):
                continue
            c = obj.data
            c.dimensions = '3D'
            c.fill_mode = 'FULL'
            c.bevel_mode = 'OBJECT'
            c.bevel_object = prof
            count += 1
        self.report({'INFO'}, f"已将轮廓应用到 {count} 条发型曲线")
        bpy.ops.ed.undo_push(message="发型曲线应用倒角")
        return {'FINISHED'}


class CH_OT_demo_setup(bpy.types.Operator):
    bl_idname = "curve_hair.demo_setup"
    bl_label = "创建测试路径"
    bl_description = "创建一条 S 形测试路径曲线，并应用当前轮廓为其倒角"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return is_profile(_active_profile(context))

    def execute(self, context):
        prof = _active_profile(context)
        curve = bpy.data.curves.new("测试路径", type='CURVE')
        curve.dimensions = '3D'
        curve.resolution_u = 16
        spline = curve.splines.new('BEZIER')
        spline.bezier_points.add(3)
        coords = [(0.0, 0.0, 0.0), (1.2, 0.9, 0.7), (2.4, -0.6, 1.4), (3.6, 0.5, 2.0)]
        for bp, co in zip(spline.bezier_points, coords):
            bp.co = co
            bp.handle_left_type = 'AUTO'
            bp.handle_right_type = 'AUTO'
        obj = bpy.data.objects.new(curve.name, curve)
        context.scene.collection.objects.link(obj)
        curve.bevel_mode = 'OBJECT'
        curve.bevel_object = prof
        for o in context.selected_objects:
            o.select_set(False)
        obj.select_set(True)
        context.view_layer.objects.active = obj
        bpy.ops.ed.undo_push(message="创建测试路径")
        return {'FINISHED'}


class CH_OT_edit_curve_profile(bpy.types.Operator):
    """编辑选中曲线正在使用的轮廓：把该轮廓设为活动后调起帧编辑器
    （v0.24.7 临时工作流：倒角物体 / Curve to Tube 两种来源都可）"""
    bl_idname = "curve_hair.edit_curve_profile"
    bl_label = "编辑曲线的轮廓"
    bl_description = "编辑选中曲线所用的轮廓（倒角物体或 Curve to Tube 的 Profile Object），帧编辑器就地打开"

    profile: bpy.props.StringProperty()

    @classmethod
    def poll(cls, context):
        return context.area is not None and context.area.type == 'VIEW_3D'

    def execute(self, context):
        from .items import is_item
        prof = bpy.data.objects.get(self.profile) if self.profile else None
        curve_obj = context.active_object if (
            context.active_object is not None
            and context.active_object.type == 'CURVE') else None
        if prof is None:
            # 未指定就按选中曲线反查
            curve_obj, prof, _kind = selected_curve_profile(context)
        if prof is None or prof.type != 'CURVE':
            self.report({'WARNING'}, "没有找到选中曲线使用的轮廓")
            return {'CANCELLED'}
        # 设为轮廓面板的活动项，帧编辑器按活动轮廓工作
        if is_item(prof, 'profile'):
            scene = context.scene
            try:
                names = [o.name for o in bpy.data.objects if o.get('hc_profile')]
                if prof.name in names:
                    scene.hc_profile_index = names.index(prof.name)
            except Exception:
                pass
        # v0.65.3：轮廓集合若在大纲里被「排除」(exclude=True)，对象就不在
        # 当前视图层的 objects 里，直接设 active 会抛
        #   RuntimeError: 视图层 'ViewLayer' 不包含对象 'xxx'
        # 这里先确保它可见可访问，必要时自动把集合的 exclude 关掉。
        ensure_in_view_layer(prof)
        # v0.71.0：曲线编辑模式下直接就地打开帧编辑器。
        # 此时把活动对象切成（通常还是隐藏的）轮廓，会把当前曲线踢出
        # EDIT_CURVE，用户正在编辑的控制点 / 选择状态全部丢失。
        # OBJECT 模式仍保持原有行为（设为活动轮廓，让 N 面板跟着走）。
        if getattr(context, 'mode', 'OBJECT') != 'EDIT_CURVE':
            try:
                context.view_layer.objects.active = prof
            except RuntimeError as e:
                self.report({'WARNING'},
                            f'无法激活轮廓「{prof.name}」：{e}')
                return {'CANCELLED'}
            try:
                prof.select_set(True)
            except RuntimeError:
                pass
        # 把"正在为哪条曲线编辑"带进帧编辑器，供实例化轮廓使用
        curve_name = ''
        if curve_obj is not None and curve_obj != prof:
            p2, _k = profile_source(curve_obj)
            if p2 == prof:
                curve_name = curve_obj.name
        bpy.ops.curve_hair.profile_frame_edit(
            'INVOKE_DEFAULT', profile=prof.name, target_curve=curve_name)
        return {'FINISHED'}


def ensure_in_view_layer(ob):
    """确保对象在当前视图层里可访问（不在就把它所在的集合解除排除）。

    背景：用户可能在大纲里把「HC 轮廓」集合的复选框取消（exclude=True），
    此时集合里的对象不属于 view_layer.objects，任何
    `view_layer.objects.active = ob` 都会抛 RuntimeError。
    轮廓集合本来就该「可见但对象隐藏」，不该被 exclude。

    返回 True 表示现在可访问。
    """
    if ob is None:
        return False
    vl = bpy.context.view_layer
    try:
        if ob.name in vl.objects:
            return True
    except Exception:
        return False

    # 优先用 hair_sets 的专用函数（它知道轮廓集合的位置）
    try:
        from . import hair_sets as HS
        HS.unhide_profile_collection()
    except Exception:
        pass
    try:
        if ob.name in vl.objects:
            return True
    except Exception:
        return False

    # 通用兜底：找出从根到目标集合的整条 LayerCollection 链，
    # 沿途每一层都解除 exclude。只解除目标集合自己是不够的 ——
    # 如果它的父集合被 exclude，对象依然进不了 view layer（用户反馈过）。
    def find_path(lc, target_col, path):
        here = path + [lc]
        try:
            if lc.collection == target_col:
                return here
        except Exception:
            pass
        for ch in lc.children:
            r = find_path(ch, target_col, here)
            if r is not None:
                return r
        return None

    changed = False
    for col in list(getattr(ob, 'users_collection', ()) or ()):
        chain = find_path(vl.layer_collection, col, [])
        if not chain:
            continue
        for node in chain:
            if not getattr(node, 'exclude', False):
                continue
            try:
                node.exclude = False
                changed = True
            except Exception:
                pass
    if changed:
        try:
            vl.update()
        except Exception:
            pass
    try:
        return ob.name in vl.objects
    except Exception:
        return False


def _is_snapshot_obj(ob):
    """快照对象 / 快照里的轮廓副本：它们不该算作"使用轮廓的曲线"。"""
    if ob is None:
        return False
    try:
        return bool(ob.get('hc_snap_of')) or bool(ob.get('hc_snap_profile_copy'))
    except Exception:
        return False


def curves_using_profile(prof):
    """所有正在使用该轮廓对象的曲线（倒角物体或 Curve to Tube 的 Profile Object）。
    跳过版本快照对象（快照的 C&T 指向的是轮廓副本，不参与共享计数）。"""
    if prof is None:
        return []
    out = []
    for ob in bpy.data.objects:
        if ob.type != 'CURVE' or ob is prof:
            continue
        if _is_snapshot_obj(ob):
            continue
        p, _kind = profile_source(ob)
        if p == prof:
            out.append(ob)
    return out


def _input_socket(mod, key):
    """取几何节点修改器的某个输入，兼容「属性访问」与「字典下标」两种形态。"""
    try:
        inputs = mod.properties.inputs
    except Exception:
        return None
    try:
        return inputs[key]
    except Exception:
        pass
    try:
        return getattr(inputs, key)
    except Exception:
        return None


def _socket_get(sock):
    try:
        return sock.value
    except Exception:
        pass
    try:
        return sock['value']
    except Exception:
        return None


def _socket_set(sock, val):
    try:
        sock.value = val
        return True
    except Exception:
        pass
    try:
        sock['value'] = val
        return True
    except Exception:
        return False


def set_curve_profile(curve, prof):
    """把曲线使用的轮廓换成 prof（自动识别倒角 / Curve to Tube 两种来源）。

    与 profile_source() 对称：只在 'Curve to Tube' 节点组里找，跳过
    'Smooth by Angle' 之类的其它几何节点组；Socket_3 / Socket_27 都支持。
    """
    if curve is None:
        return False
    old, kind = profile_source(curve)
    if kind == 'BEVEL':
        try:
            curve.data.bevel_object = prof
            return True
        except Exception:
            return False
    for m in curve.modifiers:
        if m.type != 'NODES' or m.node_group is None:
            continue
        if 'Curve to Tube' not in m.node_group.name:
            continue
        for key in ('Socket_3', 'Socket_27'):
            sock = _input_socket(m, key)
            if sock is None:
                continue
            cur = _socket_get(sock)
            if isinstance(cur, bpy.types.Object):
                if cur is not old:
                    # 这个 socket 指着别的物体，不要抢
                    continue
            elif key == 'Socket_27':
                # Socket_27 常是「Profile Geometry」几何输入，塞物体无意义
                continue
            if _socket_set(sock, prof):
                return True
    return False


def instance_profile(prof, curve):
    """复制 prof 一份，挂到 curve 上，新对象与原轮廓同集合。

    返回新轮廓对象；不需要复制（只有这条曲线在用）时返回 None。
    """
    users = curves_using_profile(prof)
    if len(users) <= 1:
        return None
    # 复制对象【和曲线数据】。注意 bpy Objects.copy() 默认共享 data，
    # 不显式复制数据的话改新轮廓会连带改原轮廓（实测踩过）。
    new_prof = prof.copy()
    from . import marks as MK
    # 自定义属性也会被 copy() 带过来：hc_uid 必须删掉，
    # 否则新轮廓和原轮廓共享同一个 UID（改名/烘焙/快照关联都会串）。
    try:
        if MK.CURVE_UID in new_prof.keys():
            del new_prof[MK.CURVE_UID]
    except Exception:
        pass
    if prof.data is not None:
        new_prof.data = prof.data.copy()
    new_prof.name = f"{prof.name}.独享"
    if new_prof.data is not None:
        new_prof.data.name = new_prof.name
    # 放到与原轮廓相同的集合里
    cols = list(prof.users_collection) or [bpy.context.scene.collection]
    for c in cols:
        if new_prof.name not in c.objects:
            try:
                c.objects.link(new_prof)
            except Exception:
                pass
    # 标记为轮廓项，让它在轮廓面板里也能看到
    if prof.get('hc_profile'):
        new_prof['hc_profile'] = 1
    # 把标记也带过去（hc_marks 存在对象上，copy() 已带；保险起见再同步一次）
    seam, sharp = MK.get_marks(prof)
    if seam or sharp:
        MK.set_marks(new_prof, seam, sharp)
    if not set_curve_profile(curve, new_prof):
        # 改不动就撤销这个复制
        data = new_prof.data
        bpy.data.objects.remove(new_prof, do_unlink=True)
        if data is not None and data.users == 0:
            bpy.data.curves.remove(data)
        return None
    return new_prof


class CH_OT_profile_instance_for_curve(bpy.types.Operator):
    """把共享的轮廓复制一份给当前曲线独享

    仅在轮廓被多条曲线共享时才真正复制；只有一条曲线用它时不做任何事。
    新轮廓与原轮廓放在同一集合里，并把当前曲线的 Curve to Tube（或倒角）
    的轮廓对象换成新的这一个。整个操作只压一步 undo，可 Ctrl+Z 撤销。
    """
    bl_idname = "curve_hair.profile_instance_for_curve"
    bl_label = "实例化轮廓（当前曲线独享）"
    bl_description = ("该轮廓正被多条曲线共享时，复制一份并只给当前曲线使用；"
                      "两条曲线以后就能各自编辑轮廓、互不影响")
    bl_options = {'REGISTER', 'UNDO'}

    profile: bpy.props.StringProperty(default='')
    curve: bpy.props.StringProperty(default='')

    @classmethod
    def poll(cls, context):
        return True

    def execute(self, context):
        prof = bpy.data.objects.get(self.profile) if self.profile else None
        curve = bpy.data.objects.get(self.curve) if self.curve else None
        if prof is None or prof.type != 'CURVE':
            self.report({'WARNING'}, "没有指定要实例化的轮廓")
            return {'CANCELLED'}
        if curve is None:
            from . import profile_frame as PF
            op = PF.STATE.get('op')
            tgt = getattr(op, 'target_curve', '') if op is not None else ''
            if tgt:
                curve = bpy.data.objects.get(tgt)
        if curve is None:
            curve, _p, _k = selected_curve_profile(context)
        if curve is None or curve.type != 'CURVE':
            self.report({'WARNING'}, "没有找到要用该轮廓的曲线")
            return {'CANCELLED'}

        users = curves_using_profile(prof)
        if len(users) <= 1:
            self.report({'INFO'},
                        f"轮廓「{prof.name}」只被 {len(users)} 条曲线使用，"
                        f"不需要实例化")
            return {'CANCELLED'}

        new_prof = instance_profile(prof, curve)
        if new_prof is None:
            self.report({'WARNING'}, "实例化失败：无法把新轮廓指定给该曲线")
            return {'CANCELLED'}

        # 让帧编辑器切到新轮廓上继续编辑（同一次操作，不额外压 undo）
        from . import profile_frame as PF
        op = PF.STATE.get('op')
        if op is not None:
            op.prof = new_prof
            op.snap0 = op._snapshot()
            op.dirty = False
            op.fit = PF.fit_of(op._splines())
            # 交互状态一起清空：历史栈里是【原轮廓】的快照，
            # 留着会让 Ctrl+Z 把原轮廓的点写进新轮廓。
            op.hist = []
            op.xform = None
            op.marquee = None
            op._marquee_cur = None
            op.drag = None
            op.sel = []
            op.hover = None
            op.changed = True
            op.target_curve = curve.name
            if getattr(context, 'area', None) is not None:
                context.area.tag_redraw()
        else:
            # 帧编辑器没开：保持原发型曲线为活动对象。
            # 新轮廓在「HC 轮廓」集合里（可能是被排除/隐藏的集合），
            # 把它设为 active 会在集合被 exclude 时抛 RuntimeError，
            # 未被排除时又会让 N 面板显示轮廓本身而变空。
            try:
                context.view_layer.objects.active = curve
            except Exception:
                pass

        self.report({'INFO'},
                    f"已为「{curve.name}」复制轮廓 →「{new_prof.name}」"
                    f"（原轮廓仍被 {len(users) - 1} 条曲线共用）")
        return {'FINISHED'}


classes = (
    CH_OT_profile_edit_window,
    CH_OT_profile_close_window,
    CH_OT_edit_curve_profile,
    CH_OT_profile_toggle_cyclic,
    CH_OT_profile_apply_bevel,
    CH_OT_haircurve_apply_bevel,
    CH_OT_demo_setup,
    CH_OT_profile_instance_for_curve,
)


def register():
    for c in classes:
        bpy.utils.register_class(c)


def unregister():
    for c in reversed(classes):
        bpy.utils.unregister_class(c)


# ======================= v0.24.7 从选中曲线反查轮廓（临时工作流） =======================

def profile_source(obj):
    """从选中的曲线对象反查它正在用的轮廓对象，两种来源：

    1) 曲线数据 -> 倒角 -> 物体（bevel_mode='OBJECT' + bevel_object）
    2) 曲面添加 Curve to Tube 几何节点修改器（Essentials 资产），
       其 'Profile Object' 输入（Socket_3）指向的物体

    返回 (profile_object, kind)；kind 为 'BEVEL' / 'TUBE' / None。没有轮廓时 (None, None)。
    """
    if obj is None or obj.type != 'CURVE':
        return None, None
    cu = obj.data
    # 1) 原生倒角物体
    if getattr(cu, 'bevel_mode', None) == 'OBJECT' and cu.bevel_object is not None:
        return cu.bevel_object, 'BEVEL'
    # 2) Curve to Tube（NODES 修改器，Profile Object 输入）
    for m in obj.modifiers:
        if m.type != 'NODES' or m.node_group is None:
            continue
        if 'Curve to Tube' not in m.node_group.name:
            continue
        for key in ('Socket_3', 'Socket_27'):          # Profile Object / Profile Geometry
            try:
                item = m.properties.inputs.bl_rna.properties.get(key)
            except Exception:
                item = None
            if item is None:
                continue
            try:
                val = getattr(m.properties.inputs, key).value
            except Exception:
                continue
            if val is not None and isinstance(val, bpy.types.Object) and val.type == 'CURVE':
                return val, 'TUBE'
    return None, None


def selected_curve_profile(context):
    """当前选中的曲线（或活动物体）所用的轮廓对象；找不到返回 (None, None, None)。

    快照对象（hc_snap_of / hc_snap_profile_copy）不算 —— 用户在看版本对比时
    N 面板不该冒出一个"快照用的轮廓"。
    """
    obj = context.active_object
    if obj is None or obj.type != 'CURVE' or _is_snapshot_obj(obj):
        obj = next((o for o in getattr(context, 'selected_objects', ())
                    if o.type == 'CURVE' and not _is_snapshot_obj(o)), None)
    if obj is None:
        return None, None, None
    prof, kind = profile_source(obj)
    return obj, prof, kind
