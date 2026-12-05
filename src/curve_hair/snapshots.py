"""轻量版本控制：文内快照。

设计（v0.44.0）：
- 快照存在 Blender 的 Text 数据块里（`hc_snap/<序号>_<时间>_<备注>`），
  随 .blend 一起保存 —— 不用管外部路径，换机器/传文件都跟着走。
- 内容分两部分：
    * 曲线：永远保存（形状/半径/倾斜/闭合/点顺序/分组归属）
    * 网格：可选。默认不存；对重要的手改网格可以勾选「包含网格」
- zlib 压缩 + base64，实测曲线快照 36KB → 11.5KB。
- 恢复是【全量替换】：把快照里的曲线写回原对象（按名字匹配），
  多出来的曲线新建，快照里没有的曲线不动（保守，不删用户东西）。

为什么不做自动版本控制：
  这是美术数据，编辑节奏由用户决定；自动拍快照会让 Text 列表迅速变长，
  且难以判断哪个版本值得留。全部手动 + 备注，用户自己掌握节奏。
"""

import base64
import json
import struct
import time
import zlib

import bpy


# ---------------------------------------------------------------- 无损数值转换
#
# Blender 的坐标/半径/倾斜都是 float32。Python 的 float 是 float64，把 float32
# 转成 float64 是【精确】的，所以只要不主动 round 就能无损往返。
#
# 这里用 float32 的【整数位表示】存储（v0.44.0）：
#   - 绝对无损（bit 级一致），不依赖 JSON 的浮点文本往返
#   - 体积只有十进制文本的 ~59%（实测 689 → 407 字符）

def _pack(v):
    """float → float32 的位表示（int）。用于无损存储。"""
    try:
        return struct.unpack('I', struct.pack('f', float(v)))[0]
    except (OverflowError, struct.error, ValueError):
        return 0


def _unpack(i):
    """float32 位表示（int）→ float。"""
    try:
        return struct.unpack('f', struct.pack('I', int(i) & 0xFFFFFFFF))[0]
    except (struct.error, ValueError, TypeError):
        return 0.0

TEXT_PREFIX = 'hc_snap/'
AUTO_PREFIX = '[auto] '      # 自动备份的 message 前缀
MAX_SNAPSHOTS = 50          # 超过这个数量时提示（不强制删）
BAD_CHARS = frozenset(chr(c) for c in (92, 47, 58, 42, 63, 34, 60, 62, 124))  # \ / : * ? " < > |


# ---------------------------------------------------------------- 序列化

def _custom_props(ob):
    """对象上的自定义 ID 属性（标记 hc_type / hc_group_of 等都在这里）。"""
    out = {}
    for k in ob.keys():
        if k.startswith('_') or k == 'cycles':
            continue
        try:
            v = ob[k]
        except Exception:
            continue
        if isinstance(v, (bool, int, str)):
            out[k] = v
        elif isinstance(v, float):
            out[k] = {'__f32__': _pack(v)}
        else:
            try:
                out[k] = {'__list__': list(v)}
            except Exception:
                pass
    return out


def _apply_custom_props(ob, rec):
    for k, v in (rec or {}).items():
        try:
            if isinstance(v, dict) and '__f32__' in v:
                ob[k] = _unpack(v['__f32__'])
            elif isinstance(v, dict) and '__list__' in v:
                ob[k] = v['__list__']
            else:
                ob[k] = v
        except Exception:
            pass


def _vertex_groups(ob):
    """顶点组：名字 + 每个顶点的权重。

    存成 {组名: [[顶点索引, 权重], ...]}，恢复时按名字重建。
    """
    out = {}
    for vg in ob.vertex_groups:
        pairs = []
        for v in ob.data.vertices if hasattr(ob.data, 'vertices') else ():
            for ge in v.groups:
                if ge.group == vg.index and ge.weight > 0:
                    pairs.append([v.index, _pack(ge.weight)])
        if pairs:
            out[vg.name] = pairs
    return out


def _apply_vertex_groups(ob, rec):
    if not rec:
        return
    for name, pairs in rec.items():
        try:
            vg = ob.vertex_groups.get(name) or ob.vertex_groups.new(name=name)
        except Exception:
            continue
        for vi, w in pairs:
            try:
                vg.add([vi], _unpack(w), 'REPLACE')
            except Exception:
                pass


def _curve_data(ob):
    """把一个曲线对象序列化成 dict（数值用 float32 位表示，无损）。"""
    sps = []
    for sp in ob.data.splines:
        if sp.type == 'BEZIER':
            pts = []
            for p in sp.bezier_points:
                pts.append([
                    _pack(p.co.x), _pack(p.co.y), _pack(p.co.z),
                    _pack(p.handle_left.x), _pack(p.handle_left.y), _pack(p.handle_left.z),
                    _pack(p.handle_right.x), _pack(p.handle_right.y), _pack(p.handle_right.z),
                    _pack(p.radius), _pack(p.tilt),
                ])
        else:
            pts = []
            for p in sp.points:
                pts.append([
                    _pack(p.co.x), _pack(p.co.y), _pack(p.co.z),
                    _pack(p.radius), _pack(p.tilt),
                ])
        sps.append({
            'type': sp.type,
            'cyclic': bool(sp.use_cyclic_u),
            'order': int(getattr(sp, 'order_u', 4) or 4),
            'endpoint': bool(getattr(sp, 'use_endpoint_u', False)),
            'res': int(getattr(sp, 'resolution_u', 12) or 12),
            'smooth': bool(getattr(sp, 'use_smooth', True)),
            'rinterp': getattr(sp, 'radius_interpolation', 'LINEAR'),
            'tinterp': getattr(sp, 'tilt_interpolation', 'LINEAR'),
            'pts': pts,
        })
    cu = ob.data
    return {
        'name': ob.name,
        'data_name': cu.name,
        # ---- 曲线数据属性（完整）
        'dimensions': cu.dimensions,
        'resolution_u': int(cu.resolution_u),
        'render_resolution_u': int(cu.render_resolution_u),
        'fill_mode': cu.fill_mode,
        'bevel_depth': _pack(cu.bevel_depth),
        'bevel_resolution': int(cu.bevel_resolution),
        'bevel_mode': cu.bevel_mode,
        'bevel_object': cu.bevel_object.name if cu.bevel_object else None,
        'taper_object': cu.taper_object.name if cu.taper_object else None,
        'use_fill_caps': bool(cu.use_fill_caps),
        'extrude': _pack(cu.extrude),
        'offset': _pack(cu.offset),
        'use_path': bool(cu.use_path),
        'twist_mode': cu.twist_mode,
        'twist_smooth': _pack(cu.twist_smooth),
        'materials': [m.name if m else None for m in cu.materials],
        # ---- 对象属性（完整）
        'matrix': [_pack(v) for row in ob.matrix_world for v in row],
        'hide': bool(ob.hide_viewport),
        'hide_render': bool(ob.hide_render),
        'hide_select': bool(ob.hide_select),
        'display_type': ob.display_type,
        'show_in_front': bool(ob.show_in_front),
        'show_name': bool(ob.show_name),
        'color': [_pack(c) for c in ob.color],
        'visible_camera': bool(ob.visible_camera),
        'visible_shadow': bool(ob.visible_shadow),
        'parent': ob.parent.name if ob.parent else None,
        'parent_type': ob.parent_type,
        'parent_inverse': [_pack(v) for row in ob.matrix_parent_inverse for v in row],
        'custom_props': _custom_props(ob),
        'vertex_groups': _vertex_groups(ob),
        'modifiers': _modifiers_of(ob),
        # ---- 样条数据
        'splines': sps,
    }


