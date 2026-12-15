"""Render the offline welcome image from the app's existing 1849 set.

Blender 5, background mode. No external textures, lights, or cameras.
Usage: blender -b -t 6 -P scripts/render_arena_welcome.py -- <file.webp> [width] [samples] [installer]
"""
from pathlib import Path
import sys
import random
from math import radians
import bpy
from mathutils import Vector

root=Path(__file__).resolve().parent.parent
args=sys.argv[sys.argv.index('--')+1:] if '--' in sys.argv else []
dest=Path(args[0]) if args else root/'ui'/'arena-table.webp'
width=int(args[1]) if len(args)>1 else 1800
samples=int(args[2]) if len(args)>2 else 48
installer=len(args)>3 and args[3]=='installer'
rng=random.Random(1849)
bpy.ops.wm.read_factory_settings(use_empty=True)
sc=bpy.context.scene
sc.world=bpy.data.worlds.new('Midnight')
sc.world.use_nodes=True
sc.world.node_tree.nodes.get('Background').inputs['Color'].default_value=(.013,.033,.06,1)
sc.world.node_tree.nodes.get('Background').inputs['Strength'].default_value=.46


def material(name,col,metal,rough,coat=0.,grain=None):
    m=bpy.data.materials.new(name)
    m.use_nodes=True
    tree=m.node_tree
    p=tree.nodes.get('Principled BSDF')
    for k,v in {'Base Color':(*col,1),'Metallic':metal,'Roughness':rough,'Coat Weight':coat,'Coat Roughness':.17}.items():
        p.inputs[k].default_value=v
    if grain:
        coord=tree.nodes.new('ShaderNodeTexCoord')
        scale=tree.nodes.new('ShaderNodeVectorMath')
        scale.operation='MULTIPLY';scale.inputs[1].default_value=grain
        noise=tree.nodes.new('ShaderNodeTexNoise')
        noise.inputs['Scale'].default_value=10
        noise.inputs['Detail'].default_value=3.5
        noise.inputs['Roughness'].default_value=.67
        roughness=tree.nodes.new('ShaderNodeMapRange')
        roughness.inputs['To Min'].default_value=rough-.085
        roughness.inputs['To Max'].default_value=rough+.085
        bump=tree.nodes.new('ShaderNodeBump')
        bump.inputs['Strength'].default_value=.085
        bump.inputs['Distance'].default_value=.0014
        tree.links.new(coord.outputs['Object'],scale.inputs[0])
        tree.links.new(scale.outputs[0],noise.inputs['Vector'])
        tree.links.new(noise.outputs['Fac'],roughness.inputs['Value'])
        tree.links.new(roughness.outputs[0],p.inputs['Roughness'])
        tree.links.new(noise.outputs['Fac'],bump.inputs['Height'])
        tree.links.new(bump.outputs[0],p.inputs['Normal'])
    return m


def face(obj,point):
    obj.rotation_euler=(Vector(point)-obj.location).to_track_quat('-Z','Y').to_euler()


def light(name,location,point,size,height,energy,color):
    bpy.ops.object.light_add(type='AREA',location=location)
    obj=bpy.context.object;obj.name=name
    obj.data.shape='RECTANGLE'
    obj.data.size=size;obj.data.size_y=height
    obj.data.energy=energy;obj.data.color=color
    face(obj,point)


def block(name,center,sizes,mat,bevel=.0035):
    bpy.ops.mesh.primitive_cube_add(size=1,location=center)
    obj=bpy.context.object;obj.name=name
    obj.dimensions=sizes;bpy.ops.object.transform_apply(location=False,rotation=False,scale=True)
    if bevel:
        mod=obj.modifiers.new('Soft cut edge','BEVEL')
        mod.width=bevel;mod.segments=3
    obj.data.materials.append(mat)
    return obj


