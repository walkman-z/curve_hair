"""探针 3：离屏渲染验证不同 ob.color 在实体模式下的真实显示。

用 GPU offscreen 渲染，读取像素判断每个对象区域的主色。
若离屏不可用则退回：用 workbench 渲染引擎出图并采样。
"""
import os
import sys

ROOT = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
sys.path.insert(0, os.path.join(ROOT, 'src'))

import bpy

L = []


def P(*a):
    L.append(' '.join(str(x) for x in a))


sc = bpy.context.scene

# ---- 建 3 个对象，间隔放置
def mkcurve(nm, x):
    cc = bpy.data.curves.new(nm, 'CURVE')
    cc.dimensions = '3D'
    cc.bevel_depth = 0.08
    cc.bevel_resolution = 4
    s = cc.splines.new('POLY')
    s.points.add(3)
    for i in range(4):
        s.points[i].co = (x, 0, i * 0.5, 1)
    ob = bpy.data.objects.new(nm, cc)
    sc.collection.objects.link(ob)
    return ob


a = mkcurve('A', 0.0)
b = mkcurve('B', 1.0)
c = mkcurve('C', 2.0)

# 把 A 复制成烘焙网格（模拟烘焙结果），C 换成 C&T 管体
import bpy as B
bpy.context.view_layer.update()
dg = bpy.context.evaluated_depsgraph_get()
for src_ob, new_nm in ((a, 'A_mesh'),):
    e = src_ob.evaluated_get(dg)
    m = B.data.meshes.new_from_object(e)
    mo = B.data.objects.new(new_nm, m)
    sc.collection.objects.link(mo)
    mo.color = src_ob.color
    mat = B.data.materials.new(f'{new_nm}_mat')
    mat.diffuse_color = src_ob.color
    m.materials.append(mat)

# C 换成 C&T 管体
pc = B.data.curves.new('prof2', 'CURVE'); pc.dimensions='2D'
psp = pc.splines.new('POLY'); psp.points.add(2)
for i,(x,y) in enumerate(((-0.12,0.12),(0.12,0.12),(0.0,-0.12))):
    psp.points[i].co=(x,y,0,1)
psp.use_cyclic_u=True
prof2 = B.data.objects.new('prof2', pc); sc.collection.objects.link(prof2)
import os as _os
path = _os.path.join(B.utils.system_resource('DATAFILES'),'assets','nodes','geometry_nodes_essentials.blend')
with B.data.libraries.load(path, link=False) as (src, dst):
    nms=[n for n in src.node_groups if 'Curve to Tube' in n]
    dst.node_groups=[nms[0]]
ng2 = B.data.node_groups.get(nms[0])
md = c.modifiers.new('Curve to Tube','NODES'); md.node_group=ng2
md.properties.inputs['Socket_4']['value']=1
md.properties.inputs['Socket_26']['value']=0
md.properties.inputs['Socket_3']['value']=prof2
# 隐藏掉原始的三条曲线，只看 A_mesh 和 C(C&T)
a.hide_viewport = True
b.hide_viewport = True
c.hide_viewport = False
bpy.context.view_layer.objects.active = c
c.select_set(True)
a.color = (1.0, 0.0, 0.0, 1.0)
b.color = (0.0, 1.0, 0.0, 1.0)
c.color = (0.0, 0.0, 1.0, 1.0)

# 材质也设成一样，避免 MATERIAL 模式干扰判断
for ob, col in ((a, (1, 0, 0, 1)), (b, (0, 1, 0, 1)), (c, (0, 0, 1, 1))):
    mat = bpy.data.materials.new(f'{ob.name}_mat')
    mat.diffuse_color = col
    ob.data.materials.append(mat)

# ---- 相机
cam_data = bpy.data.cameras.new('cam')
cam_data.type = 'ORTHO'
cam_data.ortho_scale = 4.0
cam = bpy.data.objects.new('cam', cam_data)
sc.collection.objects.link(cam)
cam.location = (1.0, -6.0, 0.75)
cam.rotation_euler = (1.5708, 0, 0)
sc.camera = cam

# ---- 渲染设置：WORKBENCH 就是"实体模式"的离线版本
sc.render.engine = 'BLENDER_WORKBENCH'
shading = sc.display.shading
P(f'默认 display.shading.color_type = {shading.color_type}')
shading.color_type = 'OBJECT'
shading.light = 'FLAT'        # 不看光影，纯色最好判断
P(f'改为 OBJECT 后 = {shading.color_type}')

sc.render.resolution_x = 300
sc.render.resolution_y = 100
sc.render.film_transparent = False

# ---- 渲染并采样
out = os.path.join(ROOT, '_probe_solid_render.png')
sc.render.filepath = out
try:
    bpy.ops.render.render(write_still=True)
    P(f'渲染成功: {out}')
except Exception as e:
    P('渲染失败:', type(e).__name__, e)

# ---- 读回像素采样三个对象所在列
try:
    img = bpy.data.images.load(out)
    w, h = img.size
    px = list(img.pixels)
    P(f'图像 {w}x{h}')

    def sample(fx, fy):
        """fx/fy 是 0..1 的相对位置，返回 (r,g,b)。"""
        x = max(0, min(w - 1, int(fx * w)))
        y = max(0, min(h - 1, int(fy * h)))
        i = (y * w + x) * 4
        return (round(px[i], 2), round(px[i + 1], 2), round(px[i + 2], 2))

    # 相机 ortho_scale=4，中心在 x=1，所以屏幕映射：
    # x_obj -> fx = (x_obj - 1)/4 + 0.5
    for nm, xo, expect in (('A_mesh', 0.0, '红'), ('C(C&T)', 2.0, '蓝')):
        fx = (xo - 1.0) / 4.0 + 0.5
        # 竖直方向取中间（物体从 z=0..1.5，相机看 z=0.75 中心）
        col = sample(fx, 0.5)
        P(f'  {nm} (期望{expect}): 采样色 = {col}')

    # 背景采样（角落）
    P(f'  背景: {sample(0.02, 0.02)}')
    bpy.data.images.remove(img)
except Exception as e:
    P('采样失败:', type(e).__name__, e)

with open(os.path.join(ROOT, '_probe_solid3.txt'), 'w', encoding='utf-8') as f:
    f.write('\n'.join(L))
