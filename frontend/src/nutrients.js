// 영양소 표시 공통 (분석 결과 카드, 기록 상세, 오늘 요약)
//
// 탄·단·지 막대: 칼로리에서 차지하는 비율 (탄수화물·단백질 4 kcal/g, 지방 9 kcal/g)
// 당류·나트륨 막대: 하루 영양성분 기준치 대비 비율
//   (식품의약품안전처 「식품등의 표시기준」 1일 영양성분 기준치: 당류 100 g, 나트륨 2,000 mg)
// 당류·나트륨은 K-FCDB에 값이 있는 음식만 들어 있다. 값이 없으면 그 줄을 보여 주지 않는다.

export const MACROS = [
  { key: 'carbs_g', label: '탄수화물', cls: 'carbs', factor: 4 },
  { key: 'protein_g', label: '단백질', cls: 'protein', factor: 4 },
  { key: 'fat_g', label: '지방', cls: 'fat', factor: 9 }
]

export const LIMITS = [
  { key: 'sugars_g', label: '당류', cls: 'sugars', unit: 'g', daily: 100, digits: 1 },
  { key: 'sodium_mg', label: '나트륨', cls: 'sodium', unit: 'mg', daily: 2000, digits: 0 }
]

export const DAILY_NOTE = '당류·나트륨 %는 하루 기준치(당류 100 g, 나트륨 2,000 mg) 대비'

function el(tag, className, text) {
  const node = document.createElement(tag)
  if (className) node.className = className
  if (text !== undefined) node.textContent = text
  return node
}

export function formatAmount(value, limit) {
  const rounded = limit.digits ? Math.round(value * 10) / 10 : Math.round(value)
  return `${rounded.toLocaleString('ko-KR')} ${limit.unit}`
}

export function dailyPercent(value, limit) {
  return Math.round((value / limit.daily) * 100)
}

export function hasLimits(values) {
  return LIMITS.some((l) => typeof values?.[l.key] === 'number')
}

// 영양정보 표 줄들: 탄·단·지 3줄 + (값이 있으면) 당류·나트륨
export function factsRows(values) {
  const list = el('ul', 'facts-rows')
  const energy = MACROS.reduce((acc, m) => acc + (values[m.key] ?? 0) * m.factor, 0)

  MACROS.forEach((m) => {
    const grams = values[m.key] ?? 0
    const row = el('li', `facts-row ${m.cls}`)
    const bar = el('span', 'facts-bar')
    const fill = el('i')
    fill.style.width = energy ? `${Math.round((grams * m.factor / energy) * 100)}%` : '0'
    bar.append(fill)
    row.append(el('span', null, m.label), bar, el('span', 'facts-value', `${Math.round(grams * 10) / 10} g`))
    list.append(row)
  })

  LIMITS.forEach((l) => {
    const value = values[l.key]
    if (typeof value !== 'number') return

    const pct = dailyPercent(value, l)
    const row = el('li', `facts-row limit ${l.cls}`)
    if (!list.querySelector('.limit')) row.classList.add('limit-first')
    if (pct >= 100) row.classList.add('over')

    const bar = el('span', 'facts-bar')
    const fill = el('i')
    fill.style.width = `${Math.min(pct, 100)}%`
    bar.append(fill)

    const v = el('span', 'facts-value', formatAmount(value, l))
    v.append(el('small', null, ` ${pct}%`))
    row.append(el('span', null, l.label), bar, v)
    list.append(row)
  })

  return list
}
