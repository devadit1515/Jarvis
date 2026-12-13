// Ghost cursor: a glowing triangle that flies along the engine's cursor_path.
//
// Every overlay runs the same simulation from the same main-process timestamp
// and draws only the part that falls inside its own display, so a flight that
// crosses monitors looks continuous. Animation constants follow Clicky's
// overlay: 16 px triangle, resting tilt -35 deg, nose along the direction of
// travel, 1.0 -> 1.3 -> 1.0 scale pulse over the flight, glow that grows with
// scale, and a resting offset of (+8, +12) from the hotspot.

import type { DipPoint, DipRect } from '../../shared/ipc'

type Pt = [number, number, number]

const TRIANGLE_SIZE = 16
const NOSE_STRETCH = 1.3
const REST_ROTATION = -35
const HOTSPOT_OFFSET = { x: 8, y: 12 }
const FLIGHT_SCALE = 0.3
const IDLE_FADE_AFTER_MS = 3000
const FADE_OUT_MS = 700
const FADE_IN_MS = 140
const ABORT_FADE_MS = 450
const RIPPLE_MS = 560
const DRAW_MARGIN = 80

interface Ripple {
  x: number
  y: number
  start: number
  strong: boolean
}

export class GhostCursor {
  private ctx: CanvasRenderingContext2D
  private dpr = 1
  private origin: DipRect = { x: 0, y: 0, width: 0, height: 0 }

  private points: Pt[] | null = null
  private startedAt = 0
  private duration = 0
  private seg = 0

  private pos: DipPoint | null = null
  private rotation = REST_ROTATION
  private scale = 1
  private opacity = 0
  private lastActivity = 0
  private abortAt = 0
  private hold = false
  private ripples: Ripple[] = []
  private raf = 0
  private lastFrame = 0

  /** Called each frame with the cursor's centre in local DIP and its opacity (null when hidden on this display). */
  onFrame: (center: DipPoint | null, opacity: number, flying: boolean) => void = () => undefined

  constructor(private readonly canvas: HTMLCanvasElement) {
    const ctx = canvas.getContext('2d')
    if (!ctx) throw new Error('2d canvas unavailable')
    this.ctx = ctx
    window.addEventListener('resize', () => this.resize())
    this.resize()
  }

  setBounds(bounds: DipRect): void {
    this.origin = bounds
    this.resize()
  }

  /** Global DIP position the cursor rests at (for anchoring cards). */
  get position(): DipPoint | null {
    return this.pos
  }

  get visible(): boolean {
    return this.opacity > 0.01
  }

  restoreAt(p: DipPoint | null): void {
    // After a reload we know where the cursor last was, but keep it hidden until new activity.
    if (p) this.pos = { ...p }
  }

  fly(startedAt: number, duration: number, points: Pt[]): void {
    const now = Date.now()
    this.abortAt = 0
    this.lastActivity = now
    if (points.length === 1 || duration <= 0) {
      // Fast mode: teleport and flash a ripple at the target.
      const [, x, y] = points[points.length - 1]
      this.points = null
      this.pos = { x, y }
      this.ripples.push({ x, y, start: now, strong: false })
    } else {
      this.points = points
      this.startedAt = startedAt
      this.duration = duration
      this.seg = 0
      if (!this.pos || this.opacity < 0.05) {
        this.pos = { x: points[0][1], y: points[0][2] }
        this.rotation = REST_ROTATION
      }
    }
    this.kick()
  }

  click(x: number, y: number, count: number): void {
    const now = Date.now()
    this.lastActivity = now
    this.abortAt = 0
    if (!this.points) this.pos = { x, y }
    for (let i = 0; i < Math.max(1, Math.min(count, 3)); i++) this.ripples.push({ x, y, start: now + i * 130, strong: true })
    this.kick()
  }

  abort(): void {
    if (this.points) {
      this.pos = this.sample((Date.now() - this.startedAt) / 1000)
      this.points = null
    }
    this.abortAt = Date.now()
    this.kick()
  }

  /** While held (a card is open beside it), the cursor does not fade out. */
  setHold(on: boolean): void {
    this.hold = on
    if (on) this.touch()
    else this.lastActivity = Date.now()
    this.kick()
  }