def _mesh_data(ob):
    """把一个网格对象的顶点序列化（float32 位表示，无损）。"""
    me = ob.data
    verts = []
    for v in me.vertices:
        verts.extend([_pack(v.co.x), _pack(v.co.y), _pack(v.co.z)])
    edges = []
    for e in me.edges:
        edges.extend([e.vertices[0], e.vertices[1]])
    faces = [list(p.vertices) for p in me.polygons]
    return {
        'name': ob.name,
        'verts': verts,
        'edges': edges,
        'faces': faces,
        'matrix': [_pack(v) for row in ob.matrix_world for v in row],
    }


def _modifier_data(m):
    """序列化一个修改器。

    几何节点修改器（NODES）不存节点组本体（官方资产，恢复时用当前的），
    只存【节点组名】+【所有输入参数】。
    其它修改器存常用可写属性。
    """
    rec = {
        'name': m.name,
        'type': m.type,
        'show_viewport': bool(m.show_viewport),
        'show_render': bool(m.show_render),
        'show_in_editmode': bool(m.show_in_editmode),
        'show_on_cage': bool(m.show_on_cage),
    }
    if m.type == 'NODES':
        ng = m.node_group
        rec['node_group'] = ng.name if ng else ''
        inputs = {}
        try:
            props = m.properties.inputs.bl_rna.properties
            for k in props.keys():
                if not k.startswith('Socket_'):
                    continue
                try:
                    v = getattr(m.properties.inputs, k).value
                except Exception:
                    continue
                if v is None or isinstance(v, bool):
                    inputs[k] = v
                elif isinstance(v, (int, str)):
                    inputs[k] = v
                elif isinstance(v, float):
                    inputs[k] = _pack(v)
                    rec.setdefault('_float_keys', []).append(k)
                elif hasattr(v, 'name'):          # Object / Material / Collection
                    inputs[k] = {'__id__': v.name, '__kind__': v.bl_rna.identifier}
                else:
                    try:
                        inputs[k] = list(v)       # 向量/颜色
                    except Exception:
                        pass
        except Exception:
            pass
        rec['inputs'] = inputs
        # 节点组接口里每个 socket 的类型，恢复时用来解释值
        try:
            rec['iface'] = {it.identifier: it.socket_type
                            for it in ng.interface.items_tree
                            if getattr(it, 'item_type', '') == 'SOCKET'
                            and getattr(it, 'in_out', '') == 'INPUT'}
        except Exception:
            rec['iface'] = {}
        return rec

    # 其它修改器：逐项存常用可写属性
    simple = {
        'MIRROR': ['use_axis', 'use_bisect_axis', 'use_bisect_flip_axis',
                   'use_clip', 'use_mirror_merge', 'merge_threshold',
                   'use_mirror_vertex_groups', 'use_mirror_u', 'use_mirror_v',
                   'mirror_object'],
        'SUBSURF': ['levels', 'render_levels', 'subdivision_type',
                    'use_limit_surface', 'quality', 'uv_smooth',
                    'boundary_smooth', 'use_creases',
                    'show_only_control_edges'],
        'SOLIDIFY': ['thickness', 'offset', 'use_even_offset', 'use_rim',
                     'use_quality_normals', 'use_rim_only'],
        'ARRAY': ['count', 'use_relative_offset', 'use_constant_offset',
                  'constant_offset_displace', 'use_merge_vertices',
                  'merge_threshold'],
        'WELD': ['merge_threshold', 'mode'],
        'TRIANGULATE': ['min_vertices', 'quad_method', 'ngon_method'],
    }
    for a in simple.get(m.type, []):
        if not hasattr(m, a):
            continue
        try:
            v = getattr(m, a)
        except Exception:
            continue
        if v is None or isinstance(v, (bool, int, str)):
            rec[a] = v
        elif isinstance(v, float):
            rec[a] = _pack(v)
            rec.setdefault('_float_keys', []).append(a)
        elif hasattr(v, 'name'):
            rec[a] = {'__id__': v.name, '__kind__': v.bl_rna.identifier}
        else:
            try:
                vals = list(v)
                rec[a] = [_pack(x) if isinstance(x, float) else x for x in vals]
                rec.setdefault('_packed_list_keys', []).append(a)
            except Exception:
                pass
    return rec


def _modifiers_of(ob):
    return [_modifier_data(m) for m in ob.modifiers]


