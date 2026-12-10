import { login, logout, getUser, getIdToken, register, confirmRegistration, resendCode } from './auth.js'
import './style.css'
import { FOOD_NAMES } from './food-names.js'
import { prepareImage, ImagePrepError } from './image-prep.js'
import { factsRows, hasLimits, DAILY_NOTE } from './nutrients.js'
import { initRecords } from './records.js'
import logoUrl from './assets/nutriscan-icon.svg'

// AWS API Gateway 주소
const API_URL =
  'https://k1tarcry5a.execute-api.ap-northeast-2.amazonaws.com'

// ================================
// 1. NutriScan 화면 구성
// ================================

const ICON_CAMERA = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 8.5A1.5 1.5 0 0 1 5.5 7h2.1l1.4-2h6l1.4 2h2.1A1.5 1.5 0 0 1 20 8.5v9a1.5 1.5 0 0 1-1.5 1.5h-13A1.5 1.5 0 0 1 4 17.5z"/><circle cx="12" cy="12.5" r="3.5"/></svg>'
const ICON_IMAGE = '<svg viewBox="0 0 24 24" aria-hidden="true"><rect x="4" y="5" width="16" height="14" rx="2"/><circle cx="9" cy="10" r="1.6"/><path d="m5 17 4.5-4.5 3 3L15 13l4 4"/></svg>'

document.querySelector('#app').innerHTML = `
  <div class="app">
    <header class="header">
      <div class="logo">
        <img src="${logoUrl}" alt="" class="logo-icon">
        <span class="logo-text">Nutri<span>Scan</span></span>
      </div>
      <button class="login-btn" id="loginBtn" type="button">로그인</button>
    </header>

    <main class="main">
      <section class="intro" id="introCard">
        <h1>먹은 음식을 사진으로 기록해요</h1>
        <p>사진 한 장이면 메뉴를 알아보고 1인분 칼로리와 탄수화물·단백질·지방을 계산해 줘요.</p>
        <button class="primary-btn" id="introLoginBtn" type="button">로그인하고 시작하기</button>
      </section>

      <section class="today" id="todayCard" hidden></section>

      <section class="card upload-card">
        <div class="card-head">
          <h2>사진으로 분석</h2>
        </div>

        <div class="upload-area" id="uploadArea">
          <input type="file" id="imageInput" accept="image/*" hidden>
          <!-- capture: 휴대폰(웹·안드로이드 앱)에서 카메라를 바로 연다 -->
          <input type="file" id="cameraInput" accept="image/*" capture="environment" hidden>

          <div class="pick-buttons">
            <button class="pick-btn primary" id="cameraBtn" type="button">${ICON_CAMERA}<span>카메라로 찍기</span></button>
            <button class="pick-btn" id="selectBtn" type="button">${ICON_IMAGE}<span>앨범에서 선택</span></button>
          </div>
        </div>

        <div class="preview-area" id="previewArea" hidden>
          <img id="previewImage" alt="고른 음식 사진">
          <div class="preview-actions">
            <button class="text-btn" id="recaptureBtn" type="button">다시 찍기</button>
            <button class="text-btn" id="changeBtn" type="button">다른 사진</button>
          </div>
        </div>

        <button class="primary-btn analyze-btn" id="analyzeBtn" type="button" disabled>분석하기</button>

        <p class="status" id="statusText" role="status"></p>
      </section>

      <section class="card records-card" id="recordsCard" hidden></section>
    </main>

    <footer class="footer">
      영양정보 출처: 식품의약품안전처 식품영양성분 데이터베이스
    </footer>
  </div>
`

// ================================
// 2. HTML 요소 가져오기
// ================================

const imageInput = document.querySelector('#imageInput')
const cameraInput = document.querySelector('#cameraInput')
const selectBtn = document.querySelector('#selectBtn')
const cameraBtn = document.querySelector('#cameraBtn')
const changeBtn = document.querySelector('#changeBtn')
const recaptureBtn = document.querySelector('#recaptureBtn')
const analyzeBtn = document.querySelector('#analyzeBtn')

