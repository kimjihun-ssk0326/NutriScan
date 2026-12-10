// "내가 먹은 음식" 기록 화면
//
// GET /records 로 내 분석 기록을 최신순으로 불러오고,
// DELETE /records/{record_id} 로 1건씩 지운다 (사진도 함께 삭제).
// 기록은 서버(Analyze Lambda)가 실제 AI 결과마다 저장한다.
// 외부 응답은 innerHTML이 아니라 textContent로만 넣는다.

import { FOOD_NAMES } from './food-names.js'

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

// 오늘 기록은 시각만, 이전 기록은 날짜만
function formatTime(iso) {
  const d = new Date(iso)
  const pad = (n) => String(n).padStart(2, '0')
  return isToday(iso)
    ? `${pad(d.getHours())}:${pad(d.getMinutes())}`
    : `${d.getMonth() + 1}/${d.getDate()}`
}

const WEEKDAYS = ['일', '월', '화', '수', '목', '금', '토']

// 칼로리 기여 비율 (탄수화물·단백질 4 kcal/g, 지방 9 kcal/g)
const MACROS = [
  { key: 'carbs_g', label: '탄수화물', cls: 'carbs', factor: 4 },
  { key: 'protein_g', label: '단백질', cls: 'protein', factor: 4 },
  { key: 'fat_g', label: '지방', cls: 'fat', factor: 9 }
]

export function initRecords(container, { apiUrl, getIdToken, summaryContainer }) {
  container.innerHTML = `
    <div class="card-head">
      <h2>기록</h2>
      <button class="text-btn records-refresh" type="button">새로고침</button>
    </div>
    <ul class="records-list"></ul>
    <p class="records-empty" hidden>아직 기록이 없어요. 사진을 분석하면 자동으로 저장돼요.</p>
    <button class="secondary-btn records-more" type="button" hidden>더 보기</button>
    <p class="records-status" role="status"></p>
  `

  const summaryBox = summaryContainer ?? container.appendChild(el('div'))
  const list = container.querySelector('.records-list')
  const empty = container.querySelector('.records-empty')
  const moreBtn = container.querySelector('.records-more')
  const status = container.querySelector('.records-status')

  let records = []
  let nextCursor = null
  let loading = false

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
  }

  function renderItem(record) {
    const li = el('li', 'record-item')
    const ok = record.status === 'success'
    if (!ok) li.classList.add('rejected')

    let name
    if (ok) {
      name = record.name_ko || FOOD_NAMES[record.food_id] || record.food_id
    } else {
      name = REJECT_LABELS[record.status] || record.status
      const candidate = (record.top_k || []).find((c) => FOOD_NAMES[c.food_id])
      if (record.status === 'low_confidence' && candidate) {
        name += ` · 후보 ${FOOD_NAMES[candidate.food_id]}`
      }
    }

    const time = el('span', 'record-time', formatTime(record.created_at))

    const body = el('div', 'record-body')
    body.append(el('span', 'record-name', name))
    const serving = record.nutrition?.serving
    const metaParts = []
    if (ok && serving) metaParts.push(serving.label)
    metaParts.push(`신뢰도 ${(record.confidence * 100).toFixed(0)}%`)
    body.append(el('span', 'record-meta', metaParts.join(' · ')))

    const kcal = el('span', 'record-kcal', ok ? `${servingOf(record).kcal}` : '–')
    if (ok) kcal.append(el('small', null, ' kcal'))

    const del = el('button', 'record-delete', '삭제')
    del.type = 'button'
    del.setAttribute('aria-label', `${name} 기록 삭제`)
    del.addEventListener('click', () => remove(record, del))

    li.append(time, body, kcal, del)
    li.title = `모델 ${record.model_version}`
    return li
  }

  function render() {
    renderSummary()
    list.replaceChildren(...records.map(renderItem))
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
      status.textContent = ''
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
      render()
      status.textContent = '기록을 삭제했습니다.'
    } catch (error) {
      button.disabled = false
      status.textContent = error.message
    }
  }

  container.querySelector('.records-refresh').addEventListener('click', () => load())
  moreBtn.addEventListener('click', () => load(true))

  return {
    refresh: () => load(),
    clear() {
      records = []
      nextCursor = null
      list.replaceChildren()
      summaryBox.replaceChildren()
      status.textContent = ''
    }
  }
}
