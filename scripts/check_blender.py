"""Run inside Blender, not the regular Python interpreter."""
import bpy

assert bpy.app.version[:2] == (3, 6), bpy.app.version_string
assert len(bpy.data.objects) > 0
print(f"PASS: Blender {bpy.app.version_string}; scene contains {len(bpy.data.objects)} objects")
