const { parser, url, channels } = require('./movistarplus.es.config.js')
const fs = require('fs')
const path = require('path')
const dayjs = require('dayjs')
const utc = require('dayjs/plugin/utc')
const customParseFormat = require('dayjs/plugin/customParseFormat')
dayjs.extend(customParseFormat)
dayjs.extend(utc)
const axios = require('axios')
jest.mock('axios')

const date = dayjs.utc('2025-05-30', 'YYYY-MM-DD').startOf('d')
const channel = {
  site_id: 'sexta',
  xmltv_id: 'LaSexta.es'
}

function page(siteId, body, canonicalSiteId = siteId) {
  return `<html><head><link rel="canonical" href="https://www.movistarplus.es/programacion-tv/${canonicalSiteId}"></head><body>${body}</body></html>`
}

function responseRequest(siteId, requestedDate = '2025-05-30') {
  return {
    res: {
      responseUrl: `https://www.movistarplus.es/programacion-tv/${siteId}/${requestedDate}`
    }
  }
}

beforeEach(() => axios.get.mockReset())
afterEach(() => jest.restoreAllMocks())

it('can generate valid url', () => {
  expect(url({ channel, date })).toBe(
    'https://www.movistarplus.es/programacion-tv/sexta/2025-05-30'
  )
})

it('can parse response', async () => {
  const content = fs.readFileSync(path.resolve(__dirname, '__data__/content.html'))

  axios.get.mockImplementation(url => {
    if (
      url ===
      'https://www.movistarplus.es/entretenimiento/venta-prime-t1/ficha?tipo=E&id=3414523'
    ) {
      return Promise.resolve({
        data: fs.readFileSync(path.resolve(__dirname, '__data__/program1.html'))
      })
    } else if (
      url ===
      'https://www.movistarplus.es/deportes/programa/pokerstars-casino-1/ficha?tipo=E&id=2057641'
    ) {
      return Promise.resolve({
        data: fs.readFileSync(path.resolve(__dirname, '__data__/program2.html'))
      })
    } else {
      return Promise.resolve({ data: '' })
    }
  })

  let results = await parser({ content, channel, date, request: responseRequest('sexta') })
  results = results.map(p => {
    p.start = p.start.toJSON()
    p.stop = p.stop.toJSON()
    return p
  })

  expect(results.length).toBe(23)
  expect(results[0]).toMatchObject({
    start: '2025-05-30T03:15:00.000Z',
    stop: '2025-05-30T04:25:00.000Z',
    title: 'Venta Prime',
	description:'Espacio de televenta.'
  })
  expect(results[19]).toMatchObject({
    start: '2025-05-31T00:45:00.000Z',
    stop: '2025-05-31T01:25:00.000Z',
    title: 'Pokerstars casino',
	description:
	  'El programa trae cada día toda la emoción de su ruleta en vivo, Spin & Win, una versión exclusiva del clásico juego de casino.'
  })
})


it('can handle empty guide', async () => {
  const results = await parser({
    date,
	channel,
    content: page('sexta', '[]'),
    request: responseRequest('sexta')
  })

  expect(results).toMatchObject([])
})

it('discovers and deduplicates normalized channel links', async () => {
  axios.get.mockResolvedValue({
    data: `
      <a href="/programacion-tv/MBALCT/"><span>M+ Baloncesto</span></a>
      <a href="https://www.movistarplus.es/programacion-tv/mbalct"> M+ Baloncesto </a>
      <a href="/programacion-tv/fecha/2025-05-30">Fecha</a>
      <a href="/programacion-tv/">Programación TV</a>
      <a href="/programacion-tv/dazba?foo=bar"><img alt="DAZN Baloncesto" /></a>
      <a href="https://example.com/programacion-tv/falso">Falso</a>
    `
  })

  await expect(channels()).resolves.toEqual([
    { site_id: 'mbalct', name: 'M+ Baloncesto' },
    { site_id: 'dazba', name: 'DAZN Baloncesto' }
  ])
})

it('returns an empty list when discovery response has no HTML', async () => {
  axios.get.mockResolvedValue({ data: '' })
  await expect(channels()).resolves.toEqual([])
})

it('rejects discovery network errors for caller fallback', async () => {
  axios.get.mockRejectedValue(new Error('network unavailable'))
  await expect(channels()).rejects.toThrow('network unavailable')
})

it('accepts a channel page when its canonical and final URL identify the requested site_id', async () => {
  axios.get.mockResolvedValue({ data: '' })
  const content = '<div id="ele-1"><a href="/programa/1"><li class="title">Noticias</li><li class="time">20:00</li></a></div>'
  const results = await parser({
    content: page('sexta', content),
    channel,
    date,
    request: responseRequest('sexta')
  })
  expect(results.map(program => program.title)).toEqual(['Noticias'])
})

