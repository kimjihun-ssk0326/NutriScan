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

function formatTime(iso) {
  const d = new Date(iso)
  const pad = (n) => String(n).padStart(2, '0')
  return `${d.getMonth() + 1}/${d.getDate()} ${pad(d.getHours())}:${pad(d.getMinutes())}`
}

export function initRecords(container, { apiUrl, getIdToken }) {
  container.innerHTML = `
    <div class="records-head">
      <h2>내가 먹은 음식</h2>
      <button class="records-refresh" type="button">새로고침</button>
    </div>
    <div class="records-summary"></div>
    <ul class="records-list"></ul>
    <p class="records-empty" hidden>아직 기록이 없습니다. 음식 사진을 분석하면 자동으로 저장됩니다.</p>
    <button class="records-more" type="button" hidden>더 보기</button>
    <p class="records-status" role="status"></p>
  `

  const summaryBox = container.querySelector('.records-summary')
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

  function renderSummary() {
    const today = records.filter((r) => r.status === 'success' && isToday(r.created_at))
    const sum = (key) => round1(today.reduce((acc, r) => acc + (servingOf(r)[key] ?? 0), 0))

    summaryBox.replaceChildren()

    const title = el('p', 'records-summary-title', `오늘 ${today.length}개 음식`)
    const kcal = el('p', 'records-summary-kcal', `${sum('kcal')} kcal`)
    const macros = el('p', 'records-summary-macros',
      `탄수화물 ${sum('carbs_g')} g · 단백질 ${sum('protein_g')} g · 지방 ${sum('fat_g')} g`)
    const note = el('small', 'records-summary-note', '각 음식 1인분(식품영양성분 DB 식품중량) 기준 합계입니다.')

    summaryBox.append(title, kcal, macros, note)
  }

  function renderItem(record) {
    const li = el('li', 'record-item')
    const ok = record.status === 'success'
    if (!ok) li.classList.add('rejected')

    const main = el('div', 'record-main')
    main.append(el('span', 'record-time', formatTime(record.created_at)))

    let name
    if (ok) {
      name = record.name_ko || FOOD_NAMES[record.food_id] || record.food_id
    } else {
      name = REJECT_LABELS[record.status] || record.status
      const candidate = (record.top_k || []).find((c) => FOOD_NAMES[c.food_id])
      if (record.status === 'low_confidence' && candidate) {
        name += ` (후보: ${FOOD_NAMES[candidate.food_id]})`
      }
    }
    main.append(el('span', 'record-name', name))

    if (ok) {
      const serving = record.nutrition?.serving
      main.append(el('span', 'record-kcal', `${servingOf(record).kcal} kcal`))
      if (serving) main.append(el('span', 'record-serving', serving.label))
    }

    const meta = el('div', 'record-meta',
      `AI 신뢰도 ${(record.confidence * 100).toFixed(1)}% · 모델 ${record.model_version}`)

    const del = el('button', 'record-delete', '삭제')
    del.type = 'button'
    del.setAttribute('aria-label', `${name} 기록 삭제`)
    del.addEventListener('click', () => remove(record, del))

    li.append(main, meta, del)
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
    status.textContent = '기록을 불러오는 중...'

    try {
      const query = new URLSearchParams({ limit: String(PAGE_SIZE) })
      if (append && nextCursor) query.set('cursor', nextCursor)

      const body = await request(`/records?${query}`)

      records = append ? records.concat(body.records) : body.records
      nextCursor = body.next_cursor
      render()
      status.textContent = ''
    } catch (error) {
      status.textContent = `❌ ${error.message}`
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
      status.textContent = `❌ ${error.message}`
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
