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
 side_vertex_count=len(verts)
 bottom_center=len(verts);verts.append((0.0,0.0,z0))
 top_center=len(verts);verts.append((0.0,0.0,z1))
 for j in range(rows-1):
  for i in range(segments):
   a=j*segments+i;b=j*segments+(i+1)%segments;faces.append((a,b,b+segments,a+segments))
 # Flat, closed end caps: bottom faces point down, top faces point up.
 for i in range(segments):
  a=i;b=(i+1)%segments;faces.append((bottom_center,b,a))
 top_ring=(rows-1)*segments
 for i in range(segments):
  a=top_ring+i;b=top_ring+(i+1)%segments;faces.append((top_center,a,b))
 mesh=bpy.data.meshes.new(name+'_mesh');mesh.from_pydata(verts,[],faces);mesh.update()
 obj=bpy.data.objects.new(name,mesh);bpy.context.collection.objects.link(obj)
 uv=mesh.uv_layers.new(name='CylindricalUV')
 side_face_count=(rows-1)*segments
 for face in mesh.polygons:
  if face.index < side_face_count:
   j=face.index//segments;i=face.index%segments
   coords=[(i/segments,j/(rows-1)),((i+1)/segments,j/(rows-1)),((i+1)/segments,(j+1)/(rows-1)),(i/segments,(j+1)/(rows-1))]
   for li,c in zip(face.loop_indices,coords):uv.data[li].uv=c
   face.use_smooth=True
  else:
   for li in face.loop_indices:uv.data[li].uv=(0.5,0.5)
   face.material_index=1
 obj['sidewall_vertex_count']=side_vertex_count
 obj['sidewall_face_count']=side_face_count
 return obj

def source_basecolor_image(items):
    for obj in items:
        for material in obj.data.materials:
            if not material or not material.use_nodes: continue
            node = next((n for n in material.node_tree.nodes if n.type == 'TEX_IMAGE' and n.image), None)
            if node: return node.image
    return None

def project_source_uv(target, source, max_distance=0.012):
    """Project each target vertex to the nearest source triangle and interpolate source UVs."""
    from mathutils.bvhtree import BVHTree
    vertices, triangles, tri_uvs = [], [], []
    for obj in source:
        mesh = obj.data
        mesh.calc_loop_triangles()
        offset = len(vertices)
        vertices.extend([obj.matrix_world @ v.co for v in mesh.vertices])
        uv_layer = mesh.uv_layers.active
        if uv_layer is None: raise RuntimeError(f'{obj.name} has no UV layer')
        for tri in mesh.loop_triangles:
            triangles.append(tuple(offset + i for i in tri.vertices))
            tri_uvs.append([Vector((uv_layer.data[li].uv.x, uv_layer.data[li].uv.y, 0.0)) for li in tri.loops])
    if not triangles: raise RuntimeError('Source mesh has no triangles')
    tree = BVHTree.FromPolygons(vertices, triangles, all_triangles=True)
    target_mesh = target.data
    target_uv = target_mesh.uv_layers.active or target_mesh.uv_layers.new(name='ProjectedSourceUV')
    projected, misses, distances = {}, 0, []
    sidewall_vertex_count = int(target.get('sidewall_vertex_count', len(target_mesh.vertices)))
    for vert in target_mesh.vertices[:sidewall_vertex_count]:
        point = target.matrix_world @ vert.co
        nearest, normal, tri_index, distance = tree.find_nearest(point, max_distance)
        if tri_index is None:
            projected[vert.index] = None; misses += 1; continue
        tri = triangles[tri_index]
        a, b, c = (vertices[i] for i in tri)
        v0, v1, v2 = b-a, c-a, nearest-a
        d00, d01, d11 = v0.dot(v0), v0.dot(v1), v1.dot(v1)
        d20, d21 = v2.dot(v0), v2.dot(v1)
        denom = d00*d11 - d01*d01
        if abs(denom) < 1e-16:
            projected[vert.index] = None; misses += 1; continue
        wb = (d11*d20 - d01*d21) / denom
        wc = (d00*d21 - d01*d20) / denom
        wa = 1.0 - wb - wc
        uvs = tri_uvs[tri_index]
        # Unwrap a triangle crossing the source image's horizontal UV seam.
        us = [uv.x for uv in uvs]
        for i in (1, 2):
            while us[i] - us[0] > 0.5: us[i] -= 1.0
            while us[i] - us[0] < -0.5: us[i] += 1.0
        uv = Vector((wa*us[0] + wb*us[1] + wc*us[2],
                     wa*uvs[0].y + wb*uvs[1].y + wc*uvs[2].y))
        projected[vert.index] = uv
        distances.append(distance)
    sidewall_face_count = int(target.get('sidewall_face_count', len(target_mesh.polygons)))
    sidewall_loop_count = sum(len(poly.loop_indices) for poly in target_mesh.polygons[:sidewall_face_count])
    for loop in target_mesh.loops[:sidewall_loop_count]:
        uv = projected.get(loop.vertex_index)
        if uv is not None: target_uv.data[loop.index].uv = uv
    coverage = 1.0 - misses / max(1, sidewall_vertex_count)
    return coverage, (max(distances) if distances else None), (sum(distances)/len(distances) if distances else None)

