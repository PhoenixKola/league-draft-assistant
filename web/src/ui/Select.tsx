import { Check, ChevronDown } from 'lucide-react'
import { AnimatePresence, motion } from 'motion/react'
import { useEffect, useId, useLayoutEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'

export interface Option { id: string; label: string; hint?: string }

export function Select({ value, options, onChange, label, className = '' }: { value: string; options: Option[]; onChange: (id: string) => void; label: string; className?: string }) {
  const [open, setOpen] = useState(false)
  const [at, setAt] = useState(0)
  const [place, setPlace] = useState<React.CSSProperties>({})
  const trigger = useRef<HTMLButtonElement>(null)
  const list = useRef<HTMLUListElement>(null)
  const typed = useRef({ text: '', time: 0 })
  const id = useId()
  const current = Math.max(0, options.findIndex((o) => o.id === value))

  const show = () => { setAt(current); setOpen(true) }
  const choose = (i: number) => { setOpen(false); if (options[i].id !== value) onChange(options[i].id) }

  useLayoutEffect(() => {
    if (!open) return
    const r = trigger.current!.getBoundingClientRect()
    const width = Math.min(Math.max(r.width, options.some((o) => o.hint) ? 300 : 0), innerWidth - 16)
    const below = innerHeight - r.bottom - 14
    const above = r.top - 14
    const up = below < Math.min(list.current!.scrollHeight, 420) && above > below
    setPlace({
      minWidth: width, maxHeight: Math.min(420, up ? above : below), transformOrigin: up ? 'bottom' : 'top',
      ...(r.left + r.width / 2 > innerWidth / 2 ? { right: innerWidth - r.right } : { left: r.left }),
      ...(up ? { bottom: innerHeight - r.top + 6 } : { top: r.bottom + 6 }),
    })
  }, [open])

  useEffect(() => {
    if (!open) return
    const close = () => setOpen(false)
    const outside = (e: Event) => { if (!list.current?.contains(e.target as Node) && !trigger.current?.contains(e.target as Node)) close() }
    window.addEventListener('pointerdown', outside, true)
    window.addEventListener('scroll', outside, true)
    window.addEventListener('resize', close)
    return () => { window.removeEventListener('pointerdown', outside, true); window.removeEventListener('scroll', outside, true); window.removeEventListener('resize', close) }
  }, [open])

  useEffect(() => { if (open) list.current?.children[at]?.scrollIntoView({ block: 'nearest' }) }, [open, at])

  const key = (e: React.KeyboardEvent) => {
    if (e.ctrlKey || e.metaKey || e.altKey) return
    const last = options.length - 1
    if (!open) {
      if (!['ArrowDown', 'ArrowUp', 'Enter', ' '].includes(e.key)) return
      show()
    } else if (e.key === 'Tab') return setOpen(false)
    else if (e.key === 'Escape') setOpen(false)
    else if (e.key === 'ArrowDown') setAt(Math.min(last, at + 1))
    else if (e.key === 'ArrowUp') setAt(Math.max(0, at - 1))
    else if (e.key === 'Home') setAt(0)
    else if (e.key === 'End') setAt(last)
    else if (e.key === 'Enter' || e.key === ' ') choose(at)
    else if (e.key.length === 1) {
      const t = typed.current
      t.text = (e.timeStamp - t.time < 700 ? t.text : '') + e.key.toLowerCase()
      t.time = e.timeStamp
      const hit = options.findIndex((o) => o.label.toLowerCase().startsWith(t.text))
      if (hit >= 0) setAt(hit)
    } else return
    e.preventDefault()
    e.stopPropagation()
  }

  return (
    <>
      <button ref={trigger} type="button" className={`select ${className}`} role="combobox" aria-haspopup="listbox" aria-expanded={open} aria-controls={open ? id : undefined}
        aria-activedescendant={open ? `${id}-${at}` : undefined} aria-label={label} onClick={() => (open ? setOpen(false) : show())} onKeyDown={key} onBlur={() => setOpen(false)}>
        <span>{options[current]?.label}</span><ChevronDown size={15} aria-hidden />
      </button>
      {createPortal(
        <AnimatePresence>{open && (
          <motion.ul ref={list} id={id} role="listbox" aria-label={label} className="menu" style={place} onMouseDown={(e) => e.preventDefault()}
            initial={{ opacity: 0, scaleY: 0.94 }} animate={{ opacity: 1, scaleY: 1 }} exit={{ opacity: 0 }} transition={{ duration: 0.13 }}>
            {options.map((o, i) => (
              <li key={o.id} id={`${id}-${i}`} role="option" aria-selected={i === current} className={i === at ? 'at' : ''} onMouseMove={() => setAt(i)} onClick={() => choose(i)}>
                <span>{o.label}{o.hint && <small>{o.hint}</small>}</span>{i === current && <Check size={15} aria-hidden />}
              </li>
            ))}
          </motion.ul>
        )}</AnimatePresence>, document.body)}
    </>
  )
}
