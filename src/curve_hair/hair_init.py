"""初始化样条：一键创建可直接编辑的 NURBS 发型曲线。

为什么要这个功能：
  以前新建一条头发曲线要手工做四步 —— 建曲线、加 Curve to Tube 修改器、
  指定轮廓、再把它们收纳进插件集合。这个操作符一步搞定。

形状取自用户工程 hibiki.blend 里的实际用例（NurbsCurve + 它的轮廓），
实测参数（Blender 5.2）：

  曲线 NurbsCurve
    · CURVE / dimensions=3D / resolution_u=12 / render_resolution_u=0
    · 一条 NURBS 样条：4 点、order_u=4、use_endpoint_u=True、不闭合
    · 点 (x, y, z, w=1)：
        (0.0,    -0.156532, 1.544288)
        (0.0,    -0.229628, 1.507747)
        (0.0,    -0.221157, 1.437156)
        (0.0,    -0.179357, 1.394583)
    · use_path=True / twist_mode=MINIMUM / bevel_mode=ROUND / bevel_depth=0
    · 修改器 Curve to Tube（Essentials 资产），关键输入：
        Profile Mode = Custom, Profile Input = Object,
        Profile Object = <轮廓对象>, Profile Resolution = 8,
        Shade Smooth = True, Resample = True, Resample Count = 10,
        Caps = True, Caps Resolution = 12,
        UV Map = True / Name = 'UVMap',
        UV Map Parameter U = 2, V = 0,
        Consider Curve Radius = True

  轮廓（hibiki 里叫 BézierCircle，但类型其实是 POLY）
    · CURVE / dimensions=3D / resolution_u=12
    · 一条 POLY 样条：4 点、闭合
    · 点 (x, y, z=0)：
        (-0.019531,  0.004730)
        (-0.008042, -0.004730)
        ( 0.008042, -0.004730)
        ( 0.019531,  0.004730)

按用户选择（v0.64.0 / v0.70.0）：
  · 已有 hair 总组时新曲线直接进 HC_hair；否则建到角色根集合
  · 轮廓【每次新建独立的一份】（多条曲线各自独享，改形状互不影响）
  · 命名 hair_001 / hair_002 …；轮廓 profile_001 / profile_002 …
"""

import bpy

from . import hair_sets as HS
from . import marks as MK

# ---------------------------------------------------------------- 模板数据

# hibiki.blend 里 NurbsCurve 的 4 个控制点（x, y, z），w 恒为 1
HAIR_POINTS = (
    (0.0, -0.156532, 1.544288),
    (0.0, -0.229628, 1.507747),
    (0.0, -0.221157, 1.437156),
    (0.0, -0.179357, 1.394583),
)

# hibiki.blend 里轮廓（名为 BézierCircle、实为 4 点闭合 POLY）的顶点
PROFILE_POINTS = (
    (-0.019531, 0.004730),
    (-0.008042, -0.004730),
    (0.008042, -0.004730),
    (0.019531, 0.004730),
)

# Curve to Tube 的输入（identifier → 值）。None 表示保持节点组默认值。
# 注意：Profile Mode / Profile Input 是 NodeSocketMenu 类型，
# 存的是【菜单索引整数】而不是字符串（实测写 'Custom' 会变成 None）。
#   菜单 ['Round', 'Custom']      → Custom = 1
#   菜单 ['Object', 'Geometry']   → Object = 0
# hibiki.blend 里实测值就是 1 和 0。
C2T_INPUTS = {
    'Socket_4': 1,              # Profile Mode = Custom（索引 1）
    'Socket_26': 0,             # Profile Input = Object（索引 0）
    'Socket_2': 8,              # Profile Resolution
    'Socket_11': True,          # Shade Smooth
    'Socket_36': True,          # Resample
    'Socket_33': 10,            # Resample Count
    'Socket_39': True,          # Caps
    'Socket_28': 12,            # Caps Resolution
    'Socket_31': True,          # UV Map
    'Socket_17': 'UVMap',       # UV Map Name
    'Socket_19': 2,             # UV Map Parameter U
    'Socket_20': 0,             # UV Map Parameter V
    'Socket_29': True,          # Consider Curve Radius
}

ESSENTIALS = ('assets', 'nodes', 'geometry_nodes_essentials.blend')
C2T_GROUP_NAME = MK.C2T_NAME          # 'Curve to Tube'


# ---------------------------------------------------------------- 节点组

