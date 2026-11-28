#!/usr/bin/env python3
"""Render matched source-scan vs estimated-can comparison views and ghost overlays."""
from __future__ import annotations
import argparse
from pathlib import Path
import bpy
from mathutils import Vector

def args():
    import sys
    av=sys.argv[sys.argv.index("--")+1:] if "--" in sys.argv else []
    p=argparse.ArgumentParser()
    p.add_argument("--blend",required=True)
    p.add_argument("--scan",required=True)
    p.add_argument("--output",required=True)
    p.add_argument("--size",type=int,default=720)
    return p.parse_args(av)

def import_scan(path):
    before=set(bpy.data.objects)
    bpy.ops.wm.obj_import(filepath=str(path))
    meshes=[o for o in bpy.data.objects if o not in before and o.type=="MESH"]
    if not meshes: raise RuntimeError("No scan mesh imported")
    return max(meshes,key=lambda o:len(o.data.vertices))

def normalize_scan(obj):
    matrix=obj.matrix_world.copy()
    points=[matrix@v.co for v in obj.data.vertices]
    spans=[max(p[i] for p in points)-min(p[i] for p in points) for i in range(3)]
    axis=max(range(3),key=lambda i:spans[i])
    center=Vector(tuple((min(p[i] for p in points)+max(p[i] for p in points))*0.5 for i in range(3)))
    for v in obj.data.vertices:
        p=matrix@v.co-center
        if axis==0: v.co=Vector((p.y,-p.z,p.x))
        elif axis==1: v.co=Vector((p.x,-p.z,p.y))
        else: v.co=p
    obj.matrix_world.identity()
    obj.data.update()
    return axis

def source_emission(obj):
    source_image=None
    for m in obj.data.materials:
        if m and m.use_nodes:
            node=next((n for n in m.node_tree.nodes if n.type=="TEX_IMAGE" and n.image),None)
            if node:
                source_image=node.image
                break
    if source_image is None: raise RuntimeError("Source scan has no image texture")
    uv_name=obj.data.uv_layers.active.name
    mat=bpy.data.materials.new("Comparison_Source_Scan_Emission")
    mat.use_nodes=True
    nodes,links=mat.node_tree.nodes,mat.node_tree.links
    nodes.clear()
    uv=nodes.new("ShaderNodeUVMap");uv.uv_map=uv_name
    tex=nodes.new("ShaderNodeTexImage");tex.image=source_image;tex.extension="REPEAT"
    links.new(uv.outputs["UV"],tex.inputs["Vector"])
    em=nodes.new("ShaderNodeEmission");out=nodes.new("ShaderNodeOutputMaterial")
    links.new(tex.outputs["Color"],em.inputs["Color"]);links.new(em.outputs[0],out.inputs["Surface"])
    obj.data.materials.clear();obj.data.materials.append(mat)

def render_layer(scene,obj,other,camera,path,size):
    obj.hide_render=False
    other.hide_render=True
    scene.camera=camera
    scene.render.resolution_x=size;scene.render.resolution_y=size
    scene.render.resolution_percentage=100
    scene.render.film_transparent=True
    scene.render.image_settings.file_format="PNG"
    scene.render.image_settings.color_mode="RGBA"
    scene.render.filepath=str(path)
    bpy.ops.render.render(write_still=True)

def main():
    a=args()
    out=Path(a.output).resolve();out.mkdir(parents=True,exist_ok=True)
    bpy.ops.wm.open_mainfile(filepath=str(Path(a.blend).resolve()))
    target=bpy.data.objects.get("coca_cola_can")
    if target is None:
        target=next((o for o in bpy.context.scene.objects if o.type=="MESH"),None)
    if target is None:raise RuntimeError("Estimated cylinder object not found")
    estimated_meshes=[o for o in bpy.context.scene.objects if o.type=="MESH"]
    for o in estimated_meshes:o.hide_render=(o!=target)
    source=import_scan(Path(a.scan).resolve())
    axis=normalize_scan(source)
    source_emission(source)
    target.hide_render=False;source.hide_render=False

    scene=bpy.context.scene
    scene.render.engine="CYCLES";scene.cycles.samples=12
    scene.view_settings.view_transform="Standard"
    scene.render.film_transparent=True
    # Remove any older comparison cameras; use one identical camera transform for both renders.
    existing=bpy.data.objects.get("Comparison_Camera")
    if existing:bpy.data.objects.remove(existing,do_unlink=True)
    cam_data=bpy.data.cameras.new("Comparison_Camera")
    camera=bpy.data.objects.new("Comparison_Camera",cam_data)
    bpy.context.collection.objects.link(camera)
    scene.camera=camera
    cam_data.type="ORTHO"
    dims=target.dimensions
    span=max(dims.x,dims.y,dims.z)
    cam_data.ortho_scale=span*1.72
    center=Vector((0,0,0))
    poses={
        "front":(0,-3.5,0),
        "back":(0,3.5,0),
        "side":(3.5,0,0),
        "perspective":(2.0,-3.5,1.8),
        "overhead_front":(0,-3.5,4.5),
        "overhead_front_right":(3.5,-3.5,4.5),
    }
    for name,direction in poses.items():
        camera.location=center+Vector(direction)*span
        camera.rotation_euler=(center-camera.location).to_track_quat("-Z","Y").to_euler()
        scan_path=out/f"{name}_01_scanned.png"
        estimate_path=out/f"{name}_02_estimated.png"
        render_layer(scene,source,target,camera,scan_path,a.size)
        render_layer(scene,target,source,camera,estimate_path,a.size)
    target.hide_render=False;source.hide_render=False
    print("COMPARISONS_OK",len(poses),"poses", "axis",axis, "files",len(list(out.glob("*.png"))))

if __name__=="__main__":
    main()