  /** Keep the cursor visible (e.g. while its label is still typing). */
  touch(): void {
    if (!this.pos) return
    this.lastActivity = Date.now()
    this.abortAt = 0
    this.kick()
  }

  private resize(): void {
    this.dpr = window.devicePixelRatio || 1
    const w = window.innerWidth
    const h = window.innerHeight
    this.canvas.width = Math.round(w * this.dpr)
    this.canvas.height = Math.round(h * this.dpr)
    this.canvas.style.width = `${w}px`
    this.canvas.style.height = `${h}px`
    this.kick()
  }

  private kick(): void {
    if (this.raf) return
    this.lastFrame = performance.now()
    this.raf = requestAnimationFrame((t) => this.frame(t))
  }

  private frame(t: number): void {
    this.raf = 0
    const dt = Math.min(0.05, (t - this.lastFrame) / 1000)
    this.lastFrame = t
    const now = Date.now()
    let flying = false

    // ---------------------------------------------------------- position / pose
    if (this.points) {
      const e = (now - this.startedAt) / 1000
      if (e >= this.duration) {
        const last = this.points[this.points.length - 1]
        this.pos = { x: last[1], y: last[2] }
        this.points = null
        this.lastActivity = now
      } else {
        flying = true
        const e0 = Math.max(0, e)
        this.pos = this.sample(e0)
        const ahead = this.sample(Math.min(this.duration, e0 + 0.03))
        const behind = this.sample(Math.max(0, e0 - 0.03))
        const dx = ahead.x - behind.x
        const dy = ahead.y - behind.y
        if (Math.hypot(dx, dy) > 0.75) {
          // +90 because the triangle's nose points up at 0 deg.
          this.rotation = approachAngle(this.rotation, (Math.atan2(dy, dx) * 180) / Math.PI + 90, dt * 22)
        }
        this.scale = 1 + Math.sin(Math.PI * clamp01(e0 / this.duration)) * FLIGHT_SCALE
        this.lastActivity = now
      }
    }
    if (!flying) {
      this.rotation = approachAngle(this.rotation, REST_ROTATION, dt * 10)
      this.scale += (1 - this.scale) * Math.min(1, dt * 12)
    }

    // ---------------------------------------------------------- opacity
    let target: number
    if (this.abortAt) target = 1 - clamp01((now - this.abortAt) / ABORT_FADE_MS)
    else if (this.hold || now - this.lastActivity < IDLE_FADE_AFTER_MS) target = 1
    else target = 1 - clamp01((now - this.lastActivity - IDLE_FADE_AFTER_MS) / FADE_OUT_MS)
    if (target > this.opacity) this.opacity = Math.min(target, this.opacity + dt * (1000 / FADE_IN_MS))
    else this.opacity = target

    // ---------------------------------------------------------- draw
    const ctx = this.ctx
    ctx.setTransform(1, 0, 0, 1, 0, 0)
    ctx.clearRect(0, 0, this.canvas.width, this.canvas.height)
    ctx.setTransform(this.dpr, 0, 0, this.dpr, 0, 0)

    this.ripples = this.ripples.filter((r) => now - r.start < RIPPLE_MS)
    for (const r of this.ripples) this.drawRipple(r, now)

    let center: DipPoint | null = null
    if (this.pos && this.opacity > 0.01) {
      const cx = this.pos.x - this.origin.x + HOTSPOT_OFFSET.x
      const cy = this.pos.y - this.origin.y + HOTSPOT_OFFSET.y
      if (cx > -DRAW_MARGIN && cy > -DRAW_MARGIN && cx < this.origin.width + DRAW_MARGIN && cy < this.origin.height + DRAW_MARGIN) {
        this.drawTriangle(cx, cy)
        center = { x: cx, y: cy }
      }
    }
    this.onFrame(center, this.opacity, flying)

    const busy = flying || this.opacity > 0.01 || this.ripples.length > 0 || Math.abs(this.rotation - REST_ROTATION) > 0.5
    if (busy) this.kick()
  }

