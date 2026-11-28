#!/usr/bin/env python3
"""Generate one measured can cylinder with a cylindrical UV bake and flat aluminum ends."""
from __future__ import annotations
import argparse
import json
import math
import sys
from pathlib import Path

import bpy
import numpy as np
from mathutils import Vector


def cli():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--name", default="can")
    parser.add_argument("--axis", choices=["auto", "x", "y", "z"], default="auto")
    parser.add_argument("--segments", type=int, default=256)
    parser.add_argument("--profile-rows", type=int, default=76)
    parser.add_argument("--texture-size", type=int, default=2048)
    parser.add_argument("--render-size", type=int, default=700)
    return parser.parse_args(argv)


def import_scan(path: Path):
    before = set(bpy.data.objects)
    if path.suffix.lower() == ".obj":
        bpy.ops.wm.obj_import(filepath=str(path))
    elif path.suffix.lower() == ".ply":
        bpy.ops.wm.ply_import(filepath=str(path))
    else:
        raise ValueError("Input must be OBJ or PLY")
    meshes = [obj for obj in bpy.data.objects
              if obj not in before and obj.type == "MESH"]
    if not meshes:
        raise RuntimeError("No mesh found in scan")
    return max(meshes, key=lambda obj: len(obj.data.vertices))


def normalize_scan(obj, axis_setting):
    matrix = obj.matrix_world.copy()
    points = [matrix @ vert.co for vert in obj.data.vertices]
    extents = [max(point[i] for point in points) - min(point[i] for point in points)
               for i in range(3)]
    axis = max(range(3), key=lambda i: extents[i]) if axis_setting == "auto" else "xyz".index(axis_setting)
    center = Vector(tuple((min(point[i] for point in points) +
                           max(point[i] for point in points)) * 0.5 for i in range(3)))
    for vert in obj.data.vertices:
        p = matrix @ vert.co - center
        if axis == 0:
            vert.co = Vector((p.y, -p.z, p.x))
        elif axis == 1:
            vert.co = Vector((p.x, -p.z, p.y))
        else:
            vert.co = p
    obj.matrix_world.identity()
    obj.data.update()
    points = [vert.co.copy() for vert in obj.data.vertices]
    z0, z1 = min(p.z for p in points), max(p.z for p in points)
    extent_x = max(p.x for p in points) - min(p.x for p in points)
    extent_y = max(p.y for p in points) - min(p.y for p in points)
    height = z1 - z0
    diameter = (extent_x + extent_y) * 0.5
    return points, axis, (extent_x, extent_y, height), z0, z1, diameter * 0.5


def find_source_image(obj):
    if not obj.data.uv_layers.active:
        raise RuntimeError("The source scan has no UV map")
    for material in obj.data.materials:
        if material and material.use_nodes:
            node = next((n for n in material.node_tree.nodes
                         if n.type == "TEX_IMAGE" and n.image), None)
            if node:
                return node.image, obj.data.uv_layers.active.name
    raise RuntimeError("The source scan has no base-colour image")


def sample_image(image, uv_points):
    pixels = np.asarray(image.pixels[:], dtype=np.float32).reshape(
        image.size[1], image.size[0], 4)
    height, width = pixels.shape[:2]
    uv = np.asarray(uv_points, dtype=np.float32)
    x = (uv[:, 0] % 1.0) * width
    y = np.clip(uv[:, 1], 0.0, 1.0) * (height - 1)
    x0 = np.floor(x).astype(np.int32) % width
    x1 = (x0 + 1) % width
    y0 = np.floor(y).astype(np.int32)
    y1 = np.minimum(y0 + 1, height - 1)
    dx = (x - np.floor(x))[:, None]
    dy = (y - np.floor(y))[:, None]
    c00, c10 = pixels[y0, x0, :3], pixels[y0, x1, :3]
    c01, c11 = pixels[y1, x0, :3], pixels[y1, x1, :3]
    return ((1-dx)*(1-dy)*c00 + dx*(1-dy)*c10 +
            (1-dx)*dy*c01 + dx*dy*c11)


