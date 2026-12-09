/* RAF scene engine (PS3 dynamic themes) for the browser: VM for the VSMX script + WebGL2 rendering.
   The scene comes from the scene.json + meshes.bin written by build.py. */
(function (root) {
  'use strict';

  // ---------------------------------------------------------------- PSJS vectors (<x, y, z>)
  function Vec(a) { this.v = a.slice(); }
  Vec.prototype.toString = function () { return '<' + this.v.join(', ') + '>'; };
  function isVec(x) { return x instanceof Vec; }
  function vecOf(x, n) {
    if (isVec(x)) return x.v.slice();
    if (Array.isArray(x)) return x.slice();
    var o = []; for (var i = 0; i < n; i++) o.push(+x || 0); return o;
  }

  // ---------------------------------------------------------------- interpolation of timed setters
  var INTERP_LINEAR = 0, INTERP_BEZIER = 1;
  function Tween(from, to, secs, kind, shape) {
    this.from = from; this.to = to; this.secs = secs; this.t = 0; this.kind = kind || 0; this.shape = shape;
  }
  Tween.prototype.value = function () {
    var u = this.secs > 0 ? Math.min(1, this.t / this.secs) : 1;
    if (this.kind === INTERP_BEZIER && this.shape) u = cubicBezier(this.shape, u);
    var o = [];
    for (var i = 0; i < this.to.length; i++) o.push(this.from[i] + (this.to[i] - this.from[i]) * u);
    return o;
  };
  function cubicBezier(p, x) {
    // CSS-style timing curve: points (p0,p1) and (p2,p3)
    var x1 = p[0], y1 = p[1], x2 = p[2], y2 = p[3];
    var t = x;
    for (var k = 0; k < 8; k++) {
      var cx = 3 * x1 * t * (1 - t) * (1 - t) + 3 * x2 * t * t * (1 - t) + t * t * t - x;
      var dx = 3 * x1 * (1 - t) * (1 - 4 * t + 3 * t * t) + 3 * x2 * (2 * t - 3 * t * t) + 3 * t * t;
      if (Math.abs(dx) < 1e-6) break;
      t = Math.min(1, Math.max(0, t - cx / dx));
    }
    return 3 * y1 * t * (1 - t) * (1 - t) + 3 * y2 * t * t * (1 - t) + t * t * t;
  }

  // ---------------------------------------------------------------- scene objects
  // __s = the engine's native properties (vectors as arrays of numbers); __c = properties the script adds
  // (lists, objects, numbers…), stored as they are: a script array is not a vector.
  function SceneObject(kind, state) { this.__kind = kind; this.__s = state; this.__c = {}; this.__tw = {}; }
  SceneObject.prototype.__get = function (k) {
    var s = this.__s;
    if (k in s) {
      var v = s[k];
      return Array.isArray(v) ? new Vec(v) : v;
    }
    return Object.prototype.hasOwnProperty.call(this.__c, k) ? this.__c[k] : undefined;
  };
  SceneObject.prototype.__set = function (k, val) {
    var s = this.__s;
    if (k === 'enable') { s.enable = !!val; return; }
    if (k in s) {
      if (Array.isArray(s[k])) { s[k] = vecOf(val, s[k].length); delete this.__tw[k]; }
      else s[k] = isVec(val) ? val.v.slice() : val;
      return;
    }
    this.__c[k] = val;
  };
  SceneObject.prototype.__setTimed = function (k, val, secs, kind, shape) {
    var cur = this.__s[k];
    var to = vecOf(val, cur.length);
    if (!secs) { this.__s[k] = to; delete this.__tw[k]; return; }
    this.__tw[k] = new Tween(cur.slice(), to, +secs, kind, shape ? vecOf(shape, 4) : null);
  };
  SceneObject.prototype.__update = function (dt) {
    for (var k in this.__tw) {
      var tw = this.__tw[k]; tw.t += dt;
      this.__s[k] = tw.value();
      if (tw.t >= tw.secs) delete this.__tw[k];
    }
  };
  var SETTERS = { setPosition: 'position', setRotation: 'rotation', setDirection: 'direction', setUp: 'up',
    setScale: 'scale', setColor: 'color', setUVScale: 'uv_scale', setUVOffset: 'uv_offset',
    setAttenuation: 'attenuation' };

  // ---------------------------------------------------------------- VM VSMX
  var OP = {};
  ['NOP', 'ASSGN', 'ADD', 'SUB', 'MUL', 'DIV', 'MOD', 'TO_NUMBER', 'CSIGN', 'NOT', 'INC', 'DEC', 'POST_INC', 'POST_DEC',
    'CMPEQ', 'CMPNEQ', 'CMPSEQ', 'CMPSNEQ', 'CMPLT', 'CMPLE', 'CMPGE', 'CMPGT', 'INSTANCEOF', 'IN', 'TYPEOF', 'BIT_AND',
    'BIT_XOR', 'BIT_OR', 'BIT_NOT', 'LSHIFT', 'S_RSHIFT', 'U_RSHIFT', 'COPY', 'SWAP', 'REMOVE', 'PUSH_UNDEFINED',
    'PUSH_NULL', 'PUSH_BOOL', 'PUSH_INT', 'PUSH_FLOAT', 'PUSH_STRING', 'PUSH_OBJECT', 'PUSH_FUNC', 'PUSH_ARRAY',
    'PUSH_THIS', 'PUSH_LOCAL', 'PUSH_GLOBAL', 'GETATTR', 'GETATTR_KEEPOBJ', 'SETATTR', 'DELATTR', 'APPEND_ATTR',
    'GETITEM', 'GETITEM_KEEPOBJ', 'SETITEM', 'DELITEM', 'APPEND_ITEM', 'JUMP', 'JUMPT', 'JUMPF', 'CALL_FUNC',
    'CALL_METHOD', 'CALL_CONSTRUCTOR', 'RET', 'THROW', 'TRYBLK_IN', 'TRYBLK_OUT', 'CATCH_FINALLYBLK_IN',
    'CATCH_FINALLYBLK_OUT', 'HALT', 'DEBUG_FILE', 'DEBUG_LINE', 'GETITEM_KEEPOBJNAME', 'PUSH_VECTOR',
    'GET_VECTOR_ELEMENT', 'GET_VECTOR_ELEMENT_KEEPVECTOR', 'ASSGN_VECTOR_ELEMENT', 'SETATTR_VECTOR_ELEMENT',
    'SETITEM_VECTOR_ELEMENT'].forEach(function (n, i) { OP[n] = i; });

  function Ref(kind, a, b, c) { this.kind = kind; this.a = a; this.b = b; this.c = c; }
  // kind: 'g' global (a=name), 'l' local (a=frame, b=index), 'p' property (a=obj, b=key),
  //       'e' vector element (a=base Ref, b=component)

  function ScriptFunction(pc, argc, nlocals) { this.pc = pc; this.argc = argc; this.nlocals = nlocals; this.proto = {}; }

  function VM(script, host) {
    this.code = script.code; this.text = script.text; this.prop = script.prop; this.names = script.names;
    this.globals = host.globals; this.host = host; this.halted = false; this.budget = 2000000;
  }

  VM.prototype.getProp = function (obj, key) {
    if (obj === null || obj === undefined) return undefined;
    if (obj instanceof SceneObject) {
      var v = obj.__get(key);
      if (v !== undefined) return v;
      var m = obj[key]; return m;
    }
    if (isVec(obj)) {
      var idx = { x: 0, y: 1, z: 2, w: 3, r: 0, g: 1, b: 2, a: 3 }[key];
      if (idx !== undefined) return obj.v[idx];
      if (key === 'length') return obj.v.length;
    }
    if (typeof obj === 'string' && key === 'length') return obj.length;
    return obj[key];
  };
  VM.prototype.setProp = function (obj, key, val) {
    if (obj instanceof SceneObject) { obj.__set(key, val); return; }
    if (isVec(obj)) {
      var idx = { x: 0, y: 1, z: 2, w: 3, r: 0, g: 1, b: 2, a: 3 }[key];
      if (idx !== undefined) { obj.v[idx] = +val; return; }
    }
    obj[key] = val;
  };
  VM.prototype.deref = function (x) {
    if (!(x instanceof Ref)) return x;
    switch (x.kind) {
      case 'g': return this.globals[x.a];
      case 'l': return x.a[x.b];
      case 'p': return this.getProp(x.a, x.b);
      case 'e': { var base = this.deref(x.a); return isVec(base) ? base.v[x.b] : (base ? base[x.b] : undefined); }
    }
  };
  VM.prototype.assign = function (x, val) {
    if (!(x instanceof Ref)) return;
    switch (x.kind) {
      case 'g': this.globals[x.a] = val; break;
      case 'l': x.a[x.b] = val; break;
      case 'p': this.setProp(x.a, x.b, val); break;
      case 'e': {
        var base = this.deref(x.a);
        var arr = isVec(base) ? base.v.slice() : vecOf(base, x.b + 1);
        arr[x.b] = +val; this.assign(x.a, new Vec(arr)); break;
      }
    }
  };

  function arith(op, a, b) {
    if (isVec(a) || isVec(b)) {
      var A = vecOf(a, isVec(b) ? b.v.length : 0), B = vecOf(b, A.length), o = [];
      if (!isVec(a)) A = vecOf(a, B.length);
      for (var i = 0; i < A.length; i++) o.push(arith(op, A[i], B[i]));
      return new Vec(o);
    }
    switch (op) {
      case OP.ADD: return a + b; case OP.SUB: return a - b; case OP.MUL: return a * b;
      case OP.DIV: return a / b; case OP.MOD: return a % b;
    }
  }

  // runs from pc to RET/end; returns the return value
  VM.prototype.run = function (pc, locals, self) {
    var st = [], code = this.code, n = code.length, tries = [];
    for (;;) {
      if (this.halted || pc >= n) return undefined;
      if (--this.budget < 0) throw new Error('VSMX: instruction budget exhausted');
      var ins = code[pc++], op = ins[0], extra = ins[1], val = ins[2];
      var a, b, c, r;
      try {
        switch (op) {
          case OP.NOP: case OP.DEBUG_FILE: case OP.DEBUG_LINE: break;
          case OP.ASSGN: a = this.deref(st.pop()); r = st.pop(); this.assign(r, a); st.push(a); break;
          case OP.ADD: case OP.SUB: case OP.MUL: case OP.DIV: case OP.MOD:
            b = this.deref(st.pop()); a = this.deref(st.pop());
            if (op === OP.ADD && (typeof a === 'string' || typeof b === 'string')) st.push(String(a) + String(b));
            else st.push(arith(op, a, b));
            break;
          case OP.TO_NUMBER: st.push(+this.deref(st.pop())); break;
          case OP.CSIGN: a = this.deref(st.pop()); st.push(isVec(a) ? arith(OP.MUL, a, -1) : -a); break;
          case OP.NOT: st.push(!this.deref(st.pop())); break;
          case OP.INC: case OP.DEC: case OP.POST_INC: case OP.POST_DEC:
            r = st.pop(); a = +this.deref(r);
            b = (op === OP.INC || op === OP.POST_INC) ? a + 1 : a - 1;
            this.assign(r, b); st.push(op === OP.INC || op === OP.DEC ? b : a); break;
          case OP.CMPEQ: b = this.deref(st.pop()); a = this.deref(st.pop()); st.push(a == b); break;
          case OP.CMPNEQ: b = this.deref(st.pop()); a = this.deref(st.pop()); st.push(a != b); break;
          case OP.CMPSEQ: b = this.deref(st.pop()); a = this.deref(st.pop()); st.push(a === b); break;
          case OP.CMPSNEQ: b = this.deref(st.pop()); a = this.deref(st.pop()); st.push(a !== b); break;
          case OP.CMPLT: b = this.deref(st.pop()); a = this.deref(st.pop()); st.push(a < b); break;
          case OP.CMPLE: b = this.deref(st.pop()); a = this.deref(st.pop()); st.push(a <= b); break;
          case OP.CMPGE: b = this.deref(st.pop()); a = this.deref(st.pop()); st.push(a >= b); break;
          case OP.CMPGT: b = this.deref(st.pop()); a = this.deref(st.pop()); st.push(a > b); break;
          case OP.INSTANCEOF: b = this.deref(st.pop()); a = this.deref(st.pop());
            st.push(b instanceof ScriptFunction ? !!(a && a.__ctor === b) : false); break;
          case OP.IN: b = this.deref(st.pop()); a = this.deref(st.pop()); st.push(b != null && (a in b)); break;
          case OP.TYPEOF: a = this.deref(st.pop());
            st.push(a instanceof ScriptFunction || typeof a === 'function' ? 'function' : isVec(a) ? 'object' : typeof a); break;
          case OP.BIT_AND: b = this.deref(st.pop()); a = this.deref(st.pop()); st.push(a & b); break;
          case OP.BIT_XOR: b = this.deref(st.pop()); a = this.deref(st.pop()); st.push(a ^ b); break;
          case OP.BIT_OR: b = this.deref(st.pop()); a = this.deref(st.pop()); st.push(a | b); break;
          case OP.BIT_NOT: st.push(~this.deref(st.pop())); break;
          case OP.LSHIFT: b = this.deref(st.pop()); a = this.deref(st.pop()); st.push(a << b); break;
          case OP.S_RSHIFT: b = this.deref(st.pop()); a = this.deref(st.pop()); st.push(a >> b); break;
          case OP.U_RSHIFT: b = this.deref(st.pop()); a = this.deref(st.pop()); st.push(a >>> b); break;
          case OP.COPY: st.push(st[st.length - 1]); break;
          case OP.SWAP: a = st.pop(); b = st.pop(); st.push(a); st.push(b); break;
          case OP.REMOVE: st.pop(); break;
          case OP.PUSH_UNDEFINED: st.push(undefined); break;
          case OP.PUSH_NULL: st.push(null); break;
          case OP.PUSH_BOOL: st.push(!!val); break;
          case OP.PUSH_INT: st.push(val | 0); break;
          case OP.PUSH_FLOAT: st.push(ins[3]); break;
          case OP.PUSH_STRING: st.push(this.text[val]); break;
          case OP.PUSH_OBJECT: st.push({}); break;
          case OP.PUSH_FUNC: st.push(new ScriptFunction(val, extra & 0xFFFF, extra >>> 16)); break;
          case OP.PUSH_ARRAY: st.push([]); break;
          case OP.PUSH_THIS: st.push(self); break;
          case OP.PUSH_LOCAL: st.push(new Ref('l', locals, val)); break;
          case OP.PUSH_GLOBAL: st.push(new Ref('g', this.names[val])); break;
          case OP.GETATTR: a = this.deref(st.pop()); st.push(new Ref('p', a, this.prop[val])); break;
          case OP.GETATTR_KEEPOBJ: a = this.deref(st.pop()); st.push(a); st.push(this.getProp(a, this.prop[val])); break;
          case OP.SETATTR: b = this.deref(st.pop()); a = this.deref(st.pop()); this.setProp(a, this.prop[val], b); st.push(b); break;
          case OP.DELATTR: a = this.deref(st.pop()); if (a) delete a[this.prop[val]]; st.push(true); break;
          case OP.APPEND_ATTR: b = this.deref(st.pop()); a = this.deref(st[st.length - 1]); a[this.prop[val]] = b; break;
          case OP.GETITEM: b = this.deref(st.pop()); a = this.deref(st.pop()); st.push(new Ref('p', a, b)); break;
          case OP.GETITEM_KEEPOBJ: case OP.GETITEM_KEEPOBJNAME:
            b = this.deref(st.pop()); a = this.deref(st.pop()); st.push(a); st.push(this.getProp(a, b)); break;
          case OP.SETITEM: c = this.deref(st.pop()); b = this.deref(st.pop()); a = this.deref(st.pop());
            this.setProp(a, b, c); st.push(c); break;
          case OP.DELITEM: b = this.deref(st.pop()); a = this.deref(st.pop()); if (a) delete a[b]; st.push(true); break;
          case OP.APPEND_ITEM: b = this.deref(st.pop()); a = this.deref(st[st.length - 1]); a.push(b); break;
          case OP.JUMP: pc = val; break;
          case OP.JUMPT: if (this.deref(st.pop())) pc = val; break;
          case OP.JUMPF: if (!this.deref(st.pop())) pc = val; break;
          case OP.CALL_FUNC: {
            var args = st.splice(st.length - val, val).map(this.deref, this);
            var f = this.deref(st.pop());
            st.push(this.call(f, undefined, args)); break;
          }
          case OP.CALL_METHOD: {
            var margs = st.splice(st.length - val, val).map(this.deref, this);
            var mf = this.deref(st.pop()); var obj = this.deref(st.pop());
            st.push(this.callMethod(obj, mf, margs)); break;
          }
          case OP.CALL_CONSTRUCTOR: {
            var cargs = st.splice(st.length - val, val).map(this.deref, this);
            var ctor = this.deref(st.pop());
            st.push(this.construct(ctor, cargs)); break;
          }
          case OP.RET: return this.deref(st.pop());
          case OP.THROW: throw { vsmxThrown: this.deref(st.pop()) };
          case OP.TRYBLK_IN: tries.push({ handler: val, depth: st.length }); break;
          case OP.TRYBLK_OUT: tries.pop(); break;
          case OP.CATCH_FINALLYBLK_IN: pc = val; break;
          case OP.CATCH_FINALLYBLK_OUT: break;
          case OP.HALT: return undefined;   // end of the main program; timers stay alive
          case OP.PUSH_VECTOR: { var vals = st.splice(st.length - val, val).map(this.deref, this); st.push(new Vec(vals.map(Number))); break; }
          case OP.GET_VECTOR_ELEMENT: r = st.pop(); st.push(new Ref('e', r, val)); break;
          case OP.GET_VECTOR_ELEMENT_KEEPVECTOR: r = st.pop(); a = this.deref(r); st.push(a); st.push(isVec(a) ? a.v[val] : undefined); break;
          case OP.ASSGN_VECTOR_ELEMENT: b = this.deref(st.pop()); r = st.pop(); this.assign(new Ref('e', r, val), b); st.push(b); break;
          case OP.SETATTR_VECTOR_ELEMENT: {
            b = this.deref(st.pop()); a = this.deref(st.pop());
            this.assign(new Ref('e', new Ref('p', a, this.prop[val]), extra), b); st.push(b); break;
          }
          case OP.SETITEM_VECTOR_ELEMENT: {
            c = this.deref(st.pop()); b = this.deref(st.pop()); a = this.deref(st.pop());
            this.assign(new Ref('e', new Ref('p', a, b), extra), c); st.push(c); break;
          }
          default: throw new Error('VSMX: unknown opcode ' + op + ' at ' + (pc - 1));
        }
      } catch (e) {
        if (tries.length && !(e instanceof Error && /presupuesto/.test(e.message))) {
          var tr = tries.pop(); st.length = tr.depth;
          var thrown = e && e.vsmxThrown !== undefined ? e.vsmxThrown
            : { name: (e && e.name) || 'Error', message: (e && e.message) || String(e) };
          if (!(e && e.vsmxThrown !== undefined) && this.host.log) this.host.log('VM: ' + thrown.name + ': ' + thrown.message + ' (instruction ' + (pc - 1) + ')');
          st.push(thrown);
          pc = tr.handler + 1;
        } else throw e;
      }
    }
  };

  VM.prototype.call = function (f, self, args) {
    if (f instanceof ScriptFunction) {
      var locals = new Array(Math.max(f.nlocals, f.argc + 1));
      locals[0] = args;
      for (var i = 0; i < f.argc; i++) locals[i + 1] = args[i];
      return this.run(f.pc, locals, self);
    }
    if (typeof f === 'function') return f.apply(self, args);
    throw new Error('VSMX: call of something that is not a function');
  };
  VM.prototype.callMethod = function (obj, f, args) {
    if (obj instanceof SceneObject && typeof f === 'string') f = obj[f];
    return this.call(f, obj, args);
  };
  VM.prototype.construct = function (ctor, args) {
    if (ctor instanceof ScriptFunction) {
      var o = Object.create(ctor.proto); o.__ctor = ctor;
      var r = this.call(ctor, o, args);
      return (r && typeof r === 'object') ? r : o;
    }
    if (typeof ctor === 'function') return ctor.__construct ? ctor.__construct.apply(null, args) : new (Function.prototype.bind.apply(ctor, [null].concat(args)))();
    throw new Error('VSMX: new of something that is not a constructor');
  };

  // ---------------------------------------------------------------- host: objects the script sees
  function makeHost(scene, rt) {
    var g = {};
    function actorCtor(id) {
      var a = rt.actorsById[id];
      if (!a) { if (rt.log) rt.log('Unknown actor: ' + id); a = rt.dummyActor(id); }
      return a.obj;
    }
    actorCtor.__construct = actorCtor;
    function cameraCtor() { return rt.camera.obj; }
    cameraCtor.__construct = cameraCtor;
    function lightCtor(id) {
      var l = rt.lightsById[id] || rt.lights[0];
      if (!l) { l = rt.dummyLight(id); }
      return l.obj;
    }
    lightCtor.__construct = lightCtor;
    function IntervalTimer(secs, fn) { this.secs = +secs; this.fn = fn; this.acc = 0; this.once = false; this.done = false; }
    IntervalTimer.__construct = function (s, f) { return new IntervalTimer(s, f); };
    function OneShotTimer(secs, fn) { this.secs = +secs; this.fn = fn; this.acc = 0; this.once = true; this.done = false; }
    OneShotTimer.__construct = function (s, f) { return new OneShotTimer(s, f); };
    function ArrayCtor() { return arguments.length === 1 ? new Array(arguments[0]) : Array.prototype.slice.call(arguments); }
    ArrayCtor.__construct = ArrayCtor;
    function DateCtor() {
      var d = new Date();
      return { hours: d.getHours(), minutes: d.getMinutes(), seconds: d.getSeconds(), year: d.getFullYear(),
        month: d.getMonth() + 1, day: d.getDate(), date: d.getDate(), getHours: function () { return d.getHours(); },
        getMinutes: function () { return d.getMinutes(); }, getSeconds: function () { return d.getSeconds(); },
        getDay: function () { return d.getDay(); }, getMonth: function () { return d.getMonth(); },
        getFullYear: function () { return d.getFullYear(); }, getTime: function () { return d.getTime(); } };
    }
    DateCtor.__construct = DateCtor;
    function ObjectCtor() { return {}; }
    ObjectCtor.__construct = ObjectCtor;
    var system = {
      timer: [], interval: 1 / 60, resolution: new Vec([1920, 1080]),
      printPerf: function () {}, printHeap: function () {}
    };
    g.Actor = actorCtor; g.Camera = cameraCtor; g.Light = lightCtor; g.System = system;
    g.IntervalTimer = IntervalTimer; g.OneShotTimer = OneShotTimer; g.Array = ArrayCtor; g.Date = DateCtor;
    g.Object = ObjectCtor; g.Math = psjsMath(); g.writeln = function () { if (rt.log) rt.log(Array.prototype.join.call(arguments, ' ')); };
    g.print = g.writeln;
    g.INTERPOLATION_LINEAR = INTERP_LINEAR; g.INTERPOLATION_BEZIER = INTERP_BEZIER;
    g.parseInt = parseInt; g.parseFloat = parseFloat; g.isNaN = isNaN; g.String = String; g.Number = Number;
    g.undefined = undefined;
    return { globals: g, system: system, IntervalTimer: IntervalTimer, OneShotTimer: OneShotTimer, log: rt.log };
  }

  // The firmware's Math: the standard object plus vector helpers. Vectors are float32 with 2-4 components; a
  // component that is NaN or infinite makes the result a vector of NaN (or undefined for dot/len), and arguments
  // of the wrong kind give undefined.
  function psjsMath() {
    var M = {}, f32 = Math.fround;
    Object.getOwnPropertyNames(Math).forEach(function (k) { M[k] = Math[k]; });
    function finite(v) { for (var i = 0; i < v.length; i++) if (!isFinite(v[i])) return false; return true; }
    function nanVec(n) { var o = []; for (var i = 0; i < n; i++) o.push(NaN); return new Vec(o); }
    function pad4(v) { var o = v.slice(0, 4); while (o.length < 4) o.push(0); return o; }
    M.dot = function (a, b) {
      if (!isVec(a) || !isVec(b) || !finite(a.v) || !finite(b.v)) return undefined;
      var x = pad4(a.v), y = pad4(b.v), s = 0;
      for (var i = 0; i < 4; i++) s = f32(f32(x[i] * y[i]) + s);
      return s;
    };
    M.cross = function (a, b) {
      if (!isVec(a) || !isVec(b)) return undefined;
      var n = Math.min(a.v.length, b.v.length);
      if (n === 4) return nanVec(4);
      if (n < 2 || n > 4) return undefined;
      if (!finite(a.v) || !finite(b.v)) return nanVec(3);
      var x = pad4(a.v), y = pad4(b.v);
      return new Vec([f32(f32(x[1] * y[2]) - f32(x[2] * y[1])), f32(f32(x[2] * y[0]) - f32(x[0] * y[2])),
        f32(f32(x[0] * y[1]) - f32(x[1] * y[0]))]);
    };
    M.normalize = function (a) {
      if (!isVec(a)) return undefined;
      var n = a.v.length;
      if (n < 2 || n > 4) return undefined;
      var nonzero = a.v.some(function (c) { return c !== 0; });
      if (!finite(a.v) || !nonzero) return nanVec(n);
      var s = 0; a.v.forEach(function (c) { s = f32(f32(c * c) + s); });
      var l = f32(Math.sqrt(s));
      return new Vec(a.v.map(function (c) { return f32(c / l); }));
    };
    M.lerp = function (a, b, t) {
      if (arguments.length < 3 || !isVec(a) || !isVec(b)) return undefined;
      var n = Math.min(a.v.length, b.v.length);
      if (n < 2 || n > 4) return undefined;
      if (!finite(a.v) || !finite(b.v)) return nanVec(n);
      var u = f32(+t), x = pad4(a.v), y = pad4(b.v), o = [];
      for (var i = 0; i < n; i++) o.push(f32(f32(f32(1 - u) * x[i]) + f32(u * y[i])));
      return new Vec(o);
    };
    // rand() * 2^-30 per component (the C library's rand() gives 30 random bits)
    function r30() { return f32(f32(Math.floor(Math.random() * 1073741824)) * f32(9.3132257e-10)); }
    M.rand01 = function () { return new Vec([r30(), r30(), r30(), r30()]); };
    M.rand11 = function () { return new Vec([0, 0, 0, 0].map(function () { var r = r30(); return f32(f32(r + r) - 1); })); };
    M.len = function (a) {
      if (arguments.length < 1) return undefined;
      if (isVec(a)) {
        if (a.v.some(function (c) { return c !== c; })) return undefined;
        if (!finite(a.v)) return Infinity;
        var s = 0; a.v.forEach(function (c) { s = f32(f32(c * c) + s); });
        return f32(Math.sqrt(s));
      }
      return typeof a === 'number' ? Math.abs(a) : undefined;
    };
    function clamp1(x, lo, hi) {
      if (x !== x || lo !== lo || hi !== hi || lo > hi) return NaN;
      return Math.min(Math.max(x, lo), hi);
    }
    M.clamp = function (x, lo, hi) {
      if (arguments.length < 3) return undefined;
      if (isVec(x) && isVec(lo) && isVec(hi)) {
        var n = Math.min(x.v.length, lo.v.length, hi.v.length), o = [];
        for (var i = 0; i < n; i++) o.push(f32(clamp1(x.v[i], lo.v[i], hi.v[i])));
        return new Vec(o);
      }
      if (typeof x === 'number' && typeof lo === 'number' && typeof hi === 'number') return clamp1(x, lo, hi);
      return undefined;
    };
    return M;
  }

  function attachMethods(obj, kind) {
    Object.keys(SETTERS).forEach(function (m) {
      obj[m] = function (val, secs, interp, shape) { obj.__setTimed(SETTERS[m], val, secs || 0, interp, shape); };
    });
    if (kind === 'actor') {
      obj.setAnimTime = function (slot, t) { obj.__anim.time[slot | 0] = +t; };
      obj.getAnimTime = function (slot) { return obj.__anim.time[slot | 0]; };
      obj.setAnimWeight = function (slot, w) { obj.__anim.weight[slot | 0] = +w; };
      obj.getAnimWeight = function (slot) { return obj.__anim.weight[slot | 0]; };
      obj.setAnimSpeed = function (slot, s) { obj.__anim.speed[slot | 0] = +s; };
      obj.getAnimSpeed = function (slot) { return obj.__anim.speed[slot | 0]; };
    }
  }

  // ---------------------------------------------------------------- runtime (no GL)
  function Runtime(scene, opts) {
    opts = opts || {};
    this.scene = scene; this.log = opts.log || null;
    var self = this;
    this.actors = []; this.actorsById = {};
    scene.actors.forEach(function (a) {
      var st = {
        position: a.position.slice(), rotation: a.rotation.slice(), scale: a.scale.slice(), color: a.color.slice(),
        uv_scale: a.uv_scale.slice(), uv_offset: a.uv_offset.slice(), direction: [0, 0, 1], up: [0, 1, 0], enable: true
      };
      var obj = new SceneObject('actor', st);
      obj.__anim = { weight: a.anim_weight.slice(), speed: a.anim_speed.slice(), time: a.anim_time.slice() };
      attachMethods(obj, 'actor');
      // index of the named animation in the actor's model, undefined if it has none by that name
      var anims = (scene.models[a.model] && scene.models[a.model].anims) || [];
      obj.getAnimIndex = function (name) {
        for (var k = 0; k < anims.length; k++) if (anims[k].id === String(name)) return k;
        return undefined;
      };
      var rec = { def: a, obj: obj, state: st };
      self.actors.push(rec); self.actorsById[a.id] = rec;
    });
    var c = scene.camera;
    var cst = { position: c.position.slice(), direction: c.direction.slice(), up: (c.up || [0, 1, 0]).slice(),
      type: c.type | 0, yfov: c.yfov, ymag: c.ymag || 0, aspect: 16 / 9, znear: c.znear || 0.01, zfar: c.zfar || 1000 };
    this.camera = { obj: new SceneObject('camera', cst), state: cst };
    attachMethods(this.camera.obj, 'camera');
    this.lights = []; this.lightsById = {};
    (scene.lights || []).forEach(function (l) {
      var lst = { position: (l.position || [0, 0, 0]).slice(), direction: (l.direction || [0, 0, -1]).slice(),
        color: (l.color || [1, 1, 1]).slice(), attenuation: (l.attenuation || [1, 0, 0]).slice(), type: l.type | 0 };
      var rec = { obj: new SceneObject('light', lst), state: lst };
      attachMethods(rec.obj, 'light');
      self.lights.push(rec); self.lightsById[l.id] = rec;
    });
    // fixed names used by the PSJS documentation
    if (this.lights[0] && !this.lightsById.mainlight) this.lightsById.mainlight = this.lights[0];
    if (this.lights[1] && !this.lightsById.filllight) this.lightsById.filllight = this.lights[1];
    this.host = makeHost(scene, this);
    this.vm = scene.script ? new VM(scene.script, this.host) : null;
    this.time = 0;
  }
  Runtime.prototype.dummyActor = function (id) {
    var st = { position: [0, 0, 0], rotation: [0, 0, 0], scale: [1, 1, 1], color: [1, 1, 1, 1], uv_scale: [1, -1],
      uv_offset: [0, 0], direction: [0, 0, 1], up: [0, 1, 0], enable: false };
    var obj = new SceneObject('actor', st);
    obj.__anim = { weight: [0, 0, 0, 0, 0, 0, 0, 0], speed: [1, 1, 1, 1, 1, 1, 1, 1], time: [0, 0, 0, 0, 0, 0, 0, 0] };
    attachMethods(obj, 'actor');
    obj.getAnimIndex = function () { return undefined; };
    var rec = { def: { id: id }, obj: obj, state: st, dummy: true };
    this.actorsById[id] = rec; return rec;
  };
  Runtime.prototype.dummyLight = function (id) {
    var lst = { position: [0, 0, 0], direction: [0, 0, -1], color: [0, 0, 0], attenuation: [1, 0, 0], type: 0 };
    var rec = { obj: new SceneObject('light', lst), state: lst };
    attachMethods(rec.obj, 'light'); this.lightsById[id] = rec; return rec;
  };
  Runtime.prototype.start = function () {
    if (this.vm) this.vm.run(0, [], undefined);
  };
  Runtime.prototype.step = function (dt) {
    this.time += dt;
    this.host.system.interval = dt;
    var timers = this.host.system.timer;
    if (this.vm && !this.vm.halted) {
      for (var i = 0; i < timers.length; i++) {
        var t = timers[i];
        if (!t || t.done || !(t.secs >= 0)) continue;
        t.acc += dt;
        var guard = 0;
        while (t.acc >= t.secs && guard++ < 8) {
          t.acc -= t.secs > 0 ? t.secs : t.acc;
          this.vm.budget = 2000000;
          this.vm.call(t.fn, undefined, []);
          if (t.once) { t.done = true; break; }
          if (timers[i] !== t) break;
        }
        if (guard >= 8) t.acc = 0;
      }
    }
    this.actors.forEach(function (a) {
      a.obj.__update(dt);
      var an = a.obj.__anim;
      for (var s = 0; s < 8; s++) an.time[s] += dt * an.speed[s];
    });
    this.camera.obj.__update(dt);
    this.lights.forEach(function (l) { l.obj.__update(dt); });
  };

  // ---------------------------------------------------------------- 4×4 math (column-major)
  var M4 = {
    ident: function () { return [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1]; },
    mul: function (a, b) {
      var o = new Array(16);
      for (var c = 0; c < 4; c++) for (var r = 0; r < 4; r++) {
        o[c * 4 + r] = a[r] * b[c * 4] + a[4 + r] * b[c * 4 + 1] + a[8 + r] * b[c * 4 + 2] + a[12 + r] * b[c * 4 + 3];
      }
      return o;
    },
    perspective: function (fovy, aspect, n, f) {
      var t = 1 / Math.tan(fovy / 2);
      return [t / aspect, 0, 0, 0, 0, t, 0, 0, 0, 0, (f + n) / (n - f), -1, 0, 0, 2 * f * n / (n - f), 0];
    },
    orthographic: function (halfH, aspect, n, f) {
      var sy = 1 / halfH, sx = sy / aspect;
      return [sx, 0, 0, 0, 0, sy, 0, 0, 0, 0, 2 / (n - f), 0, 0, 0, (f + n) / (n - f), 1];
    },
    lookDir: function (eye, dir, up) {
      var fl = Math.hypot(dir[0], dir[1], dir[2]) || 1;
      var f = [dir[0] / fl, dir[1] / fl, dir[2] / fl];
      var s = [f[1] * up[2] - f[2] * up[1], f[2] * up[0] - f[0] * up[2], f[0] * up[1] - f[1] * up[0]];
      var sl = Math.hypot(s[0], s[1], s[2]) || 1; s = [s[0] / sl, s[1] / sl, s[2] / sl];
      var u = [s[1] * f[2] - s[2] * f[1], s[2] * f[0] - s[0] * f[2], s[0] * f[1] - s[1] * f[0]];
      return [s[0], u[0], -f[0], 0, s[1], u[1], -f[1], 0, s[2], u[2], -f[2], 0,
        -(s[0] * eye[0] + s[1] * eye[1] + s[2] * eye[2]), -(u[0] * eye[0] + u[1] * eye[1] + u[2] * eye[2]),
        (f[0] * eye[0] + f[1] * eye[1] + f[2] * eye[2]), 1];
    },
    trs: function (t, r, s) {
      // Euler rotation in radians, applied X then Y then Z
      var cx = Math.cos(r[0]), sx = Math.sin(r[0]), cy = Math.cos(r[1]), sy = Math.sin(r[1]), cz = Math.cos(r[2]), sz = Math.sin(r[2]);
      var m00 = cy * cz, m01 = sx * sy * cz - cx * sz, m02 = cx * sy * cz + sx * sz;
      var m10 = cy * sz, m11 = sx * sy * sz + cx * cz, m12 = cx * sy * sz - sx * cz;
      var m20 = -sy, m21 = sx * cy, m22 = cx * cy;
      return [m00 * s[0], m10 * s[0], m20 * s[0], 0, m01 * s[1], m11 * s[1], m21 * s[1], 0,
        m02 * s[2], m12 * s[2], m22 * s[2], 0, t[0], t[1], t[2], 1];
    },
    qts: function (q, t, s) {
      var x = q[0], y = q[1], z = q[2], w = q[3];
      return [(1 - 2 * (y * y + z * z)) * s[0], 2 * (x * y + z * w) * s[0], 2 * (x * z - y * w) * s[0], 0,
        2 * (x * y - z * w) * s[1], (1 - 2 * (x * x + z * z)) * s[1], 2 * (y * z + x * w) * s[1], 0,
        2 * (x * z + y * w) * s[2], 2 * (y * z - x * w) * s[2], (1 - 2 * (x * x + y * y)) * s[2], 0,
        t[0], t[1], t[2], 1];
    },
    fromRows34: function (m, o) {
      return [m[o], m[o + 4], m[o + 8], 0, m[o + 1], m[o + 5], m[o + 9], 0, m[o + 2], m[o + 6], m[o + 10], 0, m[o + 3], m[o + 7], m[o + 11], 1];
    }
  };

  // bone pose of a model for an actor's animation state
  function jointMatrices(model, bin, anim) {
    var nj = model.joints; if (!nj) return null;
    var local = new Array(nj);
    var pose = new Array(nj);
    for (var j = 0; j < nj; j++) pose[j] = model.base[j].slice();
    var tot = 0;
    var acc = null;
    (model.anims || []).forEach(function (an, slot) {
      var w = anim.weight[slot] || 0; if (w <= 0) return;
      var data = new Float32Array(bin, an.data, an.frames * nj * 10);
      var len = (an.frames - 1) / an.fps;
      var t = anim.time[slot]; t = len > 0 ? ((t % len) + len) % len : 0;
      var f = t * an.fps, f0 = Math.floor(f), f1 = Math.min(f0 + 1, an.frames - 1), u = f - f0;
      if (!acc) { acc = []; for (var k = 0; k < nj; k++) acc.push(new Array(10).fill(0)); }
      for (var jj = 0; jj < nj; jj++) {
        var a0 = (f0 * nj + jj) * 10, a1 = (f1 * nj + jj) * 10;
        var dot = 0; for (var q = 0; q < 4; q++) dot += data[a0 + q] * data[a1 + q];
        var sg = dot < 0 ? -1 : 1;
        for (var e = 0; e < 10; e++) {
          var v1 = e < 4 ? data[a1 + e] * sg : data[a1 + e];
          acc[jj][e] += w * (data[a0 + e] + (v1 - data[a0 + e]) * u);
        }
      }
      tot += w;
    });
    if (acc && tot > 0) {
      var rest = Math.max(0, 1 - tot);
      for (var j2 = 0; j2 < nj; j2++) {
        var p = acc[j2];
        for (var e2 = 0; e2 < 10; e2++) p[e2] = p[e2] + rest * pose[j2][e2];
        var wsum = tot + rest;
        for (var e3 = 0; e3 < 10; e3++) p[e3] /= wsum;
        var ql = Math.hypot(p[0], p[1], p[2], p[3]) || 1; p[0] /= ql; p[1] /= ql; p[2] /= ql; p[3] /= ql;
        pose[j2] = p;
      }
    }
    var world = new Array(nj);
    for (var j3 = 0; j3 < nj; j3++) {
      var b = pose[j3];
      local[j3] = M4.qts(b.slice(0, 4), b.slice(4, 7), b.slice(7, 10));
      var par = model.parents[j3];
      world[j3] = par >= 0 && par < j3 ? M4.mul(world[par], local[j3]) : local[j3];
    }
    var out = new Float32Array(nj * 16);
    for (var j4 = 0; j4 < nj; j4++) {
      var m = model.invbind ? M4.mul(world[j4], M4.fromRows34(model.invbind, j4 * 12)) : world[j4];
      out.set(m, j4 * 16);
    }
    return out;
  }

  root.RAF = { Runtime: Runtime, VM: VM, Vec: Vec, M4: M4, jointMatrices: jointMatrices };
  if (typeof module !== 'undefined') module.exports = root.RAF;
})(typeof window !== 'undefined' ? window : globalThis);
