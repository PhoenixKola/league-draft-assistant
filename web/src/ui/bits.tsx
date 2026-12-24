import { X } from 'lucide-react'
import { motion } from 'motion/react'
import { useEffect, useRef, type ButtonHTMLAttributes, type ReactNode } from 'react'
import { img } from '../api'
import { useApp } from '../store'
import type { Role } from '../types'

const MAP = { top: ['M3 3h18l-4 4H7v10l-4 4z', 'M21 7v14H7l4-4h6v-6z'], adc: ['M21 21H3l4-4h10V7l4-4z', 'M3 17V3h14l-4 4H7v6z'], mid: ['M17 3h4v4L7 21H3v-4z', 'M3 3h10l-4 4H7v2l-4 4zM21 21H11l4-4h2v-2l4-4z'] }
export const RoleIcon = ({ role, size = 16 }: { role: Role; size?: number }) => (
  <svg width={size} height={size} viewBox="0 0 24 24" fill="currentColor" aria-hidden>
    {role === 'jungle' ? <path d="M5 2c4 4 6 8 6.6 13C10 12 7 9.500 3 9c4 3 6 6 7 9l2 4 2-4c1-3 3-6 7-9-3 .4-5.300 2-6.700 4C14.800 9 16.300 5.500 19 2c-3.500 2-5.700 4.600-6.700 7.800C10.800 6.500 8.500 3.800 5 2z" />
      : role === 'support' ? <path d="M9 3h6l1.500 2L12 8 7.500 5zM1 7h8l2 3-2 4-3-3H4zM23 7h-8l-2 3 2 4 3-3h2zM11 12h2l2 7-3 3-3-3z" />
        : <><path d={MAP[role][0]} /><path d={MAP[role][1]} opacity=".38" /></>}
  </svg>
)

export function Button({ variant = 'quiet', className = '', ...rest }: ButtonHTMLAttributes<HTMLButtonElement> & { variant?: 'solid' | 'quiet' | 'ghost' | 'danger' }) {
  return <button type="button" className={`btn ${variant} ${className}`} {...rest} />
}

export function Segmented<T extends string>({ value, options, onChange, label, disabled }: {
  value: T; options: { id: T; label: ReactNode; title?: string }[]; onChange: (v: T) => void; label: string; disabled?: boolean
}) {
  return (
    <div className="seg" role="radiogroup" aria-label={label}>
      {options.map((o) => (
        <button key={o.id} type="button" role="radio" aria-checked={o.id === value} aria-label={o.title} data-tip={o.title} disabled={disabled}
          className={o.id === value ? 'on' : ''} onClick={() => onChange(o.id)}>
          {o.id === value && <motion.i layoutId={`seg-${label}`} className="seg-bg" transition={{ type: 'spring', stiffness: 520, damping: 40 }} />}
          <span>{o.label}</span>
        </button>
      ))}
    </div>
  )
}

export function Icon({ champion, size = 40, className = '' }: { champion: number; size?: number; className?: string }) {
  const name = useApp((s) => s.champs.get(champion)?.name ?? '')
  return <img className={`icon ${className}`} src={img('icon', champion)} width={size} height={size} alt={name} draggable={false} loading="lazy" />
}

export const useName = () => {
  const champs = useApp((s) => s.champs)
  return (key: number) => champs.get(key)?.name ?? 'Unknown'
}

export function Empty({ title, text, children }: { title: string; text: string; children?: ReactNode }) {
  return <div className="empty"><h3>{title}</h3><p>{text}</p>{children}</div>
}

export function Rich({ text }: { text: string }) {
  return <>{text.split(/\n{2,}/).map((p, i) => <p key={i}>{p.split(/(\*\*[^*]+\*\*)/).map((x, j) => (x.startsWith('**') && x.endsWith('**') && x.length > 4 ? <strong key={j}>{x.slice(2, -2)}</strong> : x))}</p>)}</>
}

export const signed = (n: number) => `${n > 0 ? '+' : n < 0 ? '−' : ''}${Math.abs(n) % 1 ? Math.abs(n).toFixed(1) : Math.abs(n)}`

export function Modal({ onClose, label, className = '', children }: { onClose: () => void; label: string; className?: string; children: ReactNode }) {
  const box = useRef<HTMLDivElement>(null)
  useEffect(() => {
    const before = document.activeElement as HTMLElement | null
    if (!box.current!.contains(document.activeElement)) box.current!.focus()
    const key = (e: KeyboardEvent) => {
      if (e.key === 'Escape' && document.querySelector('.select[aria-expanded=true]')) return
      if (e.key === 'Escape') { e.stopPropagation(); onClose() }
      if (e.key !== 'Tab') return
      const items = [...box.current!.querySelectorAll<HTMLElement>('button:not(:disabled),input,select,a[href],[tabindex="0"]')].filter((x) => x.offsetParent)
      const edge = e.shiftKey ? items[0] : items[items.length - 1]
      if (!items.length || document.activeElement === edge || document.activeElement === box.current) {
        if (document.activeElement === box.current && !e.shiftKey) return
        e.preventDefault()
        ;(e.shiftKey ? items[items.length - 1] : items[0])?.focus()
      }
    }
    window.addEventListener('keydown', key, true)
    return () => { window.removeEventListener('keydown', key, true); before?.focus?.() }
  }, [onClose])
  return (
    <motion.div className="scrim" initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} transition={{ duration: 0.18 }} onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <motion.div ref={box} role="dialog" aria-modal aria-label={label} tabIndex={-1} className={`modal ${className}`}
        initial={{ y: 18, scale: 0.985 }} animate={{ y: 0, scale: 1 }} exit={{ y: 10, scale: 0.99 }} transition={{ type: 'spring', stiffness: 420, damping: 36 }}>
        {children}
      </motion.div>
    </motion.div>
  )
}
export const CloseButton = ({ onClick }: { onClick: () => void }) => <Button variant="ghost" className="square" aria-label="Close" onClick={onClick}><X size={18} /></Button>
