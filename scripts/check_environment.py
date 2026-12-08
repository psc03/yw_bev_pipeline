"""Check Python dependencies, fisheye projection and optionally OpenGL."""
import argparse
import sys
import importlib.metadata

import cv2
import numpy as np
import scipy
import matplotlib
import yaml
import OpenGL.GL as gl
import glfw
import glm

parser = argparse.ArgumentParser()
parser.add_argument("--opengl", action="store_true")
args = parser.parse_args()
print(f"Python {sys.version.split()[0]}; NumPy {np.__version__}; OpenCV {cv2.__version__}")
for name in ("scipy", "matplotlib", "PyYAML", "PyOpenGL", "glfw", "PyGLM"):
    print(f"{name}: {importlib.metadata.version(name)}")
assert int(np.__version__.split('.')[0]) == 1
points = np.array([[[0., 0., 1.]], [[0.1, 0.1, 1.]]], dtype=np.float64)
projected, _ = cv2.fisheye.projectPoints(points, np.zeros(3), np.zeros(3), np.eye(3), np.zeros(4))
assert np.isfinite(projected).all()
if args.opengl:
    assert glfw.init(), "GLFW init failed: run pixi run check-gl for a virtual display"
    window = None
    try:
        glfw.window_hint(glfw.VISIBLE, glfw.FALSE)
        glfw.window_hint(glfw.CONTEXT_VERSION_MAJOR, 3)
        glfw.window_hint(glfw.CONTEXT_VERSION_MINOR, 3)
        glfw.window_hint(glfw.OPENGL_PROFILE, glfw.OPENGL_CORE_PROFILE)
        window = glfw.create_window(64, 64, "Environment check", None, None)
        assert window, "OpenGL 3.3 context unavailable"
        glfw.make_context_current(window)
        print("OpenGL:", gl.glGetString(gl.GL_VERSION).decode())
        print("Renderer:", gl.glGetString(gl.GL_RENDERER).decode())
        gl.glClearColor(0.25, 0.5, 0.75, 1.0)
        gl.glClear(gl.GL_COLOR_BUFFER_BIT)
        pixel = np.frombuffer(gl.glReadPixels(0, 0, 1, 1, gl.GL_RGB, gl.GL_UNSIGNED_BYTE), dtype=np.uint8)
        assert np.allclose(pixel, [64, 128, 191], atol=2), pixel
    finally:
        if window:
            glfw.destroy_window(window)
        glfw.terminate()
print("PASS: dependencies and fisheye projection" + ("; OpenGL framebuffer" if args.opengl else ""))
