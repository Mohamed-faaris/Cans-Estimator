#!/usr/bin/env python3
"""Cylindrical scan estimator: UV-preserving transfer, sidewall fit, bake, multi-angle renders."""
from __future__ import annotations
import argparse,json,math,sys
from pathlib import Path
import bpy
from mathutils import Vector

def cli():
 argv=sys.argv[sys.argv.index('--')+1:] if '--' in sys.argv else []
 p=argparse.ArgumentParser(description=__doc__);p.add_argument('--input',required=True);p.add_argument('--output',required=True);p.add_argument('--name',default='cylindrical_product');p.add_argument('--axis',choices=['auto','x','y','z'],default='auto');p.add_argument('--texture-size',type=int,default=2048);p.add_argument('--segments',type=int,default=192);p.add_argument('--slices',type=int,default=128);p.add_argument('--margin',type=int,default=24);p.add_argument('--ray-distance',type=float,default=.015);p.add_argument('--inset',type=float,default=.0005);p.add_argument('--render-size',type=int,default=800);p.add_argument('--skip-bake',action='store_true');return p.parse_args(argv)

def import_mesh(path):
 old=set(bpy.data.objects)
 if path.suffix.lower()=='.obj':bpy.ops.wm.obj_import(filepath=str(path))
 elif path.suffix.lower()=='.ply':bpy.ops.wm.ply_import(filepath=str(path))
 else:raise ValueError('Input must be OBJ or PLY')
 items=[o for o in bpy.data.objects if o not in old and o.type=='MESH']
 if not items:raise RuntimeError('Import contains no mesh')
 return items

def points_world(items):return [o.matrix_world@v.co for o in items for v in o.data.vertices]

def axis_choice(points,setting):
 ranges=[max(p[i] for p in points)-min(p[i] for p in points) for i in range(3)];idx=max(range(3),key=lambda i:ranges[i]) if setting=='auto' else 'xyz'.index(setting)
 return idx,ranges

def bake_import_transform(items,axis):
 # Transfer source points to the new frame, but preserve original local UV data and
 # polygons. Blender OBJ importers may rotate objects (Y-up to Z-up), so use matrix_world.
 entries=[]
 for obj in items:
  matrix=obj.matrix_world.copy()
  entries.extend((obj,vert.index,matrix@vert.co) for vert in obj.data.vertices)
 points=[entry[2] for entry in entries];origin=Vector(tuple((min(p[i] for p in points)+max(p[i] for p in points))/2 for i in range(3)))
 def convert(p):
  q=p-origin
  if axis==0:return Vector((q.y,-q.z,q.x))
  if axis==1:return Vector((q.x,-q.z,q.y))
  return Vector((q.x,q.y,q.z))
 by_object={obj:{} for obj in items}
 for obj,index,p in entries:by_object[obj][index]=convert(p)
 for obj in items:
  for vert in obj.data.vertices:vert.co=by_object[obj][vert.index]
  obj.matrix_world.identity();obj.data.update()
 bpy.context.view_layer.update()
 return points_world(items)

