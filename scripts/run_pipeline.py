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
 return z0,z1,smooth,nominal,medians

def create_cylindrical_target(name,z0,z1,radii,segments,inset):
 rows=len(radii);verts=[];faces=[]
 for j,r0 in enumerate(radii):
  radius=max(.0001,r0-inset);z=z0+(z1-z0)*j/(rows-1)
  for i in range(segments):
   theta=2*math.pi*i/segments;verts.append((radius*math.cos(theta),radius*math.sin(theta),z))
 for j in range(rows-1):
  for i in range(segments):
   aa=j*segments+i;bb=j*segments+(i+1)%segments
   faces.append((aa,bb,bb+segments,aa+segments))
 mesh=bpy.data.meshes.new(name+'_mesh');mesh.from_pydata(verts,[],faces);mesh.update()
 obj=bpy.data.objects.new(name,mesh);bpy.context.collection.objects.link(obj)
 uv=mesh.uv_layers.new(name='CylindricalUV')
 for face in mesh.polygons:
  j=face.index//segments;i=face.index%segments
  coords=[(i/segments,j/(rows-1)),((i+1)/segments,j/(rows-1)),
          ((i+1)/segments,(j+1)/(rows-1)),(i/segments,(j+1)/(rows-1))]
  for li,c in zip(face.loop_indices,coords):uv.data[li].uv=c
  face.use_smooth=True
 obj['sidewall_face_count']=len(mesh.polygons)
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

def assign_projected_texture(target, image, z0, z1):
    material=bpy.data.materials.new('Projected_Scan_BaseColor')
    material.use_nodes=True
    nodes,links=material.node_tree.nodes,material.node_tree.links
    nodes.clear()
    tex=nodes.new('ShaderNodeTexImage');tex.image=image;tex.interpolation='Linear';tex.extension='REPEAT'
    emission=nodes.new('ShaderNodeEmission')
    output=nodes.new('ShaderNodeOutputMaterial')
    links.new(tex.outputs['Color'],emission.inputs['Color'])
    links.new(emission.outputs[0],output.inputs['Surface'])
    target.data.materials.clear();target.data.materials.append(material)
    # Bare aluminum shoulder and base skirt: hard material assignment is robust
    # and avoids carrying label texels over the formed can ends.
    bare=_metal_material('Bare_Aluminum_Shoulder_And_Chime',(0.36,0.39,0.42,1),0.08,0.62)
    target.data.materials.append(bare)
    for poly in target.data.polygons:
        if poly.center.z >= z1-0.0045 or poly.center.z <= z0+0.0018:
            poly.material_index=1
    image.pack()

def _metal_material(name, color=(0.42,0.44,0.47,1.0), metallic=0.12, roughness=0.58):
    mat=bpy.data.materials.new(name)
    mat.diffuse_color=color
    mat.use_nodes=True
    nodes,links=mat.node_tree.nodes,mat.node_tree.links
    nodes.clear()
    shader=nodes.new("ShaderNodeBsdfPrincipled")
    shader.inputs["Base Color"].default_value=color
    shader.inputs["Metallic"].default_value=metallic
    shader.inputs["Roughness"].default_value=roughness
    output=nodes.new("ShaderNodeOutputMaterial")
    links.new(shader.outputs["BSDF"],output.inputs["Surface"])
    return mat

def _lathe_end(name, profile, segments, material, reverse=False):
    vertices=[]; rings=[]; faces=[]
    for radius,z in profile:
        if radius<=1e-9:
            rings.append([len(vertices)]);vertices.append((0,0,z))
        else:
            ring=[]
            for i in range(segments):
                theta=2*math.pi*i/segments
                ring.append(len(vertices))
                vertices.append((radius*math.cos(theta),radius*math.sin(theta),z))
            rings.append(ring)
    for k in range(len(rings)-1):
        outer,inner=rings[k],rings[k+1]
        for i in range(segments):
            j=(i+1)%segments
            face=(outer[i],outer[j],inner[j],inner[i]) if len(inner)>1 else (outer[i],outer[j],inner[0])
            faces.append(tuple(reversed(face)) if reverse else face)
    mesh=bpy.data.meshes.new(name+"_mesh");mesh.from_pydata(vertices,[],faces);mesh.update()
    obj=bpy.data.objects.new(name,mesh);bpy.context.collection.objects.link(obj)
    obj.data.materials.append(material)
    import bmesh
    bm=bmesh.new();bm.from_mesh(mesh);bmesh.ops.recalc_face_normals(bm,faces=bm.faces);bm.to_mesh(mesh);bm.free()
    for poly in mesh.polygons:poly.use_smooth=True
    obj["cans_estimator_part"]="metal_end"
    return obj