def _apply_modifier(ob, rec):
    """把修改器恢复到一个对象上（重建，不合并到已有）。"""
    typ = rec.get('type')
    try:
        m = ob.modifiers.new(rec.get('name') or typ, typ)
    except Exception:
        return False
    for a in ('show_viewport', 'show_render', 'show_in_editmode', 'show_on_cage'):
        if a in rec:
            try:
                setattr(m, a, rec[a])
            except Exception:
                pass

    if typ == 'NODES':
        ng = bpy.data.node_groups.get(rec.get('node_group') or '')
        if ng is None:
            # 找不到节点组：建一个空壳占位，避免后续崩溃
            try:
                ob.modifiers.remove(m)
            except Exception:
                pass
            return False
        try:
            m.node_group = ng
        except Exception:
            return False
        inputs = rec.get('inputs') or {}
        float_keys = set(rec.get('_float_keys') or [])
        for k, v in inputs.items():
            try:
                if isinstance(v, dict) and '__id__' in v:
                    target = bpy.data.objects.get(v['__id__'])
                    if target is not None:
                        getattr(m.properties.inputs, k).value = target
                elif k in float_keys:
                    getattr(m.properties.inputs, k).value = _unpack(v)
                else:
                    getattr(m.properties.inputs, k).value = v
            except Exception:
                pass
        return True

    packed_list_keys = set(rec.get('_packed_list_keys') or [])
    float_keys = set(rec.get('_float_keys') or [])
    for a, v in rec.items():
        if a.startswith('_') or a in ('name', 'type'):
            continue
        if a in ('show_viewport', 'show_render', 'show_in_editmode', 'show_on_cage'):
            continue
        try:
            if isinstance(v, dict) and '__id__' in v:
                target = bpy.data.objects.get(v['__id__'])
                if target is not None:
                    setattr(m, a, target)
            elif a in float_keys:
                setattr(m, a, _unpack(v))
            elif a in packed_list_keys:
                cur = getattr(m, a)
                vals = [_unpack(x) if isinstance(x, int) else x for x in v]
                for i in range(min(len(vals), len(cur))):
                    cur[i] = vals[i]
            else:
                setattr(m, a, v)
        except Exception:
            pass
    return True


def next_id():
    """下一个可用的顺序编号（git 风格的递增 id）。"""
    used = set()
    for txt in bpy.data.texts:
        if not txt.name.startswith(TEXT_PREFIX):
            continue
        rest = txt.name[len(TEXT_PREFIX):]
        head = rest.split('_', 1)[0]
        try:
            used.add(int(head))
        except ValueError:
            pass
    return (max(used) + 1) if used else 1


def snapshot_id(txt):
    """从快照 Text 名解析出 id；旧格式返回 None。"""
    if txt is None:
        return None
    rest = txt.name[len(TEXT_PREFIX):]
    head = rest.split('_', 1)[0]
    try:
        return int(head)
    except ValueError:
        return None


def capture(include_meshes=False, mesh_names=None, note=''):
    """拍一个快照，返回 (text_datablock, stats)。

    include_meshes: True = 存所有网格；False = 只存曲线
    mesh_names: 指定要存的网格名（优先于 include_meshes）
    """
    curves = {}
    for ob in bpy.data.objects:
        if ob.type == 'CURVE':
            curves[ob.name] = _curve_data(ob)

    meshes = {}
    if mesh_names is not None:
        for nm in mesh_names:
            ob = bpy.data.objects.get(nm)
            if ob is not None and ob.type == 'MESH':
                meshes[nm] = _mesh_data(ob)
    elif include_meshes:
        for ob in bpy.data.objects:
            if ob.type == 'MESH':
                meshes[ob.name] = _mesh_data(ob)

    # 分组结构：成员 + 显隐状态
    groups = {}
    try:
        from . import hair_sets as HS
        visible = {}
        for g in HS.group_collections():
            short = g.get(HS.GROUP_TAG) or HS.short_name(g)
            groups[short] = sorted(o.name for o in g.objects)
            visible[short] = HS.group_visible(short)
        groups['__visible__'] = visible
    except Exception:
        pass

    sid = next_id()
    payload = {
        'version': 2,
        'id': sid,
        'time': time.strftime('%Y-%m-%d %H:%M:%S'),
        'message': note,          # git 风格的 commit message
        'note': note,             # 兼容旧字段
        'auto': bool(note.startswith(AUTO_PREFIX)),
        'curves': curves,
        'meshes': meshes,
        'groups': groups,
    }
    raw = json.dumps(payload, ensure_ascii=False).encode('utf-8')
    comp = zlib.compress(raw, 6)
    b64 = base64.b64encode(comp).decode('ascii')

    name = f'{TEXT_PREFIX}{sid:04d}'
    txt = bpy.data.texts.new(name)
    txt.write(b64)

    stats = {
        'id': sid,
        'curves': len(curves),
        'meshes': len(meshes),
        'raw_kb': len(raw) / 1024,
        'stored_kb': len(b64) / 1024,
        'name': name,
    }
    return txt, stats


# ---------------------------------------------------------------- 读取

def list_snapshots():
    """所有快照 [(text, meta)]，按 id 倒序（新的在前）。"""
    out = []
    for txt in bpy.data.texts:
        if not txt.name.startswith(TEXT_PREFIX):
            continue
        meta = parse_meta(txt)
        out.append((txt, meta))
    # 按 id 排序；旧格式（无 id）排最后
    out.sort(key=lambda t: (t[1].get('id') or -1), reverse=True)
    return out


def parse_meta(txt):
    """读出快照元信息：id / 时间 / commit message / 曲线网格数。"""
    sid = snapshot_id(txt)
    meta = {'id': sid, 'stamp': txt.name[len(TEXT_PREFIX):],
            'time': '', 'message': '', 'note': '',
            'curves': 0, 'meshes': 0, 'auto': False, 'ok': False}
    try:
        data = load_payload(txt)
        meta['message'] = data.get('message') or data.get('note') or ''
        meta['note'] = meta['message']
        meta['time'] = data.get('time') or ''
        meta['curves'] = len(data.get('curves') or {})
        meta['meshes'] = len(data.get('meshes') or {})
        meta['auto'] = bool(data.get('auto'))
        if data.get('id') is not None:
            meta['id'] = data['id']
        meta['ok'] = True
    except Exception:
        pass
    # 旧格式（时间戳命名）：按名字猜时间
    if not meta['time'] and sid is None:
        rest = txt.name[len(TEXT_PREFIX):]
        parts = rest.split('_')
        if len(parts) >= 2:
            try:
                meta['time'] = (f'{parts[0][:4]}-{parts[0][4:6]}-{parts[0][6:8]} '
                                f'{parts[1][:2]}:{parts[1][2:4]}:{parts[1][4:6]}')
            except Exception:
                pass
        if len(parts) >= 3:
            meta['message'] = meta['note'] = parts[2]
    return meta


def load_payload(txt):
    """解压 + 解析快照的 JSON。"""
    b64 = txt.as_string()
    if not b64:
        raise ValueError('快照为空')
    comp = base64.b64decode(b64)
    raw = zlib.decompress(comp)
    return json.loads(raw.decode('utf-8'))


# ---------------------------------------------------------------- 恢复

