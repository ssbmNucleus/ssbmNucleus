import { useEffect, useRef, useState } from 'react'
import { openExternal } from '../../shared/account/entitlement'
// Official clover from https://luckystats.gg/brand/luckystats-clover-white.svg.
import whiteClover from './luckystats-clover-white.svg'

export const SITE = 'https://luckystats.gg'

// Class art is site-relative, Start.gg serves player photos, and Lucky Stats'
// CloudFront distribution serves uploaded artwork.
const IMAGE_HOSTS = ['luckystats.gg', 'images.start.gg', 'd2lrv3m6ddtz3p.cloudfront.net']

export function httpsUrl(url, hosts = ['luckystats.gg']) {
  if (typeof url !== 'string' || !url.trim()) return null
  try {
    const parsed = new URL(url, SITE)
    if (parsed.protocol === 'https:' && !parsed.port && !parsed.username && !parsed.password &&
      hosts.includes(parsed.hostname)) return parsed.href
  } catch { /* Ignore malformed URLs supplied by Lucky Stats. */ }
  return null
}

export const luckyImageUrl = url => httpsUrl(url, IMAGE_HOSTS)

export function LuckyLink({ url, children, className, hosts, fallback = null, showArrow = true }) {
  const href = httpsUrl(url, hosts)
  if (!href) return fallback
  return (
    <a className={className} href={href} onClick={event => { event.preventDefault(); openExternal(href) }}>
      {children}{showArrow && <> <span aria-hidden="true">↗</span></>}
    </a>
  )
}

export function LuckyCredit() {
  return <LuckyLink className="lucky-credit" url={SITE} showArrow={false}>
    <img src={whiteClover} alt="" width="14" height="14" />
    LuckyStats.gg
  </LuckyLink>
}

export function LuckyImage({ url, fallbackUrl, className, fallback = null, lazy = false }) {
  const primary = luckyImageUrl(url)
  const secondary = luckyImageUrl(fallbackUrl)
  const placeholder = useRef(null)
  const [inView, setInView] = useState(false)
  const [image, setImage] = useState(null)
  const [failedSrc, setFailedSrc] = useState(null)
  const src = image?.primary === primary && image?.secondary === secondary ? image.src : null

  useEffect(() => {
    if (!lazy || inView || (!primary && !secondary)) return undefined
    // Observe the placeholder so the network fetch itself waits until the avatar is visible.
    const observer = new IntersectionObserver(([entry]) => {
      if (entry.isIntersecting) setInView(true)
    })
    observer.observe(placeholder.current)
    return () => observer.disconnect()
  }, [lazy, inView, primary, secondary])

  useEffect(() => {
    if ((!primary && !secondary) || (lazy && !inView)) return undefined
    const controller = new AbortController()
    let objectUrl
    // Fetch before assigning img.src so even a redirect cannot contact another host.
    async function load() {
      for (const href of new Set([primary, secondary])) {
        if (!href || controller.signal.aborted) continue
        try {
          const response = await fetch(href, {
            signal: controller.signal, redirect: 'error', credentials: 'omit', referrerPolicy: 'no-referrer',
          })
          const blob = response.ok ? await response.blob() : null
          if (!blob?.type.startsWith('image/') || controller.signal.aborted) continue
          objectUrl = URL.createObjectURL(blob)
          const probe = new Image()
          probe.src = objectUrl
          await probe.decode()
          if (!controller.signal.aborted) setImage({ primary, secondary, src: objectUrl })
          return
        } catch {
          if (objectUrl) URL.revokeObjectURL(objectUrl)
          objectUrl = undefined
        }
      }
    }
    load()
    return () => {
      controller.abort()
      if (objectUrl) URL.revokeObjectURL(objectUrl)
    }
  }, [primary, secondary, lazy, inView])

  const content = src && src !== failedSrc
    ? <img className={lazy ? undefined : className} src={src} alt="" onError={() => setFailedSrc(src)} />
    : fallback
  return lazy ? <span ref={placeholder} className={className} aria-hidden="true">{content}</span> : content
}
