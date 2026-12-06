"""参考图（三视图）：导入正/侧/后三张参考图 + 身高参考平面。

结构参照用户工程 SoraiSakiUnderWater.blend 里的做法（实测参数）：

  REF/三视图 集合
    refcenter    EMPTY / PLAIN_AXES，世界原点，不缩放不位移（用户自己调）
    frontref     EMPTY / IMAGE，局部 (0, +2, 0)，rotX=90°
    backref      EMPTY / IMAGE，局部 (0, -2, 0)，rotX=90° + rotZ=180°
    sideref      EMPTY / IMAGE，局部 (-2, 0, 0)，rotX=90° + rotZ=90°
    1.61m        MESH 4 顶点平面：(±w, 0, 0) → (±w, 0, 身高)

三张图都挂在 refcenter 下，所以缩放/移动 refcenter 就能整体调整。

用户决定（v0.66.0）：
  · 选一个文件夹，自动找 front.png / side.png / back.png
  · 三张图统一 scale = 1.0，不自动拟合身高
  · 已有 REF/三视图 时直接新建一套（集合带数字后缀，互不干扰）
"""

import os

import bpy

REF_ROOT_NAME = 'REF'
REF_DIR_KEY = 'hc_ref_dir'         # scene：上次选的参考图文件夹
REF_HEIGHT_KEY = 'hc_ref_height'   # scene：上次填的身高
REF_COLL_NAME = '三视图'
CENTER_NAME = 'refcenter'
PLANE_HALF_WIDTH = 2.0         # 身高参考条带半宽（总宽 4m，横跨参考图视野）
HEIGHT_BAND = 0.01             # 身高条带高度 1cm（顶部对齐指定身高）
IMAGE_DISPLAY_SIZE = 5.0       # Image Empty 的 display_size（显示边长基准）
IMAGE_NAMES = ('front', 'side', 'back')


# ---------------------------------------------------------------- 工具

def _find_image(folder, base):
    """在文件夹里找 base.png / base.jpg 等。返回绝对路径或 None。"""
    if not folder or not os.path.isdir(folder):
        return None
    for ext in ('.png', '.PNG', '.jpg', '.JPG', '.jpeg', '.JPEG',
                '.tga', '.exr'):
        p = os.path.join(folder, base + ext)
        if os.path.isfile(p):
            return p
    # 大小写不敏感兜底
    try:
        low = {f.lower(): f for f in os.listdir(folder)}
        for ext in ('.png', '.jpg', '.jpeg', '.tga', '.exr'):
            f = low.get((base + ext).lower())
            if f:
                return os.path.join(folder, f)
    except Exception:
        pass
    return None


def find_three_images(folder):
    """返回 ({'front': path, 'side': path, 'back': path}, 缺失列表)。"""
    found = {}
    missing = []
    for base in IMAGE_NAMES:
        p = _find_image(folder, base)
        if p:
            found[base] = p
        else:
            missing.append(base)
    return found, missing


def _ensure_collection(name, parent=None):
    """取得或创建集合；同名冲突时加数字后缀（绝不复用别人的集合）。"""
    cand = name
    i = 2
    while bpy.data.collections.get(cand) is not None:
        cand = f'{name}.{i:03d}'
        i += 1
    col = bpy.data.collections.new(cand)
    if parent is not None:
        parent.children.link(col)
    else:
        bpy.context.scene.collection.children.link(col)
    return col


def _load_image(path):
    """从磁盘加载图片（已加载同路径则复用）。返回 image 或 None。"""
    abspath = os.path.abspath(path)
    for img in bpy.data.images:
        try:
            if img.filepath and os.path.abspath(bpy.path.abspath(img.filepath)) == abspath:
                return img
        except Exception:
            pass
    try:
        return bpy.data.images.load(abspath, check_existing=True)
    except Exception:
        return None