const previewArea = document.querySelector('#previewArea')
const uploadArea = document.querySelector('#uploadArea')
const previewImage = document.querySelector('#previewImage')
const statusText = document.querySelector('#statusText')

const loginBtn = document.querySelector('#loginBtn')

// "내가 먹은 음식" 기록 (로그인했을 때만 보임)
const recordsCard = document.querySelector('#recordsCard')
const todayCard = document.querySelector('#todayCard')
const introCard = document.querySelector('#introCard')
const recordsView = initRecords(recordsCard, {
  apiUrl: API_URL,
  getIdToken,
  summaryContainer: todayCard
})

function showRecords(signedIn) {
  recordsCard.hidden = !signedIn
  todayCard.hidden = !signedIn
  introCard.hidden = signedIn

  if (signedIn) {
    recordsView.refresh()
  } else {
    recordsView.clear()
  }
}

let selectedFile = null
let previewUrl = null
let isUploading = false
let prepareSeq = 0 // 사진을 연달아 고를 때 마지막 선택만 반영

// 이전 분석 카드와 안내 메시지 제거
function clearAnalysisResult() {
  document.querySelector('.nutrition-result')?.remove()
  document.querySelector('.analysis-detail')?.remove()
}

// HTML 문자열로 외부 응답을 삽입하지 않고 textContent만 사용
function addResultMessage(message, isDemo = false) {
  const box = document.createElement('div')
  box.className = 'analysis-detail'

  const p = document.createElement('p')
  p.textContent = message
  box.appendChild(p)

  if (isDemo) {
    const hint = document.createElement('small')
    hint.textContent = '개발용 모의 결과이며 실제 AI 판별이 아닙니다.'
    box.appendChild(hint)
  }

  document.querySelector('.upload-card').appendChild(box)
}

// ================================
// 3. 이미지 선택 및 미리보기
// ================================

selectBtn.addEventListener('click', () => {
  imageInput.click()
})

cameraBtn.addEventListener('click', () => {
  cameraInput.click()
})

changeBtn.addEventListener('click', () => {
  if (!isUploading) {
    imageInput.click()
  }
})

recaptureBtn.addEventListener('click', () => {
  if (!isUploading) {
    cameraInput.click()
  }
})

imageInput.addEventListener('change', () => handlePickedFile(imageInput))
cameraInput.addEventListener('change', () => handlePickedFile(cameraInput))

// 앨범·카메라 어느 쪽으로 골라도 같은 준비 과정을 거친다
async function handlePickedFile(input) {
  if (isUploading) return

  const file = input.files[0]

  // 같은 파일을 다시 선택할 수 있도록 초기화
  input.value = ''

  if (!file) return

  // 새 사진 선택 시 이전 분석 결과 제거
  clearAnalysisResult()

  // 이전 이미지 상태 초기화
  selectedFile = null
  analyzeBtn.disabled = true

  const seq = ++prepareSeq
  statusText.textContent = '사진을 준비하고 있습니다...'

  let prepared

  try {
    // 30MB 이하 사진을 받아서, 2MB가 넘으면 브라우저에서 JPEG로 줄인다.
    prepared = await prepareImage(file)
  } catch (error) {
    if (seq !== prepareSeq) return

    console.error('사진 준비 오류:', error)
    statusText.textContent =
      error instanceof ImagePrepError
        ? error.message
        : '사진을 열지 못했어요. 다른 사진을 골라 주세요.'
    return
  }

  // 준비하는 동안 다른 사진을 골랐거나 업로드가 시작되었으면 무시
  if (seq !== prepareSeq || isUploading) return

  // 이전 미리보기 URL 해제
  if (previewUrl) {
    URL.revokeObjectURL(previewUrl)
  }

  selectedFile = prepared.file
  previewUrl = URL.createObjectURL(prepared.file)

  previewImage.src = previewUrl

  uploadArea.hidden = true
  previewArea.hidden = false

  analyzeBtn.disabled = false

  statusText.textContent = ''
}

