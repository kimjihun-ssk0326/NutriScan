// "내가 먹은 음식" 기록 화면
//
// GET /records 로 내 분석 기록을 불러와 사진 카드 3열 격자로 보여 주고,
// 카드를 누르면 상세 화면(사진·칼로리·탄단지)을 띄운다.
// DELETE /records/{record_id} 로 1건씩 지운다 (사진도 함께 삭제).
// 사진은 서버가 붙여 주는 15분짜리 링크(image_url)로만 불러온다.
// 기록은 서버(Analyze Lambda)가 실제 AI 결과마다 저장한다.
// 외부 응답은 innerHTML이 아니라 textContent로만 넣는다.

import { FOOD_NAMES } from './food-names.js'
import { MACROS, LIMITS, factsRows, hasLimits, formatAmount, dailyPercent, DAILY_NOTE } from './nutrients.js'

const PAGE_SIZE = 50

const REJECT_LABELS = {
  not_food: '음식 아님',
  low_confidence: '판별 어려움'
}

function el(tag, className, text) {
  const node = document.createElement(tag)
  if (className) node.className = className
  if (text !== undefined) node.textContent = text
  return node
}

function round1(value) {
  return Math.round(value * 10) / 10
}

// 1인분 값이 있으면 그 값, 없으면(이전 기록) 100g 기준 값
function servingOf(record) {
  return record.nutrition?.serving ?? record.nutrition ?? {}
}

function isToday(iso) {
  const d = new Date(iso)
  const now = new Date()
  return d.getFullYear() === now.getFullYear() &&
    d.getMonth() === now.getMonth() &&
    d.getDate() === now.getDate()
}

function formatDateTime(iso) {
  const d = new Date(iso)
  const pad = (n) => String(n).padStart(2, '0')
  return `${d.getMonth() + 1}월 ${d.getDate()}일 ${pad(d.getHours())}:${pad(d.getMinutes())}`
}

const WEEKDAYS = ['일', '월', '화', '수', '목', '금', '토']