def _make_ref_empty(name, col, parent, location, rot_z, image,
                    height=None):
    """创建一个显示图片的空物体（朝向原点）。

    height 给定时按「图片全高 = 身高」自动算 scale：
        scale = height / display_size
    依据：Image Empty 的显示高度 = display_size × scale（边长）。
    注：不做 alpha 内容边界分析 —— 按图片全高算，简单可预测。
    """
    ob = bpy.data.objects.new(name, None)
    col.objects.link(ob)
    ob.empty_display_type = 'IMAGE'
    ob.empty_display_size = IMAGE_DISPLAY_SIZE
    if image is not None:
        ob.data = image          # ImageEmpty：直接挂 Image 数据块
    ob.empty_image_offset = (-0.5, -0.5)     # 图片中心对齐空物体原点
    # 只从正面可见（数据 > 侧 > 前），背面看不到
    ob.empty_image_side = 'FRONT'
    # 只在正交视图显示（数据 > 显示于：勾正交、不勾透视）
    ob.show_empty_image_orthographic = True
    ob.show_empty_image_perspective = False
    ob.parent = parent
    ob.location = location
    # 先绕 X 轴立起来，再绕 Z 轴转向原点
    ob.rotation_euler = (1.5707963, 0.0, rot_z)
    if height is not None and height > 0:
        sc = float(height) / IMAGE_DISPLAY_SIZE
    else:
        sc = 1.0
    ob.scale = (sc, sc, sc)
    ob.hide_render = True        # 参考图不该进渲染
    return ob


def _make_height_plane(name, col, height):
    """4 顶点身高参考条带：1cm 高，顶部正好在指定高度。

    v0.66.1：以前是从 z=0 拉伸到 height 的整块平面，太抢视线。
    改成只在顶部做一条 1cm 高的窄带 —— 既标出头顶位置，又几乎不挡模型。
    顶点： (±w, 0, h-0.01) → (±w, 0, h)
    """
    w = PLANE_HALF_WIDTH
    h = float(height)
    band = HEIGHT_BAND             # 0.01 m
    z_bottom = max(0.0, h - band)
    me = bpy.data.meshes.new(name)
    verts = [(-w, 0.0, z_bottom), (w, 0.0, z_bottom),
             (-w, 0.0, h), (w, 0.0, h)]
    faces = [(0, 1, 3, 2)]
    me.from_pydata(verts, [], faces)
    me.update()
    ob = bpy.data.objects.new(name, me)
    col.objects.link(ob)
    ob.display_type = 'TEXTURED'
    ob.hide_render = True
    return ob


# ---------------------------------------------------------------- 主流程

def create_reference_setup(folder, height, ):
    """创建整套参考图设置。返回 dict（含创建出来的对象）。

    folder: 含 front/side/back 图片的目录
    height: 身高（米），用于「1.64m」这类平面命名和高度
    """
    imgs, missing = find_three_images(folder)
    # v0.66.1：front 是必须的；side / back 可以没有 —— 缺了就只建空物体骨架。
    if 'front' not in imgs:
        raise RuntimeError(
            f'文件夹里找不到 front.png（正视图是必须的）\n目录：{folder}')
    # side / back 缺失不报错，后面按需跳过挂图

    # ---- 集合：REF / 三视图
    ref_root = bpy.data.collections.get(REF_ROOT_NAME)
    if ref_root is None:
        ref_root = _ensure_collection(REF_ROOT_NAME)
    ref_col = _ensure_collection(REF_COLL_NAME, parent=ref_root)

    # ---- 父级空物体（世界原点，不缩放不位移）
    center = bpy.data.objects.new(CENTER_NAME, None)
    ref_col.objects.link(center)
    center.empty_display_type = 'PLAIN_AXES'
    center.empty_display_size = 1.0
    center.location = (0.0, 0.0, 0.0)
    center.rotation_euler = (0.0, 0.0, 0.0)
    center.scale = (1.0, 1.0, 1.0)
    center.hide_render = True

    # ---- 参考图（局部坐标 + 朝向原点）
    # front 一定要有；side / back 可能缺失 —— 缺了就只建对应的空物体骨架
    # （不挂图片），这样用户之后补图可以直接把图片拖进空物体。
    made = {}
    # frontref：世界 +Y 2m，rotX90°
    made['front'] = _make_ref_empty(
        'frontref', ref_col, center,
        (0.0, 2.0, 0.0), 0.0, _load_image(imgs['front']),
        height=height)
    # backref：世界 -Y 2m，rotX90° + rotZ180°
    made['back'] = _make_ref_empty(
        'backref', ref_col, center,
        (0.0, -2.0, 0.0), 3.14159265,
        _load_image(imgs['back']) if 'back' in imgs else None,
        height=height)
    # sideref：世界 -X 2m，rotX90° + rotZ90°
    made['side'] = _make_ref_empty(
        'sideref', ref_col, center,
        (-2.0, 0.0, 0.0), 1.5707963,
        _load_image(imgs['side']) if 'side' in imgs else None,
        height=height)

    # ---- 身高参考平面
    plane_name = f'{float(height):g}m'      # 1.61 → '1.61m'，1.6 → '1.6m'
    plane = _make_height_plane(plane_name, ref_col, float(height))

    return {
        'collection': ref_col,
        'root': ref_root,
        'center': center,
        'front': made['front'],
        'side': made['side'],
        'back': made['back'],
        'plane': plane,
        'name': plane_name,
        'missing': [m for m in ('side', 'back') if m not in imgs],
    }