// ================================
// 4. AWS S3 이미지 업로드
// ================================

analyzeBtn.addEventListener('click', async () => {
  if (!selectedFile || isUploading) return

  // 새 분석 시작 시 이전 결과 제거
  clearAnalysisResult()

  isUploading = true
  analyzeBtn.disabled = true
  changeBtn.disabled = true
  recaptureBtn.disabled = true

  statusText.textContent = '업로드 준비 중...'

  try {
    // ① Cognito JWT 가져오기
    const token = await getIdToken()

    if (!token) {
      statusText.textContent =
        '먼저 로그인해 주세요.'
      return
    }

    // ② API Gateway에 Presigned POST 요청
    statusText.textContent =
      '사진을 올리는 중...'

    const presignResponse = await fetch(
      `${API_URL}/uploads/presign`,
      {
        method: 'POST',
        headers: {
          'Authorization': `Bearer ${token}`,
          'Content-Type': 'application/json'
        },
        body: JSON.stringify({
          content_type: selectedFile.type
        })
      }
    )

    if (!presignResponse.ok) {
      throw new Error(
        `업로드 URL 발급 실패 (HTTP ${presignResponse.status})`
      )
    }

    const presign = await presignResponse.json()

    if (
      !presign.upload_url ||
      !presign.fields ||
      !presign.s3_key
    ) {
      throw new Error('잘못된 업로드 URL 응답입니다.')
    }

    // ③ S3 Presigned POST 구성
    const formData = new FormData()

    Object.entries(presign.fields).forEach(([key, value]) => {
      formData.append(key, value)
    })

    // 파일은 반드시 마지막에 추가
    formData.append('file', selectedFile)

    // ④ AWS S3에 직접 업로드
    statusText.textContent =
      '사진을 올리는 중...'

    const uploadResponse = await fetch(
      presign.upload_url,
      {
        method: 'POST',
        body: formData
      }
    )

    if (!uploadResponse.ok) {
      throw new Error(
        `S3 업로드 실패 (HTTP ${uploadResponse.status})`
      )
    }

    // ⑤ S3 업로드 성공
    console.log('S3 upload successful:', presign.s3_key)

    // ⑥ Analyze Lambda 호출
    statusText.textContent =
      '음식을 알아보는 중이에요. 첫 분석은 30초까지 걸릴 수 있어요.'

    const analyzeResponse = await fetch(
      `${API_URL}/analyze`,
      {
        method: 'POST',
        headers: {
          'Authorization': `Bearer ${token}`,
          'Content-Type': 'application/json'
        },
        body: JSON.stringify({
          s3_key: presign.s3_key
        })
      }
    )

    let analyzeResult = await analyzeResponse.json()
    let resultOk = analyzeResponse.ok

    // =====================================
    // 개발용 모의 AI 결과 테스트
    // =====================================
    // ?mock=true
    // ?mock=not_food
    // ?mock=low_confidence
    //
    // 실제 배포 빌드에서는 작동하지 않음

    const mockKind = import.meta.env.DEV
      ? new URLSearchParams(window.location.search).get('mock')
      : null

    const isMock = Boolean(
      mockKind &&
      ['true', 'not_food', 'low_confidence'].includes(mockKind)
    )

    // API 호출과 이미지 검증이 성공한 경우에만 모의 결과 표시
    if (
      isMock &&
      analyzeResponse.ok &&
      analyzeResult.status === 'image_validated'
    ) {
      if (mockKind === 'true') {
        analyzeResult = {
          status: 'success',
          food_id: 'bibimbap',
          confidence: 0.9312,
          nutrition: {
            food_id: 'bibimbap',
            name_ko: '비빔밥',
            basis: '100g',
            kcal: 142,
            carbs_g: 18.84,
            protein_g: 6.86,
            fat_g: 4.32,
            serving: {
              label: '1인분 450g',
              kcal: 639,
              carbs_g: 84.8,
              protein_g: 30.9,
              fat_g: 19.4,
              sugars_g: 9.7,
              sodium_mg: 1355
            }
          }
        }
      } else {
        analyzeResult = {
          error: {
            type: mockKind === 'not_food'
              ? 'NOT_FOOD'
              : 'LOW_CONFIDENCE',

            message: mockKind === 'not_food'
              ? '음식 사진이 아닙니다.'
              : '음식을 정확하게 판단하기 어렵습니다.'
          }
        }

        resultOk = false
      }
    }

    // =====================================
    // ⑦ HTTP 422 등 분석 오류 처리
    // =====================================

    if (!resultOk) {
      const errorType = analyzeResult.error?.type

      const errorMessage =
        analyzeResult.error?.message ||
        `분석 요청 실패 (HTTP ${analyzeResponse.status})`

      if (errorType === 'NOT_FOOD') {
        statusText.textContent =
          '음식이 아닌 사진으로 판단했어요.'

        addResultMessage(
          '음식이 나온 사진을 선택한 뒤 다시 시도해 주세요.',
          isMock
        )

      } else if (errorType === 'LOW_CONFIDENCE') {
        statusText.textContent =
          '어떤 음식인지 확실하지 않아요.'

        // 후보만 안내하고 영양정보는 붙이지 않는다 (docs/ai-inference-contract.md 3절)
        const candidates = (analyzeResult.model_result?.top_k ?? [])
          .filter((item) => FOOD_NAMES[item.food_id])
          .slice(0, 2)
          .map((item) =>
            `${FOOD_NAMES[item.food_id]} ${(item.confidence * 100).toFixed(0)}%`
          )

        addResultMessage(
          candidates.length
            ? `가능성이 있는 음식: ${candidates.join(', ')}. 음식이 선명하게 보이는 사진으로 다시 시도해 주세요.`
            : '음식이 선명하게 보이는 사진으로 다시 시도해 주세요.',
          isMock
        )

      } else {
        statusText.textContent = errorMessage
      }

      // 거부 결과도 기록에 남는다 (합계에는 포함되지 않음)
      if (!isMock && analyzeResult.record_saved) {
        recordsView.refresh()
      }

      return
    }

    // =====================================
    // ⑧ 이미지 검증 완료
    // =====================================

    if (analyzeResult.status === 'image_validated') {
      statusText.textContent =
        '이미지 검증 완료. AI 모델 연결을 준비 중입니다.'

      return
    }

    // =====================================
    // ⑨ 음식 영양정보 결과 표시
    // =====================================

    if (analyzeResult.status === 'success') {
      const nutrition = analyzeResult.nutrition

      if (!nutrition) {
        throw new Error('영양정보가 반환되지 않았습니다.')
      }

      const resultBox = document.createElement('section')
      resultBox.className = 'nutrition-result'

      // 모의 테스트임을 명확히 표시
      if (isMock) {
        const label = document.createElement('p')
        label.className = 'mock-label'
        label.textContent = '개발용 모의 결과 (실제 AI 분석 아님)'
        resultBox.appendChild(label)
      }

      // 1인분(K-FCDB 식품중량) 값이 있으면 그것을 먼저 보여 준다.
      const serving = nutrition.serving
      const shown = serving ?? nutrition

      // 영양정보 표처럼: 음식 이름과 칼로리를 크게, 아래에 탄·단·지
      const head = document.createElement('div')
      head.className = 'facts-head'

      const nameBox = document.createElement('div')
      const name = document.createElement('h3')
      name.textContent = nutrition.name_ko
      const basis = document.createElement('p')
      basis.className = 'facts-basis'
      basis.textContent =
        `${serving ? serving.label : nutrition.basis} 기준 · AI 신뢰도 ${(analyzeResult.confidence * 100).toFixed(1)}%`
      nameBox.append(name, basis)

      const kcal = document.createElement('p')
      kcal.className = 'facts-kcal'
      kcal.textContent = `${shown.kcal}`
      const unit = document.createElement('span')
      unit.textContent = 'kcal'
      kcal.appendChild(unit)

      head.append(nameBox, kcal)
      resultBox.appendChild(head)

      // 탄·단·지(칼로리 비율) + 당류·나트륨(하루 기준치 대비)
      resultBox.appendChild(factsRows(shown))

      // 100g/100ml 기준 안내와 출처
      const caution = document.createElement('p')
      caution.className = 'facts-note'
      caution.textContent = serving
        ? `${serving.label}은 식품영양성분 DB의 1회 제공량이에요. 실제 먹은 양에 따라 달라져요. ${nutrition.basis}당 ${nutrition.kcal} kcal · 탄 ${nutrition.carbs_g} g · 단 ${nutrition.protein_g} g · 지 ${nutrition.fat_g} g`
        : `영양값은 ${nutrition.basis} 기준이며 사진 속 실제 섭취량을 나타내지 않습니다.`
      resultBox.appendChild(caution)

      if (hasLimits(shown)) {
        const daily = document.createElement('p')
        daily.className = 'facts-note'
        daily.textContent = DAILY_NOTE
        resultBox.appendChild(daily)
      }

      const source = document.createElement('p')
      source.className = 'facts-note'
      source.textContent = !isMock && analyzeResult.model_version
        ? `출처 K-FCDB · 모델 ${analyzeResult.model_version}`
        : '출처 K-FCDB'
      resultBox.appendChild(source)

      document.querySelector('.upload-card').appendChild(resultBox)
      resultBox.scrollIntoView({ behavior: 'smooth', block: 'nearest' })

      if (isMock) {
        statusText.textContent = '모의 영양정보 화면 테스트 완료'
      } else if (analyzeResult.record_saved) {
        statusText.textContent = ''
        recordsView.refresh()
      } else {
        statusText.textContent = '분석은 끝났지만 기록 저장에 실패했어요.'
      }

      return
    }

    statusText.textContent =
      '분석 응답을 받았지만 예상하지 못한 상태입니다.'

  } catch (error) {
    console.error('Upload failed:', error.message)

    statusText.textContent =
      `처리 실패: ${error.message}`

  } finally {
    isUploading = false
    analyzeBtn.disabled = !selectedFile
    changeBtn.disabled = false
    recaptureBtn.disabled = false
  }
})