def ensure_c2t_group():
    """拿到 Curve to Tube 节点组（文件里没有就从 Essentials 资产加载）。

    返回 (node_group, error)。拿不到时 error 是给用户看的说明。
    """
    # 1) 文件里已有（用户可能已经用过）—— 只认 GEOMETRY 节点组。
    #    同名 Shader/Compositor 节点组（用户自己的资产）不能被误当成 C&T。
    for ng in bpy.data.node_groups:
        if ng.type == 'GEOMETRY' and ng.name == C2T_GROUP_NAME:
            return ng, None
    for ng in bpy.data.node_groups:
        if ng.type == 'GEOMETRY' and C2T_GROUP_NAME in ng.name:
            return ng, None
    # 2) 从 Blender 自带的 Essentials 资产加载
    try:
        import os
        path = os.path.join(bpy.utils.system_resource('DATAFILES'), *ESSENTIALS)
        if not os.path.exists(path):
            return None, (f'找不到 Blender 自带的几何节点资产：\n{path}')
        name = None
        before = {g.as_pointer() for g in bpy.data.node_groups}
        with bpy.data.libraries.load(path, link=False) as (src, dst):
            # 精确同名优先，避免加载到别的「Curve to Tube ...」变体
            names = [n for n in src.node_groups if n == C2T_GROUP_NAME]
            if not names:
                names = [n for n in src.node_groups if C2T_GROUP_NAME in n]
            if names:
                name = names[0]
                dst.node_groups = [name]
        # 同名 Shader 节点组占着名字时，Blender 会把加载的几何节点组改名
        # （Curve to Tube.001），所以不能按名字取 —— 用加载前后的差集找。
        loaded = [g for g in bpy.data.node_groups
                  if g.as_pointer() not in before]
        ng = None
        for g in loaded:
            if g.type == 'GEOMETRY' and C2T_GROUP_NAME in g.name:
                ng = g
                break
        if ng is None and name:
            cand = bpy.data.node_groups.get(name)
            if cand is not None and cand.type == 'GEOMETRY':
                ng = cand
        if ng is None:
            return None, '没能从 Essentials 资产里加载 Curve to Tube 节点组'
        return ng, None
    except Exception as e:
        return None, f'加载 Curve to Tube 失败：{e}'


# ---------------------------------------------------------------- 命名

def next_named(prefix, width=3):
    """生成 prefix_001 这样不重名的名字。"""
    i = 1
    while True:
        nm = f'{prefix}_{i:0{width}d}'
        if bpy.data.objects.get(nm) is None:
            return nm
        i += 1


# ---------------------------------------------------------------- 构建

def _make_profile(name):
    """建一条 4 点闭合 POLY 轮廓（形状与 hibiki 里的一致）。"""
    cu = bpy.data.curves.new(name, 'CURVE')
    cu.dimensions = '3D'
    cu.resolution_u = 12
    cu.render_resolution_u = 0
    sp = cu.splines.new('POLY')
    sp.points.add(len(PROFILE_POINTS) - 1)
    for i, (x, y) in enumerate(PROFILE_POINTS):
        sp.points[i].co = (x, y, 0.0, 1.0)
    sp.use_cyclic_u = True
    ob = bpy.data.objects.new(name, cu)
    HS.tag_object(ob, HS.T_PROFILE)
    return ob


def _make_hair(name):
    """建一条 4 点 NURBS 发型曲线（不闭合、端点打开）。"""
    cu = bpy.data.curves.new(name, 'CURVE')
    cu.dimensions = '3D'
    cu.resolution_u = 12
    cu.render_resolution_u = 0
    cu.use_path = True
    cu.twist_mode = 'MINIMUM'
    cu.twist_smooth = 0.0
    cu.bevel_mode = 'ROUND'
    cu.bevel_depth = 0.0
    cu.bevel_resolution = 4

    sp = cu.splines.new('NURBS')
    sp.points.add(len(HAIR_POINTS) - 1)
    for i, (x, y, z) in enumerate(HAIR_POINTS):
        sp.points[i].co = (x, y, z, 1.0)
    sp.use_cyclic_u = False
    sp.order_u = 4
    sp.use_endpoint_u = True
    sp.resolution_u = 12

    ob = bpy.data.objects.new(name, cu)
    return ob


def _attach_c2t(hair_ob, prof_ob, ng):
    """给曲线挂 Curve to Tube 修改器并设置输入。"""
    mod = hair_ob.modifiers.new(C2T_GROUP_NAME, 'NODES')
    mod.node_group = ng
    inputs = mod.properties.inputs
    for ident, val in C2T_INPUTS.items():
        try:
            inputs[ident]['value'] = val
        except Exception:
            # 少数输入是 object 引用，单独处理
            pass
    # Profile Object 要按 identifier 写对象引用；绑定不上就明确失败，
    # 不能静默吞掉（否则用户得到一条没有轮廓、烘不出管体的曲线）。
    try:
        inputs['Socket_3']['value'] = prof_ob
    except Exception:
        try:
            mod.properties.inputs['Socket_3'] = prof_ob
        except Exception as e:
            raise RuntimeError(f'无法把轮廓绑定到 Curve to Tube：{e}')
    return mod


def _discard_curve_object(ob):
    """删除中途创建失败的曲线对象及其数据块（不留孤儿）。"""
    if ob is None:
        return
    data = getattr(ob, 'data', None)
    try:
        bpy.data.objects.remove(ob, do_unlink=True)
    except Exception:
        pass
    if data is not None:
        try:
            if data.users == 0:
                bpy.data.curves.remove(data)
        except Exception:
            pass


