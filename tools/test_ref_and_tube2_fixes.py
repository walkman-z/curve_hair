"""第 6 项 Bug 修复回归测试：reference.py + tube2.py。

覆盖：
  reference
    · `//refs\\` 相对路径（保存 .blend 后）能正常找图/导入
    · 大小写兜底 + 同名子目录 `front.png/` 不被当图片
    · 损坏图片：front 抛异常且不留空对象/集合；side 产生 warnings
    · 横屏 / 竖屏 / 正方形图的显示高度都严格等于设定身高
    · 用户已有无标记的 REF 集合时绝不复用（新建 + 打 hc_ref_root）
    · 缺 front 时面板不同时显示「三张图都找到了」
    · ref_import 带 UNDO；热重载不覆盖 Scene RNA 属性
  tube2
    · 改名曲线后 _flush() 不误删子网格，关联自动同步
    · 改名外部轮廓后仍按 UID 找到（不退回默认方形）
    · 中间控制点 / 6 点轮廓第 5 点 / P_SMOOTH 变化都触发签名与重建
    · 烘焙保留 matrix_world，且 exclude=True 集合在场时不崩
    · 默认半径全 1.0 时 hc2_rs_scale 仍生效
    · 删空 spline 后清空子网格旧几何；editor_object 支持缩点
    · unregister 注销 _flush timer 并清空 _pending/_cache

blender -b --factory-startup -P tools/test_ref_and_tube2_fixes.py
"""
import os
import sys
import tempfile
import traceback
import types

ROOT = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
sys.path.insert(0, os.path.join(ROOT, 'src'))

ok = [0]
fail = [0]
L = []


def P(*a):
    s = ' '.join(str(x) for x in a)
    print(s)
    L.append(s)


def check(name, cond, extra=''):
    if cond:
        ok[0] += 1
        P('PASS', name, extra)
    else:
        fail[0] += 1
        P('FAIL', name, extra)


# ------------------------------------------------------------------ 工具

def make_png(path, w, h):
    """用 Blender 生成一张 w×h 的 PNG。"""
    import bpy
    d = os.path.dirname(path)
    if d and not os.path.isdir(d):
        os.makedirs(d)
    img = bpy.data.images.new('gen_' + str(abs(hash(path)) % 999999), w, h)
    img.filepath_raw = path
    img.file_format = 'PNG'
    img.save()
    bpy.data.images.remove(img)
    return path


def shown_height(ob):
    """Image Empty 上图片的实际显示高度（米）。"""
    w, h = ob.data.size
    longest = max(w, h)
    if longest <= 0:
        return 0.0
    return ob.empty_display_size * ob.scale.y * (float(h) / float(longest))


class FakeRow:
    def __init__(self, rec):
        self.rec = rec
        self.alert = False
        self.enabled = True

    def label(self, text='', icon='NONE'):
        self.rec.append(('label', text))

    def prop(self, *a, **k):
        self.rec.append(('prop', str(a[1]) if len(a) > 1 else '?'))

    def operator(self, idn, **k):
        self.rec.append(('op', idn))
        return self


class FakeLayout(FakeRow):
    def box(self):
        return self

    def row(self, align=False):
        return self

    def column(self, align=False):
        return self

    def separator(self):
        pass


class FakeCtx:
    def __init__(self, scene, area=None, active=None):
        self.scene = scene
        self.area = area
        self.active_object = active


def mk_curve(name, pts):
    import bpy
    c = bpy.data.curves.new(name, 'CURVE')
    c.dimensions = '3D'
    sp = c.splines.new('POLY')
    sp.points.add(len(pts) - 1)
    for i, p in enumerate(pts):
        sp.points[i].co = (p[0], p[1], p[2], 1.0)
    ob = bpy.data.objects.new(name, c)
    bpy.context.scene.collection.objects.link(ob)
    return ob