// ================================
// 5. Cognito 로그인 / 회원가입 모달 생성
// ================================

const loginModal = document.createElement('div')

loginModal.className = 'login-modal'
loginModal.hidden = true

loginModal.innerHTML = `
  <div class="login-box">
    <button class="close-login" id="closeLogin" aria-label="닫기">✕</button>

    <!-- 로그인 -->
    <section id="loginView">
      <h2>NutriScan 로그인</h2>
      <p>계정에 로그인하고 음식 분석을 시작하세요.</p>

      <form id="loginForm">
        <input type="email" id="loginEmail" placeholder="이메일 주소" autocomplete="username" required>
        <input type="password" id="loginPassword" placeholder="비밀번호" autocomplete="current-password" required>
        <button type="submit" id="loginSubmit">로그인</button>
      </form>

      <p class="auth-switch">
        계정이 없나요? <button type="button" class="link-btn" id="toSignup">회원가입</button>
      </p>
    </section>

    <!-- 회원가입 -->
    <section id="signupView" hidden>
      <h2>회원가입</h2>
      <p>이메일로 인증 코드를 보내 드려요.</p>

      <form id="signupForm">
        <input type="email" id="signupEmail" placeholder="이메일 주소" autocomplete="username" required>
        <input type="password" id="signupPassword" placeholder="비밀번호" autocomplete="new-password" required>
        <input type="password" id="signupPassword2" placeholder="비밀번호 확인" autocomplete="new-password" required>
        <small class="password-rule">8자 이상, 영문 대문자·소문자·숫자·특수문자를 모두 포함</small>
        <button type="submit" id="signupSubmit">인증 코드 받기</button>
      </form>

      <small class="privacy-note">
        올린 사진과 분석 기록은 내 계정에만 저장되고, 기록 목록에서 언제든 삭제할 수 있어요.
      </small>

      <p class="auth-switch">
        이미 계정이 있나요? <button type="button" class="link-btn" id="toLogin">로그인</button>
      </p>
    </section>

    <!-- 이메일 인증 코드 확인 -->
    <section id="confirmView" hidden>
      <h2>이메일 인증</h2>
      <p id="confirmHint">이메일로 받은 6자리 코드를 입력하세요.</p>

      <form id="confirmForm">
        <input type="text" id="confirmCode" placeholder="인증 코드 6자리" inputmode="numeric" autocomplete="one-time-code" maxlength="6" pattern="[0-9]{6}" required>
        <button type="submit" id="confirmSubmit">인증하고 시작하기</button>
      </form>

      <p class="auth-switch">
        메일이 안 왔나요? <button type="button" class="link-btn" id="resendCodeBtn">코드 다시 받기</button>
      </p>
    </section>

    <p id="loginMessage" role="status"></p>
  </div>
`

