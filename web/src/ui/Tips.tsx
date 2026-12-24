import { useEffect, useLayoutEffect, useRef, useState } from 'react'

export function Tips() {
  const [tip, setTip] = useState<{ text: string; box: DOMRect } | null>(null)
  const [pos, setPos] = useState({ left: 0, top: 0 })
  const ref = useRef<HTMLDivElement>(null)
  useEffect(() => {
    let timer = 0
    let on: Element | null = null
    const hide = () => { clearTimeout(timer); on = null; setTip(null) }
    const show = (target: EventTarget | null, wait: number) => {
      const el = target instanceof Element ? target.closest('[data-tip]') : null
      if (el === on) return
      hide()
      if (!el) return
      on = el
      timer = window.setTimeout(() => { if (el.isConnected) setTip({ text: el.getAttribute('data-tip')!, box: el.getBoundingClientRect() }) }, wait)
    }
    const over = (e: PointerEvent) => { if (e.pointerType !== 'touch') show(e.target, 350) }
    const focus = (e: FocusEvent) => { if ((e.target as Element).matches?.(':focus-visible')) show(e.target, 0) }
    const hiders = ['pointerdown', 'keydown', 'scroll', 'dragstart', 'focusout', 'blur'] as const
    document.addEventListener('pointerover', over)
    document.addEventListener('focusin', focus)
    document.documentElement.addEventListener('pointerleave', hide)
    hiders.forEach((h) => window.addEventListener(h, hide, true))
    return () => {
      hide()
      document.removeEventListener('pointerover', over)
      document.removeEventListener('focusin', focus)
      document.documentElement.removeEventListener('pointerleave', hide)
      hiders.forEach((h) => window.removeEventListener(h, hide, true))
    }
  }, [])
  useLayoutEffect(() => {
    if (!tip) return
    const { offsetWidth: w, offsetHeight: h } = ref.current!
    const { left, width, top, bottom } = tip.box
    setPos({ left: Math.max(8, Math.min(innerWidth - w - 8, left + width / 2 - w / 2)), top: bottom + h + 16 > innerHeight ? top - h - 8 : bottom + 8 })
  }, [tip])
  return tip && <div ref={ref} role="tooltip" className="tip" style={pos}>{tip.text}</div>
}