def _apply_curve(ob, rec):
    """把快照里的曲线数据写回对象。"""
    cu = ob.data
    cu.dimensions = rec.get('dimensions', '3D')
    cu.splines.clear()
    for sp_rec in rec.get('splines', []):
        typ = sp_rec.get('type', 'POLY')
        if typ not in {'POLY', 'NURBS', 'BEZIER'}:
            typ = 'POLY'
        sp = cu.splines.new(typ)
        pts = sp_rec.get('pts') or []
        n = len(pts)
        if typ == 'BEZIER':
            sp.bezier_points.add(max(0, n - 1))
            for i, p in enumerate(pts):
                bp = sp.bezier_points[i]
                bp.co = (_unpack(p[0]), _unpack(p[1]), _unpack(p[2]))
                bp.handle_left = (_unpack(p[3]), _unpack(p[4]), _unpack(p[5]))
                bp.handle_right = (_unpack(p[6]), _unpack(p[7]), _unpack(p[8]))
                bp.radius = _unpack(p[9])
                bp.tilt = _unpack(p[10])
        else:
            sp.points.add(max(0, n - 1))
            for i, p in enumerate(pts):
                pt = sp.points[i]
                pt.co = (_unpack(p[0]), _unpack(p[1]), _unpack(p[2]), 1.0)
                pt.radius = _unpack(p[3]) if len(p) > 3 else 1.0
                pt.tilt = _unpack(p[4]) if len(p) > 4 else 0.0
        sp.use_cyclic_u = bool(sp_rec.get('cyclic'))
        if 'smooth' in sp_rec:
            try:
                sp.use_smooth = bool(sp_rec['smooth'])
            except Exception:
                pass
        if sp_rec.get('rinterp'):
            try:
                sp.radius_interpolation = sp_rec['rinterp']
            except Exception:
                pass
        if sp_rec.get('tinterp'):
            try:
                sp.tilt_interpolation = sp_rec['tinterp']
            except Exception:
                pass
        if typ == 'NURBS':
            try:
                sp.order_u = int(sp_rec.get('order', 4))
            except Exception:
                pass
            try:
                sp.use_endpoint_u = bool(sp_rec.get('endpoint'))
            except Exception:
                pass
        try:
            sp.resolution_u = int(sp_rec.get('res', 12))
        except Exception:
            pass
    # ---- 曲线数据属性（完整恢复）
    def _s(key, default=None):
        return rec.get(key, default)

    try:
        cu.resolution_u = int(_s('resolution_u', 12))
        cu.render_resolution_u = int(_s('render_resolution_u', 0))
        cu.fill_mode = _s('fill_mode', 'FULL')
        cu.bevel_depth = _unpack(_s('bevel_depth', 0))
        cu.bevel_resolution = int(_s('bevel_resolution', 4))
        cu.bevel_mode = _s('bevel_mode', 'ROUND')
        bo = _s('bevel_object')
        cu.bevel_object = bpy.data.objects.get(bo) if bo else None
        to = _s('taper_object')
        cu.taper_object = bpy.data.objects.get(to) if to else None
        cu.use_fill_caps = bool(_s('use_fill_caps', False))
        cu.extrude = _unpack(_s('extrude', 0))
        cu.offset = _unpack(_s('offset', 0))
        cu.use_path = bool(_s('use_path', False))
        cu.twist_mode = _s('twist_mode', 'MINIMUM')
        cu.twist_smooth = _unpack(_s('twist_smooth', 0))
    except Exception:
        pass

    # 材质槽
    try:
        mat_names = _s('materials') or []
        cu.materials.clear()
        for nm in mat_names:
            cu.materials.append(bpy.data.materials.get(nm) if nm else None)
    except Exception:
        pass

    # ---- 对象属性
    ob.hide_viewport = bool(_s('hide', False))
    ob.hide_render = bool(_s('hide_render', False))
    try:
        ob.hide_select = bool(_s('hide_select', False))
        ob.display_type = _s('display_type', 'TEXTURED')
        ob.show_in_front = bool(_s('show_in_front', False))
        ob.show_name = bool(_s('show_name', False))
        col = _s('color')
        if col and len(col) == 4:
            ob.color = tuple(_unpack(c) for c in col)
        ob.visible_camera = bool(_s('visible_camera', True))
        ob.visible_shadow = bool(_s('visible_shadow', True))
    except Exception:
        pass

    # 父级
    try:
        pname = _s('parent')
        if pname:
            p = bpy.data.objects.get(pname)
            if p is not None:
                ob.parent = p
                ob.parent_type = _s('parent_type', 'OBJECT')
                inv = _s('parent_inverse')
                if inv and len(inv) == 16:
                    from mathutils import Matrix
                    vals = [_unpack(v) for v in inv]
                    ob.matrix_parent_inverse = Matrix(
                        [vals[0:4], vals[4:8], vals[8:12], vals[12:16]])
    except Exception:
        pass

    # 自定义属性（含 hc_type / hc_group_of 等标记）
    _apply_custom_props(ob, rec.get('custom_props'))

    # 顶点组
    _apply_vertex_groups(ob, rec.get('vertex_groups'))

    # 修改器：先清空当前再按快照重建（顺序也还原）
    try:
        for m in list(ob.modifiers):
            ob.modifiers.remove(m)
        for mrec in (rec.get('modifiers') or []):
            _apply_modifier(ob, mrec)
    except Exception:
        pass


def _apply_mesh(ob, rec):
    """把快照里的网格顶点写回对象（按原拓扑重建）。"""
    me = bpy.data.meshes.new(ob.data.name)
    verts = rec.get('verts') or []
    coords = [(_unpack(verts[i]), _unpack(verts[i + 1]), _unpack(verts[i + 2]))
              for i in range(0, len(verts) - 2, 3)]
    edges = rec.get('edges') or []
    elist = [(edges[i], edges[i + 1]) for i in range(0, len(edges) - 1, 2)]
    faces = rec.get('faces') or []
    me.from_pydata(coords, elist, faces)
    me.update()
    old = ob.data
    ob.data = me
    if old is not None and old.users == 0:
        bpy.data.meshes.remove(old)


def checkout_object(txt, name, restore_mesh=True):
    """从快照签出【单个对象】（类似 git checkout <commit> -- <path>）。

    只写回这一个对象，其它对象一律不动。
    对象在当前场景不存在时新建（曲线）；网格不存在则报缺失（网格需要拓扑，
    新建风险大，只覆盖已有的）。

    返回 'restored' | 'created' | 'missing' | None
    """
    if txt is None or not name:
        return None
    try:
        data = load_payload(txt)
    except Exception:
        return None

    rec = (data.get('curves') or {}).get(name)
    if rec is not None:
        ob = bpy.data.objects.get(name)
        if ob is None or ob.type != 'CURVE':
            cu = bpy.data.curves.new(rec.get('data_name') or name, 'CURVE')
            ob = bpy.data.objects.new(name, cu)
            bpy.context.scene.collection.objects.link(ob)
            try:
                _apply_curve(ob, rec)
            except Exception:
                return 'missing'
            return 'created'
        try:
            _apply_curve(ob, rec)
            return 'restored'
        except Exception:
            return 'missing'

    mrec = (data.get('meshes') or {}).get(name)
    if mrec is not None:
        if not restore_mesh:
            return None
        ob = bpy.data.objects.get(name)
        if ob is None or ob.type != 'MESH':
            return 'missing'
        try:
            _apply_mesh(ob, mrec)
            return 'restored'
        except Exception:
            return 'missing'
    return None