document.body.appendChild(loginModal)

const loginForm = document.querySelector('#loginForm')
const loginMessage = document.querySelector('#loginMessage')
const loginSubmit = document.querySelector('#loginSubmit')

const loginEmail = document.querySelector('#loginEmail')
const loginPassword = document.querySelector('#loginPassword')

const loginView = document.querySelector('#loginView')
const signupView = document.querySelector('#signupView')
const confirmView = document.querySelector('#confirmView')

const signupForm = document.querySelector('#signupForm')
const signupEmail = document.querySelector('#signupEmail')
const signupPassword = document.querySelector('#signupPassword')
const signupPassword2 = document.querySelector('#signupPassword2')
const signupSubmit = document.querySelector('#signupSubmit')

const confirmForm = document.querySelector('#confirmForm')
const confirmCode = document.querySelector('#confirmCode')
const confirmHint = document.querySelector('#confirmHint')
const confirmSubmit = document.querySelector('#confirmSubmit')
const resendCodeBtn = document.querySelector('#resendCodeBtn')

// 인증 단계에서 쓰는 값. 비밀번호는 인증 직후 자동 로그인에만 쓰고 바로 지운다.
let pendingEmail = ''
let pendingPassword = ''

function showAuthView(name) {
  loginView.hidden = name !== 'login'
  signupView.hidden = name !== 'signup'
  confirmView.hidden = name !== 'confirm'
  loginMessage.textContent = ''
}