# ---------------------------------------------------------------- 算子

class CH_OT_ref_import(bpy.types.Operator):
    """导入参考图（三视图 + 身高参考）"""
    bl_idname = 'curve_hair.ref_import'
    bl_label = '导入参考图'
    bl_description = ('选一个文件夹，自动创建 REF/三视图 集合、refcenter '
                      '父级空物体、参考图、以及身高参考平面。'
                      'front.png 必须有；side.png / back.png 可以没有')

    def execute(self, context):
        sc = context.scene
        folder = sc.get(REF_DIR_KEY, '')
        height = float(sc.get(REF_HEIGHT_KEY, 1.60))
        if not folder:
            self.report({'WARNING'}, '先在面板里选择参考图文件夹')
            return {'CANCELLED'}
        try:
            r = create_reference_setup(folder, height)
        except Exception as e:
            self.report({'ERROR'}, str(e))
            return {'CANCELLED'}
        # 选中 refcenter，方便立刻缩放/移动
        try:
            for ob in context.selected_objects:
                ob.select_set(False)
            r['center'].select_set(True)
            context.view_layer.objects.active = r['center']
        except Exception:
            pass
        msg = (f'参考图已创建（{r["collection"].name}），'
               f'身高参考「{r["name"]}」。选中 refcenter 可整体缩放/移动')
        miss = r.get('missing') or []
        if miss:
            msg += (f'。缺少 {", ".join(m + ".png" for m in miss)}，'
                    f'对应空物体已建好（可之后拖图进去）')
            self.report({'WARNING'}, msg)
        else:
            self.report({'INFO'}, msg)
        return {'FINISHED'}


class CH_OT_ref_pick_dir(bpy.types.Operator):
    """选择参考图文件夹"""
    bl_idname = 'curve_hair.ref_pick_dir'
    bl_label = '选择参考图文件夹'
    bl_description = '选择包含 front.png / side.png / back.png 的文件夹'

    directory: bpy.props.StringProperty(subtype='DIR_PATH')

    def invoke(self, context, event):
        self.directory = context.scene.get(REF_DIR_KEY, '')
        context.window_manager.fileselect_add(self)
        return {'RUNNING_MODAL'}

    def execute(self, context):
        context.scene[REF_DIR_KEY] = self.directory
        try:
            context.area.tag_redraw()
        except Exception:
            pass
        return {'FINISHED'}


