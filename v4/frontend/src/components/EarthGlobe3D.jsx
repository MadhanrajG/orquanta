import { useEffect, useRef, useState } from 'react'

/**
 * Global AI infrastructure regions rendered onto the 3D Earth surface.
 * Coordinates are real geographic positions; descriptive roles reflect
 * multi-region orchestration capabilities without fabricated latency/SLA stats.
 */
const GLOBAL_NODES = [
  { id: 'us-east', label: 'US East', city: 'Northern Virginia', lat: 39.04, lon: -77.49, role: 'Core GPU & Bedrock Control' },
  { id: 'us-west', label: 'US West', city: 'Oregon / California', lat: 45.52, lon: -122.68, role: 'Training Cluster Routing' },
  { id: 'eu-west', label: 'Europe West', city: 'Dublin / London', lat: 53.35, lon: -6.26, role: 'Inference Edge Gateway' },
  { id: 'eu-central', label: 'Europe Central', city: 'Frankfurt', lat: 50.11, lon: 8.68, role: 'EU Sovereign Policy Plane' },
  { id: 'ap-south', label: 'Asia South', city: 'Mumbai / Hyderabad', lat: 19.08, lon: 72.88, role: 'Regional Compute Mesh' },
  { id: 'ap-east', label: 'Asia Pacific', city: 'Tokyo / Singapore', lat: 35.68, lon: 139.69, role: 'Distributed Inference Pool' },
]

const ARCS = [
  ['us-east', 'eu-west'],
  ['us-east', 'us-west'],
  ['eu-west', 'eu-central'],
  ['eu-central', 'ap-south'],
  ['ap-south', 'ap-east'],
  ['us-west', 'ap-east'],
]

// Lightweight simplified continental outlines in [lat, lon] degrees for Canvas fallback + coastal sharpness
const CONTINENTS_POLY = [
  // North America
  [[70,-162],[68,-135],[60,-138],[54,-130],[48,-124],[34,-120],[22,-106],[15,-92],[9,-79],[12,-72],[22,-80],[26,-80],[32,-80],[41,-71],[45,-66],[52,-56],[60,-65],[66,-80],[72,-95],[70,-130],[70,-162]],
  // South America
  [[11,-74],[10,-62],[4,-52],[-5,-35],[-16,-39],[-23,-43],[-34,-53],[-46,-66],[-54,-69],[-50,-75],[-38,-73],[-20,-70],[-5,-81],[5,-77],[11,-74]],
  // Europe
  [[36,-9],[43,-9],[44,-2],[48,-4],[51,2],[55,8],[60,5],[68,14],[71,28],[67,42],[58,50],[46,42],[41,29],[38,24],[40,16],[44,12],[42,3],[37,-4],[36,-9]],
  // Africa
  [[35,-6],[36,10],[32,15],[31,32],[22,37],[12,44],[11,51],[2,45],[-11,40],[-26,33],[-34,20],[-24,14],[-12,13],[-4,9],[5,3],[5,-8],[15,-17],[26,-14],[35,-6]],
  // Asia
  [[41,29],[45,42],[55,55],[68,65],[73,105],[70,150],[63,175],[55,160],[44,145],[36,140],[31,122],[22,114],[11,109],[3,103],[8,98],[16,96],[22,90],[15,80],[8,77],[20,72],[25,62],[28,50],[32,35],[41,29]],
  // Australia
  [[-12,130],[-14,136],[-12,142],[-20,149],[-28,153],[-37,150],[-38,141],[-33,134],[-32,116],[-22,114],[-15,124],[-12,130]],
]

const VERT_SRC = `
attribute vec2 aPos;
varying vec2 vUv;
void main() {
  vUv = aPos * 0.5 + 0.5;
  gl_Position = vec4(aPos, 0.0, 1.0);
}
`