function clearAuthSecrets() {
  loginPassword.value = ''
  signupPassword.value = ''
  signupPassword2.value = ''
  confirmCode.value = ''
  pendingPassword = ''
}

function closeLoginModal() {
  loginModal.hidden = true
  clearAuthSecrets()
}

function goToConfirm(email, password) {
  pendingEmail = email
  pendingPassword = password
  confirmHint.textContent = `${email}(으)로 받은 6자리 코드를 입력하세요.`
  showAuthView('confirm')
  confirmCode.focus()
}

// Cognito 사용자 풀의 비밀번호 규칙과 같게 미리 확인
function passwordProblem(password) {
  if (password.length < 8) return '비밀번호는 8자 이상이어야 합니다.'
  if (!/[A-Z]/.test(password)) return '비밀번호에 영문 대문자를 넣어 주세요.'
  if (!/[a-z]/.test(password)) return '비밀번호에 영문 소문자를 넣어 주세요.'
  if (!/[0-9]/.test(password)) return '비밀번호에 숫자를 넣어 주세요.'
  if (!/[^A-Za-z0-9]/.test(password)) return '비밀번호에 특수문자를 넣어 주세요.'
  return null
}

// Cognito 오류 이름 → 사용자 안내 (원문 메시지는 화면에 내보내지 않음)
function authErrorMessage(error) {
  switch (error?.name) {
    case 'UsernameExistsException':
      return '이미 가입된 이메일입니다. 로그인해 주세요.'
    case 'InvalidPasswordException':
      return '비밀번호 규칙에 맞지 않습니다. 8자 이상, 대문자·소문자·숫자·특수문자를 모두 넣어 주세요.'
    case 'InvalidParameterException':
      return '입력한 값을 다시 확인해 주세요.'
    case 'CodeMismatchException':
      return '인증 코드가 맞지 않습니다.'
    case 'ExpiredCodeException':
      return '인증 코드가 만료되었습니다. 코드를 다시 받아 주세요.'
    case 'CodeDeliveryFailureException':
      return '인증 메일을 보내지 못했습니다. 이메일 주소를 확인해 주세요.'
    case 'LimitExceededException':
    case 'TooManyRequestsException':
    case 'TooManyFailedAttemptsException':
      return '요청이 너무 많습니다. 잠시 후 다시 시도해 주세요.'
    case 'NotAuthorizedException':
    case 'UserNotFoundException':
      return '이메일 또는 비밀번호가 올바르지 않습니다.'
    default:
      return '처리 중 문제가 발생했습니다. 잠시 후 다시 시도해 주세요.'
  }
}