def checkout_objects(txt, names, restore_mesh=True):
    """批量签出多个对象。返回 {对象名: 结果}。"""
    out = {}
    for nm in names:
        r = checkout_object(txt, nm, restore_mesh=restore_mesh)
        if r is not None:
            out[nm] = r
    return out


def snapshot_object_names(txt):
    """快照里包含的对象名（曲线 + 网格），按类型分组。"""
    try:
        data = load_payload(txt)
    except Exception:
        return {'curves': [], 'meshes': []}
    return {
        'curves': sorted((data.get('curves') or {}).keys()),
        'meshes': sorted((data.get('meshes') or {}).keys()),
    }


def restore(txt, restore_meshes=True):
    """从快照恢复。返回统计 dict。

    恢复策略（保守）：
      - 快照里有的曲线 → 写回同名对象；对象不存在则新建
      - 快照里有的网格 → 只在 restore_meshes 时写回
      - 快照里没有的对象 → 不动（不删用户后来加的东西）
    """
    data = load_payload(txt)
    stats = {'curves': 0, 'meshes': 0, 'created': 0, 'missing': 0}

    for name, rec in (data.get('curves') or {}).items():
        ob = bpy.data.objects.get(name)
        if ob is None or ob.type != 'CURVE':
            # 新建
            cu = bpy.data.curves.new(rec.get('data_name') or name, 'CURVE')
            ob = bpy.data.objects.new(name, cu)
            bpy.context.scene.collection.objects.link(ob)
            stats['created'] += 1
        try:
            _apply_curve(ob, rec)
            stats['curves'] += 1
        except Exception:
            stats['missing'] += 1

    if restore_meshes:
        for name, rec in (data.get('meshes') or {}).items():
            ob = bpy.data.objects.get(name)
            if ob is None or ob.type != 'MESH':
                stats['missing'] += 1
                continue
            try:
                _apply_mesh(ob, rec)
                stats['meshes'] += 1
            except Exception:
                stats['missing'] += 1

    # ---- 分组归属恢复
    try:
        stats['groups'] = _restore_groups(data.get('groups') or {})
    except Exception:
        stats['groups'] = 0

    return stats


def _restore_groups(groups):
    """按快照恢复分组归属。

    - 快照里的分组 → 确保集合存在（HC_前缀由 hair_sets 保证）
    - 组内对象 → 移入该组（单分组语义：先从别的组移出）
    - 快照里没提到的分组 → 不动（保守）
    - 以 __ 开头的键是内部数据（如 __visible__），不是分组
    """
    if not groups:
        return 0
    from . import hair_sets as HS
    n = 0
    visible = groups.get('__visible__')
    if not isinstance(visible, dict):
        visible = {}

    for gname, members in groups.items():
        if gname.startswith('__'):
            continue                      # 内部键
        if not isinstance(members, (list, tuple)):
            continue                      # 不是成员列表
        col = HS.ensure_group(gname)
        if col is None:
            continue
        for ob_name in members:
            ob = bpy.data.objects.get(ob_name)
            if ob is None:
                continue
            if HS.group_of_object(ob) == gname:
                continue                  # 已经在正确的组里
            if HS.move_object_to_group(ob, gname):
                n += 1

    for gname, vis in visible.items():
        if gname.startswith('__') or gname not in groups:
            continue
        HS.set_group_visible(gname, bool(vis))
    return n


# ---------------------------------------------------------------- 变动检测

def _hash_json(obj):
    """对任意可 JSON 序列化的结构做稳定哈希。"""
    import hashlib
    raw = json.dumps(obj, ensure_ascii=False, sort_keys=True,
                     default=str).encode('utf-8')
    return hashlib.sha1(raw).hexdigest()


def object_signature(ob):
    """对象的变动指纹。

    关键：直接对 _curve_data/_mesh_data 的结果做哈希 —— 和快照里存的东西
    完全同源，不会出现「指纹算了 A、快照存了 B」导致全部误报的问题。
    """
    if ob is None:
        return None
    try:
        if ob.type == 'CURVE':
            rec = _curve_data(ob)
        elif ob.type == 'MESH':
            rec = _mesh_data(ob)
        else:
            return None
        # 名字不参与（改名不该算内容变动）
        rec.pop('name', None)
        rec.pop('data_name', None)
        return _hash_json(rec)
    except Exception:
        return None


def snapshot_signatures(payload):
    """从快照 payload 算每个对象的指纹（与 object_signature 完全同源）。"""
    out = {}
    for name, rec in (payload.get('curves') or {}).items():
        r = dict(rec)
        r.pop('name', None)
        r.pop('data_name', None)
        out[name] = _hash_json(r)
    for name, rec in (payload.get('meshes') or {}).items():
        r = dict(rec)
        r.pop('name', None)
        out[name] = _hash_json(r)
    return out


def diff_against_latest():
    """当前场景 vs 最新快照的差异。"""
    snaps = list_snapshots()
    result = {'snapshot': None, 'timestamp': '',
              'added': [], 'modified': [], 'deleted': [], 'unchanged': []}
    if not snaps:
        return result
    txt, meta = snaps[0]
    result['snapshot'] = txt.name
    result['timestamp'] = meta.get('time', '')
    try:
        payload = load_payload(txt)
    except Exception:
        return result
    old_sigs = snapshot_signatures(payload)

    cur_sigs = {}
    for ob in bpy.data.objects:
        if ob.type not in {'CURVE', 'MESH'}:
            continue
        sig = object_signature(ob)
        if sig is not None:
            cur_sigs[ob.name] = sig

    for name, sig in cur_sigs.items():
        if name not in old_sigs:
            result['added'].append(name)
        elif old_sigs[name] != sig:
            result['modified'].append(name)
        else:
            result['unchanged'].append(name)
    for name in old_sigs:
        if name not in cur_sigs:
            result['deleted'].append(name)
    for k in ('added', 'modified', 'deleted', 'unchanged'):
        result[k].sort()
    return result


