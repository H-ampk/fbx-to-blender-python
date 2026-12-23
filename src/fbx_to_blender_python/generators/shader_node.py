"""シェーダーノードと接続の復元ランタイム。bpy には依存しない。"""

from __future__ import annotations

SHADER_NODE_RUNTIME = '''
def _find_socket(sockets, identifier, name, index, socket_type):
    """識別子、名前、番号の順でソケットを探す。見つからなければ None。"""
    items = list(sockets)
    if identifier:
        matches = [socket for socket in items if getattr(socket, 'identifier', None) == identifier]
        if len(matches) == 1:
            return matches[0]
    if name:
        matches = [
            socket for socket in items
            if socket.name == name and (not socket_type or socket.type == socket_type)
        ]
        if len(matches) == 1:
            return matches[0]
    if index is not None and 0 <= index < len(items):
        socket = items[index]
        if (not name or socket.name == name) and (not socket_type or socket.type == socket_type):
            return socket
    return None


def _socket_missing(diagnostics, material_id, node_id, socket_label):
    _diagnose(
        diagnostics,
        'WARNING',
        'MATERIAL_SOCKET_NOT_FOUND',
        f"マテリアル {material_id} のノード {node_id} にソケット {socket_label!r} がありません。",
        material_id=material_id,
        node_id=node_id,
    )


def _set_property(owner, key, value, diagnostics, material_id, node_id):
    if not hasattr(owner, key):
        _diagnose(
            diagnostics,
            'WARNING',
            'MATERIAL_NODE_SETTING_NOT_RESTORED',
            f"マテリアル {material_id} のノード {node_id} に設定 {key!r} がありません。",
            material_id=material_id,
            node_id=node_id,
        )
        return False
    try:
        setattr(owner, key, tuple(value) if isinstance(value, list) else value)
        return True
    except Exception as exc:
        _diagnose(
            diagnostics,
            'WARNING',
            'MATERIAL_NODE_SETTING_NOT_RESTORED',
            f"マテリアル {material_id} のノード {node_id} の設定 {key!r} を復元できません: {exc}",
            material_id=material_id,
            node_id=node_id,
        )
        return False


def _restore_color_ramp(ramp, data, diagnostics, material_id, node_id):
    elements = ramp.elements
    wanted = sorted(data.get('elements') or [], key=lambda item: item['position'])
    if len(wanted) < 2:
        _diagnose(
            diagnostics,
            'WARNING',
            'MATERIAL_NODE_SETTING_NOT_RESTORED',
            f"マテリアル {material_id} のノード {node_id} のカラーランプ要素が不足しています。",
            material_id=material_id,
            node_id=node_id,
        )
        return
    # 既存の 2 要素を両端へ置き、残りを追加する。要素は位置順に並び直される。
    elements[0].position = 0.0
    elements[1].position = 1.0
    elements[0].color = tuple(wanted[0]['color'])
    elements[1].color = tuple(wanted[-1]['color'])
    for item in wanted[1:-1]:
        created = elements.new(float(item['position']))
        created.color = tuple(item['color'])
    ordered = list(elements)
    if len(ordered) != len(wanted):
        _diagnose(
            diagnostics,
            'WARNING',
            'MATERIAL_NODE_SETTING_NOT_RESTORED',
            f"マテリアル {material_id} のノード {node_id} のカラーランプ要素数が一致しません。",
            material_id=material_id,
            node_id=node_id,
        )
        return
    # 両端の位置を最後に合わせる。
    ordered[0].position = float(wanted[0]['position'])
    ordered = list(elements)
    ordered[-1].position = float(wanted[-1]['position'])
    for element, item in zip(list(elements), wanted):
        element.color = tuple(item['color'])
    for key in ('interpolation', 'color_mode', 'hue_interpolation'):
        if key in data:
            _set_property(ramp, key, data[key], diagnostics, material_id, node_id)


def _restore_node_properties(node, data, objects, diagnostics, material_id):
    node_id = data['node_id']
    properties = data.get('properties') or {}
    for key, value in properties.items():
        if key == 'color_ramp':
            _restore_color_ramp(node.color_ramp, value, diagnostics, material_id, node_id)
        elif key in ('texture_mapping', 'color_mapping'):
            target = getattr(node, key, None)
            if target is None:
                _set_property(node, key, value, diagnostics, material_id, node_id)
                continue
            for sub_key, sub_value in value.items():
                if sub_key == 'color_ramp':
                    _restore_color_ramp(target.color_ramp, sub_value, diagnostics, material_id, node_id)
                else:
                    _set_property(target, sub_key, sub_value, diagnostics, material_id, node_id)
        elif key == 'object_id':
            target = objects.get(value)
            if target is None:
                _diagnose(
                    diagnostics,
                    'WARNING',
                    'MATERIAL_OBJECT_REFERENCE_NOT_RESTORED',
                    f"マテリアル {material_id} のノード {node_id} が参照するオブジェクト {value} がありません。",
                    material_id=material_id,
                    node_id=node_id,
                )
            else:
                node.object = target
        elif key == 'is_active_output':
            continue
        else:
            _set_property(node, key, value, diagnostics, material_id, node_id)


def _restore_socket_values(node, data, diagnostics, material_id):
    node_id = data['node_id']
    for direction in ('inputs', 'outputs'):
        sockets = getattr(node, direction)
        for socket_data in data.get(direction) or []:
            socket = _find_socket(
                sockets,
                socket_data.get('identifier'),
                socket_data.get('name'),
                socket_data.get('index'),
                socket_data.get('socket_type'),
            )
            if socket is None:
                _socket_missing(diagnostics, material_id, node_id, socket_data.get('identifier') or socket_data.get('name'))
                continue
            if socket_data.get('hide'):
                socket.hide = True
            if not socket_data.get('has_value'):
                continue
            value = socket_data.get('default_value')
            try:
                socket.default_value = tuple(value) if isinstance(value, list) else value
            except Exception as exc:
                _diagnose(
                    diagnostics,
                    'WARNING',
                    'MATERIAL_SOCKET_VALUE_NOT_RESTORED',
                    f"マテリアル {material_id} のノード {node_id} のソケット {socket.name!r} の値を復元できません: {exc}",
                    material_id=material_id,
                    node_id=node_id,
                )


def restore_material_nodes(material, data, images, objects, diagnostics):
    """ノード、設定、ソケット値、画像参照を復元する。"""
    material_id = data['material_id']
    tree = material.node_tree
    if tree is None:
        _diagnose(diagnostics, 'WARNING', 'MATERIAL_PARTIAL_RECONSTRUCTION', f"マテリアル {material_id} にノードツリーがありません。", material_id=material_id)
        return {}
    tree.nodes.clear()
    nodes = {}
    for item in data.get('nodes') or []:
        node_id = item['node_id']
        if not item.get('supported') or item['node_type'] not in SUPPORTED_SHADER_NODES:
            _diagnose(
                diagnostics,
                'WARNING',
                'MATERIAL_NODE_UNSUPPORTED',
                f"マテリアル {material_id} のノード {item['name']!r} ({item['node_type']}) は未対応のため復元しません。",
                material_id=material_id,
                node_id=node_id,
            )
            continue
        try:
            node = tree.nodes.new(item['node_type'])
        except Exception as exc:
            _diagnose(
                diagnostics,
                'WARNING',
                'MATERIAL_NODE_UNSUPPORTED',
                f"マテリアル {material_id} のノード {item['name']!r} ({item['node_type']}) を作成できません: {exc}",
                material_id=material_id,
                node_id=node_id,
            )
            continue
        node.name = item['name']
        if node.name != item['name']:
            _diagnose(
                diagnostics,
                'INFO',
                'MATERIAL_NODE_RENAMED',
                f"マテリアル {material_id} のノード {item['name']!r} は {node.name!r} として作成されました。",
                material_id=material_id,
                node_id=node_id,
            )
        node.label = item.get('label') or ''
        node.location = tuple(item.get('location') or (0.0, 0.0))
        if item.get('width') is not None:
            node.width = item['width']
        node.hide = bool(item.get('hide'))
        node.mute = bool(item.get('mute'))
        nodes[node_id] = node

    for item in data.get('nodes') or []:
        node = nodes.get(item['node_id'])
        parent_id = item.get('parent_node_id')
        if node is None or parent_id is None:
            continue
        parent = nodes.get(parent_id)
        if parent is None:
            _diagnose(
                diagnostics,
                'WARNING',
                'MATERIAL_NODE_PARENT_NOT_RESTORED',
                f"マテリアル {material_id} のノード {item['node_id']} の親フレームを復元できません。",
                material_id=material_id,
                node_id=item['node_id'],
            )
            continue
        node.parent = parent
        node.location = tuple(item.get('location') or (0.0, 0.0))

    for item in data.get('nodes') or []:
        node = nodes.get(item['node_id'])
        if node is not None:
            _restore_node_properties(node, item, objects, diagnostics, material_id)

    for item in data.get('nodes') or []:
        node = nodes.get(item['node_id'])
        if node is not None:
            _restore_socket_values(node, item, diagnostics, material_id)

    for item in data.get('nodes') or []:
        node = nodes.get(item['node_id'])
        texture_id = item.get('texture_id')
        if node is None or texture_id is None:
            continue
        image = images.get(texture_id)
        if image is None:
            _diagnose(
                diagnostics,
                'WARNING',
                'TEXTURE_RESTORE_FAILED',
                f"マテリアル {material_id} のノード {item['node_id']} の画像 {texture_id} がありません。",
                material_id=material_id,
                node_id=item['node_id'],
            )
            continue
        node.image = image
    return nodes


def restore_material_links(material, data, nodes, diagnostics):
    """ノード間の接続とアクティブな Material Output を復元する。"""
    material_id = data['material_id']
    tree = material.node_tree
    if tree is None:
        return
    for index, link in enumerate(data.get('links') or []):
        source = nodes.get(link['from_node_id'])
        target = nodes.get(link['to_node_id'])
        if source is None or target is None:
            _diagnose(
                diagnostics,
                'WARNING',
                'MATERIAL_LINK_NOT_RESTORED',
                f"マテリアル {material_id} の接続 {index} は復元されていないノードを含むため接続しません。",
                material_id=material_id,
                link_index=index,
            )
            continue
        from_socket = _find_socket(
            source.outputs,
            link.get('from_socket_identifier'),
            link.get('from_socket_name'),
            link.get('from_socket_index'),
            link.get('from_socket_type'),
        )
        to_socket = _find_socket(
            target.inputs,
            link.get('to_socket_identifier'),
            link.get('to_socket_name'),
            link.get('to_socket_index'),
            link.get('to_socket_type'),
        )
        if from_socket is None:
            _socket_missing(diagnostics, material_id, link['from_node_id'], link.get('from_socket_identifier') or link.get('from_socket_name'))
        if to_socket is None:
            _socket_missing(diagnostics, material_id, link['to_node_id'], link.get('to_socket_identifier') or link.get('to_socket_name'))
        if from_socket is None or to_socket is None:
            _diagnose(
                diagnostics,
                'WARNING',
                'MATERIAL_LINK_NOT_RESTORED',
                f"マテリアル {material_id} の接続 {index} のソケットが見つかりません。",
                material_id=material_id,
                link_index=index,
            )
            continue
        try:
            created = tree.links.new(from_socket, to_socket)
        except Exception as exc:
            created = None
            reason = str(exc)
        else:
            reason = ''
        if created is None or (link.get('is_valid', True) and not getattr(created, 'is_valid', True)):
            _diagnose(
                diagnostics,
                'WARNING',
                'MATERIAL_LINK_NOT_RESTORED',
                f"マテリアル {material_id} の接続 {index} を復元できません。{reason}",
                material_id=material_id,
                link_index=index,
            )
            continue
        if link.get('is_muted'):
            created.is_muted = True

    for item in data.get('nodes') or []:
        node = nodes.get(item['node_id'])
        if node is None or item['node_type'] != 'ShaderNodeOutputMaterial':
            continue
        if (item.get('properties') or {}).get('is_active_output'):
            node.is_active_output = True
    active = data.get('active_output_node_id')
    if active is not None:
        node = nodes.get(active)
        if node is None:
            _diagnose(
                diagnostics,
                'WARNING',
                'MATERIAL_PARTIAL_RECONSTRUCTION',
                f"マテリアル {material_id} のアクティブな Material Output を復元できません。",
                material_id=material_id,
            )
        else:
            node.is_active_output = True
'''