bpy.ops.import_scene.gltf(filepath=str(root/'ui'/'staunton1849.glb'))
pieces={k:bpy.data.objects[k] for k in 'kqbnrp'}
for o in pieces.values():o.hide_render=True
bronze=material('Champagne bronze',(.71,.435,.16),.76,.292,.19,(1.,1.,6.8))
dark=material('Verdigris enamel',(.012,.044,.044),.28,.24,.53,(4.,4.,1.2))
black=material('Obsidian',(.013,.017,.03),.34,.29,.44,(4.,4.,1.2))
pearl=material('Bone',(.46,.419,.323),.045,.31,.34,(4.,4.,.7))
slate=material('Dark squares',(.011,.022,.033),.26,.29,.16,(1.,13.,1.))
ocean=material('Light squares',(.055,.094,.113),.30,.32,.1,(1.,14.,1.))
base=material('Reflector',(.008,.018,.027),.39,.29)


def piece(kind,x,y,finish,zrot=0):
    item=pieces[kind].copy()
    item.hide_render=False
    sc.collection.objects.link(item)
    item.material_slots[0].link='OBJECT';item.material_slots[0].material=finish
    item.location=(x,y,-min(p[2] for p in item.bound_box)+.0008)
    item.rotation_euler.z=radians(zrot)
    return item


block('Foundation',(0,1,-.056),(12,12,.06),base,.012)
for y in range(-3,7):
    for x in range(-6,6):
        block('Inlay',(x,y,-.013),(.997,.997,.026),ocean if (x+y)%2==0 else slate)
hero=piece('n',0,0,bronze,39)
for kind,x,y,finish in [('p',-1,1,dark),('p',1,1,black),('k',0,2,black),
         ('b',1,3,dark),('r',-2,2,black),('p',2,0,pearl),('p',-2,-1,black),
         ('q',-1,4,black),('n',2,3,dark),('b',3,-1,dark),('p',1,-2,black)]:
    piece(kind,x,y,finish,rng.uniform(-10,10))
light('Warm window',(-1.3,-1.16,2.4),(0,0,.7),.64,2.85,125,(1.,.84,.62))
light('Blue silk',(1.75,-1.8,2.15),(0,0,.6),1.7,1.8,44,(.61,.78,1.))
light('Champagne edge',(.52,1.5,2.65),(-.12,.07,.82),.48,1.95,188,(1.,.68,.34))
light('Cold rim',(-3.45,.02,2),(0,.31,.76),.35,2.8,176,(.25,.83,1.))
light('Teal bounce',(.26,3.86,1.4),(.5,1,1),1.8,.12,65,(.20,.99,.83))
light('Side card',(1.31,.07,1.28),(0,0,.6),.24,1.61,42,(.77,1.,1.))
bpy.ops.object.camera_add(location=(1.56,-5.25,1.57))
camera=bpy.context.object
sc.camera=camera
face(camera,(-.42,-.12,.62))
camera.data.lens=66
camera.data.sensor_width=36
camera.data.dof.use_dof=True
camera.data.dof.focus_distance=(Vector((0,-.05,.87))-camera.location).length
camera.data.dof.aperture_fstop=.97
camera.data.dof.aperture_blades=9
if installer:
    # The tall Setup panel needs its own projection and focus plane.
    camera.location=(1.58,-5.2,1.62)
    face(camera,(-.017,-.01,.768))
    camera.data.lens=90
    camera.data.dof.focus_distance=(Vector((0,-.05,.79))-camera.location).length
    camera.data.dof.aperture_fstop=1.46
sc.render.engine='CYCLES';sc.cycles.device='CPU'
sc.cycles.samples=samples;sc.cycles.use_denoising=True
sc.cycles.max_bounces=6;sc.cycles.diffuse_bounces=2
sc.cycles.use_adaptive_sampling=True
sc.render.threads_mode='FIXED';sc.render.threads=6
sc.view_settings.view_transform='AgX'
sc.view_settings.look='AgX - Medium High Contrast'
sc.view_settings.exposure=-.5
sc.render.resolution_x=width;sc.render.resolution_y=round(width*.55)
if installer:sc.render.resolution_y=round(width*314/164)
sc.render.resolution_percentage=100
sc.render.image_settings.file_format='WEBP' if dest.suffix.lower()=='.webp' else 'PNG'
sc.render.image_settings.quality=93;sc.render.image_settings.color_mode='RGB'
sc.render.filepath=str(dest)
bpy.ops.render.render(write_still=True)