export function initRecords(container, { apiUrl, getIdToken, summaryContainer }) {
  container.innerHTML = `
    <div class="card-head">
      <h2>기록 <span class="records-count"></span></h2>
      <button class="text-btn records-sort" type="button" hidden>최근순</button>
    </div>
    <ul class="food-grid"></ul>
    <p class="records-empty" hidden>아직 기록이 없어요. 사진을 분석하면 여기에 모여요.</p>
    <button class="secondary-btn records-more" type="button" hidden>더 보기</button>
    <p class="records-status" role="status"></p>
  `

  const summaryBox = summaryContainer ?? container.appendChild(el('div'))
  const grid = container.querySelector('.food-grid')
  const countLabel = container.querySelector('.records-count')
  const sortBtn = container.querySelector('.records-sort')
  const empty = container.querySelector('.records-empty')
  const moreBtn = container.querySelector('.records-more')
  const status = container.querySelector('.records-status')

  // 카드를 누르면 뜨는 상세 화면
  const modal = el('div', 'food-modal')
  modal.hidden = true
  const sheet = el('div', 'food-sheet')
  sheet.setAttribute('role', 'dialog')
  sheet.setAttribute('aria-modal', 'true')
  modal.append(sheet)
  document.body.append(modal)

  let records = []
  let nextCursor = null
  let loading = false
  let sortByKcal = false
  let lastTile = null

  async function request(path, options = {}) {
    const token = await getIdToken()
    if (!token) throw new Error('로그인이 필요합니다.')

    const res = await fetch(`${apiUrl}${path}`, {
      ...options,
      headers: { Authorization: `Bearer ${token}` }
    })

    const body = await res.json().catch(() => ({}))

    if (!res.ok) {
      throw new Error(body.error?.message || `요청 실패 (HTTP ${res.status})`)
    }

    return body
  }

  // 오늘 먹은 양: 큰 칼로리 숫자 + 탄·단·지 비율 막대
  function renderSummary() {
    const today = records.filter((r) => r.status === 'success' && isToday(r.created_at))
    const sum = (key) => round1(today.reduce((acc, r) => acc + (servingOf(r)[key] ?? 0), 0))
    const now = new Date()

    summaryBox.replaceChildren()

    const head = el('div', 'today-head')
    head.append(
      el('h2', null, '오늘'),
      el('span', 'today-date', `${now.getMonth() + 1}월 ${now.getDate()}일 ${WEEKDAYS[now.getDay()]}요일`)
    )

    const kcal = el('p', 'today-kcal', `${Math.round(sum('kcal')).toLocaleString('ko-KR')}`)
    kcal.append(el('span', null, ' kcal'))
    const count = el('p', 'today-count', today.length
      ? `${today.length}개 음식 · 1인분 기준`
      : '아직 기록한 음식이 없어요')

    const grams = MACROS.map((m) => sum(m.key))
    const energy = MACROS.reduce((acc, m, i) => acc + grams[i] * m.factor, 0)

    const bar = el('div', 'macro-bar')
    const legend = el('ul', 'macro-legend')
    MACROS.forEach((m, i) => {
      const seg = el('i', m.cls)
      seg.style.width = energy ? `${(grams[i] * m.factor / energy) * 100}%` : '0'
      bar.append(seg)

      const item = el('li', m.cls)
      item.append(el('span', 'macro-name', m.label), el('span', 'macro-value', `${grams[i]} g`))
      legend.append(item)
    })
    if (!energy) bar.classList.add('empty')

    summaryBox.append(head, kcal, count, bar, legend)

    // 당류·나트륨: 값이 있는 기록만 더하고, 하루 기준치 대비로 보여 준다
    const withLimits = today.filter((r) => hasLimits(servingOf(r)))
    if (withLimits.length) {
      const limits = el('ul', 'today-limits')
      LIMITS.forEach((l) => {
        const total = withLimits.reduce((acc, r) => acc + (servingOf(r)[l.key] ?? 0), 0)
        const pct = dailyPercent(total, l)
        const item = el('li', pct >= 100 ? `${l.cls} over` : l.cls)
        const top = el('div', 'limit-top')
        top.append(el('span', 'limit-name', l.label), el('span', 'limit-value', formatAmount(total, l)))
        const meter = el('span', 'limit-bar')
        const fill = el('i')
        fill.style.width = `${Math.min(pct, 100)}%`
        meter.append(fill)
        item.append(top, meter, el('span', 'limit-pct', `하루 기준치의 ${pct}%`))
        limits.append(item)
      })
      summaryBox.append(limits)
      if (withLimits.length < today.length) {
        summaryBox.append(el('p', 'today-note', `당류·나트륨은 값이 있는 ${withLimits.length}개 음식만 더했어요`))
      }
    }
  }

  function nameOf(record) {
    if (record.status === 'success') {
      return record.name_ko || FOOD_NAMES[record.food_id] || record.food_id
    }
    return REJECT_LABELS[record.status] || record.status
  }

  function candidateOf(record) {
    if (record.status !== 'low_confidence') return null
    const c = (record.top_k || []).find((k) => FOOD_NAMES[k.food_id])
    return c ? FOOD_NAMES[c.food_id] : null
  }

  // 사진 원형. 링크가 없거나 만료되면 이름 첫 글자로 대신한다.
  function photo(record, className) {
    const box = el('div', className)
    const ok = record.status === 'success'
    const fallback = () => box.replaceChildren(el('span', ok ? 'photo-fallback' : 'photo-fallback muted', ok ? nameOf(record).slice(0, 1) : '?'))

    if (record.image_url) {
      const img = el('img')
      img.alt = ''
      img.loading = 'lazy'
      img.decoding = 'async'
      img.referrerPolicy = 'no-referrer'
      img.addEventListener('error', fallback, { once: true })
      img.src = record.image_url
      box.append(img)
    } else {
      fallback()
    }
    return box
  }

  function renderTile(record) {
    const ok = record.status === 'success'
    const li = el('li')
    const tile = el('button', ok ? 'food-tile' : 'food-tile rejected')
    tile.type = 'button'

    const kcal = el('span', 'tile-kcal')
    kcal.append(el('small', null, 'kcal'), document.createTextNode(ok ? ` ${servingOf(record).kcal ?? '–'}` : ' –'))

    const bar = el('span', 'tile-bar')
    const fill = el('i')
    fill.style.width = `${Math.round((record.confidence ?? 0) * 100)}%`
    bar.append(fill)

    tile.append(kcal, photo(record, 'tile-photo'), el('span', 'tile-name', nameOf(record)), bar)
    tile.setAttribute('aria-label', `${nameOf(record)}, ${ok ? `${servingOf(record).kcal} kcal` : '칼로리 없음'}, ${formatDateTime(record.created_at)}`)
    tile.addEventListener('click', () => openDetail(record, tile))

    li.append(tile)
    return li
  }

  function openDetail(record, tile) {
    lastTile = tile
    const ok = record.status === 'success'
    const serving = servingOf(record)

    const close = el('button', 'close-sheet', '✕')
    close.type = 'button'
    close.setAttribute('aria-label', '닫기')
    close.addEventListener('click', closeDetail)

    const head = el('div', 'detail-head')
    const titleBox = el('div')
    const title = el('h3', null, nameOf(record))
    title.id = 'foodDetailTitle'
    titleBox.append(title, el('p', 'detail-time', formatDateTime(record.created_at)))
    head.append(titleBox)
    if (ok) {
      const kcal = el('p', 'facts-kcal', `${serving.kcal}`)
      kcal.append(el('span', null, 'kcal'))
      head.append(kcal)
    }

    const parts = [photo(record, 'detail-photo'), head]

    if (ok) parts.push(factsRows(serving))

    const meta = []
    if (ok && record.nutrition?.serving?.label) meta.push(`${record.nutrition.serving.label} 기준`)
    meta.push(`AI 신뢰도 ${((record.confidence ?? 0) * 100).toFixed(0)}%`)
    if (!ok && candidateOf(record)) meta.push(`후보 ${candidateOf(record)}`)
    parts.push(el('p', 'detail-meta', meta.join(' · ')))
    if (ok && hasLimits(serving)) parts.push(el('p', 'detail-meta', DAILY_NOTE))

    const del = el('button', 'detail-delete', '기록 삭제')
    del.type = 'button'
    del.addEventListener('click', () => remove(record, del))
    parts.push(del)

    sheet.setAttribute('aria-labelledby', 'foodDetailTitle')
    sheet.replaceChildren(close, ...parts)
    modal.hidden = false
    document.body.classList.add('sheet-open')
    close.focus({ preventScroll: true })
  }

  function closeDetail() {
    if (modal.hidden) return
    modal.hidden = true
    sheet.replaceChildren()
    document.body.classList.remove('sheet-open')
    if (lastTile?.isConnected) lastTile.focus({ preventScroll: true })
  }

  modal.addEventListener('click', (event) => {
    if (event.target === modal) closeDetail()
  })
  document.addEventListener('keydown', (event) => {
    if (event.key === 'Escape') closeDetail()
  })

  function sorted() {
    if (!sortByKcal) return records
    const kcal = (r) => (r.status === 'success' ? servingOf(r).kcal ?? 0 : -1)
    return [...records].sort((a, b) => kcal(b) - kcal(a))
  }

  function render() {
    renderSummary()
    grid.replaceChildren(...sorted().map(renderTile))
    countLabel.textContent = records.length ? `${records.length}` : ''
    sortBtn.hidden = records.length < 2
    sortBtn.textContent = sortByKcal ? '칼로리순' : '최근순'
    empty.hidden = records.length > 0
    moreBtn.hidden = !nextCursor
  }

  async function load(append = false) {
    if (loading) return
    loading = true
    status.textContent = ''

    try {
      const query = new URLSearchParams({ limit: String(PAGE_SIZE) })
      if (append && nextCursor) query.set('cursor', nextCursor)

      const body = await request(`/records?${query}`)

      records = append ? records.concat(body.records) : body.records
      nextCursor = body.next_cursor
      render()
    } catch (error) {
      status.textContent = error.message
    } finally {
      loading = false
    }
  }

  async function remove(record, button) {
    if (!window.confirm('이 기록과 사진을 삭제할까요?')) return

    button.disabled = true

    try {
      await request(`/records/${encodeURIComponent(record.record_id)}`, { method: 'DELETE' })
      records = records.filter((r) => r.record_id !== record.record_id)
      closeDetail()
      render()
    } catch (error) {
      button.disabled = false
      status.textContent = error.message
    }
  }

  sortBtn.addEventListener('click', () => {
    sortByKcal = !sortByKcal
    render()
  })
  moreBtn.addEventListener('click', () => load(true))

  return {
    refresh: () => load(),
    clear() {
      closeDetail()
      records = []
      nextCursor = null
      grid.replaceChildren()
      countLabel.textContent = ''
      sortBtn.hidden = true
      summaryBox.replaceChildren()
      status.textContent = ''
    }
  }
}
