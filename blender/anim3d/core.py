"""Shared helpers for the 3D modules. Runs inside Blender only (needs bpy).

Taken from blender/soft_character_test.py so every module builds things the same way.
World conventions: metres, Z up, a character at rest faces -Y (towards a camera placed at -Y).
"""
from __future__ import annotations

import math

import bpy
from mathutils import Quaternion, Vector

X, Y, Z = Vector((1, 0, 0)), Vector((0, 1, 0)), Vector((0, 0, 1))


def reset_scene():
    bpy.ops.wm.read_factory_settings(use_empty=True)
    return bpy.context.scene


def collection():
    return bpy.context.scene.collection


# ---------------------------------------------------------------- easing


def ease(p: float) -> float:
    p = min(max(p, 0.0), 1.0)
    return p * p * (3 - 2 * p)


def window(t: float, a: float, b: float, fade: float = 0.3) -> float:
    """1 between a and b, easing in and out over `fade` seconds; 0 outside."""
    return ease((t - a) / fade) * (1 - ease((t - b) / fade))


def lerp(a, b, t):
    return tuple(a[i] + (b[i] - a[i]) * t for i in range(len(a)))


# ---------------------------------------------------------------- materials


def material(name, color, rough=0.6, metal=0.0, emission=None, strength=0.0, sss=0.0, bump=0.0, bump_scale=60.0,
             transmission=0.0, wood=False):
    """A Principled material. bump adds fine noise texture (wool, knit, hair); wood adds rings of grain."""
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    nt = m.node_tree
    bsdf = nt.nodes.get("Principled BSDF")
    bsdf.inputs["Base Color"].default_value = (*color, 1)
    bsdf.inputs["Roughness"].default_value = rough
    bsdf.inputs["Metallic"].default_value = metal
    if sss:
        bsdf.inputs["Subsurface Weight"].default_value = sss
        bsdf.inputs["Subsurface Radius"].default_value = (1.0, 0.35, 0.2)
        bsdf.inputs["Subsurface Scale"].default_value = 0.02
    if emission:
        bsdf.inputs["Emission Color"].default_value = (*emission, 1)
        bsdf.inputs["Emission Strength"].default_value = strength
    if transmission:
        bsdf.inputs["Transmission Weight"].default_value = transmission
    if bump:
        noise = nt.nodes.new("ShaderNodeTexNoise")
        noise.inputs["Scale"].default_value = bump_scale
        noise.inputs["Detail"].default_value = 8.0
        b = nt.nodes.new("ShaderNodeBump")
        b.inputs["Strength"].default_value = bump
        nt.links.new(noise.outputs["Fac"], b.inputs["Height"])
        nt.links.new(b.outputs["Normal"], bsdf.inputs["Normal"])
    if wood:
        tex = nt.nodes.new("ShaderNodeTexWave")
        tex.wave_type = "RINGS"
        tex.inputs["Scale"].default_value = 3.0
        tex.inputs["Distortion"].default_value = 6.0
        mapping = nt.nodes.new("ShaderNodeMapping")
        mapping.inputs["Scale"].default_value = (1.0, 1.0, 0.15)
        coord = nt.nodes.new("ShaderNodeTexCoord")
        ramp = nt.nodes.new("ShaderNodeValToRGB")
        ramp.color_ramp.elements[0].color = (*[c * 0.6 for c in color], 1)
        ramp.color_ramp.elements[1].color = (*color, 1)
        nt.links.new(coord.outputs["Object"], mapping.inputs["Vector"])
        nt.links.new(mapping.outputs["Vector"], tex.inputs["Vector"])
        nt.links.new(tex.outputs["Fac"], ramp.inputs["Fac"])
        nt.links.new(ramp.outputs["Color"], bsdf.inputs["Base Color"])
    return m


# ---------------------------------------------------------------- objects


def smooth(obj):
    for p in obj.data.polygons:
        p.use_smooth = True