class CH_PT_reference(bpy.types.Panel):
    """参考图：三视图 + 身高参考"""
    bl_idname = 'CH_PT_reference'
    bl_label = '参考图'
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = '曲线头发'
    bl_order = 1

    def draw(self, context):
        layout = self.layout
        sc = context.scene

        # ---- 输入：参考图文件夹 + 身高
        box = layout.box()
        box.label(text='参考图文件夹', icon='FILE_FOLDER')
        row = box.row(align=True)
        if sc.get(REF_DIR_KEY) is None:
            sc[REF_DIR_KEY] = ''
        row.prop(sc, f'["{REF_DIR_KEY}"]', text='', icon='FILE_FOLDER')
        row.operator('curve_hair.ref_pick_dir', text='选择', icon='VIEWZOOM')

        box.separator()
        box.label(text='身高参考', icon='CON_SIZELIMIT')
        if sc.get(REF_HEIGHT_KEY) is None:
            sc[REF_HEIGHT_KEY] = 1.60
        box.prop(sc, f'["{REF_HEIGHT_KEY}"]', text='身高 (m)')

        # 提示：三张图的要求
        folder = sc.get(REF_DIR_KEY, '')
        if folder:
            found, missing = find_three_images(folder)
            if 'front' not in found:
                warn = box.row()
                warn.alert = True
                warn.label(text='缺少 front.png（必须有）', icon='ERROR')
            miss = [m for m in ('side', 'back') if m not in found]
            if miss:
                box.label(text=f'缺少 {", ".join(x + ".png" for x in miss)}'
                               f'（可缺，会建空骨架）', icon='INFO')
            else:
                box.label(text='三张图都找到了', icon='CHECKMARK')
        else:
            box.label(text='还没选文件夹', icon='INFO')

        # ---- 执行
        layout.separator()
        row = layout.row(align=True)
        op = row.operator('curve_hair.ref_import', text='导入参考图',
                          icon='IMAGE_DATA')
        if not folder:
            row.enabled = False

        # ---- 现状
        info = reference_setup_info()
        layout.separator()
        if info:
            box2 = layout.box()
            box2.label(text=f'已有：{info["collection"]}', icon='INFO')
            box2.label(text=f'  身高参考：{info["plane"] or "无"}')
            box2.label(text='  （再导入会新建一套，互不干扰）')
        else:
            layout.label(text='还没有参考图设置', icon='INFO')


def reference_setup_info():
    """当前文件里的参考图设置概况（给面板显示用）。"""
    root = bpy.data.collections.get(REF_ROOT_NAME)
    if root is None:
        return None
    cols = [c for c in root.children]
    if not cols:
        return None
    col = cols[0]
    plane = None
    for ob in col.objects:
        if ob.type == 'MESH' and len(ob.data.vertices) == 4:
            plane = ob.name
            break
    return {'collection': col.name, 'plane': plane,
            'objects': [o.name for o in col.objects]}


classes = (CH_OT_ref_import, CH_OT_ref_pick_dir, CH_PT_reference)


_PROPS_READY = False


def _ensure_scene_props():
    """确保 Scene 上有参考图的输入属性，并把缺省值补上。

    坑：`setattr(Scene, key, prop)` 只是挂 RNA 属性定义，**不会给当前文件
    的 scene 写值**。所以 `scene.get('hc_ref_height')` 第一次是 None，
    面板上 `prop()` 画出来的框可能是空的/不可用。
    这里显式补一次默认值。
    """
    global _PROPS_READY
    sc = bpy.types.Scene
    if not _PROPS_READY or not hasattr(sc, REF_DIR_KEY):
        setattr(sc, REF_DIR_KEY, bpy.props.StringProperty(
            name='参考图文件夹', subtype='DIR_PATH', default=''))
    if not _PROPS_READY or not hasattr(sc, REF_HEIGHT_KEY):
        setattr(sc, REF_HEIGHT_KEY, bpy.props.FloatProperty(
            name='身高 (m)', default=1.60, min=0.3, max=3.0, precision=2))
    _PROPS_READY = True
    _fill_scene_defaults()


def _fill_scene_defaults():
    """给所有 scene 补上默认值（None 会让面板输入框显示不出来）。

    v0.66.3：register() 阶段 bpy.data 还是 _RestrictData（没有 scenes），
    直接遍历会抛 AttributeError。所以先检查数据是否就绪。
    """
    try:
        scenes = bpy.data.scenes
    except Exception:
        return          # 数据还没就绪，等 on_load_post / 面板绘制时再补
    for scene in scenes:
        try:
            if scene.get(REF_DIR_KEY) is None:
                scene[REF_DIR_KEY] = ''
            if scene.get(REF_HEIGHT_KEY) is None:
                scene[REF_HEIGHT_KEY] = 1.60
        except Exception:
            pass


def register():
    for c in classes:
        bpy.utils.register_class(c)
    _ensure_scene_props()


def unregister():
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
    # 热重载时保留 Scene 属性（删除它们会让面板报错，且下次注册会重建）
    # 只有真正禁用插件时才清 —— 这里保守保留。
