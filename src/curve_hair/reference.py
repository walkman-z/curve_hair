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
  · 参考图按「图片显示高度 = 指定身高」自动缩放（v0.66.5 起）
  · 已有 REF/三视图 时直接新建一套（集合带数字后缀，互不干扰）

v0.68.0 修复：
  · 文件夹支持 `//refs\\` 相对路径（保存 .blend 后仍能找到图片）
  · 损坏 / 0×0 图片会被拦截，不再静默创建无图 frontref
  · 横屏（非正方形）图按最长边换算，实际显示高度严格等于身高
  · REF 根集合带 `hc_ref_root` 标记，绝不复用用户自己的同名集合
"""

import os

import bpy

REF_ROOT_NAME = 'REF'
REF_DIR_KEY = 'hc_ref_dir'         # scene：上次选的参考图文件夹
REF_HEIGHT_KEY = 'hc_ref_height'   # scene：上次填的身高
REF_COLL_NAME = '三视图'
REF_ROOT_TAG = 'hc_ref_root'       # REF 根集合标记：这是插件创建的
CENTER_NAME = 'refcenter'
PLANE_HALF_WIDTH = 2.0         # 身高参考条带半宽（总宽 4m，横跨参考图视野）
HEIGHT_BAND = 0.01             # 身高条带高度 1cm（顶部对齐指定身高）
IMAGE_DISPLAY_SIZE = 5.0       # Image Empty 的 display_size（对应图片【最长边】）
IMAGE_NAMES = ('front', 'side', 'back')
DEFAULT_HEIGHT = 1.60          # 身高兜底值（米）


# ---------------------------------------------------------------- 工具

def _abs_folder(folder):
    """把可能含 `//` 的相对路径（保存 .blend 后常见）转成绝对路径。"""
    if not folder:
        return ''
    try:
        return bpy.path.abspath(folder)
    except Exception:
        return folder


def _find_image(folder, base):
    """在文件夹里找 base.png / base.jpg 等。返回绝对路径或 None。

    folder 允许是 `//refs\\` 这类相对路径 —— 先转绝对路径再查磁盘，
    否则保存 .blend 后当前工作目录变化就找不到图片。
    大小写不敏感兜底时必须确认候选是【文件】：同名的子目录
    （例如 `front.png/`）不能被误判成图片。
    """
    folder = _abs_folder(folder)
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
            if not f:
                continue
            cand = os.path.join(folder, f)
            if os.path.isfile(cand):
                return cand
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


# draw() 每次重绘都会问「三张图找到了吗」；按 (绝对路径, 目录 mtime) 缓存，
# 目录内容没变就不重复 os.listdir / os.path.isfile（视口重绘很频繁）。
_FIND_CACHE = {}
_FIND_CACHE_MAX = 8


def find_three_images_cached(folder):
    """find_three_images 的轻量缓存版（给面板 draw() 用）。"""
    folder = _abs_folder(folder)
    if not folder:
        return find_three_images(folder)
    try:
        mtime = os.stat(folder).st_mtime_ns
    except Exception:
        return find_three_images(folder)
    key = (os.path.normcase(os.path.abspath(folder)), mtime)
    hit = _FIND_CACHE.get(key)
    if hit is not None:
        return hit
    res = find_three_images(folder)
    if len(_FIND_CACHE) >= _FIND_CACHE_MAX:
        _FIND_CACHE.clear()
    _FIND_CACHE[key] = res
    return res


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


def _link_to_scene(col):
    """确保集合链接到当前场景（否则创建完的参考图在视口里根本看不到）。"""
    if col is None:
        return
    try:
        children = bpy.context.scene.collection.children
        if children.get(col.name) is None:
            children.link(col)
    except Exception:
        pass


def _find_ref_root():
    """按 hc_ref_root 标记找插件自己的 REF 根集合。"""
    for col in bpy.data.collections:
        try:
            if col.get(REF_ROOT_TAG):
                return col
        except Exception:
            pass
    return None


def _ensure_ref_root():
    """取得/创建 REF 根集合。

    只认 `hc_ref_root` 标记：用户自己的同名 `REF` 集合没有标记，
    绝不复用（_ensure_collection 会编号避让，如 REF.002）。
    返回的集合一定链接在当前场景里。
    """
    root = _find_ref_root()
    if root is None:
        root = _ensure_collection(REF_ROOT_NAME)
        root[REF_ROOT_TAG] = True
    _link_to_scene(root)
    return root


def _load_image(path):
    """从磁盘加载图片（已加载同路径则复用）。返回 image 或 None。

    损坏 / 无权限 / 0×0 的图片会被拦截：Blender 有时能「加载成功」但
    尺寸是 0，挂到 Image Empty 上就是一个看不见的空图（却报告成功）。
    """
    if not path:
        return None
    abspath = os.path.abspath(_abs_folder(path))
    for img in bpy.data.images:
        try:
            if (img.filepath
                    and os.path.abspath(bpy.path.abspath(img.filepath)) == abspath
                    and img.size[0] > 0 and img.size[1] > 0):
                return img
        except Exception:
            pass
    try:
        img = bpy.data.images.load(abspath, check_existing=True)
    except Exception:
        return None
    if img is None:
        return None
    try:
        w, h = img.size
    except Exception:
        w = h = 0
    if w <= 0 or h <= 0:
        # 无效 Image 数据块不能留在文件里
        try:
            bpy.data.images.remove(img)
        except Exception:
            pass
        return None
    return img


def _image_scale_for_height(image, height):
    """算 Image Empty 的 scale，使【图片实际显示高度】等于 height。

    Blender 的 empty_display_size 对应图片【最长边】max(w, h)：
      · 竖屏 / 正方形（h >= w）：显示高度 = display_size × scale
            scale = height / display_size
      · 横屏（w > h）：显示宽度 = display_size × scale，
        Empty 显示高度 = display_size × scale × (h / w)
            scale = height / display_size × (w / h)
    这样横屏、竖屏、正方形图的显示高度都严格等于 height。
    """
    if height is None or height <= 0:
        return 1.0
    base = float(height) / IMAGE_DISPLAY_SIZE
    if image is None:
        return base
    try:
        w, h = image.size
    except Exception:
        return base
    if w > 0 and h > 0 and w > h:
        return base * (float(w) / float(h))
    return base


def _make_ref_empty(name, col, parent, location, rot_z, image,
                    height=None):
    """创建一个显示图片的空物体（朝向原点）。

    height 给定时按「图片实际显示高度 = 身高」自动算 scale
    （见 _image_scale_for_height；横屏图会按宽高比补偿）。
    注：不做 alpha 内容边界分析 —— 按图片外框算，简单可预测。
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
    sc = _image_scale_for_height(image, height)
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

    folder: 含 front/side/back 图片的目录（支持 `//refs\\` 相对路径）
    height: 身高（米），用于「1.64m」这类平面命名和显示高度
    """
    folder = _abs_folder(folder)
    try:
        height = float(height)
    except Exception:
        height = 0.0
    if height <= 0:
        raise ValueError(f'身高必须大于 0（当前 {height:g} 米）')

    imgs, missing = find_three_images(folder)
    # v0.66.1：front 是必须的；side / back 可以没有 —— 缺了就只建空物体骨架。
    if 'front' not in imgs:
        raise RuntimeError(
            f'文件夹里找不到 front.png（正视图是必须的）\n目录：{folder}')

    # ---- 先加载图片，再建对象/集合：
    # front 加载失败时还没有创建任何东西，不会残留空集合 / 空物体。
    front_img = _load_image(imgs['front'])
    if front_img is None:
        raise RuntimeError(
            f'front.png 无法加载（文件损坏 / 无权限 / 空图片）\n'
            f'路径：{imgs["front"]}')
    warnings = []
    side_img = _load_image(imgs['side']) if 'side' in imgs else None
    if 'side' in imgs and side_img is None:
        warnings.append('side.png 加载失败（文件可能损坏），已建空骨架')
    back_img = _load_image(imgs['back']) if 'back' in imgs else None
    if 'back' in imgs and back_img is None:
        warnings.append('back.png 加载失败（文件可能损坏），已建空骨架')

    # ---- 集合：REF / 三视图
    # REF 根集合只认 hc_ref_root 标记：用户自己的同名集合绝不复用。
    ref_root = _ensure_ref_root()
    ref_col = _ensure_collection(REF_COLL_NAME, parent=ref_root)
    _link_to_scene(ref_col)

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
        (0.0, 2.0, 0.0), 0.0, front_img,
        height=height)
    # backref：世界 -Y 2m，rotX90° + rotZ180°
    made['back'] = _make_ref_empty(
        'backref', ref_col, center,
        (0.0, -2.0, 0.0), 3.14159265, back_img,
        height=height)
    # sideref：世界 -X 2m，rotX90° + rotZ90°
    made['side'] = _make_ref_empty(
        'sideref', ref_col, center,
        (-2.0, 0.0, 0.0), 1.5707963, side_img,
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
        'warnings': warnings,
    }


# ---------------------------------------------------------------- 算子

class CH_OT_ref_import(bpy.types.Operator):
    """导入参考图（三视图 + 身高参考）"""
    bl_idname = 'curve_hair.ref_import'
    bl_label = '导入参考图'
    bl_description = ('选一个文件夹，自动创建 REF/三视图 集合、refcenter '
                      '父级空物体、参考图、以及身高参考平面。'
                      'front.png 必须有；side.png / back.png 可以没有')
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        sc = context.scene
        folder = sc.get(REF_DIR_KEY) or ''
        try:
            height = float(sc.get(REF_HEIGHT_KEY, DEFAULT_HEIGHT))
        except Exception:
            height = DEFAULT_HEIGHT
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
            for ob in list(context.selected_objects):
                ob.select_set(False)
            r['center'].select_set(True)
            context.view_layer.objects.active = r['center']
        except Exception:
            pass
        msg = (f'参考图已创建（{r["collection"].name}），'
               f'身高参考「{r["name"]}」。选中 refcenter 可整体缩放/移动')
        miss = r.get('missing') or []
        warns = r.get('warnings') or []
        if miss:
            msg += (f'。缺少 {", ".join(m + ".png" for m in miss)}，'
                    f'对应空物体已建好（可之后拖图进去）')
        if warns:
            msg += '。' + '；'.join(warns)
        if miss or warns:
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
        row.prop(sc, REF_DIR_KEY, text='', icon='FILE_FOLDER')
        row.operator('curve_hair.ref_pick_dir', text='选择', icon='VIEWZOOM')

        box.separator()
        box.label(text='身高参考', icon='CON_SIZELIMIT')
        box.prop(sc, REF_HEIGHT_KEY, text='身高 (m)')

        # 提示：三张图的要求（draw 里用缓存版，目录没变不扫磁盘）
        folder = sc.get(REF_DIR_KEY) or ''
        if folder:
            found, missing = find_three_images_cached(folder)
            miss = [m for m in ('side', 'back') if m not in found]
            if 'front' not in found:
                warn = box.row()
                warn.alert = True
                warn.label(text='缺少 front.png（必须有）', icon='ERROR')
                if miss:
                    box.label(text=f'另外还缺 '
                                   f'{", ".join(x + ".png" for x in miss)}',
                              icon='INFO')
            elif miss:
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
    # 优先按标记找插件自己的根集合；旧文件没有标记时退回按名字找。
    root = _find_ref_root() or bpy.data.collections.get(REF_ROOT_NAME)
    if root is None:
        return None
    cols = [c for c in root.children]
    if not cols:
        return None
    col = cols[0]
    plane = None
    for ob in col.objects:
        if ob.type == 'MESH' and ob.data is not None and len(ob.data.vertices) == 4:
            plane = ob.name
            break
    return {'collection': col.name, 'plane': plane,
            'objects': [o.name for o in col.objects]}


classes = (CH_OT_ref_import, CH_OT_ref_pick_dir, CH_PT_reference)


def _ensure_scene_props():
    """确保 Scene 上有参考图的输入属性。

    v0.67.3：改用【RNA 属性 + getter/setter】而不是纯 IDProperty。

    为什么改：之前用 `sc.get(KEY)` 读，第一次是 None，于是在 `draw()` 里
    写了 `sc[KEY] = ''` 兜底。但 Blender **禁止在面板 draw() 里写 ID 数据块**：

        AttributeError: Writing to ID classes in this context is not allowed:
        Scene, Scene data-block, error setting Scene.hc_ref_dir

    这个错误只要有任何面板触发重绘就会炸（用户点「初始化分组」时踩到了）。

    现在用 getter 返回默认值，draw() 只读不写。

    v0.68.0：去掉模块级 _PROPS_READY —— 热重载时模块会被重新 import，
    那个标志永远回到 False，导致重复 setattr 覆盖 RNA 定义、丢掉已填的值。
    只靠 `hasattr` 判断才真正幂等。
    """
    sc = bpy.types.Scene

    if not hasattr(sc, REF_DIR_KEY):
        setattr(sc, REF_DIR_KEY, bpy.props.StringProperty(
            name='参考图文件夹', subtype='DIR_PATH',
            get=lambda self: (self.get(REF_DIR_KEY) or ''),
            set=lambda self, v: self.__setitem__(REF_DIR_KEY, v)))
    if not hasattr(sc, REF_HEIGHT_KEY):
        def _get_height(self):
            try:
                return float(self.get(REF_HEIGHT_KEY))
            except Exception:
                return DEFAULT_HEIGHT

        setattr(sc, REF_HEIGHT_KEY, bpy.props.FloatProperty(
            name='身高 (m)', default=DEFAULT_HEIGHT, min=0.3, max=3.0,
            precision=2,
            get=_get_height,
            set=lambda self, v: self.__setitem__(REF_HEIGHT_KEY, float(v))))


def register():
    for c in classes:
        bpy.utils.register_class(c)
    _ensure_scene_props()


def unregister(wheel_reload=False):
    """注销面板/算子。

    wheel_reload=True 是开发期热重载：保留 Scene 上的 RNA 属性，
    否则下次 register() 重新 setattr 会覆盖定义、丢掉用户已填的值。
    真正禁用插件时（False）清掉这些属性，避免在 Scene 上留残影。
    """
    for c in reversed(classes):
        try:
            bpy.utils.unregister_class(c)
        except Exception:
            pass
    _FIND_CACHE.clear()
    if not wheel_reload:
        for key in (REF_DIR_KEY, REF_HEIGHT_KEY):
            try:
                if hasattr(bpy.types.Scene, key):
                    delattr(bpy.types.Scene, key)
            except Exception:
                pass