it('accepts a dated canonical when it identifies the requested channel', async () => {
  axios.get.mockResolvedValue({ data: '' })
  const content = page(
    'sexta',
    '<div id="ele-1"><li class="title">Noticias</li><li class="time">20:00</li></div>'
  ).replace('/programacion-tv/sexta', '/programacion-tv/sexta/2025-05-31')
  const results = await parser({
    content,
    channel,
    date: date.add(1, 'day'),
    request: responseRequest('sexta', '2025-05-31')
  })
  expect(results.map(program => program.title)).toEqual(['Noticias'])
})

it('rejects a stale channel redirected to the generic La 1 schedule before description requests', async () => {
  const warn = jest.spyOn(console, 'warn').mockImplementation(() => undefined)
  const content = '<html><head><link rel="canonical" href="https://www.movistarplus.es/programacion-tv"></head><body><div id="ele-1"><a href="/programa/la-1"><li class="title">Telediario</li><li class="time">20:00</li></a></div></body></html>'
  const results = await parser({
    content,
    channel: { site_id: 'parch', name: 'Paramount Channel' },
    date,
    request: { res: { responseUrl: 'https://www.movistarplus.es/programacion-tv' } }
  })
  expect(results).toEqual([])
  expect(axios.get).not.toHaveBeenCalled()
  expect(warn).toHaveBeenCalledWith(expect.stringContaining('canonical link is invalid'))
})

it('rejects a canonical for another channel and does not request descriptions', async () => {
  jest.spyOn(console, 'warn').mockImplementation(() => undefined)
  const content = page('parch', '<div id="ele-1"><a href="/programa/1"><li class="title">Show</li><li class="time">20:00</li></a></div>', 'tve')
  const results = await parser({
    content,
    channel: { site_id: 'parch' },
    date,
    request: responseRequest('parch')
  })
  expect(results).toEqual([])
  expect(axios.get).not.toHaveBeenCalled()
})

it('rejects a dated canonical for another channel', async () => {
  jest.spyOn(console, 'warn').mockImplementation(() => undefined)
  const content = page(
    'parch',
    '<div id="ele-1"><li class="title">Show</li><li class="time">20:00</li></div>',
    'tve/2025-05-31'
  )
  const results = await parser({
    content,
    channel: { site_id: 'parch' },
    date,
    request: responseRequest('parch')
  })
  expect(results).toEqual([])
  expect(axios.get).not.toHaveBeenCalled()
})

it('accepts La 1 when the requested site_id, canonical and final URL all match', async () => {
  axios.get.mockResolvedValue({ data: '' })
  const content = page('tve', '<div id="ele-1"><a><li class="title">La 1</li><li class="time">20:00</li></a></div>')
  const results = await parser({
    content,
    channel: { site_id: 'tve', name: 'LA 1' },
    date,
    request: responseRequest('tve')
  })
  expect(results).toHaveLength(1)
  expect(results[0].title).toBe('La 1')
})

it('accepts an empty schedule when the channel identity is valid', async () => {
  const results = await parser({
    content: page('sexta', ''),
    channel,
    date,
    request: responseRequest('sexta')
  })
  expect(results).toEqual([])
  expect(axios.get).not.toHaveBeenCalled()
})

it('uses a matching canonical when final response URL metadata is unavailable', async () => {
  const content = page('sexta', '<div id="ele-1"><li class="title">Noticias</li><li class="time">20:00</li></div>')
  const results = await parser({ content, channel, date })
  expect(results.map(program => program.title)).toEqual(['Noticias'])
})

it.each([
  ['missing', '<html><body><div id="ele-1"><li class="title">Show</li><li class="time">20:00</li></div></body></html>'],
  ['invalid', '<html><head><link rel="canonical" href="https://example.com/programacion-tv/sexta"></head><body><div id="ele-1"><li class="title">Show</li><li class="time">20:00</li></div></body></html>']
])('rejects a %s canonical without requesting programme descriptions', async (_label, content) => {
  jest.spyOn(console, 'warn').mockImplementation(() => undefined)
  const results = await parser({ content, channel, date, request: responseRequest('sexta') })
  expect(results).toEqual([])
  expect(axios.get).not.toHaveBeenCalled()
})

it('rejects a final URL for a different channel even when the canonical matches', async () => {
  jest.spyOn(console, 'warn').mockImplementation(() => undefined)
  const content = page('sexta', '<div id="ele-1"><li class="title">Show</li><li class="time">20:00</li></div>')
  const results = await parser({
    content,
    channel,
    date,
    request: responseRequest('tve')
  })
  expect(results).toEqual([])
  expect(axios.get).not.toHaveBeenCalled()
})