const FRAG_SRC = `
precision highp float;
varying vec2 vUv;
uniform vec2 uRes;
uniform float uTime;
uniform float uYaw;
uniform float uPitch;

float hash(vec3 p) {
  p = fract(p * 0.3183099 + vec3(0.11, 0.17, 0.23));
  p *= 17.0;
  return fract(p.x * p.y * p.z * (p.x + p.y + p.z));
}

float noise(vec3 x) {
  vec3 i = floor(x);
  vec3 f = fract(x);
  f = f * f * (3.0 - 2.0 * f);
  return mix(
    mix(mix(hash(i + vec3(0,0,0)), hash(i + vec3(1,0,0)), f.x),
        mix(hash(i + vec3(0,1,0)), hash(i + vec3(1,1,0)), f.x), f.y),
    mix(mix(hash(i + vec3(0,0,1)), hash(i + vec3(1,0,1)), f.x),
        mix(hash(i + vec3(0,1,1)), hash(i + vec3(1,1,1)), f.x), f.y),
    f.z
  );
}

float fbm(vec3 p) {
  float v = 0.0;
  float a = 0.52;
  for (int i = 0; i < 5; i++) {
    v += a * noise(p);
    p = p * 2.06 + vec3(1.7, 9.2, 4.3);
    a *= 0.5;
  }
  return v;
}

mat3 rotY(float a) {
  float c = cos(a), s = sin(a);
  return mat3(c, 0.0, s, 0.0, 1.0, 0.0, -s, 0.0, c);
}

mat3 rotX(float a) {
  float c = cos(a), s = sin(a);
  return mat3(1.0, 0.0, 0.0, 0.0, c, -s, 0.0, s, c);
}

void main() {
  vec2 uv = (2.0 * gl_FragCoord.xy - uRes) / min(uRes.x, uRes.y);
  float rGlobe = 0.78;
  float d = length(uv);

  // Clean outer atmospheric glow fading seamlessly into white background
  if (d > rGlobe) {
    float rimDist = (d - rGlobe);
    float outerAtmo = exp(-rimDist * 16.0) * 0.45;
    vec3 glowCol = mix(vec3(0.45, 0.68, 0.98), vec3(0.545, 0.486, 0.965), 0.48);
    gl_FragColor = vec4(glowCol, outerAtmo);
    return;
  }

  float z = sqrt(max(0.0, rGlobe * rGlobe - dot(uv, uv)));
  vec3 normal = normalize(vec3(uv, z));

  // Rotate sample vector to match interactive yaw & pitch
  vec3 p = rotY(uYaw) * rotX(uPitch) * normal;

  // Procedural Earth continents + mountain relief
  float continent = fbm(p * 2.35 + vec3(0.4, -0.2, 0.8));
  float detail = fbm(p * 6.5);
  float coast = continent + detail * 0.16;
  float landMask = smoothstep(0.495, 0.525, coast);

  // Ocean depth + subtle coastal shelf
  vec3 deepOcean = vec3(0.045, 0.105, 0.235);
  vec3 shelfOcean = vec3(0.085, 0.215, 0.405);
  float shelf = smoothstep(0.42, 0.50, coast);
  vec3 oceanCol = mix(deepOcean, shelfOcean, shelf);

  // Land palette: refined slate-silver highlands + subtle emerald vegetation
  vec3 landLow = vec3(0.11, 0.34, 0.29);
  vec3 landMid = vec3(0.24, 0.33, 0.41);
  vec3 landHigh = vec3(0.75, 0.80, 0.86);
  float elev = smoothstep(0.51, 0.78, coast);
  vec3 landCol = mix(landLow, landMid, smoothstep(0.0, 0.45, elev));
  landCol = mix(landCol, landHigh, smoothstep(0.45, 0.95, elev));

  // Polar ice caps
  float lat = abs(p.y);
  float polar = smoothstep(0.80, 0.93, lat + detail * 0.06);
  landCol = mix(landCol, vec3(0.92, 0.95, 0.98), polar);

  vec3 surfaceCol = mix(oceanCol, landCol, landMask);

  // Directional sun + ambient orbital fill
  vec3 sunDir = normalize(vec3(0.68, 0.42, 0.62));
  float diff = max(dot(normal, sunDir), 0.0);
  float wrap = max(dot(normal, sunDir) * 0.55 + 0.45, 0.0);

  // Crisp ocean sun specular
  vec3 halfVec = normalize(sunDir + vec3(0.0, 0.0, 1.0));
  float spec = pow(max(dot(normal, halfVec), 0.0), 42.0) * (1.0 - landMask) * 0.32;

  // Drifting translucent cloud layer
  vec3 cloudP = rotY(uTime * 0.032) * p;
  float clouds = smoothstep(0.55, 0.82, fbm(cloudP * 3.8 + vec3(3.1, 1.4, -2.2)));

  // Subtle night-side node illumination mesh
  float nightMask = smoothstep(0.15, -0.25, dot(normal, sunDir));
  float cityNoise = smoothstep(0.74, 0.88, fbm(p * 18.0)) * landMask * nightMask;

  vec3 lit = surfaceCol * (0.28 + 0.78 * wrap) + vec3(0.95, 0.97, 1.0) * spec;
  lit = mix(lit, vec3(0.95, 0.97, 1.0), clouds * (0.24 + 0.52 * diff));
  lit += vec3(0.545, 0.486, 0.965) * cityNoise * 0.55;
  lit += vec3(0.082, 0.608, 0.396) * cityNoise * 0.35;

  // Fresnel atmospheric limb scatter (lavender-blue sky halo)
  float fresnel = pow(1.0 - max(normal.z, 0.0), 3.1);
  vec3 atmoColor = mix(vec3(0.45, 0.68, 0.98), vec3(0.545, 0.486, 0.965), 0.45);
  lit += atmoColor * fresnel * (0.65 + 0.35 * diff);

  // Crisp sub-pixel horizon edge antialias
  float edgeAlpha = smoothstep(rGlobe, rGlobe - 0.008, d);
  gl_FragColor = vec4(lit, edgeAlpha);
}
`

