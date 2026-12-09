/* WebGL2 rendering of RAF scenes with the firmware's own shaders (translated from RSX microcode by build.py).
   Render state and uniforms as measured in an RSX capture of the real RAF engine:
   - SRC_ALPHA / ONE_MINUS_SRC_ALPHA blending on every draw; back faces culled, front faces counter-clockwise;
   - effects with "depth_0": no depth test or write; otherwise LEQUAL test and write;
   - _Material[i] = (tint_i, Y_i, Z_i, W_i) with tint = actor colour, Y=(1,0.7,40,0), Z=(0,6,0,0), W=(0.12,3,0,0);
   - _LightingMisc[i] = (ambient_i, 0, lightColour_i, brightness=1);  _SpotLight[i] = (lightPos_i, attenuation_i, (pos+dir)_i, 1). */
(function (root) {
  'use strict';
  var RAF = root.RAF;
  var M4 = RAF.M4;
  var MAX_BONES = 48;   // recomputed per scene in the constructor (as many as the model with the most bones)
  var MAT_Y = [1, 0.7, 40, 0], MAT_Z = [0, 6, 0, 0], MAT_W = [0.12, 3, 0, 0];

  // port of lib/raf/vert0.vpo (+ skinning, which the console does on the SPU before the vertex program)
  function vsSource() { return '#version 300 es\n' +
    'layout(location=0) in vec3 aPos; layout(location=1) in vec3 aNrm; layout(location=2) in vec2 aUV;\n' +
    'layout(location=3) in vec4 aJoint; layout(location=4) in vec4 aWeight; layout(location=5) in vec4 aColor;\n' +
    'layout(location=6) in vec3 aTangent;\n' +
    'uniform mat4 uModel, uViewProj; uniform mat4 uBones[' + MAX_BONES + ']; uniform bool uSkin;\n' +
    'uniform vec4 uUVTransform, uEye;\n' +
    'out vec4 vCol0, vTex0, vTex3, vTex4, vTex5, vTex6;\n' +
    'void main(){ vec4 p=vec4(aPos,1.0); vec3 n=aNrm; vec3 tg=aTangent;\n' +
    ' if(uSkin){ mat4 m=uBones[int(aJoint.x)]*aWeight.x+uBones[int(aJoint.y)]*aWeight.y+uBones[int(aJoint.z)]*aWeight.z+uBones[int(aJoint.w)]*aWeight.w;\n' +
    '   p=m*p; n=mat3(m)*n; tg=mat3(m)*tg; }\n' +
    ' vCol0=aColor;\n' +
    ' vTex6=vec4(uEye.xyz,0.0);\n' +
    ' vTex0=vec4(aUV*uUVTransform.zw+uUVTransform.xy,0.0,1.0);\n' +
    ' vec4 w=uModel*p; vTex5=vec4(w.xyz,0.0);\n' +
    ' vec4 rn=vec4(mat3(uModel)*n, 0.0); rn.w=dot(rn,rn); vTex3=vec4(rn.w*rn.xyz,0.0);\n' +
    ' vec4 rt=vec4(mat3(uModel)*tg, 0.0); rt.w=dot(rt,rt); vTex4=vec4(rt.w*rt.xyz,0.0);\n' +
    ' gl_Position=uViewProj*w; }\n'; }

  function fsSource(sh) {
    var s = '#version 300 es\nprecision highp float;\n' +
      'in vec4 vCol0, vTex0, vTex3, vTex4, vTex5, vTex6; out vec4 o;\n' +
      'const vec4 vCol1=vec4(0.0), vFog=vec4(0.0), vTex1=vec4(0.0), vTex2=vec4(0.0), vTex7=vec4(0.0), vTex8=vec4(0.0), vTex9=vec4(0.0);\n';
    for (var u = 0; u < 4; u++) s += 'uniform sampler2D uTex' + u + ';\n';
    Object.keys(sh.uniforms).forEach(function (k) { s += 'uniform vec4 ' + k + '[' + Math.max(4, sh.uniforms[k]) + '];\n'; });
    // alpha test (x = enabled, y = reference): the RSX compares the 8-bit fragment alpha with GREATER
    s += 'uniform vec2 uAlphaTest;\n';
    return s + 'void main(){\n' + sh.body +
      ' if (uAlphaTest.x > 0.5 && !(floor(clamp(o.a, 0.0, 1.0) * 255.0 + 0.5) > uAlphaTest.y * 255.0)) discard;\n}\n';
  }

  function compile(gl, type, src) {
    var s = gl.createShader(type); gl.shaderSource(s, src); gl.compileShader(s);
    if (!gl.getShaderParameter(s, gl.COMPILE_STATUS)) throw new Error(gl.getShaderInfoLog(s) + '\n' + src);
    return s;
  }

  function Renderer(canvas, scene, bin, images, runtime, opts) {
    opts = opts || {};
    var gl = canvas.getContext('webgl2', { antialias: true, alpha: false, premultipliedAlpha: false, preserveDrawingBuffer: !!opts.preserve });
    if (!gl) throw new Error('WebGL2 not available');
    this.gl = gl; this.canvas = canvas; this.scene = scene; this.bin = bin; this.rt = runtime;
    if (!scene.shaders) throw new Error('scene.json has no firmware shaders: convert the theme again with build.py');
    var maxJoints = 1;
    Object.keys(scene.models).forEach(function (k) { maxJoints = Math.max(maxJoints, scene.models[k].joints || 0); });
    var budget = Math.floor((gl.getParameter(gl.MAX_VERTEX_UNIFORM_VECTORS) - 16) / 4);
    if (maxJoints > budget && runtime.log) runtime.log('warning: ' + maxJoints + ' bones and the GPU only allows ' + budget);
    MAX_BONES = Math.max(1, Math.min(maxJoints, budget));
    this.vs = compile(gl, gl.VERTEX_SHADER, vsSource());
    this.programs = {};
    var self = this;
    // textures: the mip levels stored in the theme (no generated ones). Measured in RSX captures: the firmware ignores
    // the theme's wrap_* and *_filter attributes (0, 2 and 3 gave the same state as 1/0): theme textures always use
    // WRAP and min LINEAR_MIPMAP_NEAREST / mag LINEAR; its default ramp CLAMP_TO_EDGE + LINEAR, its default white
    // texture WRAP + NEAREST.
    this.tex = {};
    Object.keys(scene.textures).forEach(function (id) {
      var levels = images[id].length ? images[id] : [images[id]];
      var t = gl.createTexture(); gl.bindTexture(gl.TEXTURE_2D, t);
      levels.forEach(function (im, lv) { gl.texImage2D(gl.TEXTURE_2D, lv, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, im); });
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAX_LEVEL, levels.length - 1);
      var wrap = id === '__default_warp' ? gl.CLAMP_TO_EDGE : gl.REPEAT;
      var minF = id === '__default_spec' ? gl.NEAREST : levels.length > 1 ? gl.LINEAR_MIPMAP_NEAREST : gl.LINEAR;
      var magF = id === '__default_spec' ? gl.NEAREST : gl.LINEAR;
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, wrap); gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, wrap);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, minF);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, magF);
      self.tex[id] = t;
    });
    // meshes
    this.models = {};
    Object.keys(scene.models).forEach(function (mid) {
      var md = scene.models[mid];
      self.models[mid] = md.parts.map(function (pt) {
        var vao = gl.createVertexArray(); gl.bindVertexArray(vao);
        function attr(loc, off, n) {
          if (off === undefined || off === null) { gl.disableVertexAttribArray(loc); return false; }
          var b = gl.createBuffer(); gl.bindBuffer(gl.ARRAY_BUFFER, b);
          gl.bufferData(gl.ARRAY_BUFFER, new Float32Array(bin, off, pt.vertices * n), gl.STATIC_DRAW);
          gl.enableVertexAttribArray(loc); gl.vertexAttribPointer(loc, n, gl.FLOAT, false, 0, 0);
          return true;
        }
        attr(0, pt.pos, 3); attr(1, pt.nrm, 3); attr(2, pt.uv && pt.uv[0], 2); attr(3, pt.joints, 4); attr(4, pt.weights, 4);
        var hasColor = attr(5, pt.color, 4); attr(6, pt.tangent, 3);
        var ib = gl.createBuffer(); gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, ib);
        gl.bufferData(gl.ELEMENT_ARRAY_BUFFER, new Uint32Array(bin, pt.idx, pt.indices), gl.STATIC_DRAW);
        gl.bindVertexArray(null);
        return { vao: vao, count: pt.indices, skinned: pt.joints !== undefined, hasColor: hasColor };
      });
    });
    // materials, as the firmware builds them: each texture goes to the slot given by its type (0 ColorMap,
    // 1 NormalMap, 2 SpecularMap, 3 second NormalMap, 4 ReflectionMap, 5 DiffuseWarp; at most 4 textures, a later
    // one of the same type replaces the earlier one); the program comes from the effect name and the filled slots.
    this.mats = {};
    Object.keys(scene.materials).forEach(function (id) {
      var m = scene.materials[id], fx = parseEffect(m.effect);
      var slot = [];
      m.textures.slice(0, 4).forEach(function (t) {
        var ty = scene.textures[t] ? scene.textures[t].type : 0;
        if (ty >= 0 && ty < 6) slot[ty] = t;
        else if (runtime.log) runtime.log('warning: material ' + id + ' texture ' + t + ' has type ' + ty + ' (no slot)');
      });
      var variant;
      if (fx.program === 'pure_texture') variant = '0000';
      else if (fx.program === 'sce01') variant = 'sce01';
      else {
        var idx = slot[1] !== undefined ? 1 : 0;
        if (slot[3] !== undefined) idx = 3;
        if (slot[4] !== undefined) idx |= 4;
        idx |= 8;   // the material's lighting flag is always set
        variant = [1, 2, 4, 8].map(function (b) { return idx & b ? '1' : '0'; }).join('');
      }
      self.mats[id] = {
        variant: variant, fx: fx,
        maps: {
          _ColorMap: slot[0] !== undefined ? slot[0] : '__default_spec',
          _NormalMap: slot[3] !== undefined ? slot[3] : slot[1],
          _SpecularMap: slot[2] !== undefined ? slot[2] : '__default_spec',
          _ReflectionMap: slot[4],
          _DiffuseWarp: slot[5] !== undefined ? slot[5] : '__default_warp'
        }
      };
    });
  }

  // Effect name -> render state, the same substring tests and order as the firmware's parser. Defaults:
  // program pure_texture, depth test LEQUAL with writes, alpha test GREATER 0, blend SRC_ALPHA/ONE_MINUS_SRC_ALPHA.
  // "edge_lit" is parsed by the firmware but its renderer never reads it.
  var GL_ALWAYS = 0x0207, GL_LEQUAL = 0x0203, GL_GREATER = 0x0204, GL_ONE = 1, GL_SRC_A = 0x0302, GL_1_SRC_A = 0x0303;
  function parseEffect(name) {
    var e = String(name || '').toLowerCase(), has = function (s) { return e.indexOf(s) >= 0; };
    var fx = { program: 'pure_texture', edgeLit: false, depthTest: true, depthFunc: GL_LEQUAL, depthWrite: true,
      alphaTest: true, alphaFunc: GL_GREATER, alphaRef: 0, blend: true, src: GL_SRC_A, dst: GL_1_SRC_A };
    if (has('pure_texture')) fx.program = 'pure_texture';
    if (has('basic_lighting')) fx.program = 'basic_lighting';
    if (has('sce01')) fx.program = 'sce01';
    if (has('edge_lit')) fx.edgeLit = true;
    if (has('alpha_0')) { fx.blend = false; fx.alphaTest = false; }
    if (has('alpha_1')) { fx.alphaFunc = GL_GREATER; fx.alphaRef = 0; fx.blend = true; fx.src = GL_SRC_A; fx.dst = GL_1_SRC_A; fx.alphaTest = true; }
    if (has('alpha_add')) { fx.alphaFunc = GL_GREATER; fx.alphaRef = 0; fx.blend = true; fx.src = GL_ONE; fx.dst = GL_ONE; fx.alphaTest = true; }
    if (has('depth_0')) { fx.depthWrite = false; fx.depthFunc = GL_ALWAYS; fx.depthTest = false; }
    if (has('depth_1')) { fx.depthWrite = true; fx.depthFunc = GL_LEQUAL; fx.depthTest = true; }
    return fx;
  }
  RAF.parseEffect = parseEffect;

  Renderer.prototype.program = function (variant) {
    if (this.programs[variant]) return this.programs[variant];
    var gl = this.gl, sh = this.scene.shaders[variant];
    var p = gl.createProgram();
    gl.attachShader(p, this.vs); gl.attachShader(p, compile(gl, gl.FRAGMENT_SHADER, fsSource(sh)));
    gl.linkProgram(p);
    if (!gl.getProgramParameter(p, gl.LINK_STATUS)) throw new Error(gl.getProgramInfoLog(p));
    var U = {};
    ['uModel', 'uViewProj', 'uBones', 'uSkin', 'uUVTransform', 'uEye', 'uMaterial', 'uLightingMisc', 'uSpotLight',
      'uModelInverseTranspose', 'uTex0', 'uTex1', 'uTex2', 'uTex3', 'uAlphaTest'].forEach(function (n) { U[n] = gl.getUniformLocation(p, n); });
    return (this.programs[variant] = { prog: p, U: U, samplers: sh.samplers });
  };

  Renderer.prototype.resize = function () {
    var dpr = Math.min(window.devicePixelRatio || 1, 2);
    var w = Math.round(this.canvas.clientWidth * dpr), h = Math.round(this.canvas.clientHeight * dpr);
    if (this.canvas.width !== w || this.canvas.height !== h) { this.canvas.width = w; this.canvas.height = h; }
  };

  function inverseTransposeRows(m) {
    // m: column-major 4x4; returns the 3 rows of the inverse transpose of its 3x3
    var a = m[0], b = m[4], c = m[8], d = m[1], e = m[5], f = m[9], g = m[2], h = m[6], i = m[10];
    var A = e * i - f * h, B = -(d * i - f * g), C = d * h - e * g;
    var det = a * A + b * B + c * C || 1;
    var inv = [A / det, (c * h - b * i) / det, (b * f - c * e) / det,
      B / det, (a * i - c * g) / det, (c * d - a * f) / det,
      C / det, (b * g - a * h) / det, (a * e - b * d) / det];
    // inverse (rows) -> transpose: row k of the transpose = column k of the inverse
    return [[inv[0], inv[3], inv[6], 0], [inv[1], inv[4], inv[7], 0], [inv[2], inv[5], inv[8], 0]];
  }

  // Draw order, measured in RSX captures: first the actors with zsort unset/"unspecified" in file order, then the
  // "front_to_back" ones nearest first, then the "back_to_front" ones farthest first; depth is measured along the
  // camera direction and actors at the same depth keep their file order (a stable sort).
  function zsortMode(z) {
    z = String(z || '').toLowerCase();
    return z === 'back_to_front' ? 1 : z === 'front_to_back' ? 2 : 0;
  }
  Renderer.prototype.drawOrder = function (cam) {
    var acts = this.rt.actors, eye = cam.position, d = cam.direction;
    var len = Math.sqrt(d[0] * d[0] + d[1] * d[1] + d[2] * d[2]) || 1;
    var groups = { 0: [], 1: [], 2: [] };
    acts.forEach(function (a, i) {
      var p = a.state.position;
      groups[zsortMode(a.def.zsort)].push(
        { a: a, i: i, z: ((p[0] - eye[0]) * d[0] + (p[1] - eye[1]) * d[1] + (p[2] - eye[2]) * d[2]) / len });
    });
    groups[2].sort(function (x, y) { return (x.z - y.z) || x.i - y.i; });   // front_to_back: nearest first
    groups[1].sort(function (x, y) { return (y.z - x.z) || x.i - y.i; });   // back_to_front: farthest first
    return groups[0].concat(groups[2], groups[1]).map(function (g) { return g.a; });
  };

  Renderer.prototype.draw = function () {
    var gl = this.gl, rt = this.rt, scene = this.scene, self = this;
    gl.viewport(0, 0, this.canvas.width, this.canvas.height);
    gl.clearColor(0, 0, 0, 1); gl.depthMask(true); gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT);
    var cam = rt.camera.state;
    var aspect = this.canvas.width / this.canvas.height, authored = 16 / 9;
    var proj;
    if (cam.type === 1) {
      // orthographic camera (type 1): ymag is the full height of the view volume, the width follows the 16:9 aspect
      // and znear/zfar map to -1..1 as in the perspective case. Matches an RSX capture to float32 precision.
      var halfH = cam.ymag / 2;
      if (aspect > authored) halfH = halfH * authored / aspect;
      proj = M4.orthographic(halfH, aspect, cam.znear, cam.zfar);
    } else {
      var yfov = cam.yfov;
      if (aspect > authored) yfov = 2 * Math.atan(Math.tan(cam.yfov / 2) * authored / aspect);
      proj = M4.perspective(yfov, aspect, cam.znear, cam.zfar);
    }
    var viewProj = new Float32Array(M4.mul(proj, M4.lookDir(cam.position, cam.direction, cam.up)));
    // lights: type 2 adds to the ambient; the first one of another type is the main light
    var amb = [0, 0, 0], main = null;
    rt.lights.forEach(function (l) {
      var s = l.state;
      if (s.type === 2) { amb[0] += s.color[0]; amb[1] += s.color[1]; amb[2] += s.color[2]; } else if (!main) main = s;
    });
    var lc = main ? main.color : [0, 0, 0], lp = main ? main.position : [0, 0, 0], la = main ? main.attenuation : [1, 0, 0];
    var ld = main ? main.direction : [0, 0, 0];
    var lm = [], sl = [];
    for (var k = 0; k < 3; k++) {
      lm.push(amb[k], 0, lc[k], 1);
      sl.push(lp[k], la[k], lp[k] + ld[k], 1);
    }
    lm.push(0, 0, 0, 1); sl.push(0, 0, 0, 1);
    gl.enable(gl.CULL_FACE); gl.cullFace(gl.BACK); gl.frontFace(gl.CCW);
    self.drawOrder(cam).forEach(function (a) {
      var st = a.state;
      if (!st.enable || a.dummy) return;
      var parts = self.models[a.def.model]; if (!parts) return;
      var mat = self.mats[a.def.material]; if (!mat) return;
      var P = self.program(mat.variant), U = P.U;
      gl.useProgram(P.prog);
      var fx = mat.fx;
      if (fx.depthTest) { gl.enable(gl.DEPTH_TEST); gl.depthFunc(fx.depthFunc); } else gl.disable(gl.DEPTH_TEST);
      gl.depthMask(fx.depthWrite);
      if (fx.blend) { gl.enable(gl.BLEND); gl.blendFuncSeparate(fx.src, fx.dst, fx.src, fx.dst); } else gl.disable(gl.BLEND);
      gl.uniform2f(U.uAlphaTest, fx.alphaTest ? 1 : 0, fx.alphaRef);
      var model = M4.trs(st.position, st.rotation, st.scale);
      gl.uniformMatrix4fv(U.uViewProj, false, viewProj);
      gl.uniformMatrix4fv(U.uModel, false, new Float32Array(model));
      gl.uniform4f(U.uUVTransform, st.uv_offset[0], st.uv_offset[1], st.uv_scale[0], st.uv_scale[1]);
      gl.uniform4f(U.uEye, cam.position[0], cam.position[1], cam.position[2], 1);
      var tint = st.color.length === 4 ? st.color : st.color.concat([1]);
      var mt = [];
      for (var i = 0; i < 4; i++) mt.push(tint[i], MAT_Y[i], MAT_Z[i], MAT_W[i]);
      if (U.uMaterial) gl.uniform4fv(U.uMaterial, mt);
      if (U.uLightingMisc) gl.uniform4fv(U.uLightingMisc, lm);
      if (U.uSpotLight) gl.uniform4fv(U.uSpotLight, sl);
      if (U.uModelInverseTranspose) {
        var it = inverseTransposeRows(model);
        gl.uniform4fv(U.uModelInverseTranspose, it[0].concat(it[1], it[2], [0, 0, 0, 1]));
      }
      for (var u = 0; u < 4; u++) gl.uniform1i(U['uTex' + u], u);
      Object.keys(P.samplers).forEach(function (name) {
        var id = mat.maps[name];
        gl.activeTexture(gl.TEXTURE0 + P.samplers[name]);
        gl.bindTexture(gl.TEXTURE_2D, id !== undefined ? self.tex[id] : null);
      });
      var md = scene.models[a.def.model];
      var bones = md.joints ? RAF.jointMatrices(md, self.bin, a.obj.__anim) : null;
      if (bones) gl.uniformMatrix4fv(U.uBones, false, bones.subarray(0, Math.min(bones.length, MAX_BONES * 16)));
      parts.forEach(function (pt) {
        gl.uniform1i(U.uSkin, bones && pt.skinned ? 1 : 0);
        gl.bindVertexArray(pt.vao);
        if (!pt.hasColor) gl.vertexAttrib4f(5, 1, 1, 1, 1);
        gl.drawElements(gl.TRIANGLES, pt.count, gl.UNSIGNED_INT, 0);
      });
    });
    gl.bindVertexArray(null); gl.depthMask(true);
  };

  RAF.Renderer = Renderer;
})(typeof window !== 'undefined' ? window : globalThis);