def blob(name, size, loc, mat, rot=(0, 0, 0), kind="sphere", segments=40, subdiv=1):
    """A smooth sphere or cylinder scaled to `size`."""
    if kind == "sphere":
        bpy.ops.mesh.primitive_uv_sphere_add(radius=1, segments=segments, ring_count=segments // 2, location=loc, rotation=rot)
    else:
        bpy.ops.mesh.primitive_cylinder_add(radius=1, depth=1, vertices=segments, location=loc, rotation=rot)
    obj = bpy.context.active_object
    obj.name = name
    obj.scale = size
    obj.data.materials.append(mat)
    smooth(obj)
    if subdiv:
        sub = obj.modifiers.new("smooth", "SUBSURF")
        sub.levels = sub.render_levels = subdiv
    return obj


def box(name, size, loc, mat, rot=(0, 0, 0), kind="cube", segments=32):
    """A plain box (cube) or cylinder; size is the full width, depth, height for a cube, radii and height for a cylinder."""
    if kind == "cube":
        bpy.ops.mesh.primitive_cube_add(size=1, location=loc, rotation=rot)
    else:
        bpy.ops.mesh.primitive_cylinder_add(radius=1, depth=1, vertices=segments, location=loc, rotation=rot)
    o = bpy.context.active_object
    o.name = name
    o.scale = size
    o.data.materials.append(mat)
    return o


def empty(name, loc=(0, 0, 0)):
    e = bpy.data.objects.new(name, None)
    e.empty_display_size = 0.05
    collection().objects.link(e)
    e.location = loc
    return e


def light(kind, name, loc, energy, color, size=0.5, rot=(0, 0, 0)):
    data = bpy.data.lights.new(name, kind)
    data.energy = energy
    data.color = color
    if hasattr(data, "shadow_soft_size"):
        data.shadow_soft_size = size
    obj = bpy.data.objects.new(name, data)
    obj.location, obj.rotation_euler = loc, rot
    collection().objects.link(obj)
    return obj


# ---------------------------------------------------------------- parenting


def on_bone(obj, rig, bone):
    """Fix an object to a bone so it moves with it, keeping where it is now."""
    bpy.context.view_layer.update()
    mw = obj.matrix_world.copy()
    obj.parent = rig
    obj.parent_type = "BONE"
    obj.parent_bone = bone
    bpy.context.view_layer.update()
    obj.matrix_world = mw


def hang(obj, parent):
    """Plain parenting that keeps the object where it is."""
    bpy.context.view_layer.update()
    obj.parent = parent
    obj.matrix_parent_inverse = parent.matrix_world.inverted()


# ---------------------------------------------------------------- skeletons and soft shapes


def build_rig(name, joints: dict, bones: dict):
    """An armature. joints: name -> (x, y, z). bones: name -> (head joint, tail joint, parent bone or None).

    Returns (rig object, rest orientations {bone: 3x3 matrix}) for `turn`.
    """
    data = bpy.data.armatures.new(name + "_rig")
    rig = bpy.data.objects.new(name, data)
    collection().objects.link(rig)
    bpy.context.view_layer.objects.active = rig
    bpy.ops.object.mode_set(mode="EDIT")
    for bname, (h, t, parent) in bones.items():
        eb = data.edit_bones.new(bname)
        eb.head, eb.tail = joints[h], joints[t]
        if parent:
            eb.parent = data.edit_bones[parent]
            eb.use_connect = False
    bpy.ops.object.mode_set(mode="POSE")
    for pb in rig.pose.bones:
        pb.rotation_mode = "QUATERNION"
    bpy.ops.object.mode_set(mode="OBJECT")
    rig.rotation_mode = "QUATERNION"
    rest = {b.name: b.matrix_local.to_3x3() for b in data.bones}
    return rig, rest


def turn(rest: dict, bone: str, axis: Vector, angle: float) -> Quaternion:
    """A rotation about a world axis (as the rest pose sees it), expressed in the bone's own frame.

    Character faces -Y at rest. For a limb hanging down: about X with a negative angle swings it forward;
    a positive angle on a shin bends the knee. About Z turns (yaw); about Y tilts sideways.
    """
    local = (rest[bone].inverted() @ axis).normalized()
    return Quaternion(local, angle)


def skin_shape(rig, name, points, edges, mat, subdiv=2):
    """A smooth shape grown around a stick figure tied to bones.

    points: [(position, radius_x, radius_y, bone)]. The armature bends the stick figure first, then the Skin
    modifier grows the body around it, so bends never stretch or tear.
    """
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata([p[0] for p in points], edges, [])
    obj = bpy.data.objects.new(name, mesh)
    collection().objects.link(obj)
    obj.data.materials.append(mat)
    groups = {}
    for i, (_, _, _, bone) in enumerate(points):
        g = groups.get(bone) or obj.vertex_groups.new(name=bone)
        groups[bone] = g
        g.add([i], 1.0, "REPLACE")
    arm_mod = obj.modifiers.new("rig", "ARMATURE")
    arm_mod.object = rig
    sk = obj.modifiers.new("skin", "SKIN")
    sk.use_smooth_shade = True
    sub = obj.modifiers.new("smooth", "SUBSURF")
    sub.levels = sub.render_levels = subdiv
    for i, p in enumerate(points):
        mesh.skin_vertices[0].data[i].radius = (p[1], p[2])
    mesh.skin_vertices[0].data[0].use_root = True
    obj.parent = rig
    return obj


def rigid_on_bone(rig, obj, bone):
    """A mesh carried entirely by one bone (through an armature modifier, so it renders deformed)."""
    g = obj.vertex_groups.new(name=bone)
    g.add(list(range(len(obj.data.vertices))), 1.0, "REPLACE")
    m = obj.modifiers.new("rig", "ARMATURE")
    m.object = rig
    while obj.modifiers[0].name != "rig":
        bpy.context.view_layer.objects.active = obj
        bpy.ops.object.modifier_move_up(modifier="rig")
    obj.parent = rig


# ---------------------------------------------------------------- contact shadows


def shadow_material(strength):
    """Black that fades out from the middle: a soft patch where something touches the floor."""
    m = bpy.data.materials.new(f"contact_shadow_{strength}")
    m.use_nodes = True
    nt = m.node_tree
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    mix = nt.nodes.new("ShaderNodeMixShader")
    clear = nt.nodes.new("ShaderNodeBsdfTransparent")
    dark = nt.nodes.new("ShaderNodeBsdfDiffuse")
    dark.inputs["Color"].default_value = (0, 0, 0, 1)
    grad = nt.nodes.new("ShaderNodeTexGradient")
    grad.gradient_type = "SPHERICAL"
    coord = nt.nodes.new("ShaderNodeTexCoord")
    ramp = nt.nodes.new("ShaderNodeValToRGB")
    ramp.color_ramp.elements[0].color = (0, 0, 0, 1)
    ramp.color_ramp.elements[1].position = 0.9
    ramp.color_ramp.elements[1].color = (strength, strength, strength, 1)
    nt.links.new(coord.outputs["Object"], grad.inputs["Vector"])
    nt.links.new(grad.outputs["Fac"], ramp.inputs["Fac"])
    nt.links.new(ramp.outputs["Color"], mix.inputs["Fac"])
    nt.links.new(clear.outputs[0], mix.inputs[1])
    nt.links.new(dark.outputs[0], mix.inputs[2])
    nt.links.new(mix.outputs[0], out.inputs["Surface"])
    if hasattr(m, "surface_render_method"):
        m.surface_render_method = "BLENDED"
    return m


def contact_shadow(rig, name, size, bone, strength):
    """A soft patch on the floor that follows a bone across it (never leaves the floor)."""
    bpy.ops.mesh.primitive_circle_add(vertices=32, radius=1, fill_type="NGON", location=(0, 0, 0.004))
    o = bpy.context.active_object
    o.name = name
    o.scale = (size[0], size[1], 1)
    o.data.materials.append(shadow_material(strength))
    con = o.constraints.new("COPY_LOCATION")
    con.target, con.subtarget = rig, bone
    con.use_z = False
    rot = o.constraints.new("COPY_ROTATION")
    rot.target = rig
    rot.use_x = rot.use_y = False
    return o


def heading_to(src_xy, dst_xy) -> float:
    """The Z rotation (radians) that turns a -Y facing character at src to face dst."""
    dx, dy = dst_xy[0] - src_xy[0], dst_xy[1] - src_xy[1]
    return math.atan2(dx, -dy)