def _sync_new_curve_color(hair):
    """分组着色开启时，新曲线同步默认色（根集合未分组对象）。"""
    if not HS.color_tint_enabled():
        return
    try:
        rgb = HS.DEFAULT_GROUP_COLOR
        if HS._ORIG_COLOR_KEY not in hair.keys():
            hair[HS._ORIG_COLOR_KEY] = [float(c) for c in hair.color]
        hair.color = (rgb[0], rgb[1], rgb[2], 1.0)
    except Exception:
        pass


def create_initial_hair():
    """创建一个初始化发型曲线（含独立轮廓 + C&T 修改器）。

    返回 dict：
      {'hair': 曲线对象, 'profile': 轮廓对象, 'group': 所在集合名}
    失败时抛 RuntimeError（由调用方转成 report）。
    """
    ng, err = ensure_c2t_group()
    if ng is None:
        raise RuntimeError(err or 'Curve to Tube 节点组不可用')

    # v0.69.0：先安全退出编辑模式，否则连续两次调用 / 从 Cube 的 EDIT_MESH
    # 调用时会把旧对象留在编辑态，切选中还可能跨类型同时处于 EDIT。
    if bpy.context.mode != 'OBJECT':
        try:
            bpy.ops.object.mode_set(mode='OBJECT')
        except Exception:
            pass

    root = HS.root_collection(create=True)
    if root is None:
        raise RuntimeError('无法创建角色根集合「HC 角色」')
    pcol = HS.profiles_collection(create=True)
    # v0.70.0：已有头发总组时直接建到 HC_hair 下（并打归属标记），
    # 否则沿用旧行为建到角色根集合。
    hair_col = HS.hair_root_collection()

    hair_name = next_named('hair')
    prof_name = next_named('profile')

    prof = None
    hair = None
    try:
        prof = _make_profile(prof_name)
        hair = _make_hair(hair_name)

        # 轮廓进「HC 轮廓」集合（永不显示）
        for c in list(prof.users_collection):
            c.objects.unlink(prof)
        if pcol is not None:
            pcol.objects.link(prof)
        else:
            root.objects.link(prof)

        # 曲线进头发总组（存在时）或根集合
        for c in list(hair.users_collection):
            c.objects.unlink(hair)
        if hair_col is not None:
            hair_col.objects.link(hair)
        else:
            root.objects.link(hair)

        # 标记 + 显隐
        HS.tag_object(hair, HS.T_CURVE)
        if hair_col is not None:
            hair[HS.GROUP_OF] = (hair_col.get(HS.GROUP_TAG)
                                 or HS.short_name(hair_col))
        prof.hide_viewport = True
        prof.hide_render = True
        # 曲线：让用户立刻能看见并编辑（不受当前视图模式影响）
        hair.hide_viewport = False
        hair.hide_render = False
        try:
            hair.hide_set(False)
        except Exception:
            pass
        try:
            hair[HS.JUST_ADOPTED] = True
        except Exception:
            pass

        _attach_c2t(hair, prof, ng)

        # 确保轮廓集合没被大纲排除（否则里面对象不可访问）
        try:
            HS.unhide_profile_collection()
        except Exception:
            pass

        _sync_new_curve_color(hair)

        # v0.70.0：场景已有 HC_Root 时自动挂入（轮廓绝不挂）
        try:
            HS.attach_to_char_root(hair, create_root=False)
        except Exception:
            pass

        # 登记，避免被 adopt_new_objects 误处理
        try:
            HS._remember(hair, prof)
            HS.prime_user_hide()
        except Exception:
            pass

        # 选中并进入编辑态的关键一步：设为活动对象
        try:
            for ob in list(bpy.context.selected_objects):
                ob.select_set(False)
            hair.select_set(True)
            bpy.context.view_layer.objects.active = hair
        except Exception:
            pass
    except Exception:
        # 中途失败：清掉已创建的对象/数据块，不留孤儿
        _discard_curve_object(hair)
        _discard_curve_object(prof)
        raise

    return {'hair': hair, 'profile': prof,
            'group': HS.short_name(hair_col) if hair_col is not None
            else HS.short_name(root)}


# ---------------------------------------------------------------- 算子

class CH_OT_create_initial_hair(bpy.types.Operator):
    """创建一条初始化发型曲线（自带轮廓与 Curve to Tube 修改器）"""
    bl_idname = 'curve_hair.create_initial_hair'
    bl_label = '初始化样条'
    bl_description = ('一键创建可直接编辑的发型曲线：4 点 NURBS 样条 + '
                      '独立的 4 点闭合轮廓 + Curve to Tube 修改器。'
                      '已有 hair 总组时曲线进 HC_hair，轮廓进「HC 轮廓」')
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        try:
            r = create_initial_hair()
        except Exception as e:
            self.report({'ERROR'}, str(e))
            return {'CANCELLED'}
        hair = r['hair']
        # 试图进入编辑模式，方便直接拖动点
        try:
            bpy.ops.object.mode_set(mode='EDIT')
        except Exception:
            pass
        self.report({'INFO'},
                    f'已创建「{hair.name}」（轮廓「{r["profile"].name}」）')
        return {'FINISHED'}


classes = (CH_OT_create_initial_hair,)


def register():
    for c in classes:
        bpy.utils.register_class(c)


def unregister():
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