def _torus(name, radius, tube, z, material):
    bpy.ops.mesh.primitive_torus_add(major_segments=128,minor_segments=16,
        major_radius=radius,minor_radius=tube,location=(0,0,z))
    obj=bpy.context.object;obj.name=name;obj.data.materials.append(material)
    for poly in obj.data.polygons:poly.use_smooth=True
    obj["cans_estimator_part"]="metal_end_detail"
    return obj

def _ellipse_curve(name, cy, rx, ry, z, material, width):
    curve=bpy.data.curves.new(name+"_curve","CURVE")
    curve.dimensions="3D";curve.resolution_u=2
    spline=curve.splines.new("POLY");count=96;spline.points.add(count-1)
    for i,pt in enumerate(spline.points):
        t=2*math.pi*i/count
        pt.co=(rx*math.cos(t),cy+ry*math.sin(t),z,1)
    spline.use_cyclic_u=True;curve.bevel_depth=width;curve.bevel_resolution=3
    obj=bpy.data.objects.new(name,curve);bpy.context.collection.objects.link(obj)
    obj.data.materials.append(material);obj["cans_estimator_part"]="score_groove"
    return obj

def _opening_oval(name, cy, rx, ry, z, material):
    count=96;verts=[(0,cy,z)]
    for i in range(count):
        t=2*math.pi*i/count
        verts.append((rx*math.cos(t),cy+ry*math.sin(t),z))
    faces=[(0,i+1,(i+1)%count+1) for i in range(count)]
    mesh=bpy.data.meshes.new(name+"_mesh");mesh.from_pydata(verts,[],faces);mesh.update()
    obj=bpy.data.objects.new(name,mesh);bpy.context.collection.objects.link(obj)
    obj.data.materials.append(material);obj["cans_estimator_part"]="tear_opening"
    return obj

def _pull_tab(cy,z,radius,material):
    count=96
    ox,oy=radius*0.145,radius*0.315
    ix,iy=radius*0.078,radius*0.205
    z0,z1=z-0.00020,z+0.00012
    verts=[]
    for zz,rx,ry in [(z0,ox,oy),(z0,ix,iy),(z1,ox,oy),(z1,ix,iy)]:
        for i in range(count):
            t=2*math.pi*i/count
            verts.append((rx*math.cos(t),cy+ry*math.sin(t),zz))
    faces=[]
    for i in range(count):
        j=(i+1)%count
        faces.extend([(2*count+i,2*count+j,3*count+j,3*count+i),
                      (i,count+i,count+j,j),
                      (i,j,2*count+j,2*count+i),
                      (count+i,3*count+i,3*count+j,count+j)])
    mesh=bpy.data.meshes.new("Stamped_Pull_Tab_mesh");mesh.from_pydata(verts,[],faces);mesh.update()
    obj=bpy.data.objects.new("Stamped_Pull_Tab",mesh);bpy.context.collection.objects.link(obj)
    obj.data.materials.append(material)
    import bmesh
    bm=bmesh.new();bm.from_mesh(mesh);bmesh.ops.recalc_face_normals(bm,faces=bm.faces);bm.to_mesh(mesh);bm.free()
    for f in mesh.polygons:f.use_smooth=True
    obj["cans_estimator_part"]="pull_tab"
    bpy.ops.mesh.primitive_uv_sphere_add(segments=32,ring_count=12,radius=radius*0.052,
        location=(0,cy+radius*0.245,z+0.00002))
    rivet=bpy.context.object;rivet.name="Pull_Tab_Rivet";rivet.scale.z=0.34
    rivet.data.materials.append(material)
    for f in rivet.data.polygons:f.use_smooth=True
    rivet["cans_estimator_part"]="pull_tab_rivet"
    return [obj,rivet]

def _measured_end_radius(points,z0,z1,which):
    height=z1-z0
    if which=="top":
        band=max(0.0010,height*0.010)
        values=[math.hypot(p.x,p.y) for p in points if p.z>=z1-band]
        quantile=0.95
    else:
        band=max(0.0010,height*0.0075)
        values=[math.hypot(p.x,p.y) for p in points if p.z<=z0+band]
        quantile=0.90
    values.sort()
    if not values:raise RuntimeError(f"No {which} end samples found")
    return values[round(quantile*(len(values)-1))],len(values)