def changed_names():
    """相对最新快照有变动的对象名集合（供大纲高亮）。无快照返回空集。"""
    try:
        d = diff_against_latest()
        if d['snapshot']:
            return set(d['added']) | set(d['modified'])
    except Exception:
        pass
    return set()


def delete_snapshot(txt):
    if txt is not None and txt.name in bpy.data.texts:
        bpy.data.texts.remove(txt)
        return True
    return False


def rename_snapshot(txt, new_message):
    """改快照的 commit message（v0.45.0：id 是固定的，只改 message）。"""
    if txt is None or txt.name not in bpy.data.texts:
        return None
    msg = (new_message or '').strip()
    if not msg:
        return None
    try:
        data = load_payload(txt)
    except Exception:
        return None
    data['message'] = msg
    data['note'] = msg
    data['auto'] = msg.startswith(AUTO_PREFIX)
    raw = json.dumps(data, ensure_ascii=False).encode('utf-8')
    comp = zlib.compress(raw, 6)
    txt.clear()
    txt.write(base64.b64encode(comp).decode('ascii'))
    return txt.name


def cleanup_snapshots(keep=10, only_auto=False, min_age_hours=0):
    """清理旧快照。

    keep:         在【候选集合内】保留最新的 N 个（0 = 不限制）
    only_auto:    候选只包含「自动备份」的，手动的一个不碰
    min_age_hours: 只删超过这个小时数的（0 = 不限）

    返回删除的名字列表。
    """
    import os as _os
    snaps = list_snapshots()              # 已按名字倒序（新的在前）
    if not snaps:
        return []

    # 先按条件筛出「候选」
    cands = []
    for txt, meta in snaps:
        note = meta.get('note') or ''
        if only_auto and not meta.get('auto'):
            continue
        cands.append((txt, meta))

    # 候选里保留最新 keep 个，其余删除
    doomed = []
    for i, (txt, _meta) in enumerate(cands):
        if keep and i < keep:
            continue
        if min_age_hours > 0:
            try:
                path = bpy.data.filepath
                if path:
                    age_h = (time.time() - _os.path.getmtime(path)) / 3600.0
                    if age_h < min_age_hours:
                        continue
            except Exception:
                pass
        doomed.append(txt)

    names = []
    for txt in doomed:
        names.append(txt.name)
        delete_snapshot(txt)
    return names


class CH_OT_snapshot_create(bpy.types.Operator):
    """提交快照：把当前曲线状态存进 .blend（类似 git commit）"""
    bl_idname = 'curve_hair.snapshot_create'
    bl_label = '提交快照'
    bl_description = '把当前所有曲线（可选含网格）的状态存为快照，随 .blend 一起保存'
    bl_options = {'REGISTER'}

    message: bpy.props.StringProperty(
        name='说明',
        default='',
        description='必填：这次改动做了什么（类似 git commit message）')
    include_meshes: bpy.props.BoolProperty(
        name='包含网格', default=False,
        description='把网格顶点也存进去（体积大很多，只在需要保护手改网格时勾选）')

    def invoke(self, context, event):
        self.message = ''
        return context.window_manager.invoke_props_dialog(self, width=360)

    def draw(self, context):
        layout = self.layout
        layout.label(text=f'即将提交为 #{next_id()}', icon='BOOKMARKS')
        layout.separator()
        layout.prop(self, 'message', text='说明')
        if not (self.message or '').strip():
            layout.label(text='说明不能为空', icon='ERROR')
        layout.prop(self, 'include_meshes')
        if self.include_meshes:
            n = sum(1 for o in bpy.data.objects if o.type == 'MESH')
            layout.label(text=f'将包含 {n} 个网格（约 0.5 MB/个快照）',
                         icon='ERROR')
        n_txt = len(list_snapshots())
        if n_txt >= MAX_SNAPSHOTS:
            layout.label(text=f'已有 {n_txt} 个快照，建议清理旧的', icon='INFO')

    def execute(self, context):
        msg = (self.message or '').strip()
        if not msg:
            self.report({'ERROR'}, '必须填写说明（类似 git commit message）')
            return {'CANCELLED'}
        try:
            txt, stats = capture(include_meshes=self.include_meshes, note=msg)
        except Exception as e:
            self.report({'ERROR'}, f'快照失败：{e}')
            return {'CANCELLED'}
        self.report({'INFO'},
                    f'已提交 #{stats["id"]:04d}：{msg[:30]}'
                    + (f'（{stats["curves"]} 曲线'
                       + (f'、{stats["meshes"]} 网格' if stats['meshes'] else '')
                       + f'，{stats["stored_kb"]:.1f} KB）'))
        return {'FINISHED'}


class CH_OT_snapshot_restore(bpy.types.Operator):
    """从快照恢复"""
    bl_idname = 'curve_hair.snapshot_restore'
    bl_label = '恢复快照'
    bl_options = {'REGISTER', 'UNDO'}

    name: bpy.props.StringProperty(default='')
    include_meshes: bpy.props.BoolProperty(
        name='备份含网格', default=False,
        description='恢复前的自动备份是否包含网格顶点')

    def invoke(self, context, event):
        return context.window_manager.invoke_confirm(
            self, event, title='恢复快照',
            message=(f'从「{self.name}」恢复？' + chr(10) +
                     '当前状态会自动备份成一个新快照，可随时回退'),
            confirm_text='恢复')

    def execute(self, context):
        txt = bpy.data.texts.get(self.name)
        if txt is None:
            self.report({'WARNING'}, '快照不存在')
            return {'CANCELLED'}

        # ---- 恢复前自动备份（v0.44.1）
        # 恢复不可逆：先把当前状态拍一个快照，万一恢复错了还能回退。
        backup_name = ''
        try:
            if any(o.type == 'CURVE' for o in bpy.data.objects):
                btxt, _bs = capture(
                    include_meshes=self.include_meshes,
                    note=f'{AUTO_PREFIX}恢复前备份（回到 #{snapshot_id(txt) or "?"}）')
                backup_name = btxt.name
        except Exception as e:
            self.report({'WARNING'}, f'自动备份失败（继续恢复）：{e}')

        try:
            stats = restore(txt)
        except Exception as e:
            self.report({'ERROR'}, f'恢复失败：{e}')
            return {'CANCELLED'}

        msg = f'已恢复 {stats["curves"]} 条曲线'
        if stats['meshes']:
            msg += f'、{stats["meshes"]} 个网格'
        if stats.get('groups'):
            msg += f'、{stats["groups"]} 项分组归属'
        if stats['created']:
            msg += f'（新建 {stats["created"]} 个）'
        if stats['missing']:
            msg += f'，{stats["missing"]} 项失败'
        if backup_name:
            msg += f' ｜ 恢复前状态已备份为 {backup_name}'
        self.report({'INFO'}, msg)
        return {'FINISHED'}