def dominant_shell_colour(obj, source_image):
    mesh = obj.data
    uv_layer = mesh.uv_layers.active
    mesh.calc_loop_triangles()
    points = []
    for tri in mesh.loop_triangles:
        a, b, c = (mesh.vertices[i].co for i in tri.vertices)
        normal = (b-a).cross(c-a)
        if normal.length < 1e-12:
            continue
        normal.normalize()
        if abs(normal.z) >= 0.78:
            continue
        uv = [uv_layer.data[li].uv for li in tri.loops]
        points.append(((uv[0].x+uv[1].x+uv[2].x)/3,
                       (uv[0].y+uv[1].y+uv[2].y)/3))
    if not points:
        raise RuntimeError("No sidewall UVs found")
    colours = sample_image(source_image, points)
    saturation = colours.max(axis=1) - colours.min(axis=1)
    brightness = colours.mean(axis=1)
    painted = colours[(saturation > 0.10) & (brightness > 0.015) & (brightness < 0.85)]
    if not len(painted):
        painted = colours
    quantized = np.clip(np.round(painted * 31), 0, 31).astype(np.int32)
    keys = quantized[:, 0]*1024 + quantized[:, 1]*32 + quantized[:, 2]
    counts = np.bincount(keys, minlength=32768)
    key = int(counts.argmax())
    colour = painted[keys == key].mean(axis=0)
    return colour.astype(np.float32), int((keys == key).sum())


def create_cylindrical_bake_uv(obj, z0, z1, original_uv_name, aluminum_color):
    mesh = obj.data
    original = mesh.uv_layers[original_uv_name]
    cylindrical = mesh.uv_layers.new(name="CanCylindricalUV")
    for poly in mesh.polygons:
        raw = []
        for loop_index in poly.loop_indices:
            vert = mesh.vertices[mesh.loops[loop_index].vertex_index]
            u = (math.atan2(vert.co.y, vert.co.x) / (2*math.pi)) % 1.0
            v = (vert.co.z - z0) / (z1-z0)
            raw.append([u, v])
        reference = raw[0][0]
        for index in range(1, len(raw)):
            raw[index][0] -= round(raw[index][0] - reference)
        for loop_index, uv in zip(poly.loop_indices, raw):
            cylindrical.data[loop_index].uv = uv
        # Horizontal end faces are represented as aluminum, not label texture.
        poly.material_index = 1 if abs(poly.normal.z) >= 0.78 else 0
    mesh.uv_layers.active_index = len(mesh.uv_layers) - 1


def bake_shell_texture(obj, source_image, original_uv_name, z0, z1,
                       texture_size, dominant, output_path):
    create_cylindrical_bake_uv(obj, z0, z1, original_uv_name, dominant)
    mesh = obj.data
    shell = bpy.data.materials.new("Bake_Source_Outer_Shell")
    shell.use_nodes = True
    nodes, links = shell.node_tree.nodes, shell.node_tree.links
    nodes.clear()
    source_uv = nodes.new("ShaderNodeUVMap")
    source_uv.uv_map = original_uv_name
    tex = nodes.new("ShaderNodeTexImage")
    tex.image = source_image
    links.new(source_uv.outputs["UV"], tex.inputs["Vector"])
    emission = nodes.new("ShaderNodeEmission")
    output = nodes.new("ShaderNodeOutputMaterial")
    links.new(tex.outputs["Color"], emission.inputs["Color"])
    links.new(emission.outputs[0], output.inputs["Surface"])

    aluminum = bpy.data.materials.new("Bake_Source_Aluminum")
    aluminum.use_nodes = True
    cap_nodes, cap_links = aluminum.node_tree.nodes, aluminum.node_tree.links
    cap_nodes.clear()
    rgb = cap_nodes.new("ShaderNodeRGB")
    rgb.outputs[0].default_value = (0.52, 0.55, 0.59, 1.0)
    cap_emission = cap_nodes.new("ShaderNodeEmission")
    cap_output = cap_nodes.new("ShaderNodeOutputMaterial")
    cap_links.new(rgb.outputs[0], cap_emission.inputs["Color"])
    cap_links.new(cap_emission.outputs[0], cap_output.inputs["Surface"])

    target = bpy.data.images.new("Cylinder_Baked_BaseColor",
                                 width=texture_size, height=texture_size, alpha=True)
    for material in (shell, aluminum):
        target_node = material.node_tree.nodes.new("ShaderNodeTexImage")
        target_node.image = target
        material.node_tree.nodes.active = target_node
    mesh.materials.clear()
    mesh.materials.append(shell)
    mesh.materials.append(aluminum)
    scene = bpy.context.scene
    scene.render.engine = "CYCLES"
    scene.cycles.samples = 1
    scene.cycles.bake_type = "EMIT"
    scene.render.bake.use_selected_to_active = False
    scene.render.bake.use_clear = True
    scene.render.bake.margin = 16
    bpy.ops.object.select_all(action="DESELECT")
    obj.select_set(True)
    bpy.context.view_layer.objects.active = obj
    bpy.ops.object.bake(type="EMIT")

    pixels = np.asarray(target.pixels[:], dtype=np.float32).reshape(
        texture_size, texture_size, 4)
    rgb_pixels = pixels[:, :, :3]
    alpha = pixels[:, :, 3]
    chroma = rgb_pixels.max(axis=2) - rgb_pixels.min(axis=2)
    luminance = rgb_pixels.mean(axis=2)
    # Missing/neutral scan texels on the shell get the most common paint colour.
    missing = (alpha < 0.96) | (
        (chroma < 0.055) & (luminance > 0.10) & (luminance < 0.38))
    # The top and bottom planes have their own aluminum material on the final mesh.
    edge = max(1, int(texture_size * 0.012))
    missing[:edge, :] = True
    missing[-edge:, :] = True
    rgb_pixels[missing] = dominant
    pixels[:, :, 3] = 1.0
    target.pixels.foreach_set(pixels.reshape(-1))
    target.filepath_raw = str(output_path)
    target.file_format = "PNG"
    target.save()
    target.pack()
    valid_ratio = float(1.0 - missing.mean())
    return target, valid_ratio