  private sample(e: number): DipPoint {
    const pts = this.points!
    if (e <= pts[0][0]) return { x: pts[0][1], y: pts[0][2] }
    const last = pts[pts.length - 1]
    if (e >= last[0]) return { x: last[1], y: last[2] }
    // Points arrive in time order; walk from the last segment used.
    let i = this.seg
    if (pts[i][0] > e) i = 0
    while (i < pts.length - 2 && pts[i + 1][0] <= e) i++
    this.seg = i
    const [t0, x0, y0] = pts[i]
    const [t1, x1, y1] = pts[i + 1]
    const u = t1 > t0 ? (e - t0) / (t1 - t0) : 1
    return { x: x0 + (x1 - x0) * u, y: y0 + (y1 - y0) * u }
  }

  private drawTriangle(cx: number, cy: number): void {
    const ctx = this.ctx
    const size = TRIANGLE_SIZE
    const h = (size * Math.sqrt(3)) / 2
    // Slightly longer nose than Clicky's equilateral triangle, so the heading
    // stays readable mid-flight.
    const nose = (h / 1.5) * NOSE_STRETCH
    const half = (size / 2) * 0.88
    const glow = 8 + (this.scale - 1) * 20
    ctx.save()
    ctx.translate(cx, cy)
    ctx.rotate((this.rotation * Math.PI) / 180)
    ctx.scale(this.scale, this.scale)
    ctx.globalAlpha = this.opacity
    ctx.beginPath()
    ctx.moveTo(0, -nose)
    ctx.lineTo(-half, h / 3)
    ctx.lineTo(half, h / 3)
    ctx.closePath()
    ctx.lineJoin = 'round'

    // Outer bloom (twice, for a soft wide halo), a dark rim that keeps the
    // shape legible on white pages, then the gradient body and a bright edge.
    ctx.shadowColor = 'rgba(40, 170, 255, 0.95)'
    ctx.shadowBlur = glow * 2.6 * this.dpr
    ctx.fillStyle = 'rgba(56, 182, 255, 1)'
    ctx.fill()
    ctx.fill()
    ctx.shadowBlur = 0
    ctx.lineWidth = 2
    ctx.strokeStyle = 'rgba(6, 40, 92, 0.55)'
    ctx.stroke()
    ctx.shadowColor = 'rgba(120, 214, 255, 0.95)'
    ctx.shadowBlur = glow * this.dpr
    const grad = ctx.createLinearGradient(0, -nose, 0, h / 3)
    grad.addColorStop(0, '#c4f0ff')
    grad.addColorStop(0.5, '#4cc2ff')
    grad.addColorStop(1, '#2186ff')
    ctx.fillStyle = grad
    ctx.fill()
    ctx.shadowBlur = 0
    ctx.lineWidth = 0.75
    ctx.strokeStyle = 'rgba(235, 250, 255, 0.9)'
    ctx.stroke()
    ctx.restore()
  }

  private drawRipple(r: Ripple, now: number): void {
    const age = now - r.start
    if (age < 0) return
    const u = age / RIPPLE_MS
    const ease = 1 - Math.pow(1 - u, 3)
    const x = r.x - this.origin.x
    const y = r.y - this.origin.y
    if (x < -60 || y < -60 || x > this.origin.width + 60 || y > this.origin.height + 60) return
    const ctx = this.ctx
    ctx.save()
    ctx.globalAlpha = (1 - u) * (r.strong ? 0.95 : 0.7)
    ctx.shadowColor = 'rgba(76, 194, 255, 0.9)'
    ctx.shadowBlur = 10 * this.dpr
    ctx.strokeStyle = '#7fd6ff'
    ctx.lineWidth = r.strong ? 2.25 : 1.75
    ctx.beginPath()
    ctx.arc(x, y, 5 + ease * (r.strong ? 26 : 34), 0, Math.PI * 2)
    ctx.stroke()
    if (r.strong && u < 0.35) {
      ctx.globalAlpha = (1 - u / 0.35) * 0.9
      ctx.fillStyle = '#c9f0ff'
      ctx.beginPath()
      ctx.arc(x, y, 3.5, 0, Math.PI * 2)
      ctx.fill()
    }
    ctx.restore()
  }
}

function clamp01(v: number): number {
  return v < 0 ? 0 : v > 1 ? 1 : v
}

/** Move angle a toward b along the shorter arc, by a fraction k (0..1). */
function approachAngle(a: number, b: number, k: number): number {
  let d = ((b - a + 540) % 360) - 180
  if (Math.abs(d) < 0.01) return b
  d *= Math.min(1, k)
  return a + d
}