function onSignedIn() {
  loginBtn.textContent = '로그아웃'
  statusText.textContent = ''
  showRecords(true)
  closeLoginModal()
}

// ================================
// 6. 로그인 모달 열기 / 로그아웃
// ================================

document.querySelector('#introLoginBtn').addEventListener('click', () => loginBtn.click())

loginBtn.addEventListener('click', async () => {
  try {
    const user = await getUser()

    if (user) {
      await logout()

      // 로그아웃 시 이전 분석 결과와 기록 화면 제거
      clearAnalysisResult()
      showRecords(false)

      loginBtn.textContent = '로그인'
      clearAuthSecrets()

      statusText.textContent = ''
      return
    }

    showAuthView('login')
    loginModal.hidden = false

  } catch (error) {
    console.error('Auth error:', error.name)

    statusText.textContent =
      '인증 처리 중 문제가 발생했습니다.'
  }
})

document.querySelector('#closeLogin').addEventListener('click', closeLoginModal)

// 배경 클릭 시 닫기
loginModal.addEventListener('click', (event) => {
  if (event.target === loginModal) {
    closeLoginModal()
  }
})

document.querySelector('#toSignup').addEventListener('click', () => {
  signupEmail.value = loginEmail.value.trim()
  showAuthView('signup')
})

document.querySelector('#toLogin').addEventListener('click', () => {
  loginEmail.value = signupEmail.value.trim()
  showAuthView('login')
})

// ================================
// 7. 실제 Cognito 로그인 / 회원가입
// ================================

loginForm.addEventListener('submit', async (event) => {
  event.preventDefault()

  const email = loginEmail.value.trim()
  const password = loginPassword.value

  loginMessage.textContent = '로그인 중...'
  loginSubmit.disabled = true

  try {
    const result = await login(email, password)

    if (!result.isSignedIn) {
      // 가입만 하고 이메일 인증을 안 끝낸 계정
      if (result.nextStep?.signInStep === 'CONFIRM_SIGN_UP') {
        await resendCode(email).catch(() => {})
        goToConfirm(email, password)
        loginMessage.textContent = '이메일 인증이 아직 안 끝났습니다. 새 코드를 보냈습니다.'
        return
      }

      loginMessage.textContent =
        `추가 인증이 필요합니다: ${
          result.nextStep?.signInStep ?? '확인 필요'
        }`

      return
    }

    onSignedIn()

  } catch (error) {
    console.error('Cognito login failed:', error.name)

    if (error.name === 'UserNotConfirmedException') {
      await resendCode(email).catch(() => {})
      goToConfirm(email, password)
      loginMessage.textContent = '이메일 인증이 아직 안 끝났습니다. 새 코드를 보냈습니다.'
      return
    }

    loginMessage.textContent = authErrorMessage(error)

  } finally {
    loginSubmit.disabled = false
  }
})