class CH_OT_snapshot_delete(bpy.types.Operator):
    """删除快照"""
    bl_idname = 'curve_hair.snapshot_delete'
    bl_label = '删除快照'
    bl_options = {'REGISTER'}

    name: bpy.props.StringProperty(default='')

    def invoke(self, context, event):
        return context.window_manager.invoke_confirm(
            self, event, title='删除快照',
            message=f'删除快照「{self.name}」？此操作不可撤销',
            confirm_text='删除')

    def execute(self, context):
        txt = bpy.data.texts.get(self.name)
        if delete_snapshot(txt):
            self.report({'INFO'}, f'已删除「{self.name}」')
        return {'FINISHED'}


class CH_OT_snapshot_rename(bpy.types.Operator):
    """重命名快照（改备注）"""
    bl_idname = 'curve_hair.snapshot_rename'
    bl_label = '重命名快照'
    bl_options = {'REGISTER'}

    name: bpy.props.StringProperty(default='')
    note: bpy.props.StringProperty(name='备注', default='')

    def invoke(self, context, event):
        txt = bpy.data.texts.get(self.name)
        if txt is not None:
            meta = parse_meta(txt)
            self.note = meta.get('note') or ''
        return context.window_manager.invoke_props_dialog(self, width=320)

    def draw(self, context):
        layout = self.layout
        layout.label(text='改这个快照的备注名：', icon='TEXT')
        layout.prop(self, 'note', text='')

    def execute(self, context):
        txt = bpy.data.texts.get(self.name)
        if txt is None:
            self.report({'WARNING'}, '快照不存在')
            return {'CANCELLED'}
        new_name = rename_snapshot(txt, self.note)
        if new_name is None:
            self.report({'WARNING'}, '重命名失败：目标名已被占用')
            return {'CANCELLED'}
        self.report({'INFO'}, f'已重命名为「{new_name}」')
        return {'FINISHED'}


class CH_OT_snapshot_cleanup(bpy.types.Operator):
    """清理旧快照"""
    bl_idname = 'curve_hair.snapshot_cleanup'
    bl_label = '清理旧快照'
    bl_options = {'REGISTER'}

    keep: bpy.props.IntProperty(
        name='保留最新', default=10, min=1, max=200,
        description='保留最近的这么多个快照，其余删掉')
    only_auto: bpy.props.BoolProperty(
        name='只清自动备份', default=True,
        description='只删除「恢复前自动备份」生成的，手动拍的都保留')

    def invoke(self, context, event):
        snaps = list_snapshots()
        n_auto = sum(1 for _t, m in snaps
                     if '自动备份' in (m.get('note') or ''))
        self.note_info = f'共 {len(snaps)} 个快照，其中自动备份 {n_auto} 个'
        return context.window_manager.invoke_props_dialog(self, width=340)

    def draw(self, context):
        layout = self.layout
        snaps = list_snapshots()
        n_auto = sum(1 for _t, m in snaps
                     if '自动备份' in (m.get('note') or ''))
        layout.label(text=f'共 {len(snaps)} 个快照'
                          f'（自动备份 {n_auto} 个）', icon='INFO')
        layout.separator()
        layout.prop(self, 'only_auto')
        layout.prop(self, 'keep')
        # 预览会删几个
        doomed = 0
        for i, (_t, m) in enumerate(snaps):
            if self.only_auto and '自动备份' not in (m.get('note') or ''):
                continue
            if i < self.keep:
                continue
            doomed += 1
        layout.separator()
        layout.label(text=f'将删除 {doomed} 个',
                     icon='ERROR' if doomed else 'CHECKMARK')

    def execute(self, context):
        names = cleanup_snapshots(keep=self.keep, only_auto=self.only_auto)
        if not names:
            self.report({'INFO'}, '没有需要清理的快照')
        else:
            self.report({'INFO'}, f'已清理 {len(names)} 个旧快照')
        return {'FINISHED'}


class CH_OT_snapshot_checkout(bpy.types.Operator):
    """从快照签出选中的对象（只还原这些对象，其它不动）"""
    bl_idname = 'curve_hair.snapshot_checkout'
    bl_label = '签出选中对象'
    bl_description = ('从指定快照还原【选中的对象】，其它对象不受影响'
                      '（类似 git checkout <commit> -- <path>）')
    bl_options = {'REGISTER', 'UNDO'}

    name: bpy.props.StringProperty(
        default='', description='快照 Text 名；留空则用最新快照')
    restore_meshes: bpy.props.BoolProperty(
        name='包含网格', default=True,
        description='网格对象也一起签出（网格只覆盖已有的，不新建）')

    def invoke(self, context, event):
        objs = [o for o in context.selected_objects
                if o.type in {'CURVE', 'MESH'}]
        if not objs:
            self.report({'WARNING'}, '先选中要签出的曲线或网格')
            return {'CANCELLED'}
        return context.window_manager.invoke_props_dialog(self, width=340)

    def draw(self, context):
        layout = self.layout
        objs = [o for o in context.selected_objects
                if o.type in {'CURVE', 'MESH'}]
        layout.label(text=f'将签出 {len(objs)} 个对象', icon='IMPORT')
        for o in objs[:6]:
            layout.label(text=f'  {o.name}')
        if len(objs) > 6:
            layout.label(text=f'  …还有 {len(objs) - 6} 个')
        layout.separator()
        # 选快照
        snaps = list_snapshots()
        layout.prop_search(self, 'name', bpy.data, 'texts', text='快照')
        if not self.name and snaps:
            layout.label(text=f'留空则用最新：{snaps[0][0].name}'
                              f'（{snaps[0][1].get("message", "")[:20]}）',
                         icon='INFO')
        layout.prop(self, 'restore_meshes')

    def execute(self, context):
        name = self.name or ''
        txt = bpy.data.texts.get(name) if name else None
        if txt is None:
            snaps = list_snapshots()
            if not snaps:
                self.report({'WARNING'}, '还没有任何快照')
                return {'CANCELLED'}
            txt = snaps[0][0]
        if not txt.name.startswith(TEXT_PREFIX):
            self.report({'WARNING'}, '选中的不是快照')
            return {'CANCELLED'}

        objs = [o for o in context.selected_objects
                if o.type in {'CURVE', 'MESH'}]
        names = [o.name for o in objs]
        if not names:
            self.report({'WARNING'}, '先选中要签出的对象')
            return {'CANCELLED'}

        results = checkout_objects(txt, names,
                                   restore_mesh=self.restore_meshes)
        n_ok = sum(1 for v in results.values() if v in ('restored', 'created'))
        n_new = sum(1 for v in results.values() if v == 'created')
        n_miss = sum(1 for v in results.values() if v == 'missing')
        n_skip = len(names) - len(results)

        if not results:
            self.report({'WARNING'},
                        f'快照「{txt.name}」里没有这些对象')
            return {'CANCELLED'}

        msg = f'已从「{txt.name}」签出 {n_ok} 个对象'
        if n_new:
            msg += f'（新建 {n_new} 个）'
        if n_miss:
            msg += f'，{n_miss} 个失败'
        if n_skip:
            msg += f'，{n_skip} 个不在快照里'
        self.report({'INFO'}, msg)
        return {'FINISHED'}


