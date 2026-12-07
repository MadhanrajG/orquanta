/**
 * OrQuantaLogo — Official OrQuanta brand mark and lockup component.
 *
 * Uses the official OrQuanta emblem derived from the attached master artwork
 * (public/brand/orquanta-emblem.png & orquanta-emblem-dark.png, sourced from
 * public/brand/orquanta-new-logo-source.jpg) paired with typographic lockups
 * tailored for light-first enterprise surfaces and dark technical panels.
 */
const BASE = import.meta.env.BASE_URL || '/app/'

function assetUrl(rel) {
  return `${BASE}${rel}`.replace(/\/{2,}/g, '/')
}

const SIZE_MAP = {
  xs: 24,
  sm: 28,
  md: 36,
  lg: 48,
  xl: 64,
}

export function OrQuantaLogo({
  variant = 'full', // 'full' | 'emblem' | 'icon' | 'mark' | 'wordmark' | 'compact'
  size = 36,
  onDark = false,
  tone, // 'light' | 'dark' (overrides onDark when provided)
  subtitle = false, // true | string
  className = '',
  style = {},
}) {
  const px = typeof size === 'number' ? size : (SIZE_MAP[size] || 36)
  const darkSurface = tone ? tone === 'dark' : Boolean(onDark)
  const emblemOnly = variant === 'emblem' || variant === 'icon' || variant === 'mark'
  const wordmarkOnly = variant === 'wordmark'
  const compact = variant === 'compact'

  const emblemSrc = assetUrl(
    darkSurface ? 'brand/orquanta-emblem-dark.png' : 'brand/orquanta-emblem.png'
  )

  const textColor = darkSurface ? '#FFFFFF' : '#151922'
  const subColor = darkSurface ? '#B9C1CB' : '#657080'

  return (
    <span
      className={`oq-logo ${className}`.trim()}
      style={{
        display: 'inline-flex',
        alignItems: 'center',
        gap: compact ? Math.max(7, Math.round(px * 0.24)) : Math.max(9, Math.round(px * 0.28)),
        lineHeight: 1,
        userSelect: 'none',
        flexShrink: 0,
        ...style,
      }}
    >
      {!wordmarkOnly && (
        <img
          src={emblemSrc}
          alt={emblemOnly ? 'OrQuanta' : 'OrQuanta emblem'}
          width={px}
          height={px}
          decoding="async"
          style={{
            width: px,
            height: px,
            objectFit: 'contain',
            display: 'block',
            flexShrink: 0,
          }}
        />
      )}
      {!emblemOnly && (
        <span
          style={{
            display: 'inline-flex',
            flexDirection: 'column',
            justifyContent: 'center',
            gap: subtitle ? 2 : 0,
          }}
        >
          <span
            style={{
              fontFamily: "var(--oq-font-display, 'Space Grotesk', Inter, system-ui, sans-serif)",
              fontWeight: 700,
              fontSize: compact
                ? Math.max(14, Math.round(px * 0.44))
                : Math.max(15, Math.round(px * 0.48)),
              letterSpacing: '0.07em',
              color: textColor,
              lineHeight: 1.05,
              whiteSpace: 'nowrap',
            }}
          >
            ORQUANTA
          </span>
          {subtitle && (
            <span
              style={{
                fontFamily: "var(--oq-font-sans, 'Inter', system-ui, sans-serif)",
                fontWeight: 600,
                fontSize: Math.max(9, Math.round(px * 0.2)),
                letterSpacing: '0.14em',
                textTransform: 'uppercase',
                color: subColor,
                lineHeight: 1,
                whiteSpace: 'nowrap',
              }}
            >
              {typeof subtitle === 'string' ? subtitle : 'AI Infrastructure'}
            </span>
          )}
        </span>
      )}
    </span>
  )
}

export const OrQuantaLogoSm = (props) => <OrQuantaLogo size="sm" {...props} />
export const OrQuantaLogoMd = (props) => <OrQuantaLogo size="md" {...props} />
export const OrQuantaLogoLg = (props) => <OrQuantaLogo size="lg" {...props} />
export const OrQuantaLogoXl = (props) => <OrQuantaLogo size="xl" {...props} />

export default OrQuantaLogo
