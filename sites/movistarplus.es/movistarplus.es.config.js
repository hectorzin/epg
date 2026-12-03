const axios = require('axios')
const cheerio = require('cheerio')
const dayjs = require('dayjs')
const timezone = require('dayjs/plugin/timezone')
const utc = require('dayjs/plugin/utc')
const GENERIC_TITLES = new Set([
  'programación no disponible', 'sin programación', 'sin título',
  'programaciÃ³n no disponible', 'sin programaciÃ³n', 'sin tÃ­tulo'
])

dayjs.extend(utc)
dayjs.extend(timezone)

module.exports = {
  site: 'movistarplus.es',
  days: 2,
  url({ channel, date }) {
    return `https://www.movistarplus.es/programacion-tv/${channel.site_id}/${date.format('YYYY-MM-DD')}`
  },
  async parser({ content, channel, date, request }) {
    let programs = []
    if (!content) return programs
    try {
    const $ = cheerio.load(content.toString())

    const identity = validateScheduleIdentity({ $, channel, request })
    if (!identity.valid) {
      console.warn(
        `[movistarplus.es] Rejected schedule for ${channel?.site_id || '(unknown channel)'}: ${identity.reason}`
      )
      return programs
    }
    
    // Obtener todos los elementos de programas
    const programElements = $('div[id^="ele-"]')
    
    if (programElements.length === 0) return programs

    // Keep every valid clock row as a boundary, even when its title is one of
    // Movistar's explicit placeholders. This ensures the preceding programme
    // still ends at the correct time.
    const rawItems = []
    programElements.each((i, element) => {
      const programDiv = $(element)
      const title = programDiv.find('li.title').text().replace(/\s+/g, ' ').trim()
      const programUrl = programDiv.find('a').attr('href')
      const timeElement = programDiv.find('li.time').text().trim()
      const match = timeElement.match(/^(\d{2}):(\d{2})$/)
      if (!match || Number(match[1]) > 23 || Number(match[2]) > 59) return
      rawItems.push({ title, timeElement, hour: Number(match[1]), programUrl })
    })

    const programsData = []
    const firstHour = rawItems[0]?.hour
    const secondHour = rawItems[1]?.hour
    // Movistar's date page can lead with the previous night's final block
    // (for example 23:20), followed by that page's morning schedule (06:10).
    let dayOffset = firstHour >= 18 && secondHour > 0 && secondHour < 12 ? -1 : 0
    let previousHour = dayOffset === -1 ? firstHour : -1
    rawItems.forEach((item, index) => {
      if (previousHour >= 12 && item.hour < previousHour) dayOffset += 1
      previousHour = item.hour
      item.start = dayjs.tz(`${date.format('YYYY-MM-DD')} ${item.timeElement}`, 'YYYY-MM-DD HH:mm', 'Europe/Madrid').add(dayOffset, 'day').utc()
      const next = rawItems[index + 1]
      const stop = next
        ? dayjs.tz(`${date.format('YYYY-MM-DD')} ${next.timeElement}`, 'YYYY-MM-DD HH:mm', 'Europe/Madrid')
            .add(dayOffset + (item.hour >= 12 && next.hour < item.hour ? 1 : 0), 'day').utc()
        : item.start.add(2, 'hours')
      if (item.title && !isGenericTitle(item.title) && stop.isAfter(item.start)) {
        programsData.push({
          title: item.title,
          start: item.start,
          stop,
          programUrl: item.programUrl && item.programUrl.startsWith('http')
            ? item.programUrl
            : (item.programUrl ? `https://www.movistarplus.es${item.programUrl}` : null)
        })
      }
    })

    // Obtener descripciones en lotes para optimizar rendimiento
    const descriptions = await getDescriptionsInBatches(programsData.map(p => p.programUrl).filter(Boolean))
    
    // Combinar datos básicos con descripciones
    programsData.forEach((program) => {
      programs.push({
        title: program.title,
        start: program.start,
        stop: program.stop,
        description: descriptions[program.programUrl] || ''
      })
    })

    return programs
    } catch (error) {
      console.error('Error parsing Movistar schedule:', error.message)
      return []
    }
  },
  async channels() {
    const data = await axios.get('https://www.movistarplus.es/programacion-tv/', {
      headers: {
        'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/91.0.4472.124 Safari/537.36'
      }
    })
    
    if (!data || !data.data) return []
    const $ = cheerio.load(data.data.toString())
    const channels = []
    
    const seen = new Set()
    $('a[href]').each((i, el) => {
      const href = $(el).attr('href')
      if (!href) return

      let pathname
      try {
        const parsedUrl = new URL(href, 'https://www.movistarplus.es')
        if (!['www.movistarplus.es', 'movistarplus.es'].includes(parsedUrl.hostname.toLowerCase())) {
          return
        }
        pathname = parsedUrl.pathname
      } catch {
        return
      }

      const match = pathname.match(/^\/programacion-tv\/([^/]+)\/?$/i)
      if (!match) return

      const channelId = decodeURIComponent(match[1]).trim().toLowerCase()
      if (!/^[a-z0-9_-]+$/.test(channelId) || seen.has(channelId)) return

      const link = $(el)
      const name = normalizeChannelName(
        link.find('[title]').first().attr('title') ||
          link.find('img[alt]').first().attr('alt') ||
          link.text()
      )
      if (!name || isGenericTitle(name)) return

      seen.add(channelId)
      channels.push({ site_id: channelId, name })
    })
    
    return channels
  }
}