function degToVec(latDeg, lonDeg) {
  const lat = (latDeg * Math.PI) / 180
  const lon = (lonDeg * Math.PI) / 180
  return [
    Math.cos(lat) * Math.sin(lon),
    Math.sin(lat),
    Math.cos(lat) * Math.cos(lon),
  ]
}

function rotateVec(v, yaw, pitch) {
  // Inverse of shader's rotY(yaw)*rotX(pitch): match exact screen alignment
  // Screen P -> World p = rotY(yaw) * rotX(pitch) * P
  // So World p -> Screen P = rotX(-pitch) * rotY(-yaw) * p
  const cy = Math.cos(-yaw), sy = Math.sin(-yaw)
  const x1 = cy * v[0] + sy * v[2]
  const y1 = v[1]
  const z1 = -sy * v[0] + cy * v[2]

  const cp = Math.cos(-pitch), sp = Math.sin(-pitch)
  const x2 = x1
  const y2 = cp * y1 - sp * z1
  const z2 = sp * y1 + cp * z1
  return [x2, y2, z2]
}

export default function EarthGlobe3D({ size = 480, interactive = true }) {
  const glCanvasRef = useRef(null)
  const overlayCanvasRef = useRef(null)
  const containerRef = useRef(null)
  const stateRef = useRef({
    yaw: -0.65,
    pitch: 0.32,
    targetYaw: -0.65,
    targetPitch: 0.32,
    dragging: false,
    lastX: 0,
    lastY: 0,
    visible: true,
    webglReady: false,
    reducedMotion: false,
  })
  const [activeNode, setActiveNode] = useState(GLOBAL_NODES[0])
  const [fallbackMode, setFallbackMode] = useState(false)

  useEffect(() => {
    const mq = typeof window !== 'undefined' && window.matchMedia
      ? window.matchMedia('(prefers-reduced-motion: reduce)')
      : null
    stateRef.current.reducedMotion = Boolean(mq?.matches)
    const onMq = (e) => { stateRef.current.reducedMotion = e.matches }
    mq?.addEventListener?.('change', onMq)

    const container = containerRef.current
    let observer = null
    if (container && typeof IntersectionObserver !== 'undefined') {
      observer = new IntersectionObserver(
        (entries) => {
          stateRef.current.visible = entries.some((entry) => entry.isIntersecting)
        },
        { threshold: 0.05 }
      )
      observer.observe(container)
    }

    const glCanvas = glCanvasRef.current
    const ovCanvas = overlayCanvasRef.current
    if (!glCanvas || !ovCanvas) return () => { mq?.removeEventListener?.('change', onMq); observer?.disconnect() }

    let gl = null
    let prog = null
    let uRes = null
    let uTime = null
    let uYaw = null
    let uPitch = null

    try {
      gl = glCanvas.getContext('webgl', { alpha: true, antialias: true, powerPreference: 'high-performance' })
      if (gl) {
        const compile = (type, src) => {
          const s = gl.createShader(type)
          gl.shaderSource(s, src)
          gl.compileShader(s)
          if (!gl.getShaderParameter(s, gl.COMPILE_STATUS)) return null
          return s
        }
        const vs = compile(gl.VERTEX_SHADER, VERT_SRC)
        const fs = compile(gl.FRAGMENT_SHADER, FRAG_SRC)
        if (vs && fs) {
          prog = gl.createProgram()
          gl.attachShader(prog, vs)
          gl.attachShader(prog, fs)
          gl.linkProgram(prog)
          if (gl.getProgramParameter(prog, gl.LINK_STATUS)) {
            gl.useProgram(prog)
            const buf = gl.createBuffer()
            gl.bindBuffer(gl.ARRAY_BUFFER, buf)
            gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1,-1, 1,-1, -1,1, -1,1, 1,-1, 1,1]), gl.STATIC_DRAW)
            const loc = gl.getAttribLocation(prog, 'aPos')
            gl.enableVertexAttribArray(loc)
            gl.vertexAttribPointer(loc, 2, gl.FLOAT, false, 0, 0)
            uRes = gl.getUniformLocation(prog, 'uRes')
            uTime = gl.getUniformLocation(prog, 'uTime')
            uYaw = gl.getUniformLocation(prog, 'uYaw')
            uPitch = gl.getUniformLocation(prog, 'uPitch')
            gl.enable(gl.BLEND)
            gl.blendFunc(gl.SRC_ALPHA, gl.ONE_MINUS_SRC_ALPHA)
            stateRef.current.webglReady = true
          }
        }
      }
    } catch {
      stateRef.current.webglReady = false
    }

    if (!stateRef.current.webglReady) {
      setFallbackMode(true)
    }

    const resize = () => {
      const rect = container?.getBoundingClientRect()
      const cssW = Math.max(240, Math.round(rect?.width || size))
      const cssH = Math.max(240, Math.round(rect?.height || size))
      const isNarrow = cssW < 380
      const dpr = Math.min(window.devicePixelRatio || 1, isNarrow ? 1.5 : 2)
      glCanvas.width = Math.round(cssW * dpr)
      glCanvas.height = Math.round(cssH * dpr)
      ovCanvas.width = Math.round(cssW * dpr)
      ovCanvas.height = Math.round(cssH * dpr)
      if (gl && stateRef.current.webglReady) {
        gl.viewport(0, 0, glCanvas.width, glCanvas.height)
      }
    }
    resize()
    window.addEventListener('resize', resize)

    const nodeVecs = Object.fromEntries(
      GLOBAL_NODES.map((n) => [n.id, { ...n, vec: degToVec(n.lat, n.lon) }])
    )

    let rafId = 0
    const startMs = performance.now()

    const drawOverlay = (tSec) => {
      const ctx = ovCanvas.getContext('2d')
      if (!ctx) return
      const w = ovCanvas.width
      const h = ovCanvas.height
      const cx = w / 2
      const cy = h / 2
      const rGlobe = Math.min(w, h) * 0.39 // matches shader 0.78 / 2 = 0.39
      const { yaw, pitch, webglReady } = stateRef.current

      ctx.clearRect(0, 0, w, h)

      // 2D Canvas Globe fallback if WebGL is disabled/unavailable
      if (!webglReady) {
        ctx.save()
        const grad = ctx.createRadialGradient(cx - rGlobe * 0.25, cy - rGlobe * 0.25, rGlobe * 0.1, cx, cy, rGlobe)
        grad.addColorStop(0, '#1D3E6E')
        grad.addColorStop(0.65, '#0F2347')
        grad.addColorStop(1, '#081226')
        ctx.beginPath()
        ctx.arc(cx, cy, rGlobe, 0, Math.PI * 2)
        ctx.fillStyle = grad
        ctx.fill()

        ctx.clip()
        // Subtle graticule & simplified landmasses
        ctx.fillStyle = 'rgba(185, 193, 203, 0.24)'
        ctx.strokeStyle = 'rgba(139, 124, 246, 0.22)'
        ctx.lineWidth = Math.max(1, w * 0.002)
        for (const poly of CONTINENTS_POLY) {
          ctx.beginPath()
          let started = false
          for (const [lat, lon] of poly) {
            const p = rotateVec(degToVec(lat, lon), yaw, pitch)
            const sx = cx + p[0] * rGlobe
            const sy = cy - p[1] * rGlobe
            if (p[2] > -0.15) {
              if (!started) { ctx.moveTo(sx, sy); started = true }
              else ctx.lineTo(sx, sy)
            }
          }
          ctx.closePath()
          ctx.fill()
          ctx.stroke()
        }
        ctx.restore()
      }

      // Outer faint orbital track ring
      ctx.save()
      ctx.beginPath()
      ctx.ellipse(cx, cy, rGlobe * 1.13, rGlobe * 1.07, -0.18, 0, Math.PI * 2)
      ctx.strokeStyle = 'rgba(139, 124, 246, 0.24)'
      ctx.lineWidth = Math.max(1, w * 0.002)
      ctx.setLineDash([w * 0.008, w * 0.012])
      ctx.stroke()
      ctx.setLineDash([])
      ctx.restore()

      // Geodesic compute arcs between regions
      for (let i = 0; i < ARCS.length; i++) {
        const [aId, bId] = ARCS[i]
        const va = nodeVecs[aId].vec
        const vb = nodeVecs[bId].vec

        const pts = []
        let frontCount = 0
        const steps = 28
        for (let s = 0; s <= steps; s++) {
          const u = s / steps
          const mixV = [
            va[0] * (1 - u) + vb[0] * u,
            va[1] * (1 - u) + vb[1] * u,
            va[2] * (1 - u) + vb[2] * u,
          ]
          const len = Math.hypot(mixV[0], mixV[1], mixV[2]) || 1
          const lift = 1 + Math.sin(Math.PI * u) * 0.14
          const worldP = [(mixV[0] / len) * lift, (mixV[1] / len) * lift, (mixV[2] / len) * lift]
          const rp = rotateVec(worldP, yaw, pitch)
          if (rp[2] > 0) frontCount++
          pts.push([cx + rp[0] * rGlobe, cy - rp[1] * rGlobe, rp[2]])
        }

        if (frontCount < 6) continue

        ctx.beginPath()
        let drawing = false
        for (const [px, py, pz] of pts) {
          if (pz > -0.05) {
            if (!drawing) { ctx.moveTo(px, py); drawing = true }
            else ctx.lineTo(px, py)
          } else {
            drawing = false
          }
        }
        ctx.strokeStyle = i % 2 === 0 ? 'rgba(139, 124, 246, 0.62)' : 'rgba(21, 155, 101, 0.58)'
        ctx.lineWidth = Math.max(1.2, w * 0.0032)
        ctx.stroke()

        // Animated orbital packet moving along the arc
        if (!stateRef.current.reducedMotion) {
          const safeT = Math.max(0, tSec)
          const phase = (safeT * 0.28 + i * 0.19) % 1
          const idx = Math.max(0, Math.min(steps, Math.floor(phase * steps)))
          const pt = pts[idx]
          if (pt && pt[2] > 0.05) {
            const [px, py] = pt
            ctx.beginPath()
            ctx.arc(px, py, Math.max(2.5, w * 0.006), 0, Math.PI * 2)
            ctx.fillStyle = i % 2 === 0 ? '#A799FF' : '#34D399'
            ctx.fill()
          }
        }
      }

      // Render visible regional infrastructure nodes
      for (const n of Object.values(nodeVecs)) {
        const rp = rotateVec(n.vec, yaw, pitch)
        if (rp[2] <= 0.04) continue
        const sx = cx + rp[0] * rGlobe
        const sy = cy - rp[1] * rGlobe
        const alpha = Math.min(1, rp[2] * 1.4)

        // Outer beacon pulse
        const pulse = stateRef.current.reducedMotion ? 1 : (0.75 + 0.35 * Math.sin(tSec * 2.6 + n.lat))
        ctx.beginPath()
        ctx.arc(sx, sy, Math.max(6, w * 0.015) * pulse, 0, Math.PI * 2)
        ctx.fillStyle = `rgba(21, 155, 101, ${(0.22 * alpha).toFixed(3)})`
        ctx.fill()

        // Crisp core dot
        ctx.beginPath()
        ctx.arc(sx, sy, Math.max(3.2, w * 0.008), 0, Math.PI * 2)
        ctx.fillStyle = `rgba(21, 155, 101, ${alpha.toFixed(3)})`
        ctx.fill()
        ctx.lineWidth = Math.max(1.5, w * 0.003)
        ctx.strokeStyle = `rgba(255, 255, 255, ${(0.95 * alpha).toFixed(3)})`
        ctx.stroke()
      }
    }

    const renderFrame = (now) => {
      const st = stateRef.current
      if (!st.visible || document.hidden) {
        if (!st.reducedMotion) rafId = requestAnimationFrame(renderFrame)
        return
      }

      const tSec = Math.max(0, (now - startMs) * 0.001)
      if (!st.dragging && !st.reducedMotion) {
        st.targetYaw += 0.0022
      }
      st.yaw += (st.targetYaw - st.yaw) * 0.08
      st.pitch += (st.targetPitch - st.pitch) * 0.08

      if (gl && st.webglReady) {
        gl.clearColor(0, 0, 0, 0)
        gl.clear(gl.COLOR_BUFFER_BIT)
        gl.uniform2f(uRes, glCanvas.width, glCanvas.height)
        gl.uniform1f(uTime, st.reducedMotion ? 0 : tSec)
        gl.uniform1f(uYaw, st.yaw)
        gl.uniform1f(uPitch, st.pitch)
        gl.drawArrays(gl.TRIANGLES, 0, 6)
      }

      drawOverlay(tSec)

      if (!st.reducedMotion) {
        rafId = requestAnimationFrame(renderFrame)
      }
    }

    rafId = requestAnimationFrame(renderFrame)

    const onVis = () => {
      if (!document.hidden && !stateRef.current.reducedMotion) {
        cancelAnimationFrame(rafId)
        rafId = requestAnimationFrame(renderFrame)
      }
    }
    document.addEventListener('visibilitychange', onVis)

    return () => {
      cancelAnimationFrame(rafId)
      window.removeEventListener('resize', resize)
      document.removeEventListener('visibilitychange', onVis)
      mq?.removeEventListener?.('change', onMq)
      observer?.disconnect()
    }
  }, [size])

  const handlePointerDown = (e) => {
    if (!interactive) return
    stateRef.current.dragging = true
    stateRef.current.lastX = e.clientX
    stateRef.current.lastY = e.clientY
    e.currentTarget.setPointerCapture?.(e.pointerId)
  }

  const handlePointerMove = (e) => {
    if (!interactive || !stateRef.current.dragging) return
    const dx = e.clientX - stateRef.current.lastX
    const dy = e.clientY - stateRef.current.lastY
    stateRef.current.lastX = e.clientX
    stateRef.current.lastY = e.clientY
    stateRef.current.targetYaw -= dx * 0.0065
    stateRef.current.targetPitch = Math.max(-0.7, Math.min(0.7, stateRef.current.targetPitch + dy * 0.005))
  }

  const handlePointerUp = () => {
    stateRef.current.dragging = false
  }

  const focusNode = (node) => {
    setActiveNode(node)
    const lonRad = (node.lon * Math.PI) / 180
    const latRad = (node.lat * Math.PI) / 180
    stateRef.current.targetYaw = lonRad
    stateRef.current.targetPitch = Math.max(-0.6, Math.min(0.6, -latRad * 0.75))
  }

  return (
    <div
      ref={containerRef}
      role="img"
      aria-label="Interactive 3D Earth visualization illustrating OrQuanta multi-region AI infrastructure routing"
      style={{
        position: 'relative',
        width: '100%',
        maxWidth: size,
        aspectRatio: '1 / 1',
        margin: '0 auto',
        userSelect: 'none',
        touchAction: 'pan-y',
      }}
    >
      {/* Subtle orbital ambient ring backdrop matching white-first palette */}
      <div
        aria-hidden="true"
        style={{
          position: 'absolute',
          inset: '8%',
          borderRadius: '50%',
          background: 'radial-gradient(circle, rgba(139,124,246,0.14) 0%, rgba(21,155,101,0.06) 55%, transparent 74%)',
          filter: 'blur(20px)',
          pointerEvents: 'none',
        }}
      />

      <canvas
        ref={glCanvasRef}
        aria-hidden="true"
        style={{
          position: 'absolute',
          inset: 0,
          width: '100%',
          height: '100%',
          display: 'block',
          pointerEvents: 'none',
        }}
      />

      <canvas
        ref={overlayCanvasRef}
        onPointerDown={handlePointerDown}
        onPointerMove={handlePointerMove}
        onPointerUp={handlePointerUp}
        onPointerCancel={handlePointerUp}
        style={{
          position: 'relative',
          width: '100%',
          height: '100%',
          display: 'block',
          cursor: interactive ? 'grab' : 'default',
        }}
      />

      {/* Interactive Region Selector Pills */}
      <div
        style={{
          position: 'absolute',
          left: 12,
          right: 12,
          bottom: 10,
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'space-between',
          gap: 10,
          padding: '10px 14px',
          borderRadius: 12,
          background: 'rgba(255, 255, 255, 0.92)',
          backdropFilter: 'blur(10px)',
          border: '1px solid #E4E7EC',
          boxShadow: '0 8px 24px rgba(21, 25, 34, 0.08)',
        }}
      >
        <div style={{ minWidth: 0 }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: 6, fontSize: 12, fontWeight: 700, color: '#151922' }}>
            <span style={{ width: 7, height: 7, borderRadius: '50%', background: '#159B65', flexShrink: 0 }} />
            <span style={{ whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>
              {activeNode.label} · {activeNode.city}
            </span>
          </div>
          <div style={{ fontSize: 11, color: '#657080', whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>
            {activeNode.role}{fallbackMode ? ' · Canvas mode' : ''}
          </div>
        </div>
        <div style={{ display: 'flex', gap: 4, flexShrink: 0 }}>
          {GLOBAL_NODES.slice(0, 4).map((n) => {
            const selected = activeNode.id === n.id
            return (
              <button
                key={n.id}
                type="button"
                onClick={() => focusNode(n)}
                aria-label={`Focus globe on ${n.label}`}
                aria-pressed={selected}
                style={{
                  padding: '4px 8px',
                  borderRadius: 6,
                  fontSize: 10.5,
                  fontWeight: 600,
                  border: selected ? '1px solid #8B7CF6' : '1px solid #E4E7EC',
                  background: selected ? '#F1EDFF' : '#FFFFFF',
                  color: selected ? '#5B4AD1' : '#657080',
                  cursor: 'pointer',
                  transition: 'all 0.15s ease',
                }}
              >
                {n.id.toUpperCase().replace('-', ' ')}
              </button>
            )
          })}
        </div>
      </div>
    </div>
  )
}