def _quantile(values, q):
    values = sorted(values)
    if not values:
        raise RuntimeError("Cannot estimate a can profile from an empty sample")
    return values[min(len(values)-1, max(0, int(round(q*(len(values)-1)))))]


def measure_bottom_radius(source, z0, quantile=0.50):
    """Measure the recessed bottom footprint from downward-facing scan triangles."""
    mesh = source.data
    mesh.calc_loop_triangles()
    samples = []
    for tri in mesh.loop_triangles:
        a, b, c = (mesh.vertices[i].co for i in tri.vertices)
        normal = (b-a).cross(c-a)
        if normal.length < 1e-12:
            continue
        normal.normalize()
        center_z = (a.z+b.z+c.z)/3.0
        if normal.z < -0.50 and center_z <= z0 + 0.012:
            for point in (a, b, c):
                samples.append(math.hypot(point.x, point.y))
    if len(samples) < 30:
        raise RuntimeError(f"Insufficient bottom scan surface samples: {len(samples)}")
    return _quantile(samples, quantile), len(samples)


def measure_sidewall_profile(source, z0, z1, bottom_radius, top_radius, row_count=76):
    """
    Estimate an axisymmetric radius profile from side-facing scan triangles.
    Per-height robust quantiles suppress dents/outliers; smoothing removes scan noise.
    The measured bottom and top end radii close the profile.
    """
    mesh = source.data
    mesh.calc_loop_triangles()
    side_samples = []
    for tri in mesh.loop_triangles:
        ids = tri.vertices
        a, b, c = (mesh.vertices[i].co for i in ids)
        normal = (b-a).cross(c-a)
        if normal.length < 1e-12:
            continue
        normal.normalize()
        # Reject horizontal top/bottom cap surfaces and retain the cylindrical wall.
        if abs(normal.z) >= 0.60:
            continue
        for index in ids:
            point = mesh.vertices[index].co
            side_samples.append((point.z, math.hypot(point.x, point.y)))

    if len(side_samples) < 500:
        raise RuntimeError("Insufficient sidewall samples for a profile model")

    # The lowermost 2.5 mm and uppermost 1.6 mm are end transitions.
    body_z0 = z0 + 0.0025
    body_z1 = z1 - 0.0016
    if body_z1 <= body_z0:
        raise RuntimeError("Invalid measured end-transition range")
    step = (body_z1-body_z0)/max(8, row_count-2)
    raw_z = [body_z0 + i*step for i in range(max(8, row_count-2))]
    radii = []
    for z in raw_z:
        local = [radius for sample_z, radius in side_samples
                 if abs(sample_z-z) <= max(0.00115, step*0.72)]
        if len(local) < 12:
            local = [radius for sample_z, radius in side_samples
                     if abs(sample_z-z) <= max(0.0025, step*1.35)]
        if len(local) < 8:
            radii.append(None)
        else:
            # q60 traces the outer can silhouette without allowing isolated scan spikes
            radii.append(_quantile(local, 0.60))

    valid = [i for i, value in enumerate(radii) if value is not None]
    if len(valid) < len(radii)*0.70:
        raise RuntimeError("Too many empty height bands in the can scan profile")
    for i, value in enumerate(radii):
        if value is None:
            nearest = min(valid, key=lambda j: abs(j-i))
            radii[i] = radii[nearest]

    # Median filter followed by a light moving average. Keep real end tapers.
    filtered = []
    for i in range(len(radii)):
        window = sorted(radii[max(0, i-2):min(len(radii), i+3)])
        filtered.append(window[len(window)//2])
    smoothed = []
    for i in range(len(filtered)):
        left = filtered[max(0, i-1)]
        mid = filtered[i]
        right = filtered[min(len(filtered)-1, i+1)]
        smoothed.append(0.25*left + 0.50*mid + 0.25*right)

    # Join the body profile to the measured bottom footprint and scanned top lid.
    profile = [(z0, bottom_radius)]
    profile.extend(zip(raw_z, smoothed))
    profile.append((z1, top_radius))

    # Avoid duplicate heights and retain a strictly increasing lathe profile.
    clean = []
    for z, radius in profile:
        if clean and z <= clean[-1][0] + 1e-7:
            continue
        clean.append((float(z), float(radius)))

    middle = [radius for z, radius in clean
              if z0 + 0.25*(z1-z0) <= z <= z0 + 0.72*(z1-z0)]
    nominal_radius = sorted(middle)[len(middle)//2]
    return clean, nominal_radius, len(side_samples)


def build_profile_can(name, profile, segments):
    """Create one closed rotational mesh with measured bottom and lid tapers."""
    vertices = []
    for z, radius in profile:
        for i in range(segments):
            angle = 2.0*math.pi*i/segments
            vertices.append((radius*math.cos(angle), radius*math.sin(angle), z))

    bottom_center = len(vertices)
    vertices.append((0.0, 0.0, profile[0][0]))
    top_center = len(vertices)
    vertices.append((0.0, 0.0, profile[-1][0]))

    faces = []
    face_materials = []
    for row in range(len(profile)-1):
        for i in range(segments):
            j = (i+1) % segments
            a = row*segments+i
            b = row*segments+j
            c = (row+1)*segments+j
            d = (row+1)*segments+i
            faces.append((a,b,c,d))
            # Bottom and top formed transition bands are bare aluminum.
            face_materials.append(1 if row == 0 or row == len(profile)-2 else 0)

    side_face_count = len(faces)
    top_face_start = side_face_count
    for i in range(segments):
        j = (i+1) % segments
        faces.append((top_center, (len(profile)-1)*segments+i,
                      (len(profile)-1)*segments+j))
        face_materials.append(2)

    bottom_face_start = len(faces)
    for i in range(segments):
        j = (i+1) % segments
        faces.append((bottom_center, j, i))
        face_materials.append(1)

    mesh = bpy.data.meshes.new(name+"_profile_mesh")
    mesh.from_pydata(vertices, [], faces)
    mesh.update()
    obj = bpy.data.objects.new(name, mesh)
    bpy.context.collection.objects.link(obj)
    uv_layer = mesh.uv_layers.new(name="CanUV")

    for poly in mesh.polygons:
        for li in poly.loop_indices:
            uv_layer.data[li].uv = (0.5, 0.5)
        poly.material_index = face_materials[poly.index]
        if poly.index < side_face_count:
            row = poly.index // segments
            column = poly.index % segments
            z0_row = profile[row][0]
            z1_row = profile[row+1][0]
            coords = [
                (column/segments, (z0_row-profile[0][0])/(profile[-1][0]-profile[0][0])),
                ((column+1)/segments, (z0_row-profile[0][0])/(profile[-1][0]-profile[0][0])),
                ((column+1)/segments, (z1_row-profile[0][0])/(profile[-1][0]-profile[0][0])),
                (column/segments, (z1_row-profile[0][0])/(profile[-1][0]-profile[0][0]))
            ]
            for li, uv in zip(poly.loop_indices, coords):
                uv_layer.data[li].uv = uv
            poly.use_smooth = True
        elif top_face_start <= poly.index < bottom_face_start:
            for li in poly.loop_indices:
                co = mesh.vertices[mesh.loops[li].vertex_index].co
                radius = profile[-1][1]
                uv_layer.data[li].uv = (0.5+co.x/(2*radius),
                                        0.5+co.y/(2*radius))
            poly.use_smooth = False
        else:
            poly.use_smooth = False

    z0, bottom_radius = profile[0]
    z1, lid_radius = profile[-1]
    radial_values = [radius for _, radius in profile]
    obj["shape"] = "single_closed_rotational_profile"
    obj["height_mm"] = (z1-z0)*1000
    obj["nominal_body_diameter_mm"] = 2*sum(
        radius for z, radius in profile
        if z0+0.25*(z1-z0) <= z <= z0+0.72*(z1-z0)
    )/max(1, sum(1 for z, _ in profile if z0+0.25*(z1-z0) <= z <= z0+0.72*(z1-z0)))*1000
    obj["bottom_foot_diameter_mm"] = bottom_radius*2000
    obj["top_lid_diameter_mm"] = lid_radius*2000
    obj["max_profile_diameter_mm"] = max(radial_values)*2000
    obj["profile_ring_count"] = len(profile)
    obj["sidewall_face_count"] = side_face_count
    obj["top_face_start"] = top_face_start
    obj["bottom_face_start"] = bottom_face_start
    obj["segments"] = segments
    return obj


def sample_pixels_array(pixels, uv_points):
    h, w = pixels.shape[:2]
    uv = np.asarray(uv_points, dtype=np.float32)
    x = (uv[:, 0] % 1.0) * w
    y = np.clip(uv[:, 1], 0.0, 1.0) * (h-1)
    x0 = np.floor(x).astype(np.int32) % w
    x1 = (x0+1) % w
    y0 = np.floor(y).astype(np.int32)
    y1 = np.minimum(y0+1, h-1)
    dx = (x-np.floor(x))[:, None]
    dy = (y-np.floor(y))[:, None]
    c00, c10 = pixels[y0,x0,:3], pixels[y0,x1,:3]
    c01, c11 = pixels[y1,x0,:3], pixels[y1,x1,:3]
    return ((1-dx)*(1-dy)*c00 + dx*(1-dy)*c10 +
            (1-dx)*dy*c01 + dx*dy*c11)


def top_lid_source_triangles(source, original_uv_name, z1):
    mesh = source.data
    mesh.calc_loop_triangles()
    uv_layer = mesh.uv_layers[original_uv_name]
    vertices = [v.co.copy() for v in mesh.vertices]
    triangles, triangle_uvs, radii = [], [], []
    for tri in mesh.loop_triangles:
        a,b,c = (vertices[i] for i in tri.vertices)
        normal=(b-a).cross(c-a)
        if normal.length < 1e-12:
            continue
        normal.normalize()
        center=(a+b+c)/3.0
        radial=math.hypot(center.x,center.y)
        # Only the actual top end panel, not upper sidewall/shoulder triangles.
        if normal.z < 0.55 or center.z < z1-0.0012:
            continue
        triangles.append(tuple(tri.vertices))
        triangle_uvs.append([
            Vector((uv_layer.data[li].uv.x,uv_layer.data[li].uv.y))
            for li in tri.loops
        ])
        radii.append(radial)
    if len(triangles) < 20:
        raise RuntimeError(f"Too few genuine top-lid triangles: {len(triangles)}")
    sorted_r=sorted(radii)
    top_radius=sorted_r[min(len(sorted_r)-1,int(0.99*(len(sorted_r)-1)))] + 0.00015
    return vertices,triangles,triangle_uvs,top_radius


def bake_top_lid_texture(source, source_image, original_uv_name, z1,
                         top_radius, texture_size, output_path):
    """Pixelwise transfer from the scanned top lid; only misses become aluminum."""
    from mathutils.bvhtree import BVHTree
    vertices,triangles,triangle_uvs,_=top_lid_source_triangles(
        source,original_uv_name,z1)
    tree=BVHTree.FromPolygons(vertices,triangles,all_triangles=True)
    source_pixels=np.asarray(source_image.pixels[:],dtype=np.float32).reshape(
        source_image.size[1],source_image.size[0],4)
    size=texture_size
    aluminum=np.asarray((0.52,0.55,0.59),dtype=np.float32)
    output=np.empty((size,size,4),dtype=np.float32)
    output[:,:,:3]=aluminum
    output[:,:,3]=1.0
    uv_samples=[]; pixel_indices=[]; tested=0
    for py in range(size):
        y=((py+0.5)/size*2.0-1.0)*top_radius
        for px in range(size):
            x=((px+0.5)/size*2.0-1.0)*top_radius
            if x*x+y*y > top_radius*top_radius:
                continue
            tested+=1
            query=Vector((x,y,z1+0.00025))
            nearest,normal,tri_index,distance=tree.find_nearest(query,0.012)
            if tri_index is None or normal.z < 0.40:
                continue
            tri=triangles[tri_index]
            a,b,c=(vertices[i] for i in tri)
            v0,v1,v2=b-a,c-a,nearest-a
            d00,d01,d11=v0.dot(v0),v0.dot(v1),v1.dot(v1)
            d20,d21=v2.dot(v0),v2.dot(v1)
            denom=d00*d11-d01*d01
            if abs(denom)<1e-16:
                continue
            wb=(d11*d20-d01*d21)/denom
            wc=(d00*d21-d01*d20)/denom
            wa=1.0-wb-wc
            uvs=triangle_uvs[tri_index]
            us=[uvs[0].x,uvs[1].x,uvs[2].x]
            us[1]-=round(us[1]-us[0])
            us[2]-=round(us[2]-us[0])
            u=wa*us[0]+wb*us[1]+wc*us[2]
            v=wa*uvs[0].y+wb*uvs[1].y+wc*uvs[2].y
            uv_samples.append((u,v))
            pixel_indices.append((py,px))
    if uv_samples:
        colours=sample_pixels_array(source_pixels,uv_samples)
        for (py,px),colour in zip(pixel_indices,colours):
            output[py,px,:3]=colour
    coverage=len(pixel_indices)/max(1,tested)
    image=bpy.data.images.new("Scanned_Top_Lid_Texture",
                              width=size,height=size,alpha=True)
    image.pixels.foreach_set(output.reshape(-1))
    image.filepath_raw=str(output_path)
    image.file_format="PNG"
    image.save()
    image.pack()
    return image,coverage,len(pixel_indices),tested


def render_source_top_texture(source, source_image, original_uv_name,
                              lid_radius, z1, texture_size, output_path):
    """
    Render the scanned lid straight from above using its original UV texture.
    This preserves the real lid appearance and avoids triangular UV interpolation.
    """
    material=bpy.data.materials.new("Source_Top_Ortho_Emission")
    material.use_nodes=True
    nodes,links=material.node_tree.nodes,material.node_tree.links
    nodes.clear()
    uv=nodes.new("ShaderNodeUVMap")
    uv.uv_map=original_uv_name
    tex=nodes.new("ShaderNodeTexImage")
    tex.image=source_image
    tex.interpolation="Linear"
    tex.extension="REPEAT"
    emission=nodes.new("ShaderNodeEmission")
    output=nodes.new("ShaderNodeOutputMaterial")
    links.new(uv.outputs["UV"],tex.inputs["Vector"])
    links.new(tex.outputs["Color"],emission.inputs["Color"])
    links.new(emission.outputs[0],output.inputs["Surface"])
    source.data.materials.clear()
    source.data.materials.append(material)

    scene=bpy.context.scene
    camera_data=bpy.data.cameras.new("Source_Top_Ortho_Camera")
    camera=bpy.data.objects.new("Source_Top_Ortho_Camera",camera_data)
    bpy.context.collection.objects.link(camera)
    scene.camera=camera
    camera.location=(0.0,0.0,z1+0.25)
    camera.rotation_euler=(0.0,0.0,0.0)  # camera local -Z looks vertically down
    camera_data.type="ORTHO"
    # A slight overscan retains the scanned rolled edge around the lid.
    camera_data.ortho_scale=lid_radius*2.08

    scene.render.engine="CYCLES"
    scene.cycles.samples=1
    scene.render.resolution_x=texture_size
    scene.render.resolution_y=texture_size
    scene.render.resolution_percentage=100
    scene.render.film_transparent=True
    scene.render.image_settings.file_format="PNG"
    scene.render.image_settings.color_mode="RGBA"
    scene.render.filepath=str(output_path)
    scene.view_settings.view_transform="Standard"
    bpy.ops.render.render(write_still=True)

    image=bpy.data.images.load(str(output_path),check_existing=False)
    image.name="Source_Top_Lid_Ortho_Texture"
    image.pack()
    pixels=np.asarray(image.pixels[:],dtype=np.float32).reshape(
        texture_size,texture_size,4)
    # Coverage is measured only in the circular lid image area.
    yy,xx=np.ogrid[:texture_size,:texture_size]
    cx=(xx+0.5-texture_size/2)/(texture_size/2)
    cy=(yy+0.5-texture_size/2)/(texture_size/2)
    circle=(cx*cx+cy*cy)<=1.0
    alpha=pixels[:,:,3]
    coverage=float(np.mean(alpha[circle]>0.98))
    return image,coverage


def assign_final_materials(obj, baked_image, top_lid_image):
    shell = bpy.data.materials.new("Outer_Shell_Baked_Texture")
    shell.use_nodes = True
    nodes, links = shell.node_tree.nodes, shell.node_tree.links
    nodes.clear()
    tex = nodes.new("ShaderNodeTexImage")
    tex.image = baked_image
    tex.interpolation = "Linear"
    tex.extension = "REPEAT"
    emission = nodes.new("ShaderNodeEmission")
    output = nodes.new("ShaderNodeOutputMaterial")
    links.new(tex.outputs["Color"], emission.inputs["Color"])
    links.new(emission.outputs[0], output.inputs["Surface"])

    aluminum = bpy.data.materials.new("Flat_Aluminum_Caps")
    aluminum.diffuse_color = (0.52, 0.55, 0.59, 1.0)
    aluminum.use_nodes = True
    cn, cl = aluminum.node_tree.nodes, aluminum.node_tree.links
    cn.clear()
    rgb = cn.new("ShaderNodeRGB")
    rgb.outputs[0].default_value = (0.52, 0.55, 0.59, 1.0)
    em = cn.new("ShaderNodeEmission")
    out = cn.new("ShaderNodeOutputMaterial")
    cl.new(rgb.outputs[0], em.inputs["Color"])
    cl.new(em.outputs[0], out.inputs["Surface"])

    top = bpy.data.materials.new("Source_Top_Lid_Texture")
    top.use_nodes = True
    tn, tl = top.node_tree.nodes, top.node_tree.links
    tn.clear()
    top_tex = tn.new("ShaderNodeTexImage")
    top_tex.image = top_lid_image
    top_tex.interpolation = "Linear"
    top_tex.extension = "CLIP"
    top_emission = tn.new("ShaderNodeEmission")
    top_output = tn.new("ShaderNodeOutputMaterial")
    tl.new(top_tex.outputs["Color"], top_emission.inputs["Color"])
    tl.new(top_emission.outputs[0], top_output.inputs["Surface"])
    top_lid_image.pack()

    obj.data.materials.clear()
    obj.data.materials.append(shell)
    obj.data.materials.append(aluminum)
    obj.data.materials.append(top)
    # Blender resets polygon material_index to zero when material slots are cleared.
    # Restore the intended regions only after all three slots exist.
    side_face_count = int(obj["sidewall_face_count"])
    top_face_start = int(obj["top_face_start"])
    bottom_face_start = int(obj["bottom_face_start"])
    segments = int(obj["segments"])
    profile_rows = int(obj["profile_ring_count"])
    for poly in obj.data.polygons:
        if poly.index < side_face_count:
            row = poly.index // segments
            poly.material_index = 1 if row == 0 or row == profile_rows-2 else 0
        elif poly.index < bottom_face_start:
            poly.material_index = 2
        else:
            poly.material_index = 1
    top_lid_image.pack()


def render_views(obj, outdir, name, size):
    scene = bpy.context.scene
    # Top-texture capture uses a transparent world; restore an opaque studio
    # background for every product render and overhead pose.
    scene.render.film_transparent = False
    world = bpy.data.worlds.new("Simple_Can_Studio")
    world.use_nodes = True
    world.node_tree.nodes["Background"].inputs["Color"].default_value = (0.14, 0.16, 0.19, 1)
    world.node_tree.nodes["Background"].inputs["Strength"].default_value = 0.7
    scene.world = world
    corners = [obj.matrix_world @ Vector(c) for c in obj.bound_box]
    lo = Vector(tuple(min(p[i] for p in corners) for i in range(3)))
    hi = Vector(tuple(max(p[i] for p in corners) for i in range(3)))
    center = (lo+hi)*0.5
    span = max((hi-lo).x, (hi-lo).y, (hi-lo).z)
    for label, direction, energy in [
        ("Key", (2,-3,2), 450), ("Fill", (-2,-2,0.3), 180),
        ("Rim", (1,2,2), 260), ("Bottom", (0,-2,-2), 180)]:
        light_data = bpy.data.lights.new(label, "AREA")
        lamp = bpy.data.objects.new(label, light_data)
        bpy.context.collection.objects.link(lamp)
        lamp.location = center + Vector(direction)*span
        light_data.energy = energy
        light_data.shape = "DISK"
        light_data.size = span*1.4
        lamp.rotation_euler = (center-lamp.location).to_track_quat("-Z","Y").to_euler()
    cam_data = bpy.data.cameras.new("Can_Camera")
    cam = bpy.data.objects.new("Can_Camera", cam_data)
    bpy.context.collection.objects.link(cam)
    scene.camera = cam
    cam_data.type = "ORTHO"
    cam_data.ortho_scale = span*1.65
    scene.render.engine = "CYCLES"
    scene.cycles.samples = 16
    scene.render.resolution_x = size
    scene.render.resolution_y = size
    scene.render.resolution_percentage = 100
    scene.view_settings.view_transform = "Standard"
    views = {
        "front": (0,-3.5,0), "back": (0,3.5,0),
        "left": (-3.5,0,0), "right": (3.5,0,0),
        "top": (0,0,4), "bottom": (0,0,-4),
        "perspective": (2,-3.5,1.8),
        "overhead_front": (0,-3.5,4.5),
        "overhead_front_right": (3.5,-3.5,4.5),
        "overhead_back": (0,3.5,4.5),
        "overhead_left": (-3.5,0,4.5)
    }
    outputs = []
    for label, direction in views.items():
        cam.location = center + Vector(direction)*span
        cam.rotation_euler = (center-cam.location).to_track_quat("-Z","Y").to_euler()
        path = outdir / f"{name}_{label}.png"
        scene.render.filepath = str(path)
        bpy.ops.render.render(write_still=True)
        outputs.append(path)
    return outputs


def main():
    args = cli()
    input_path = Path(args.input).expanduser().resolve()
    out = Path(args.output).expanduser().resolve()
    if not input_path.exists():
        raise FileNotFoundError(input_path)
    out.mkdir(parents=True, exist_ok=True)
    renders = out / "renders"
    renders.mkdir(exist_ok=True)
    bpy.ops.object.select_all(action="SELECT")
    bpy.ops.object.delete(use_global=False)

    source = import_scan(input_path)
    points, axis, bounds, z0, z1, radius = normalize_scan(source, args.axis)
    source_image, original_uv_name = find_source_image(source)
    dominant, dominant_samples = dominant_shell_colour(source, source_image)
    top_vertices,top_tris,top_uvs,top_radius=top_lid_source_triangles(
        source,original_uv_name,z1)
    top_texture_path=out/f"{args.name}_top_lid_texture.png"
    top_image,top_coverage=render_source_top_texture(
        source,source_image,original_uv_name,top_radius,z1,
        min(1024,args.texture_size),top_texture_path)
    top_valid_pixels=int(top_coverage*top_image.size[0]*top_image.size[1])
    top_tested_pixels=top_image.size[0]*top_image.size[1]

    texture_path = out / f"{args.name}_texture.png"
    baked_image, valid_ratio = bake_shell_texture(
        source, source_image, original_uv_name, z0, z1,
        args.texture_size, dominant, texture_path)

    bottom_radius, bottom_samples = measure_bottom_radius(source, z0)
    profile, nominal_radius, profile_samples = measure_sidewall_profile(
        source, z0, z1, bottom_radius, top_radius, args.profile_rows)
    target = build_profile_can(args.name, profile, args.segments)
    assign_final_materials(target, baked_image, top_image)
    bpy.data.objects.remove(source, do_unlink=True)

    render_paths = render_views(target, renders, args.name, args.render_size)
    report = {
        "shape": "one closed rotational profile with measured top and bottom taper",
        "source_dimensions_mm_xyz": [v*1000 for v in bounds],
        "can_height_mm": (z1-z0)*1000,
        "can_diameter_mm": nominal_radius*2000,
        "nominal_body_diameter_mm": nominal_radius*2000,
        "bottom_foot_diameter_mm": bottom_radius*2000,
        "top_lid_diameter_mm": top_radius*2000,
        "maximum_profile_diameter_mm": max(r for _,r in profile)*2000,
        "profile_ring_count": len(profile),
        "profile_source_samples": profile_samples,
        "bottom_surface_samples": bottom_samples,
        "profile_measurements_mm": [
            {"height_from_bottom_mm": (z-z0)*1000, "radius_mm": r*1000,
             "diameter_mm": r*2000} for z,r in profile
        ],
        "top_lid_texture_coverage": top_coverage,
        "top_lid_texture_method": "direct orthographic render of source scan using original UV image",
        "top_lid_textured_pixels": top_valid_pixels,
        "top_lid_tested_pixels": top_tested_pixels,
        "top_lid_texture_size": [top_image.size[0],top_image.size[1]],
        "top_lid_texture_file": top_texture_path.name,
        "diameter_method": "median of robust sidewall radial profile through central body height",
        "profile_method": "side-facing scan triangles, per-height q60 radius, median/moving-average smoothing; bottom and top end radii measured from scan cap surfaces",
        "dominant_shell_colour_linear_rgb": [float(x) for x in dominant],
        "dominant_colour_samples": dominant_samples,
        "baked_texture_valid_ratio_before_fill": valid_ratio,
        "texture_size": [args.texture_size, args.texture_size],
        "mesh_objects": 1,
        "mesh_vertices": len(target.data.vertices),
        "mesh_faces": len(target.data.polygons),
        "mesh_profile": "single lathed mesh with rings from scan-derived radius samples",
        "cap_material": "source scan lid texture on measured top panel; flat aluminum on outer rim and bottom, and only on top pixels with no source hit",
        "render_files": [str(path.relative_to(out)) for path in render_paths]
    }
    (out/"measurements.json").write_text(json.dumps(report, indent=2))
    bpy.ops.object.select_all(action="DESELECT")
    target.select_set(True)
    bpy.context.view_layer.objects.active = target
    bpy.ops.wm.save_as_mainfile(filepath=str(out/f"{args.name}.blend"))
    bpy.ops.export_scene.gltf(filepath=str(out/f"{args.name}.glb"),
                              export_format="GLB", use_selection=True)
    print("PROFILE_CAN_OK "+json.dumps(report))


if __name__ == "__main__":
    main()