signupForm.addEventListener('submit', async (event) => {
  event.preventDefault()

  const email = signupEmail.value.trim()
  const password = signupPassword.value

  const problem = passwordProblem(password)
  if (problem) {
    loginMessage.textContent = problem
    return
  }

  if (password !== signupPassword2.value) {
    loginMessage.textContent = '비밀번호 확인이 일치하지 않습니다.'
    return
  }

  loginMessage.textContent = '가입 요청 중...'
  signupSubmit.disabled = true

  try {
    const result = await register(email, password)

    if (result.isSignUpComplete) {
      // 이메일 인증이 필요 없는 설정이면 바로 로그인
      const signedIn = await login(email, password)
      if (signedIn.isSignedIn) {
        onSignedIn()
        return
      }
    }

    goToConfirm(email, password)
    loginMessage.textContent = '인증 코드를 이메일로 보냈습니다. 스팸함도 확인해 주세요.'

  } catch (error) {
    console.error('Cognito sign-up failed:', error.name)
    loginMessage.textContent = authErrorMessage(error)

  } finally {
    signupSubmit.disabled = false
  }
})

confirmForm.addEventListener('submit', async (event) => {
  event.preventDefault()

  const code = confirmCode.value.trim()

  loginMessage.textContent = '인증 확인 중...'
  confirmSubmit.disabled = true

  try {
    await confirmRegistration(pendingEmail, code)

    if (!pendingPassword) {
      loginEmail.value = pendingEmail
      showAuthView('login')
      loginMessage.textContent = '인증이 끝났습니다. 로그인해 주세요.'
      return
    }

    const result = await login(pendingEmail, pendingPassword)

    if (result.isSignedIn) {
      onSignedIn()
      statusText.textContent = ''
    } else {
      loginEmail.value = pendingEmail
      showAuthView('login')
      loginMessage.textContent = '인증이 끝났습니다. 로그인해 주세요.'
    }

  } catch (error) {
    console.error('Cognito confirm failed:', error.name)
    loginMessage.textContent = authErrorMessage(error)

  } finally {
    confirmSubmit.disabled = false
  }
})

resendCodeBtn.addEventListener('click', async () => {
  if (!pendingEmail) return

  resendCodeBtn.disabled = true

  try {
    await resendCode(pendingEmail)
    loginMessage.textContent = '인증 코드를 다시 보냈습니다.'
  } catch (error) {
    console.error('Cognito resend failed:', error.name)
    loginMessage.textContent = authErrorMessage(error)
  } finally {
    // 연타 방지
    setTimeout(() => { resendCodeBtn.disabled = false }, 30000)
  }
})

// ================================
// 8. 새로고침 시 로그인 상태 복원
// ================================

// 발표용 QR: 주소 끝의 #demo=<비밀번호>로 공용 체험 계정에 바로 로그인한다.
// # 뒤는 서버로 전송되지 않고(로그에 안 남음), 읽자마자 주소창에서 지운다.
// 비밀번호는 코드에 없고 QR에만 있으며, 발표 후 계정을 막으면 QR도 더는 안 된다.
const DEMO_EMAIL = 'demo@example.com'

async function demoLoginFromLink() {
  const match = window.location.hash.match(/^#demo=(.+)$/)
  if (!match) return false

  history.replaceState(null, '', window.location.pathname + window.location.search)

  let password
  try {
    password = decodeURIComponent(match[1])
  } catch {
    return false
  }

  try {
    const user = await getUser()
    if (user?.signInDetails?.loginId === DEMO_EMAIL) {
      onSignedIn()
      return true
    }
    if (user) {
      await logout()
      clearAnalysisResult()
    }

    const result = await login(DEMO_EMAIL, password)
    if (result.isSignedIn) {
      onSignedIn()
      return true
    }
  } catch (error) {
    console.error('Demo login failed:', error.name)
  }

  loginBtn.textContent = '로그인'
  showRecords(false)
  statusText.textContent = '체험 계정으로 로그인하지 못했어요. 체험 기간이 끝났을 수 있어요.'
  return true
}

async function initializeAuth() {
  if (await demoLoginFromLink()) return

  const user = await getUser()

  if (user) {
    loginBtn.textContent = '로그아웃'
  } else {
    loginBtn.textContent = '로그인'
  }

  showRecords(Boolean(user))
}

initializeAuth()