async function getProgramDescription(programUrl) {
  try {
    const response = await axios.get(programUrl, {
      headers: {
        'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/91.0.4472.124 Safari/537.36',
        'Referer': 'https://www.movistarplus.es/programacion-tv/'
      },
      timeout: 10000
    })
    
    const $ = cheerio.load(response.data)
    const description = $('.show-content .text p').text().trim() ||
                      $('meta[property="og:description"]').attr('content') ||
                      $('meta[name="description"]').attr('content') || ''
    
    return description
  } catch (error) {
    console.error(`Error fetching description from ${programUrl}:`, error.message)
    return ''
  }
}

// Función optimizada para obtener descripciones en lotes
async function getDescriptionsInBatches(urls) {
  const descriptions = {}
  const batchSize = 5 // Procesar 5 URLs en paralelo
  const delay = 100 // Pequeño retraso entre lotes para no sobrecargar el servidor
  
  for (let i = 0; i < urls.length; i += batchSize) {
    const batch = urls.slice(i, i + batchSize)
    
    const promises = batch.map(async (url) => {
      const description = await getProgramDescription(url).catch(() => '')
      return { url, description }
    })
    
    const results = await Promise.all(promises)
    
    results.forEach(({ url, description }) => {
      descriptions[url] = description
    })
    
    // Pequeño retraso entre lotes
    if (i + batchSize < urls.length) {
      await new Promise(resolve => setTimeout(resolve, delay))
    }
  }
  
  return descriptions
}

function normalizeChannelName(value) {
  return String(value || '').replace(/\s+/g, ' ').trim()
}

function isGenericTitle(value) {
  const normalized = normalizeChannelName(value).toLocaleLowerCase('es')
  return !normalized || GENERIC_TITLES.has(normalized) || normalized === 'sin título'
}

function validateScheduleIdentity({ $, channel, request }) {
  const requestedId = String(channel?.site_id || '').trim().toLowerCase()
  if (!requestedId) return { valid: false, reason: 'requested channel has no site_id' }

  const canonicalHref = $('link[rel="canonical"]').attr('href')
  if (!canonicalHref) return { valid: false, reason: 'canonical link is missing' }

  const canonical = readMovistarChannelId(canonicalHref, { allowDate: true })
  if (!canonical) return { valid: false, reason: `canonical link is invalid (${canonicalHref})` }
  if (canonical !== requestedId) {
    return { valid: false, reason: `canonical identifies ${canonical}, not ${requestedId}` }
  }

  const finalUrl = request?.res?.responseUrl || request?._redirectable?._currentUrl || request?.responseURL
  if (finalUrl) {
    const finalId = readMovistarChannelId(finalUrl, { allowDate: true })
    if (!finalId) return { valid: false, reason: 'final response URL is not a channel schedule' }
    if (finalId !== requestedId) {
      return { valid: false, reason: `final response URL identifies ${finalId}, not ${requestedId}` }
    }
  }

  return { valid: true }
}

function readMovistarChannelId(value, { allowDate = false } = {}) {
  try {
    const url = new URL(value, 'https://www.movistarplus.es')
    if (!['www.movistarplus.es', 'movistarplus.es'].includes(url.hostname.toLowerCase())) return null
    const match = url.pathname.match(
      allowDate ? /^\/programacion-tv\/([^/]+)(?:\/[^/]+)?\/?$/i : /^\/programacion-tv\/([^/]+)\/?$/i
    )
    return match ? decodeURIComponent(match[1]).toLowerCase() : null
  } catch {
    return null
  }
}
