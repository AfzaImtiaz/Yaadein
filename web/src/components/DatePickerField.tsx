import { useEffect, useMemo, useRef, useState } from 'react'

interface DatePickerFieldProps {
  id: string
  label: string
  value: string
  onChange: (nextValue: string) => void
  placeholder?: string
  minDate?: string
}

const WEEKDAYS = ['Su', 'Mo', 'Tu', 'We', 'Th', 'Fr', 'Sa']

function parseIsoDate(iso: string): Date | null {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(iso)) return null
  const [y, m, d] = iso.split('-').map(Number)
  const dt = new Date(y, m - 1, d)
  if (dt.getFullYear() !== y || dt.getMonth() !== m - 1 || dt.getDate() !== d) return null
  return dt
}

function toIsoDate(year: number, monthIndex: number, day: number): string {
  const mm = String(monthIndex + 1).padStart(2, '0')
  const dd = String(day).padStart(2, '0')
  return `${year}-${mm}-${dd}`
}

export function DatePickerField({
  id,
  label,
  value,
  onChange,
  placeholder = 'Select date',
  minDate,
}: DatePickerFieldProps) {
  const [open, setOpen] = useState(false)
  const [todayIso] = useState(() => {
    const now = new Date()
    return toIsoDate(now.getFullYear(), now.getMonth(), now.getDate())
  })
  const [viewYear, setViewYear] = useState(() => {
    const d = parseIsoDate(value) || parseIsoDate(minDate || '') || new Date()
    return d.getFullYear()
  })
  const [viewMonth, setViewMonth] = useState(() => {
    const d = parseIsoDate(value) || parseIsoDate(minDate || '') || new Date()
    return d.getMonth()
  })
  const wrapperRef = useRef<HTMLDivElement | null>(null)

  useEffect(() => {
    if (!open) return
    const onDocClick = (e: MouseEvent) => {
      if (wrapperRef.current && !wrapperRef.current.contains(e.target as Node)) {
        setOpen(false)
      }
    }
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setOpen(false)
    }
    document.addEventListener('mousedown', onDocClick)
    document.addEventListener('keydown', onKeyDown)
    return () => {
      document.removeEventListener('mousedown', onDocClick)
      document.removeEventListener('keydown', onKeyDown)
    }
  }, [open])

  const days = useMemo(() => {
    const firstWeekday = new Date(viewYear, viewMonth, 1).getDay()
    const totalDays = new Date(viewYear, viewMonth + 1, 0).getDate()
    const cells: Array<{ day: number; iso: string } | null> = []
    for (let i = 0; i < firstWeekday; i++) cells.push(null)
    for (let d = 1; d <= totalDays; d++) {
      cells.push({ day: d, iso: toIsoDate(viewYear, viewMonth, d) })
    }
    return cells
  }, [viewYear, viewMonth])

  const monthLabel = useMemo(
    () =>
      new Date(viewYear, viewMonth, 1).toLocaleDateString('en-US', {
        month: 'long',
        year: 'numeric',
      }),
    [viewYear, viewMonth],
  )

  const handleToggle = () => {
    if (!open) {
      const target = parseIsoDate(value) || parseIsoDate(minDate || '') || new Date()
      setViewYear(target.getFullYear())
      setViewMonth(target.getMonth())
    }
    setOpen((prev) => !prev)
  }

  const shiftMonth = (delta: number) => {
    const next = new Date(viewYear, viewMonth + delta, 1)
    setViewYear(next.getFullYear())
    setViewMonth(next.getMonth())
  }

  return (
    <div className="date-picker-field" ref={wrapperRef}>
      <label htmlFor={id}>{label}</label>
      <div className="date-input-wrap">
        <input
          id={id}
          type="text"
          value={value}
          placeholder={placeholder}
          onFocus={() => {
            const target = parseIsoDate(value) || parseIsoDate(minDate || '') || new Date()
            setViewYear(target.getFullYear())
            setViewMonth(target.getMonth())
            setOpen(true)
          }}
          onChange={(e) => onChange(e.target.value)}
          autoComplete="off"
        />
        <button
          type="button"
          className="calendar-icon-btn"
          onClick={handleToggle}
          aria-label={`Open calendar for ${label}`}
          aria-expanded={open}
        >
          <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.9" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
            <rect x="3" y="4" width="18" height="18" rx="2" />
            <line x1="16" y1="2" x2="16" y2="6" />
            <line x1="8" y1="2" x2="8" y2="6" />
            <line x1="3" y1="10" x2="21" y2="10" />
          </svg>
        </button>
      </div>

      {open && (
        <div className="calendar-popover" role="dialog" aria-label={label}>
          <div className="calendar-header">
            <button type="button" className="cal-nav-btn" onClick={() => shiftMonth(-1)} aria-label="Previous month">
              ‹
            </button>
            <span className="cal-month-title">{monthLabel}</span>
            <button type="button" className="cal-nav-btn" onClick={() => shiftMonth(1)} aria-label="Next month">
              ›
            </button>
          </div>
          <div className="calendar-weekdays">
            {WEEKDAYS.map((wd) => (
              <span key={wd}>{wd}</span>
            ))}
          </div>
          <div className="calendar-grid">
            {days.map((cell, idx) => {
              if (!cell) return <span key={`empty-${idx}`} className="cal-empty" />
              const isDisabled = Boolean(minDate && cell.iso < minDate)
              const isSelected = value === cell.iso
              const isToday = todayIso === cell.iso
              return (
                <button
                  type="button"
                  key={cell.iso}
                  disabled={isDisabled}
                  className={`cal-day ${isSelected ? 'selected' : ''} ${isToday ? 'today' : ''}`}
                  onClick={() => {
                    onChange(cell.iso)
                    setOpen(false)
                  }}
                >
                  {cell.day}
                </button>
              )
            })}
          </div>
          <div className="calendar-footer">
            <button
              type="button"
              className="cal-foot-btn"
              onClick={() => {
                onChange(todayIso)
                setOpen(false)
              }}
            >
              Today
            </button>
            {value && (
              <button
                type="button"
                className="cal-foot-btn"
                onClick={() => {
                  onChange('')
                  setOpen(false)
                }}
              >
                Clear
              </button>
            )}
          </div>
        </div>
      )}
    </div>
  )
}