def assign_projected_texture(target, image):
    material = bpy.data.materials.new('Projected_Scan_BaseColor')
    material.use_nodes = True
    nodes, links = material.node_tree.nodes, material.node_tree.links
    nodes.clear()
    tex = nodes.new('ShaderNodeTexImage'); tex.image = image; tex.interpolation = 'Linear'
    tex.extension = 'REPEAT'
    emission = nodes.new('ShaderNodeEmission')
    output = nodes.new('ShaderNodeOutputMaterial')
    links.new(tex.outputs['Color'], emission.inputs['Color'])
    links.new(emission.outputs[0], output.inputs['Surface'])
    target.data.materials.clear(); target.data.materials.append(material)
    # Flat aluminum top and bottom end caps, matching the scan inspection cap.
    aluminum = bpy.data.materials.new('Flat_Aluminum_EndCaps')
    aluminum.diffuse_color = (0.34, 0.36, 0.39, 1.0)
    aluminum.use_nodes = True
    cap_nodes, cap_links = aluminum.node_tree.nodes, aluminum.node_tree.links
    cap_nodes.clear()
    color = cap_nodes.new('ShaderNodeRGB')
    color.outputs[0].default_value = (0.34, 0.36, 0.39, 1.0)
    emission = cap_nodes.new('ShaderNodeEmission')
    cap_output = cap_nodes.new('ShaderNodeOutputMaterial')
    cap_links.new(color.outputs[0], emission.inputs['Color'])
    cap_links.new(emission.outputs[0], cap_output.inputs['Surface'])
    target.data.materials.append(aluminum)
    # Clearing material slots resets polygon indices to zero; restore cap
    # assignments only after both slots exist.
    sidewall_face_count = int(target.get('sidewall_face_count', len(target.data.polygons)))
    for poly in target.data.polygons[sidewall_face_count:]:
        poly.material_index = 1
        poly.use_smooth = False
    image.pack()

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
 out.mkdir(parents=True,exist_ok=True);renders_dir=out/'renders';renders_dir.mkdir(exist_ok=True);bpy.ops.object.select_all(action='SELECT');bpy.ops.object.delete(use_global=False);source=import_mesh(source_path);initial=points_world(source);axis,bounds=axis_choice(initial,a.axis);aligned=bake_import_transform(source,axis);z0,z1,radii,nominal,raw=make_profile(aligned,a.slices);source_image=source_basecolor_image(source);appearance=source_emission(source);target=create_cylindrical_target(a.name,z0,z1,radii,a.segments,a.inset)
 if source_image:
  coverage,max_dist,mean_dist=project_source_uv(target,source,a.ray_distance);assign_projected_texture(target,source_image);source_image.filepath_raw=str(out/f'{a.name}_source_texture.png');source_image.file_format='PNG';source_image.save()
 elif not a.skip_bake:
  coverage,max_dist,mean_dist=0.0,None,None;bake_color(target,source,a.texture_size,a.margin,a.ray_distance,out/f'{a.name}_basecolor.png')
 else:
  coverage,max_dist,mean_dist=0.0,None,None;m=bpy.data.materials.new('PreviewMaterial');m.diffuse_color=(.5,.5,.5,1);target.data.materials.append(m)
 for obj in source:obj.hide_render=True
 paths=setup_render(target,renders_dir,a.name,a.render_size);values=sorted(v for v in raw if v is not None);report={'input':str(source_path),'appearance_source':appearance,'axis_index_xyz':axis,'input_bounds_extent_m':bounds,'estimated_height_m':z1-z0,'nominal_sidewall_radius_m':nominal,'nominal_sidewall_diameter_m':2*nominal,'radius_samples_min_m':min(values),'radius_samples_max_m':max(values),'profile_slices':a.slices,'target_vertices':len(target.data.vertices),'target_faces':len(target.data.polygons),'end_cap_faces':2*a.segments,'texture_size':a.texture_size,'uv_projection_coverage':coverage,'projection_max_distance_m':max_dist,'projection_mean_distance_m':mean_dist,'renders':[str(p.relative_to(out)) for p in paths]};(out/'measurements.json').write_text(json.dumps(report,indent=2));bpy.ops.object.select_all(action='DESELECT');target.select_set(True);bpy.context.view_layer.objects.active=target;bpy.ops.wm.save_as_mainfile(filepath=str(out/f'{a.name}.blend'));bpy.ops.export_scene.gltf(filepath=str(out/f'{a.name}.glb'),export_format='GLB',use_selection=True);print('PIPELINE_OK '+json.dumps(report))
if __name__=='__main__':main()