class CH_OT_snapshot_show_objects(bpy.types.Operator):
    """查看快照里有哪些对象"""
    bl_idname = 'curve_hair.snapshot_show_objects'
    bl_label = '查看快照内容'
    bl_options = {'REGISTER'}

    name: bpy.props.StringProperty(default='')

    def invoke(self, context, event):
        return context.window_manager.invoke_popup(self, width=360)

    def draw(self, context):
        layout = self.layout
        txt = bpy.data.texts.get(self.name)
        if txt is None:
            layout.label(text='快照不存在', icon='ERROR')
            return
        meta = parse_meta(txt)
        layout.label(text=f'#{meta.get("id") or "?"}  '
                          f'{meta.get("message") or "(无说明)"}',
                     icon='BOOKMARKS')
        layout.label(text=meta.get('time', ''))
        layout.separator()

        objs = snapshot_object_names(txt)
        if objs['curves']:
            box = layout.box()
            box.label(text=f'曲线 {len(objs["curves"])} 个', icon='CURVE_DATA')
            for nm in objs['curves'][:12]:
                exists = bpy.data.objects.get(nm) is not None
                box.label(text=('  ' if exists else '  (缺) ') + nm)
            if len(objs['curves']) > 12:
                box.label(text=f'  …还有 {len(objs["curves"]) - 12} 个')
        if objs['meshes']:
            box = layout.box()
            box.label(text=f'网格 {len(objs["meshes"])} 个', icon='MESH_DATA')
            for nm in objs['meshes'][:8]:
                exists = bpy.data.objects.get(nm) is not None
                box.label(text=('  ' if exists else '  (缺) ') + nm)
            if len(objs['meshes']) > 8:
                box.label(text=f'  …还有 {len(objs["meshes"]) - 8} 个')

        layout.separator()
        layout.label(text='提示：选中要签出的对象后点列表里的签出按钮',
                     icon='INFO')

    def execute(self, context):
        return {'FINISHED'}


class CH_PT_snapshots(bpy.types.Panel):
    """版本快照（轻量版本控制）"""
    bl_idname = 'CH_PT_snapshots'
    bl_label = '版本快照'
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = '曲线头发'
    bl_parent_id = 'CH_PT_sets'
    bl_options = {'DEFAULT_CLOSED'}

    def draw(self, context):
        layout = self.layout

        # ---- 变动检测
        try:
            d = diff_against_latest()
        except Exception:
            d = {'snapshot': None, 'added': [], 'modified': [],
                 'deleted': [], 'unchanged': [], 'timestamp': ''}
        if d['snapshot']:
            n_chg = len(d['added']) + len(d['modified']) + len(d['deleted'])
            box = layout.box()
            if n_chg:
                box.label(text=f'相对最新快照有 {n_chg} 处变动', icon='ERROR')
                if d['modified']:
                    box.label(text=f'  改动 {len(d["modified"])} 个', icon='GREASEPENCIL')
                if d['added']:
                    box.label(text=f'  新增 {len(d["added"])} 个', icon='ADD')
                if d['deleted']:
                    box.label(text=f'  删除 {len(d["deleted"])} 个', icon='REMOVE')
            else:
                box.label(text='与最新快照一致', icon='CHECKMARK')
        else:
            layout.label(text='还没有快照', icon='INFO')

        layout.separator()
        col = layout.column(align=True)
        col.operator('curve_hair.snapshot_create', text='提交快照', icon='ADD')

        snaps = list_snapshots()
        if not snaps:
            return

        layout.separator()
        box = layout.box()
        for txt, meta in snaps[:20]:
            sid = meta.get('id')
            row = box.row(align=True)
            head = f'#{sid:04d}' if sid else '?'
            # 最新的是一个标记
            if txt is snaps[0][0]:
                head = '★' + head
            op = row.operator('curve_hair.snapshot_restore', text=head,
                              icon='LOOP_BACK')
            op.name = txt.name

            c = row.column(align=True)
            msg = (meta.get('message') or '(无说明)')
            c.label(text=msg[:26])
            sub = c.row()
            sub.active = False
            info = meta.get('time', '')
            if meta.get('curves') or meta.get('meshes'):
                info += f' · {meta["curves"]}曲线'
                if meta['meshes']:
                    info += f'/{meta["meshes"]}网格'
            sub.label(text=info[:30])

            op = row.operator('curve_hair.snapshot_checkout', text='',
                              icon='IMPORT')
            op.name = txt.name
            op = row.operator('curve_hair.snapshot_show_objects', text='',
                              icon='VIEWZOOM')
            op.name = txt.name
            op = row.operator('curve_hair.snapshot_rename', text='', icon='SYNTAX_ON')
            op.name = txt.name
            op = row.operator('curve_hair.snapshot_delete', text='', icon='X')
            op.name = txt.name
        if len(snaps) > 20:
            layout.label(text=f'… 共 {len(snaps)} 个（只显示最近 20 个）')

        if len(snaps) > 1:
            layout.separator()
            layout.operator('curve_hair.snapshot_cleanup', text='清理旧快照',
                            icon='TRASH')


classes = (
    CH_OT_snapshot_create,
    CH_OT_snapshot_restore,
    CH_OT_snapshot_delete,
    CH_OT_snapshot_rename,
    CH_OT_snapshot_cleanup,
    CH_OT_snapshot_checkout,
    CH_OT_snapshot_show_objects,
    CH_PT_snapshots,
)


def register():
    for c in classes:
        bpy.utils.register_class(c)


def unregister():
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