def add_can_end_details(z0,z1,top_radius,bottom_radius,segments):
    parts=[]
    metal=_metal_material("Brushed_Aluminum_End",(0.40,0.43,0.46,1),0.10,0.62)
    tab_metal=_metal_material("Stamped_PullTab_Aluminum",(0.58,0.61,0.64,1),0.20,0.48)
    dark=_metal_material("Aluminum_Score_Groove",(0.08,0.10,0.13,1),0.0,0.82)
    rt,rb=top_radius,bottom_radius
    top_profile=[
        (rt,z1-0.00024),(rt-0.00015,z1-0.00007),
        (rt-0.00042,z1-0.00007),(rt-0.00070,z1-0.00027),
        (rt-0.00105,z1-0.00050),(rt-0.00145,z1-0.00067),
        (rt-0.00210,z1-0.00077),(0.0,z1-0.00082)]
    parts.append(_lathe_end("Top_End_Lid",top_profile,segments,metal))
    parts.append(_torus("Top_Rolled_Double_Seam",rt-0.00024,0.00020,z1-0.00027,metal))
    parts.append(_torus("Top_Countersink_Bead",rt-0.00105,0.000085,z1-0.00055,metal))
    panel_z=z1-0.00069
    parts.append(_opening_oval("Scored_Tear_Panel",-rt*0.235,rt*0.185,rt*0.265,panel_z,dark))
    parts.append(_ellipse_curve("Tear_Score_Line",-rt*0.235,rt*0.245,rt*0.355,panel_z+0.000015,dark,0.000065))
    parts.extend(_pull_tab(rt*0.035,z1-0.00048,rt,tab_metal))
    bottom_profile=[
        (rb,z0+0.00022),(rb-0.00016,z0+0.00008),
        (rb-0.00043,z0+0.00008),(rb-0.00078,z0+0.00031),
        (rb-0.00115,z0+0.00062),(rb-0.00190,z0+0.00098),
        (0.0,z0+0.00125)]
    parts.append(_lathe_end("Bottom_Recessed_Base",bottom_profile,segments,metal,reverse=True))
    parts.append(_torus("Bottom_Rolled_Chime",rb-0.00023,0.00020,z0+0.00025,metal))
    parts.append(_torus("Bottom_Inner_Foot_Ring",rb*0.48,0.000085,z0+0.00112,metal))
    return parts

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
 for label,offset,power in [('Key',(2,-3,2),38),('Fill',(-2,-2,.4),24),('Rim',(1,2,2),28),('Bottom_Fill',(0,-2,-2),42)]:
  data=bpy.data.lights.new(label,'AREA');lamp=bpy.data.objects.new(label,data);bpy.context.collection.objects.link(lamp);lamp.location=center+Vector(offset)*radius;data.energy=power;data.shape='DISK';data.size=radius*1.6;lamp.rotation_euler=(center-lamp.location).to_track_quat('-Z','Y').to_euler()
 camera_data=bpy.data.cameras.new('ProductCamera');camera=bpy.data.objects.new('ProductCamera',camera_data);bpy.context.collection.objects.link(camera);scene.camera=camera;camera_data.type='ORTHO';camera_data.ortho_scale=radius*3.6;scene.render.engine='CYCLES';scene.cycles.samples=20;scene.render.resolution_x=size;scene.render.resolution_y=size;scene.render.resolution_percentage=100;scene.view_settings.view_transform='AgX';views={'front':(0,-4,0),'back':(0,4,0),'left':(-4,0,0),'right':(4,0,0),'top':(0,0,4.5),'bottom':(0,0,-4.5),'perspective':(2,-3,1.8)};paths=[]
 for label,offset in views.items():camera.location=center+Vector(offset)*radius;camera.rotation_euler=(center-camera.location).to_track_quat('-Z','Y').to_euler();file=outdir/f'{name}_{label}.png';scene.render.filepath=str(file);bpy.ops.render.render(write_still=True);paths.append(file)
 return paths