def mk_prof(name, pts2d):
    import bpy
    c = bpy.data.curves.new(name, 'CURVE')
    c.dimensions = '2D'
    sp = c.splines.new('POLY')
    sp.points.add(len(pts2d) - 1)
    for i, (x, y) in enumerate(pts2d):
        sp.points[i].co = (x, y, 0.0, 1.0)
    sp.use_cyclic_u = True
    ob = bpy.data.objects.new(name, c)
    bpy.context.scene.collection.objects.link(ob)
    return ob


def rect(w, h):
    return [(-w / 2, -h / 2), (w / 2, -h / 2), (w / 2, h / 2), (-w / 2, h / 2)]


# ------------------------------------------------------------------ main

def main():
    import bpy
    import curve_hair
    curve_hair.register()
    from curve_hair import reference as RF
    from curve_hair import tube2 as T2

    sc = bpy.context.scene
    tmp = tempfile.mkdtemp(prefix='curve_hair_fix_')
    P('临时目录:', tmp)

    # ============================================================ reference

    # ---- R0：用户自己的 REF 集合（无标记）绝不能被复用
    P('\n=== R0) REF 集合隔离')
    user_ref = bpy.data.collections.new('REF')
    sc.collection.children.link(user_ref)
    normal = os.path.join(tmp, 'normal')
    make_png(os.path.join(normal, 'front.png'), 16, 16)
    make_png(os.path.join(normal, 'side.png'), 16, 16)
    make_png(os.path.join(normal, 'back.png'), 16, 16)
    r0 = RF.create_reference_setup(normal, 1.60)
    check('没有复用用户的无标记 REF', r0['root'] is not user_ref,
          r0['root'].name)
    check('新 REF 根集合带 hc_ref_root 标记',
          bool(r0['root'].get(RF.REF_ROOT_TAG)), str(r0['root'].name))
    check('新根集合避让了同名（不叫 REF）', r0['root'].name != 'REF',
          r0['root'].name)
    check('新根集合已链接到当前场景',
          sc.collection.children.get(r0['root'].name) is not None,
          str([c.name for c in sc.collection.children]))
    check('三视图集合挂在插件根集合下',
          r0['collection'].name in [c.name for c in r0['root'].children],
          str([c.name for c in r0['root'].children]))

    # ---- R1：保存 .blend 后用 `//refs\` 相对路径
    P('\n=== R1) 相对路径 //refs')
    rel_root = os.path.join(tmp, 'relproj')
    refs = os.path.join(rel_root, 'refs')
    make_png(os.path.join(refs, 'front.png'), 16, 16)
    make_png(os.path.join(refs, 'side.png'), 16, 16)
    make_png(os.path.join(refs, 'back.png'), 16, 16)
    blend = os.path.join(rel_root, 'scene.blend')
    bpy.ops.wm.save_as_mainfile(filepath=blend)
    check('.blend 已保存（filepath 生效）',
          os.path.normcase(bpy.data.filepath) == os.path.normcase(blend),
          bpy.data.filepath)
    found, missing = RF.find_three_images('//refs')
    check('相对路径找不到时不再误报缺失', not missing, str(missing))
    check('找到的是绝对路径',
          all(os.path.isabs(found[k]) for k in ('front', 'side', 'back')
              if k in found), str(found))
    r_rel = RF.create_reference_setup('//refs', 1.62)
    check('相对路径能创建整套参考图', r_rel['collection'] is not None)
    check('相对路径下 front 挂了图片', r_rel['front'].data is not None,
          getattr(r_rel['front'].data, 'name', None))
    check('相对路径下三张图都在',
          r_rel['front'].data is not None and r_rel['side'].data is not None
          and r_rel['back'].data is not None)

    # ---- R2：大小写兜底 + 同名子目录
    P('\n=== R2) 子目录 / 大小写')
    d_sub = os.path.join(tmp, 'case_subdir')
    os.makedirs(os.path.join(d_sub, 'front.png'), exist_ok=True)
    check('同名子目录 front.png/ 不被当图片',
          RF._find_image(d_sub, 'front') is None,
          str(RF._find_image(d_sub, 'front')))
    d_case = os.path.join(tmp, 'case_upper')
    upper = make_png(os.path.join(d_case, 'FRONT.PNG'), 16, 16)
    got = RF._find_image(d_case, 'front')
    check('大小写兜底能找到 FRONT.PNG',
          got is not None and os.path.normcase(got) == os.path.normcase(upper),
          str(got))

    # ---- R3：损坏图片
    P('\n=== R3) 损坏图片')
    d_bad_front = os.path.join(tmp, 'bad_front')
    os.makedirs(d_bad_front, exist_ok=True)
    with open(os.path.join(d_bad_front, 'front.png'), 'wb') as f:
        f.write(b'this is definitely not a png')
    cols_before = set(bpy.data.collections)
    objs_before = set(bpy.data.objects)
    raised = False
    err = ''
    try:
        RF.create_reference_setup(d_bad_front, 1.60)
    except RuntimeError as e:
        raised = True
        err = str(e)
    check('损坏 front.png 抛 RuntimeError', raised, err[:80])
    check('损坏 front 不残留新集合',
          set(bpy.data.collections) == cols_before,
          str(set(bpy.data.collections) - cols_before))
    check('损坏 front 不残留新对象',
          set(bpy.data.objects) == objs_before,
          str(set(bpy.data.objects) - objs_before))

    d_bad_side = os.path.join(tmp, 'bad_side')
    make_png(os.path.join(d_bad_side, 'front.png'), 16, 16)
    make_png(os.path.join(d_bad_side, 'back.png'), 16, 16)
    with open(os.path.join(d_bad_side, 'side.png'), 'wb') as f:
        f.write(b'garbage side image')
    r_bad = RF.create_reference_setup(d_bad_side, 1.60)
    check("返回结果保留 'warnings' 键", 'warnings' in r_bad, str(r_bad.keys()))
    check('损坏 side 记录到 warnings',
          any('side' in w for w in r_bad.get('warnings') or []),
          str(r_bad.get('warnings')))
    check('损坏 side 不误报文件缺失',
          'side' not in (r_bad.get('missing') or []),
          str(r_bad.get('missing')))
    check('损坏 side 的空物体没有图片', r_bad['side'].data is None,
          getattr(r_bad['side'].data, 'name', None))
    check('损坏 side 时 front 仍正常', r_bad['front'].data is not None)

    # ---- R4：横屏 / 竖屏 / 正方形显示高度
    P('\n=== R4) 图片宽高比')
    aspect_h = 1.75
    d_land = os.path.join(tmp, 'landscape')
    make_png(os.path.join(d_land, 'front.png'), 32, 16)
    make_png(os.path.join(d_land, 'side.png'), 16, 32)
    make_png(os.path.join(d_land, 'back.png'), 16, 16)
    r_asp = RF.create_reference_setup(d_land, aspect_h)
    base = aspect_h / RF.IMAGE_DISPLAY_SIZE
    check('横屏 32×16 scale 按宽高比补偿',
          abs(r_asp['front'].scale.x - base * 2.0) < 1e-6,
          f'{r_asp["front"].scale.x:.6f} vs {base * 2.0:.6f}')
    check('竖屏 16×32 scale = height/display',
          abs(r_asp['side'].scale.x - base) < 1e-6,
          f'{r_asp["side"].scale.x:.6f} vs {base:.6f}')
    for key in ('front', 'side', 'back'):
        ob = r_asp[key]
        h = shown_height(ob)
        check(f'{key} 实际显示高度 = {aspect_h}',
              abs(h - aspect_h) < 1e-5, f'{h:.6f}')

    # ---- R5：缺 front 但 side/back 都在时面板提示不自相矛盾
    P('\n=== R5) 面板提示')
    d_nofront = os.path.join(tmp, 'nofront')
    make_png(os.path.join(d_nofront, 'side.png'), 16, 16)
    make_png(os.path.join(d_nofront, 'back.png'), 16, 16)
    sc[RF.REF_DIR_KEY] = d_nofront
    lay = FakeLayout([])
    panel = RF.CH_PT_reference
    panel.draw(types.SimpleNamespace(layout=lay), FakeCtx(sc))
    labels = [t for kind, t in lay.rec if kind == 'label']
    check('缺 front 时显示「必须有」提示',
          any('缺少 front.png' in t for t in labels), str(labels))
    check('缺 front 时绝不同时显示「三张图都找到了」',
          not any('三张图都找到了' in t for t in labels), str(labels))

    # 缓存版与直接扫描结果一致
    check('缓存版 find_three_images 结果一致',
          RF.find_three_images_cached(d_nofront) == RF.find_three_images(d_nofront))
    check('缓存命中返回同一结果对象',
          RF.find_three_images_cached(d_nofront)
          is RF.find_three_images_cached(d_nofront))

    # ---- R6：UNDO + 热重载幂等 + height<=0
    P('\n=== R6) UNDO / 热重载 / 身高防护')
    check('ref_import 含 UNDO 选项',
          'UNDO' in RF.CH_OT_ref_import.bl_options,
          str(RF.CH_OT_ref_import.bl_options))
    sc[RF.REF_DIR_KEY] = '//refs'
    prop_before = bpy.types.Scene.hc_ref_dir
    val_before = sc.hc_ref_dir
    RF.unregister(wheel_reload=True)
    check('热重载后 Scene 属性仍在',
          hasattr(bpy.types.Scene, RF.REF_DIR_KEY))
    RF.register()
    check('热重载不重复覆盖 Scene RNA 属性',
          bpy.types.Scene.hc_ref_dir is prop_before,
          f'{id(bpy.types.Scene.hc_ref_dir)} vs {id(prop_before)}')
    check('热重载保留已填的目录值', sc.hc_ref_dir == val_before,
          repr(sc.hc_ref_dir))
    # 未写过值的新场景：getter 应回落到 DEFAULT_HEIGHT
    sc2 = bpy.data.scenes.new('_height_default_probe')
    check('未设值时 getter 回落 DEFAULT_HEIGHT',
          abs(sc2.hc_ref_height - RF.DEFAULT_HEIGHT) < 1e-6,
          repr(sc2.hc_ref_height))
    bpy.data.scenes.remove(sc2)

    # 彻底注销会清掉 Scene RNA 属性
    RF.unregister()
    check('彻底注销会移除 Scene 目录属性',
          not hasattr(bpy.types.Scene, RF.REF_DIR_KEY))
    check('彻底注销会移除 Scene 身高属性',
          not hasattr(bpy.types.Scene, RF.REF_HEIGHT_KEY))
    RF.register()
    check('重新注册后属性恢复',
          hasattr(bpy.types.Scene, RF.REF_DIR_KEY)
          and hasattr(bpy.types.Scene, RF.REF_HEIGHT_KEY))

    for bad_h in (0, -1.5):
        raised = False
        try:
            RF.create_reference_setup(normal, bad_h)
        except ValueError:
            raised = True
        check(f'height={bad_h} 抛 ValueError', raised)

    # ============================================================ tube2

    # ---- T1：改名源曲线后 _flush 不误删
    P('\n=== T1) 曲线改名')
    c1 = mk_curve('改名源曲线', [(0.0, 0.0, i * 0.2) for i in range(4)])
    bpy.context.view_layer.objects.active = c1
    bpy.ops.curve_hair.hair2_add(root='', tip='')
    child1 = T2._child_of(c1)
    check('T1 子网格已建立', child1 is not None)
    c1.name = '改名后曲线'
    T2._pending.add(c1.name)
    T2._flush()
    check('改名后子网格未被当孤儿删除',
          bpy.data.objects.get(child1.name) is not None)
    check('子网格标记同步到新曲线名',
          child1.get(T2.P_MESH_TAG) == c1.name,
          f'{child1.get(T2.P_MESH_TAG)} vs {c1.name}')
    check('曲线重新记住子网格',
          c1.get(T2.P_MESH) == child1.name,
          f'{c1.get(T2.P_MESH)} vs {child1.name}')

    # ---- T2：外部轮廓改名后按 UID 找回
    P('\n=== T2) 外部轮廓改名')
    c2 = mk_curve('轮廓关联曲线', [(0.0, 0.0, i * 0.2) for i in range(5)])
    p_root = mk_prof('外部根轮廓', rect(0.20, 0.02))
    p_tip = mk_prof('外部梢轮廓', rect(0.20, 0.02))
    bpy.context.view_layer.objects.active = c2
    bpy.ops.curve_hair.hair2_add(root=p_root.name, tip=p_tip.name)
    check('记录根部轮廓 UID', bool(c2.get(T2.P_ROOT_UID)),
          repr(c2.get(T2.P_ROOT_UID)))
    check('记录梢部轮廓 UID', bool(c2.get(T2.P_TIP_UID)),
          repr(c2.get(T2.P_TIP_UID)))
    old_root_name = p_root.name
    p_root.name = '外部根轮廓_改名后'
    check('旧名字确实已失效', bpy.data.objects.get(old_root_name) is None)
    resolved = T2.external_profile(c2, T2.P_ROOT, T2.P_ROOT_UID)
    check('按 UID 找到改名后的轮廓', resolved is p_root,
          getattr(resolved, 'name', None))
    T2._cache.pop(c2.name, None)
    child2 = T2.rebuild(c2, force=True)
    rings = c2.get(T2.P_RINGS)
    xs = [v.co.x for v in child2.data.vertices[:rings]]
    width = max(xs) - min(xs)
    check('轮廓未退回默认方形（宽度≈0.20）', width > 0.15,
          f'{width:.4f}（默认方形 ≈0.06）')

    # ---- T3：中间控制点 / 轮廓第 5 点 / P_SMOOTH 都触发重建
    P('\n=== T3) 签名完整采样')
    dg = bpy.context.evaluated_depsgraph_get()
    before = [v.co.copy() for v in child2.data.vertices]
    sig_a = T2._signature(c2, dg, T2.params(c2))[1]
    T2._cache[c2.name] = sig_a
    c2.data.splines[0].points[2].co.x = 0.5      # 中间控制点
    bpy.context.view_layer.update()
    sig_b = T2._signature(c2, dg, T2.params(c2))[1]
    check('修改中间控制点使签名变化', sig_a != sig_b)
    T2.rebuild(c2)                                # 非 force，靠签名刷新
    after = [v.co.copy() for v in child2.data.vertices]
    moved = any((a - b).length > 1e-5 for a, b in zip(before, after))
    check('中间控制点改动刷新了子网格几何', moved)
    check('签名缓存已更新', T2._cache.get(c2.name) == sig_b)

    # 6 点外部轮廓：改第 5 个点（索引 4）
    prof6 = mk_prof('六点轮廓',
                    [(0.10, -0.02), (0.10, 0.02), (0.05, 0.04),
                     (-0.10, 0.02), (-0.10, -0.02), (-0.05, -0.04)])
    c3 = mk_curve('六点轮廓曲线', [(0.0, 0.0, i * 0.2) for i in range(4)])
    bpy.context.view_layer.objects.active = c3
    bpy.ops.curve_hair.hair2_add(root=prof6.name, tip='')
    dg3 = bpy.context.evaluated_depsgraph_get()
    sig_p1 = T2._signature(c3, dg3, T2.params(c3))[1]
    prof6.data.splines[0].points[4].co.x = -0.60   # 第 5 个点
    sig_p2 = T2._signature(c3, dg3, T2.params(c3))[1]
    check('修改 6 点轮廓的第 5 点使签名变化', sig_p1 != sig_p2)
    cc3 = T2._child_of(c3)
    geo_before = [v.co.copy() for v in cc3.data.vertices]
    T2.rebuild(c3)
    geo_after = [v.co.copy() for v in cc3.data.vertices]
    check('轮廓第 5 点改动刷新了子网格几何',
          any((a - b).length > 1e-5 for a, b in zip(geo_before, geo_after)))

    # P_SMOOTH 切换
    sig_s1 = T2._signature(c3, dg3, T2.params(c3))[1]
    c3[T2.P_SMOOTH] = False
    sig_s2 = T2._signature(c3, dg3, T2.params(c3))[1]
    check('切换 P_SMOOTH 使签名变化', sig_s1 != sig_s2)
    T2.rebuild(c3)
    check('关闭平滑后重建的网格是平直着色',
          all(not p.use_smooth for p in cc3.data.polygons))

    # ---- T4：烘焙保留世界矩阵 + exclude 集合不崩
    P('\n=== T4) 烘焙世界变换')
    c4 = mk_curve('带变换曲线', [(0.0, 0.0, i * 0.2) for i in range(4)])
    c4.location = (1.0, 2.0, 3.0)
    c4.rotation_euler = (0.3, 0.2, 0.1)
    c4.scale = (1.5, 1.2, 2.0)
    bpy.context.view_layer.update()
    bpy.context.view_layer.objects.active = c4
    bpy.ops.curve_hair.hair2_add(root='', tip='')
    mw = c4.matrix_world.copy()

    ex_col = bpy.data.collections.new('_excluded_probe')
    sc.collection.children.link(ex_col)
    ex_ob = bpy.data.objects.new('_excluded_obj', bpy.data.meshes.new('_exm'))
    ex_col.objects.link(ex_ob)
    lc = bpy.context.view_layer.layer_collection.children.get('_excluded_probe')
    if lc is not None:
        lc.exclude = True
    bpy.context.view_layer.objects.active = c4
    crashed = False
    res = set()
    try:
        res = bpy.ops.curve_hair.hair2_bake()
    except Exception as e:
        crashed = True
        P('  烘焙异常:', repr(e))
    check('exclude=True 集合在场时烘焙不崩', not crashed)
    check('烘焙成功', 'FINISHED' in res, str(res))
    baked = bpy.context.view_layer.objects.active
    check('烘焙结果是网格', baked is not None and baked.type == 'MESH')
    if baked is not None:
        diff = max(abs(baked.matrix_world[r][c] - mw[r][c])
                   for r in range(4) for c in range(4))
        check('烘焙网格保留曲线 matrix_world', diff < 1e-5, f'maxdiff={diff:.2e}')
        check('烘焙网格没有被挪回原点',
              baked.matrix_world.translation.length > 1.0,
              str(tuple(round(v, 3) for v in baked.matrix_world.translation)))

    # ---- T5：默认半径 + hc2_rs_scale
    P('\n=== T5) Resample Scale（全默认半径）')
    c5 = mk_curve('半径缩放曲线', [(0.0, 0.0, i * 0.2) for i in range(5)])
    bpy.context.view_layer.objects.active = c5
    bpy.ops.curve_hair.hair2_add(root='', tip='')
    child5 = T2._child_of(c5)
    rings5 = c5.get(T2.P_RINGS)

    def ring_radius(idx):
        vs = child5.data.vertices[idx * rings5:(idx + 1) * rings5]
        import math
        return max(math.hypot(v.co.x, v.co.y) for v in vs)

    r1 = ring_radius(0)
    c5[T2.P_RS_SCALE] = 2.0
    T2._cache.pop(c5.name, None)
    T2.rebuild(c5, force=True)
    r2 = ring_radius(0)
    check('hc2_rs_scale=2.0 在默认半径下仍放大 2 倍',
          abs(r2 / r1 - 2.0) < 0.02 if r1 > 1e-9 else False,
          f'{r1:.5f} → {r2:.5f}')

    # ---- T6：删空 spline 后清空旧几何
    P('\n=== T6) 空曲线清理')
    c6 = mk_curve('清空曲线', [(0.0, 0.0, i * 0.2) for i in range(4)])
    bpy.context.view_layer.objects.active = c6
    bpy.ops.curve_hair.hair2_add(root='', tip='')
    child6 = T2._child_of(c6)
    check('T6 初始有几何', len(child6.data.vertices) > 0)
    c6.data.splines.clear()
    T2._cache.pop(c6.name, None)
    T2.rebuild(c6, force=True)
    check('删空 spline 后子网格旧几何被清空',
          len(child6.data.vertices) == 0,
          str(len(child6.data.vertices)))

    # ---- T7：editor_object 缩点
    P('\n=== T7) 编辑器缩点')
    c7 = mk_curve('缩点曲线', [(0.0, 0.0, i * 0.2) for i in range(3)])
    five = [(0.10, -0.02), (0.10, 0.02), (0.0, 0.05),
            (-0.10, 0.02), (-0.10, -0.02)]
    three = [(0.10, -0.02), (0.0, 0.05), (-0.10, -0.02)]
    T2.set_builtin_profile(c7, 'root', five)
    ed = T2.editor_object(c7, 'root')
    check('编辑对象同步为 5 点',
          len(ed.data.splines[0].points) == 5,
          str(len(ed.data.splines[0].points)))
    T2.set_builtin_profile(c7, 'root', three)
    ed2 = T2.editor_object(c7, 'root')
    check('缩点后编辑对象只剩 3 点（无残留）',
          len(ed2.data.splines[0].points) == 3,
          str(len(ed2.data.splines[0].points)))

    # ---- T8：edit_builtin poll + 失败清理
    P('\n=== T8) 内置轮廓编辑器失败清理')
    T2.drop_editor_objects()
    check('poll 在非 3D 视口返回 False',
          not T2.CH_OT_hair2_edit_builtin.poll(
              types.SimpleNamespace(area=None, active_object=c2)))
    fake_area = types.SimpleNamespace(type='VIEW_3D')
    check('poll 在 3D 视口 + tube2 曲线返回 True',
          T2.CH_OT_hair2_edit_builtin.poll(
              types.SimpleNamespace(area=fake_area, active_object=c2)))
    orig_invoke = T2._invoke_profile_editor
    try:
        T2._invoke_profile_editor = lambda name: {'CANCELLED'}
        res = T2.start_builtin_edit(c7, 'root')
    finally:
        T2._invoke_profile_editor = orig_invoke
    check('帧编辑器未启动时返回 CANCELLED', res == {'CANCELLED'}, str(res))
    check('失败后临时编辑对象已清理',
          bpy.data.objects.get(f'{T2.EDITOR_PREFIX}root_{c7.name}') is None)
    check('失败后临时集合已清理',
          bpy.data.collections.get(T2.HIDDEN_COLL_NAME) is None)

    # ---- T9：unregister 清 timer / pending / cache
    P('\n=== T9) 注销清理')
    if not bpy.app.timers.is_registered(T2._flush):
        bpy.app.timers.register(T2._flush, first_interval=30.0)
    check('timer 已注册（前置）', bpy.app.timers.is_registered(T2._flush))
    T2._pending.add('_probe_curve')
    T2._cache['_probe_curve'] = ('sig',)
    T2.unregister()
    check('unregister 注销了 _flush timer',
          not bpy.app.timers.is_registered(T2._flush))
    check('unregister 清空 _pending', not T2._pending)
    check('unregister 清空 _cache', not T2._cache)
    T2.register()
    check('重新注册后算子可用', 'hair2_add' in dir(bpy.ops.curve_hair))

    curve_hair.unregister()


try:
    main()
except Exception as e:
    P('EXCEPTION', repr(e))
    P(traceback.format_exc())
finally:
    P('')
    P(f'RESULT {ok[0]} passed, {fail[0]} failed')
    out = os.path.join(tempfile.gettempdir(), '_test_ref_and_tube2_fixes.txt')
    try:
        with open(out, 'w', encoding='utf-8') as f:
            f.write('\n'.join(L))
        P('日志:', out)
    except Exception:
        pass
    if fail[0]:
        sys.exit(1)