it('ignores generic and malformed schedule blocks', async () => {
  const content = `
    <div id="ele-1"><a href="/programa/1"><li class="title">Programación no disponible</li><li class="time">20:00</li></a></div>
    <div id="ele-2"><a href="/programa/2"><li class="title">Sin título</li><li class="time">20:30</li></a></div>
    <div id="ele-3"><a href="/programa/3"><li class="title">Noticia</li><li class="time">25:90</li></a></div>
  `
  await expect(parser({ content: page('sexta', content), channel, date, request: responseRequest('sexta') })).resolves.toEqual([])
})

it('drops explicit unavailable titles but uses their clock rows as end boundaries', async () => {
  axios.get.mockResolvedValue({ data: '' })
  const content = `
    <div id="ele-1"><a><li class="title">Programa válido</li><li class="time">12:00</li></a></div>
    <div id="ele-2"><a><li class="title">Sin programación</li><li class="time">13:00</li></a></div>
    <div id="ele-3"><a><li class="title">Programación no disponible</li><li class="time">13:30</li></a></div>
    <div id="ele-4"><a><li class="title">Sin título</li><li class="time">14:00</li></a></div>
    <div id="ele-5"><a><li class="title">Otro programa</li><li class="time">15:00</li></a></div>
  `
  const results = await parser({ content: page('sexta', content), channel, date, request: responseRequest('sexta') })
  expect(results.map(p => p.title)).toEqual(['Programa válido', 'Otro programa'])
  expect(results[0].stop.toJSON()).toBe('2025-05-30T11:00:00.000Z')
})

it('keeps time-bounded channel-title blocks for discovered channels', async () => {
  axios.get.mockResolvedValue({ data: '' })
  const channel = {
    name: 'M+ Vamos 2',
    _movistarDiscovered: true
  }
  const content = `
    <div id="ele-1"><a><li class="title">M+ Vamos 2</li><li class="time">10:00</li></a></div>
    <div id="ele-2"><a><li class="title">Partido de baloncesto</li><li class="time">12:00</li></a></div>
    <div id="ele-3"><a><li class="title">M+ Vamos 2</li><li class="time">14:00</li></a></div>
  `

  const results = await parser({ content: page('mplus2', content), channel: { ...channel, site_id: 'mplus2' }, date, request: responseRequest('mplus2') })
  expect(results.map(program => program.title)).toEqual([
    'M+ Vamos 2', 'Partido de baloncesto', 'M+ Vamos 2'
  ])
  expect(results[0].start.toJSON()).toBe('2025-05-30T08:00:00.000Z')
  expect(results[0].stop.toJSON()).toBe('2025-05-30T10:00:00.000Z')
})

it('assigns a leading late-night block to the previous day on a date page', async () => {
  axios.get.mockResolvedValue({ data: '' })
  const content = `
    <div id="ele-1"><a><li class="title">M+ Baloncesto</li><li class="time">23:20</li></a></div>
    <div id="ele-2"><a><li class="title">M+ Baloncesto</li><li class="time">06:10</li></a></div>
    <div id="ele-3"><a><li class="title">M+ Baloncesto</li><li class="time">18:10</li></a></div>
    <div id="ele-4"><a><li class="title">M+ Baloncesto</li><li class="time">00:00</li></a></div>
  `
  const results = await parser({ content: page('mbalct', content), channel: { site_id: 'mbalct', name: 'M+ Baloncesto', _movistarDiscovered: true }, request: responseRequest('mbalct', '2026-12-01'), date: dayjs.utc('2026-12-01') })
  expect(results.map(p => p.start.toJSON())).toEqual([
    '2026-11-30T22:20:00.000Z',
    '2026-12-01T05:10:00.000Z',
    '2026-12-01T17:10:00.000Z',
    '2026-12-01T23:00:00.000Z'
  ])
  expect(results.every(p => p.stop.isAfter(p.start))).toBe(true)
})

it('uses the requested date and advances the schedule over midnight', async () => {
  axios.get.mockResolvedValue({ data: '' })
  const content = `
    <div id="ele-1"><a><li class="title">Programa noche</li><li class="time">23:30</li></a></div>
    <div id="ele-2"><a><li class="title">Programa madrugada</li><li class="time">00:15</li></a></div>
  `
  const results = await parser({ content: page('sexta', content), channel, request: responseRequest('sexta', '2025-06-01'), date: dayjs.utc('2025-06-01') })

  expect(results[0].start.toJSON()).toBe('2025-06-01T21:30:00.000Z')
  expect(results[0].stop.toJSON()).toBe('2025-06-01T22:15:00.000Z')
  expect(results[1].start.toJSON()).toBe('2025-06-01T22:15:00.000Z')
  expect(results[1].stop.toJSON()).toBe('2025-06-02T00:15:00.000Z')
})