def render_cap_closeups(outdir,name,size,z0,z1,top_radius,bottom_radius):
    scene=bpy.context.scene
    camera=scene.camera
    camera.data.type='ORTHO'
    camera.data.dof.use_dof=False
    outputs=[]
    for label,origin,direction,rad in [
        ('top_cap_detail',Vector((0,0,z1)),Vector((0,0,1)),top_radius),
        ('bottom_cap_detail',Vector((0,0,z0)),Vector((0,0,-1)),bottom_radius)]:
        camera.location=origin+direction*0.12
        camera.rotation_euler=(origin-camera.location).to_track_quat('-Z','Y').to_euler()
        camera.data.ortho_scale=rad*2.45
        scene.render.resolution_x=size;scene.render.resolution_y=size
        path=outdir/f'{name}_{label}.png'
        scene.render.filepath=str(path)
        bpy.ops.render.render(write_still=True)
        outputs.append(path)
    return outputs


def main():
 a=cli();source_path=Path(a.input).expanduser().resolve();out=Path(a.output).expanduser().resolve()
 if not source_path.exists():raise FileNotFoundError(source_path)
 out.mkdir(parents=True,exist_ok=True);renders_dir=out/'renders';renders_dir.mkdir(exist_ok=True);bpy.ops.object.select_all(action='SELECT');bpy.ops.object.delete(use_global=False);source=import_mesh(source_path);initial=points_world(source);axis,bounds=axis_choice(initial,a.axis);aligned=bake_import_transform(source,axis);z0,z1,radii,nominal,raw=make_profile(aligned,a.slices);top_radius,top_samples=_measured_end_radius(aligned,z0,z1,'top');bottom_radius,bottom_samples=_measured_end_radius(aligned,z0,z1,'bottom');source_image=source_basecolor_image(source);appearance=source_emission(source);target=create_cylindrical_target(a.name,z0,z1,radii,a.segments,a.inset);end_parts=add_can_end_details(z0,z1,top_radius,bottom_radius,a.segments)
 if source_image:
  coverage,max_dist,mean_dist=project_source_uv(target,source,a.ray_distance);assign_projected_texture(target,source_image,z0,z1);source_image.filepath_raw=str(out/f'{a.name}_source_texture.png');source_image.file_format='PNG';source_image.save()
 elif not a.skip_bake:
  coverage,max_dist,mean_dist=0.0,None,None;bake_color(target,source,a.texture_size,a.margin,a.ray_distance,out/f'{a.name}_basecolor.png')
 else:
  coverage,max_dist,mean_dist=0.0,None,None;m=bpy.data.materials.new('PreviewMaterial');m.diffuse_color=(.5,.5,.5,1);target.data.materials.append(m)
 for obj in source:obj.hide_render=True
 paths=setup_render(target,renders_dir,a.name,a.render_size);cap_renders=render_cap_closeups(renders_dir,a.name,a.render_size,z0,z1,top_radius,bottom_radius);values=sorted(v for v in raw if v is not None);report={'input':str(source_path),'appearance_source':appearance,'axis_index_xyz':axis,'input_bounds_extent_m':bounds,'source_dimensions_mm':[v*1000 for v in bounds],'estimated_height_m':z1-z0,'nominal_sidewall_radius_m':nominal,'nominal_sidewall_diameter_m':2*nominal,'radius_samples_min_m':min(values),'radius_samples_max_m':max(values),'profile_slices':a.slices,'target_vertices':len(target.data.vertices),'target_faces':len(target.data.polygons),'end_cap_parts':len(end_parts),'measured_top_lid_diameter_mm':top_radius*2000,'measured_bottom_base_diameter_mm':bottom_radius*2000,'top_end_scan_samples':top_samples,'bottom_end_scan_samples':bottom_samples,'cap_detail_renders':[str(p.relative_to(out)) for p in cap_renders],'texture_size':a.texture_size,'uv_projection_coverage':coverage,'projection_max_distance_m':max_dist,'projection_mean_distance_m':mean_dist,'renders':[str(p.relative_to(out)) for p in paths]};(out/'measurements.json').write_text(json.dumps(report,indent=2));bpy.ops.object.select_all(action='DESELECT')
 for obj in [target]+end_parts:obj.select_set(True)
 bpy.context.view_layer.objects.active=target
 bpy.ops.wm.save_as_mainfile(filepath=str(out/f'{a.name}.blend'))
 bpy.ops.export_scene.gltf(filepath=str(out/f'{a.name}.glb'),export_format='GLB',use_selection=True)
 print('PIPELINE_OK '+json.dumps(report))
if __name__=='__main__':main()
