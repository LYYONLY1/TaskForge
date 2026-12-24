import { useEffect, useRef } from 'react'
import { PerspectiveCamera } from 'three/src/cameras/PerspectiveCamera.js'
import { Vector3 } from 'three/src/math/Vector3.js'
import { Matrix4 } from 'three/src/math/Matrix4.js'

// A projected 3D ribbon. Draw its longitudinal paths in canvas to retain
// hairlines on displays with fractional pixel ratios, even without WebGL.
export default function Field({ moving }) {
  const ref = useRef(null)
  useEffect(() => {
    const el = ref.current,
      ctx = el.getContext('2d')
    if (!ctx) return
    const camera = new PerspectiveCamera(48, 1, 0.1, 50),
      point = new Vector3(),
      matrix = new Matrix4()
    let width,
      height,
      ratio,
      frame,
      visible = true,
      prev = 0,
      t = 0
    const { exp, sin, cos } = Math,
      hill = (x, c, r) => exp(-((x - c) ** 2) / (r * r))
    let seed = 791
    const rand = () => (seed = (seed * 16807) % 2147483647) / 2147483647
    const flecks = Array.from({ length: 1250 }, () => [rand(), rand(), rand(), rand()])
    function draw() {
      const w = width,
        h = height
      if (!w || !h) return
      ctx.setTransform(ratio, 0, 0, ratio, 0, 0)
      ctx.clearRect(0, 0, w, h)
      const aspect = w / h
      camera.aspect = aspect
      camera.position.set(sin(t * 0.16) * 0.12, 0.025 * cos(t * 0.35), 3.6)
      camera.lookAt(0, 0, 0)
      camera.updateProjectionMatrix()
      camera.updateMatrixWorld()
      matrix.multiplyMatrices(camera.projectionMatrix, camera.matrixWorldInverse)
      const project = (x, y, z) => {
        const height = (3.6 - z) * 0.89046
        point.set((x - 0.5) * aspect * height, (0.5 - y) * height, z).applyMatrix4(matrix)
        point.x = ((point.x + 1) * w) / 2
        point.y = ((1 - point.y) * h) / 2
        return point
      }
      ctx.globalCompositeOperation = 'lighter'
      for (const [x, y, z, a] of flecks) {
        const p = project(
          x + 0.005 * sin(z * 29 + t * 0.4),
          y + 0.03 * sin(z * 19 + t * (a + 0.12)),
          z * 1.6 - 0.8,
        )
        ctx.fillStyle = 'rgba(255,131,78,' + (a * a * 0.55 + 0.03) + ')'
        const r = 0.28 + z * z * 1.15
        ctx.fillRect(p.x, p.y, r, r)
      }
      const gradient = (colors) => {
        const g = ctx.createLinearGradient(0, 0, w, 0)
        colors.forEach(([s, c]) => g.addColorStop(s, c))
        return g
      }
      const fire = gradient([
        [0, '#370f0a'],
        [0.22, '#ad3311'],
        [0.34, '#ff7742'],
        [0.48, '#c1390d'],
        [0.59, '#ff5614'],
        [0.67, '#ff9760'],
        [0.81, '#ef4610'],
        [0.96, '#fc7840'],
        [1, '#ff8349'],
      ])
      const silk = gradient([
        [0, '#3e1917'],
        [0.25, '#ca4a28'],
        [0.48, '#ff4d14'],
        [0.61, '#eb2909'],
        [0.72, '#ff7046'],
        [0.84, '#ff905b'],
        [1, '#790c08'],
      ])
      const violet = gradient([
        [0, '#241931'],
        [0.29, '#7969bb'],
        [0.56, '#7a3849'],
        [0.73, '#614475'],
        [1, '#aa3655'],
      ])
      const segments = Math.min(430, Math.max(216, Math.ceil(w / 2.6)))
      function line(b, d) {
        const c = d - 0.5
        const z = 1.1 * c + 0.25 * b
        ctx.beginPath()
        const path = new Path2D()
        for (let i = 0; i <= segments; i++) {
          const x = (i / segments) * 1.08 - 0.04 + 0.024 * sin(6 * d + (5 * i) / segments + 0.2 * t)
          const shift = 0.022 * sin(t * 0.33 + 3 * d) + 0.015 * sin(8 * x - t * 0.47)
          const u = x + shift
          let y
          if (b === 0) {
            y =
              0.88 -
              0.52 * hill(u, 0.38 + 0.1 * c, 0.18) -
              0.47 * hill(u, 0.93 + 0.14 * c, 0.17) +
              0.19 * c +
              0.047 * sin(16 * x + 5 * d + 0.27 * t)
          } else if (b === 1) {
            y =
              0.91 -
              0.31 * hill(u, 0.29 + 0.07 * c, 0.137) -
              (0.72 - 0.35 * d) * hill(u, 0.605 + 0.235 * d, 0.134 + 0.052 * d) -
              0.22 * hill(u, 1.04 + 0.12 * c, 0.104) +
              0.063 * sin(15 * u + 4.6 * d + t * 0.18) +
              0.05 * c
          } else {
            y =
              0.925 -
              0.28 * hill(u, 0.34 - 0.12 * c, 0.154) -
              (0.56 - 0.25 * c) * hill(u, 0.92 + 0.24 * c, 0.146) +
              0.155 * c +
              0.088 * sin(13 * u + 3.15 * d - t * 0.32)
          }
          const p = project(x, y, z + 0.32 * sin(x * 9 + c * 2 + t * 0.13))
          if (i === 0) ctx.moveTo(p.x, p.y)
          else ctx.lineTo(p.x, p.y)
          if (i % 2 === 0) {
            const r = (b === 1 ? 1.25 : 0.93) + 0.4 * sin(i * 37 + d * 6)
            path.rect(p.x - r * 0.5, p.y - r * 0.5, r, r)
          }
        }
        const col = b === 1 ? fire : b === 2 ? silk : violet
        ctx.strokeStyle = col
        ctx.lineWidth = b === 1 ? 0.78 : 0.6
        ctx.globalAlpha =
          (b === 1 ? 0.27 : b === 2 ? 0.235 : 0.11) *
          (0.4 + 0.6 * (1 - d)) *
          (0.79 + 0.21 * cos(d * 38))
        ctx.stroke()
        ctx.fillStyle = col
        ctx.globalAlpha = b === 1 ? 0.74 : b === 2 ? 0.48 : 0.15
        ctx.fill(path)
      }
      for (let i = 0; i < 42; i++) line(0, i / 42)
      for (let i = 0; i < 75; i++) line(1, i / 75)
      for (let i = 0; i < 53; i++) line(2, i / 53)
      ctx.globalAlpha = 1
      ctx.globalCompositeOperation = 'source-over'
    }
    function tick(now) {
      if (!moving || !visible || document.hidden) return
      if (now - prev >= 60) {
        t += Math.min(85, now - prev) * 0.001
        prev = now
        draw()
      }
      frame = requestAnimationFrame(tick)
    }
    function sync() {
      cancelAnimationFrame(frame)
      if (moving && visible && !document.hidden) frame = requestAnimationFrame(tick)
    }
    const ro = new ResizeObserver(() => {
      ratio = Math.min(2, Math.max(1.35, window.devicePixelRatio))
      width = el.clientWidth
      height = el.clientHeight
      el.width = Math.round(width * ratio)
      el.height = Math.round(height * ratio)
      draw()
    })
    const io = new IntersectionObserver(([entry]) => {
      visible = entry.isIntersecting
      sync()
    })
    ro.observe(el)
    io.observe(el)
    document.addEventListener('visibilitychange', sync)
    return () => {
      ro.disconnect()
      io.disconnect()
      cancelAnimationFrame(frame)
      document.removeEventListener('visibilitychange', sync)
    }
  }, [moving])
  return (
    <div className="atmosphere" aria-hidden="true">
      <canvas ref={ref} />
    </div>
  )
}