def make_profile(points,n):
 z0=min(p.z for p in points);z1=max(p.z for p in points)
 if z1-z0<1e-6:raise RuntimeError('Scan height is too small')
 bands=[[] for _ in range(n)]
 for p in points:
  index=min(n-1,max(0,int((p.z-z0)/(z1-z0)*n)));bands[index].append(math.hypot(p.x,p.y))
 medians=[]
 for b in bands:
  if len(b)<5:medians.append(None)
  else:b.sort();medians.append(b[len(b)//2])
 valid=[i for i,r in enumerate(medians) if r is not None]
 if len(valid)<.6*n:raise RuntimeError(f'Insufficient cylindrical profile: {len(valid)}/{n} bands')
 for i,r in enumerate(medians):
  if r is None:medians[i]=medians[min(valid,key=lambda k:abs(k-i))]
 smooth=[]
 for i in range(n):
  sample=sorted(medians[max(0,i-2):min(n,i+3)]);smooth.append(sample[len(sample)//2])
 mid=sorted(smooth[int(.2*n):int(.8*n)]);nominal=mid[len(mid)//2]
 smooth=[min(max(r,nominal*.90),nominal*1.10) for r in smooth]
 return z0,z1,smooth,nominal,medians

def create_cylindrical_target(name,z0,z1,radii,segments,inset):
 rows=len(radii);verts=[];faces=[]
 for j,r0 in enumerate(radii):
  radius=max(.0001,r0-inset);z=z0+(z1-z0)*j/(rows-1)
  for i in range(segments):
   theta=2*math.pi*i/segments;verts.append((radius*math.cos(theta),radius*math.sin(theta),z))
 for j in range(rows-1):
  for i in range(segments):
   a=j*segments+i;b=j*segments+(i+1)%segments;faces.append((a,b,b+segments,a+segments))
 mesh=bpy.data.meshes.new(name+'_mesh');mesh.from_pydata(verts,[],faces);mesh.update();obj=bpy.data.objects.new(name,mesh);bpy.context.collection.objects.link(obj);uv=mesh.uv_layers.new(name='CylindricalUV')
 for face in mesh.polygons:
  j=face.index//segments;i=face.index%segments;coords=[(i/segments,j/(rows-1)),((i+1)/segments,j/(rows-1)),((i+1)/segments,(j+1)/(rows-1)),(i/segments,(j+1)/(rows-1))]
  for li,c in zip(face.loop_indices,coords):uv.data[li].uv=c
  face.use_smooth=True
 return obj

def source_emission(items):
 mode='uv-texture'
 for obj in items:
  attrs=[a for a in obj.data.color_attributes if a.domain=='POINT' and a.data_type in {'BYTE_COLOR','FLOAT_COLOR'}];mat=bpy.data.materials.new(obj.name+'_EmissionSource');mat.use_nodes=True;nd=mat.node_tree.nodes;links=mat.node_tree.links;nd.clear()
  if attrs:
   node=nd.new('ShaderNodeVertexColor');node.layer_name=attrs[0].name;colour=node.outputs['Color'];mode='vertex-color'
  else:
   image=None
   for old in obj.data.materials:
    if old and old.use_nodes:
     candidate=next((n for n in old.node_tree.nodes if n.type=='TEX_IMAGE' and n.image),None)
     if candidate:image=candidate.image;break
   if image:node=nd.new('ShaderNodeTexImage');node.image=image;colour=node.outputs['Color']
   else:node=nd.new('ShaderNodeRGB');node.outputs[0].default_value=(.5,.5,.5,1);colour=node.outputs[0];mode='no-colour'
  em=nd.new('ShaderNodeEmission');out=nd.new('ShaderNodeOutputMaterial');links.new(colour,em.inputs['Color']);links.new(em.outputs[0],out.inputs['Surface']);obj.data.materials.clear();obj.data.materials.append(mat)
 return mode

def bake_color(target,source,size,margin,ray,path):
 mat=bpy.data.materials.new('Baked_BaseColor');mat.use_nodes=True;nd=mat.node_tree.nodes;links=mat.node_tree.links;nd.clear();img=bpy.data.images.new('Baked_BaseColor',width=size,height=size,alpha=True);tex=nd.new('ShaderNodeTexImage');tex.image=img;em=nd.new('ShaderNodeEmission');out=nd.new('ShaderNodeOutputMaterial');links.new(tex.outputs['Color'],em.inputs['Color']);links.new(em.outputs[0],out.inputs['Surface']);nd.active=tex;target.data.materials.clear();target.data.materials.append(mat)
 scene=bpy.context.scene;scene.render.engine='CYCLES';scene.cycles.bake_type='EMIT';scene.render.bake.use_selected_to_active=True;scene.render.bake.use_clear=True;scene.render.bake.margin=margin;scene.render.bake.use_cage=False;scene.render.bake.max_ray_distance=ray
 bpy.ops.object.select_all(action='DESELECT')
 for obj in source:obj.select_set(True)
 target.select_set(True);bpy.context.view_layer.objects.active=target;bpy.ops.object.bake(type='EMIT');img.filepath_raw=str(path);img.file_format='PNG';img.save()
 # Use emission for deterministic inspection renders: the baked albedo must
 # not be washed out by studio lights. A physically lit material can be added
 # as a separate export/look-dev option later.
 emission=nd.new('ShaderNodeEmission');surface=out.inputs['Surface']
 for link in list(surface.links):links.remove(link)
 links.new(tex.outputs['Color'],emission.inputs['Color']);links.new(emission.outputs[0],surface)
 img.pack()
 return img

def setup_render(obj,outdir,name,size):
 scene=bpy.context.scene;world=bpy.data.worlds.new('CansEstimatorStudio');world.use_nodes=True;world.node_tree.nodes['Background'].inputs['Color'].default_value=(.12,.14,.18,1);world.node_tree.nodes['Background'].inputs['Strength'].default_value=.5;scene.world=world
 corners=[obj.matrix_world@Vector(c) for c in obj.bound_box];lo=Vector(tuple(min(p[i] for p in corners) for i in range(3)));hi=Vector(tuple(max(p[i] for p in corners) for i in range(3)));center=(lo+hi)/2;radius=max((hi-lo).x,(hi-lo).y,(hi-lo).z)*.85
 for label,offset,power in [('Key',(2,-3,2),500),('Fill',(-2,-2,.4),250),('Rim',(1,2,2),350)]:
  data=bpy.data.lights.new(label,'AREA');lamp=bpy.data.objects.new(label,data);bpy.context.collection.objects.link(lamp);lamp.location=center+Vector(offset)*radius;data.energy=power;data.shape='DISK';data.size=radius*1.6;lamp.rotation_euler=(center-lamp.location).to_track_quat('-Z','Y').to_euler()
 camera_data=bpy.data.cameras.new('ProductCamera');camera=bpy.data.objects.new('ProductCamera',camera_data);bpy.context.collection.objects.link(camera);scene.camera=camera;camera_data.type='ORTHO';camera_data.ortho_scale=radius*3.6;scene.render.engine='CYCLES';scene.cycles.samples=20;scene.render.resolution_x=size;scene.render.resolution_y=size;scene.render.resolution_percentage=100;scene.view_settings.view_transform='AgX';views={'front':(0,-4,0),'back':(0,4,0),'left':(-4,0,0),'right':(4,0,0),'top':(0,-3,3.5),'bottom':(0,-3,-3.5),'perspective':(2,-3,1.8)};paths=[]
 for label,offset in views.items():camera.location=center+Vector(offset)*radius;camera.rotation_euler=(center-camera.location).to_track_quat('-Z','Y').to_euler();file=outdir/f'{name}_{label}.png';scene.render.filepath=str(file);bpy.ops.render.render(write_still=True);paths.append(file)
 return paths

def main():
 a=cli();source_path=Path(a.input).expanduser().resolve();out=Path(a.output).expanduser().resolve()
 if not source_path.exists():raise FileNotFoundError(source_path)
 out.mkdir(parents=True,exist_ok=True);renders_dir=out/'renders';renders_dir.mkdir(exist_ok=True);bpy.ops.object.select_all(action='SELECT');bpy.ops.object.delete(use_global=False);source=import_mesh(source_path);initial=points_world(source);axis,bounds=axis_choice(initial,a.axis);aligned=bake_import_transform(source,axis);z0,z1,radii,nominal,raw=make_profile(aligned,a.slices);appearance=source_emission(source);target=create_cylindrical_target(a.name,z0,z1,radii,a.segments,a.inset)
 if not a.skip_bake:bake_color(target,source,a.texture_size,a.margin,a.ray_distance,out/f'{a.name}_basecolor.png')
 else:
  m=bpy.data.materials.new('PreviewMaterial');m.diffuse_color=(.5,.5,.5,1);target.data.materials.append(m)
 for obj in source:obj.hide_render=True
 paths=setup_render(target,renders_dir,a.name,a.render_size);values=sorted(v for v in raw if v is not None);report={'input':str(source_path),'appearance_source':appearance,'axis_index_xyz':axis,'input_bounds_extent_m':bounds,'estimated_height_m':z1-z0,'nominal_sidewall_radius_m':nominal,'nominal_sidewall_diameter_m':2*nominal,'radius_samples_min_m':min(values),'radius_samples_max_m':max(values),'profile_slices':a.slices,'target_vertices':len(target.data.vertices),'target_faces':len(target.data.polygons),'texture_size':a.texture_size,'renders':[str(p.relative_to(out)) for p in paths]};(out/'measurements.json').write_text(json.dumps(report,indent=2));bpy.ops.object.select_all(action='DESELECT');target.select_set(True);bpy.context.view_layer.objects.active=target;bpy.ops.wm.save_as_mainfile(filepath=str(out/f'{a.name}.blend'));bpy.ops.export_scene.gltf(filepath=str(out/f'{a.name}.glb'),export_format='GLB',use_selection=True);print('PIPELINE_OK '+json.dumps(report))
if __name__=='__main__':main()
