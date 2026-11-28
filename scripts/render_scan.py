#!/usr/bin/env python3
"""Render an imported textured OBJ or vertex-colour PLY from seven product views."""
from __future__ import annotations
import argparse,sys
from pathlib import Path
import bpy
from mathutils import Vector

def main():
 argv=sys.argv[sys.argv.index('--')+1:] if '--' in sys.argv else []
 p=argparse.ArgumentParser();p.add_argument('--input',required=True);p.add_argument('--output',required=True);p.add_argument('--size',type=int,default=1000);p.add_argument('--axis',choices=['auto','x','y','z'],default='auto');a=p.parse_args(argv)
 source=Path(a.input).expanduser().resolve();out=Path(a.output).expanduser().resolve();out.mkdir(parents=True,exist_ok=True)
 bpy.ops.object.select_all(action='SELECT');bpy.ops.object.delete(use_global=False);before=set(bpy.data.objects)
 if source.suffix.lower()=='.obj':bpy.ops.wm.obj_import(filepath=str(source))
 elif source.suffix.lower()=='.ply':bpy.ops.wm.ply_import(filepath=str(source))
 else:raise ValueError('Input must be OBJ or PLY')
 objects=[o for o in bpy.data.objects if o not in before and o.type=='MESH']
 if not objects:raise RuntimeError('No mesh imported')
 # Use the imported base-colour image directly as an emission surface for scan
 # inspection, bypassing importer-generated Principled values that washed out.
 for obj in objects:
  image=None
  for material in obj.data.materials:
   if material and material.use_nodes:
    tex=next((n for n in material.node_tree.nodes if n.type=='TEX_IMAGE' and n.image),None)
    if tex:image=tex.image;break
  if image:
   material=bpy.data.materials.new(obj.name+'_InspectionUnlit');material.use_nodes=True
   nodes=material.node_tree.nodes;links=material.node_tree.links;nodes.clear()
   tex=nodes.new('ShaderNodeTexImage');tex.image=image
   emission=nodes.new('ShaderNodeEmission');output=nodes.new('ShaderNodeOutputMaterial')
   links.new(tex.outputs['Color'],emission.inputs['Color']);links.new(emission.outputs[0],output.inputs['Surface'])
   obj.data.materials.clear();obj.data.materials.append(material)
  else:
   attrs=[x for x in obj.data.color_attributes if x.domain=='POINT' and x.data_type in {'BYTE_COLOR','FLOAT_COLOR'}]
   if attrs:
    material=bpy.data.materials.new(obj.name+'_InspectionColor');material.use_nodes=True
    nodes=material.node_tree.nodes;links=material.node_tree.links;nodes.clear()
    color=nodes.new('ShaderNodeVertexColor');color.layer_name=attrs[0].name
    emission=nodes.new('ShaderNodeEmission');output=nodes.new('ShaderNodeOutputMaterial')
    links.new(color.outputs['Color'],emission.inputs['Color']);links.new(emission.outputs[0],output.inputs['Surface'])
    obj.data.materials.clear();obj.data.materials.append(material)
 pts=[o.matrix_world@v.co for o in objects for v in o.data.vertices]
 spans=[max(p[i] for p in pts)-min(p[i] for p in pts) for i in range(3)];axis=max(range(3),key=lambda i:spans[i]) if a.axis=='auto' else 'xyz'.index(a.axis)
 # Convert objects into world-space geometry (do not alter UV coordinates/material textures).
 for obj in objects:
  matrix=obj.matrix_world.copy()
  for v in obj.data.vertices:v.co=matrix@v.co
  obj.matrix_world.identity();obj.data.update()
 # Explicitly rotate the long axis into Z for consistent views.
 # Points now in world coordinates; map the selected axis to +Z.
 if axis==0:
  for obj in objects:
   for v in obj.data.vertices:
    p=v.co.copy();v.co=(p.y,-p.z,p.x)
 elif axis==1:
  for obj in objects:
   for v in obj.data.vertices:
    p=v.co.copy();v.co=(p.x,-p.z,p.y)
 for obj in objects:obj.data.update()
 pts=[v.co.copy() for obj in objects for v in obj.data.vertices]
 center=Vector(tuple((min(p[i] for p in pts)+max(p[i] for p in pts))/2 for i in range(3)))
 for obj in objects:
  for v in obj.data.vertices:v.co-=center
  obj.data.update()
 # Add an aluminum finish only to the actual downward-facing bottom end-cap.
 # Do this after world-axis normalization: the OBJ importer initially stores
 # the scan Y-up and applies a Y-to-Z object rotation.
 for obj in objects:
  if not obj.data.uv_layers: continue
  zmin=min(v.co.z for v in obj.data.vertices)
  cap_faces=[poly for poly in obj.data.polygons
             if poly.normal.z < -0.45 and poly.center.z < zmin + 0.004]
  if cap_faces:
   cap=bpy.data.materials.new(obj.name+'_BottomAluminum');cap.diffuse_color=(0.34,0.36,0.39,1)
   cap.use_nodes=True;nodes=cap.node_tree.nodes;links=cap.node_tree.links;nodes.clear()
   color=nodes.new('ShaderNodeRGB');color.outputs[0].default_value=(0.34,0.36,0.39,1)
   emission=nodes.new('ShaderNodeEmission');output=nodes.new('ShaderNodeOutputMaterial')
   links.new(color.outputs[0],emission.inputs['Color']);links.new(emission.outputs[0],output.inputs['Surface'])
   obj.data.materials.append(cap);cap_index=len(obj.data.materials)-1
   for poly in cap_faces:poly.material_index=cap_index
 pts=[v.co for obj in objects for v in obj.data.vertices]
 lo=Vector(tuple(min(p[i] for p in pts) for i in range(3)));hi=Vector(tuple(max(p[i] for p in pts) for i in range(3)));extent=hi-lo
 world=bpy.data.worlds.new('ProductStudio');world.use_nodes=True;world.node_tree.nodes['Background'].inputs['Color'].default_value=(.22,.24,.28,1);world.node_tree.nodes['Background'].inputs['Strength'].default_value=.7;bpy.context.scene.world=world
 radius=max(extent)*.85
 for label,offset,power,scale in [('Key',(2,-3,2),1200,1.8),('Fill',(-2,-2,.5),650,2.0),('Rim',(1,2,2),900,1.6)]:
  ld=bpy.data.lights.new(label,'AREA');lamp=bpy.data.objects.new(label,ld);bpy.context.collection.objects.link(lamp);lamp.location=center+Vector(offset)*radius;ld.energy=power;ld.shape='DISK';ld.size=radius*scale;lamp.rotation_euler=(center-lamp.location).to_track_quat('-Z','Y').to_euler()
 cd=bpy.data.cameras.new('InspectionCamera');cam=bpy.data.objects.new('InspectionCamera',cd);bpy.context.collection.objects.link(cam);bpy.context.scene.camera=cam;cd.type='ORTHO';cd.ortho_scale=max(extent)*3.2
 sc=bpy.context.scene;sc.render.engine='CYCLES';sc.cycles.samples=32;sc.render.resolution_x=a.size;sc.render.resolution_y=a.size;sc.render.resolution_percentage=100;sc.view_settings.view_transform='Standard';sc.view_settings.look='Medium High Contrast';sc.view_settings.exposure=0;sc.view_settings.gamma=1
 views={'front':(0,-3.2,0),'back':(0,3.2,0),'left':(-3.2,0,0),'right':(3.2,0,0),'top':(0,-2.5,3.2),'bottom':(0,-2.5,-3.2),'perspective':(2.0,-3.2,1.8)};paths=[]
 for label,offset in views.items():
  cam.location=center+Vector(offset)*radius;cam.rotation_euler=(center-cam.location).to_track_quat('-Z','Y').to_euler();path=out/f'original_{label}.png';sc.render.filepath=str(path);bpy.ops.render.render(write_still=True);paths.append(path)
 print('SCAN_RENDER_OK',len(paths),'views','extent_m',tuple(extent),'axis',axis)

if __name__=='__main__':main()
