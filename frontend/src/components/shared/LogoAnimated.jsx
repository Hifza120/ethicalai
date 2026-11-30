import { useEffect, useRef } from "react"

export default function LogoAnimated({ size = 48, variant = "color" }) {
  const bubbleRef   = useRef(null)
  const infinityRef = useRef(null)
  const glowRef     = useRef(null)
  const trailRef    = useRef(null)

  const isLight     = variant === "light"
  const bubbleColor = isLight ? "#E1F5EE" : "#1A4A42"
  const gradStart   = isLight ? "#E1F5EE" : "#1A4A42"
  const gradMid     = isLight ? "#A8D9C8" : "#2E7D6B"
  const gradEnd     = "#5DCAA5"
  const gradId      = `infinityGrad-${variant}`
  const glowId      = `glowGrad-${variant}`

  useEffect(() => {
    const bubble   = bubbleRef.current
    const infinity = infinityRef.current
    const glow     = glowRef.current
    const trail    = trailRef.current
    if (!bubble || !infinity || !glow || !trail) return

    let cancelled = false

    const run = () => {
      const bLen = bubble.getTotalLength()
      const iLen = infinity.getTotalLength()
      if (bLen === 0 || iLen === 0) { requestAnimationFrame(run); return }

      trail.style.setProperty("--iLen", iLen)
      trail.style.setProperty("--dotLen", iLen * 0.12)
      trail.style.setProperty("--gapLen", iLen * 0.88)
      glow.style.setProperty("--iLen", iLen)

      const BUBBLE_DRAW    = 3200
      const BUBBLE_DELAY   = 1000
      const DRAW_DURATION  = 6000
      const ERASE_DURATION = 4000
      const PAUSE          = 1600
      const INFINITY_DELAY = 4400

      bubble.style.strokeDasharray  = bLen
      bubble.style.strokeDashoffset = bLen
      bubble.style.transition       = "none"
      setTimeout(() => {
        bubble.style.transition       = `stroke-dashoffset ${BUBBLE_DRAW}ms ease-out`
        bubble.style.strokeDashoffset = 0
      }, BUBBLE_DELAY)

      const loopInfinity = () => {
        if (cancelled) return
        infinity.style.transition       = "none"
        infinity.style.strokeDasharray  = iLen
        infinity.style.strokeDashoffset = iLen
        infinity.getBoundingClientRect()
        infinity.style.transition       = `stroke-dashoffset ${DRAW_DURATION}ms ease-in-out`
        infinity.style.strokeDashoffset = 0

        setTimeout(() => {
          if (cancelled) return
          infinity.style.transition       = `stroke-dashoffset ${ERASE_DURATION}ms ease-in-out`
          infinity.style.strokeDashoffset = -iLen
          setTimeout(loopInfinity, ERASE_DURATION + 400)
        }, DRAW_DURATION + PAUSE)
      }

      setTimeout(loopInfinity, INFINITY_DELAY)

      setTimeout(() => {
        glow.classList.add("glow-forever")
        trail.classList.add("trail-spin")
      }, INFINITY_DELAY + DRAW_DURATION + PAUSE)
    }

    requestAnimationFrame(run)
    return () => { cancelled = true }
  }, [])

  const INFINITY_PATH = `M 100 85
     C 95 70 85 60 70 60
     C 50 60 38 72 38 85
     C 38 98 50 110 70 110
     C 85 110 95 100 100 85
     C 105 70 115 60 130 60
     C 150 60 162 72 162 85
     C 162 98 150 110 130 110
     C 115 110 105 100 100 85`

  return (
    <>
      <style>{`
        .glow-forever {
          stroke-dasharray:  var(--iLen);
          stroke-dashoffset: 0;
          opacity: 1;
          animation: glowPulse 6s ease-in-out infinite;
        }
        @keyframes glowPulse {
          0%   { stroke-opacity: 0.15; filter: drop-shadow(0 0 3px #5DCAA5); }
          50%  { stroke-opacity: 0.85; filter: drop-shadow(0 0 16px #5DCAA5) drop-shadow(0 0 32px #2E7D6B) drop-shadow(0 0 48px #1A4A42); }
          100% { stroke-opacity: 0.15; filter: drop-shadow(0 0 3px #5DCAA5); }
        }
        .trail-spin {
          stroke-dasharray:  var(--dotLen) var(--gapLen);
          stroke-dashoffset: 0;
          opacity: 1;
          animation: spinTrail 6s linear infinite;
          filter: drop-shadow(0 0 5px #5DCAA5) drop-shadow(0 0 10px #fff);
        }
        @keyframes spinTrail {
          from { stroke-dashoffset: 0; }
          to   { stroke-dashoffset: calc(var(--iLen) * -1); }
        }
      `}</style>

      <svg
        width={size}
        height={size}
        viewBox="0 0 200 200"
        fill="none"
        xmlns="http://www.w3.org/2000/svg"
      >
        <defs>
          <linearGradient id={gradId} x1="0%" y1="0%" x2="100%" y2="0%">
            <stop offset="0%"   stopColor={gradStart} />
            <stop offset="50%"  stopColor={gradMid}   />
            <stop offset="100%" stopColor={gradEnd}    />
          </linearGradient>
          <linearGradient id={glowId} x1="0%" y1="0%" x2="100%" y2="0%">
            <stop offset="0%"   stopColor={gradMid} />
            <stop offset="100%" stopColor={gradEnd}  />
          </linearGradient>
        </defs>

        <path
          ref={bubbleRef}
          d="M 40 25 Q 12 25 12 52 L 12 118 Q 12 145 40 145 L 72 145 L 57 168 L 88 145 L 160 145 Q 188 145 188 118 L 188 52 Q 188 25 160 25 Z"
          stroke={bubbleColor}
          strokeWidth="8"
          strokeLinejoin="round"
          strokeLinecap="round"
          fill="none"
          style={{ strokeDashoffset: 9999, strokeDasharray: 9999 }}
        />

        <path
          ref={infinityRef}
          d={INFINITY_PATH}
          stroke={`url(#${gradId})`}
          strokeWidth="8"
          strokeLinecap="round"
          fill="none"
          style={{ strokeDashoffset: 9999, strokeDasharray: 9999 }}
        />

        <path
          ref={glowRef}
          d={INFINITY_PATH}
          stroke={`url(#${glowId})`}
          strokeWidth="16"
          strokeLinecap="round"
          fill="none"
          style={{ opacity: 0, strokeOpacity: 0.3 }}
        />

        <path
          ref={trailRef}
          d={INFINITY_PATH}
          stroke="#5DCAA5"
          strokeWidth="5"
          strokeLinecap="round"
          fill="none"
          style={{ opacity: 0 }}
        />
      </svg>
    </>
  )
}