// 업로드 전 사진 준비
//
// 사용자는 최대 30MB 사진을 고를 수 있다. 서버(Presign·Analyze Lambda·SageMaker
// inference.py)는 2MiB까지만 받으므로, 큰 사진은 브라우저에서 JPEG로 줄여서 올린다.
// 모델은 어차피 짧은 변 256px로 줄여서 보므로 긴 변 1600px이면 정확도 손실이 없다.

export const MAX_SELECT_BYTES = 30 * 1024 * 1024
export const SERVER_LIMIT_BYTES = 2 * 1024 * 1024

const TARGET_BYTES = Math.floor(1.9 * 1024 * 1024)
const SIZES = [1600, 1280, 1024]
const QUALITIES = [0.9, 0.8, 0.7, 0.6]

export class ImagePrepError extends Error {}

export function formatBytes(bytes) {
  if (bytes >= 1024 * 1024) return `${(bytes / (1024 * 1024)).toFixed(1)}MB`
  return `${Math.max(1, Math.round(bytes / 1024))}KB`
}

// 휴대폰 회전 정보(EXIF)를 반영해 디코딩한다. 실패하면 <img>로 한 번 더 시도.
async function decode(file) {
  if (typeof createImageBitmap === 'function') {
    try {
      return await createImageBitmap(file, { imageOrientation: 'from-image' })
    } catch {
      // 아래 <img> 경로로 재시도
    }
  }

  const url = URL.createObjectURL(file)

  try {
    const img = new Image()
    img.src = url
    await img.decode()
    return img
  } catch {
    throw new ImagePrepError(
      '이 사진 형식은 브라우저에서 열 수 없습니다. JPG 또는 PNG로 바꿔서 올려 주세요. (아이폰 HEIC: 설정 → 카메라 → 포맷 → 높은 호환성)'
    )
  } finally {
    URL.revokeObjectURL(url)
  }
}

// 파일 이름/표시 형식이 아니라 실제 내용(앞부분 바이트)으로 형식을 판별한다.
// 인터넷에서 저장한 사진은 이름이 .jpg여도 내용은 WebP인 경우가 많고,
// 서버(Analyze Lambda)는 실제 내용이 JPEG/PNG가 아니면 거절한다.
async function sniffType(file) {
  const head = new Uint8Array(await file.slice(0, 8).arrayBuffer())

  if (head[0] === 0xff && head[1] === 0xd8 && head[2] === 0xff) return 'image/jpeg'

  const png = [0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]
  if (png.every((b, i) => head[i] === b)) return 'image/png'

  return null
}

function toJpeg(canvas, quality) {
  return new Promise((resolve) => canvas.toBlob(resolve, 'image/jpeg', quality))
}

// 반환: { file, originalBytes, resized }
// file은 항상 실제 내용이 image/jpeg 또는 image/png이고 2MiB 이하이다.
export async function prepareImage(file) {
  if (!file || file.size === 0) {
    throw new ImagePrepError('빈 파일입니다.')
  }

  if (file.size > MAX_SELECT_BYTES) {
    throw new ImagePrepError(`사진은 ${formatBytes(MAX_SELECT_BYTES)} 이하만 선택할 수 있습니다.`)
  }

  if (file.type && !file.type.startsWith('image/')) {
    throw new ImagePrepError('사진 파일만 선택할 수 있습니다.')
  }

  // 실제 내용이 JPEG/PNG이고 2MB 이하면 원본 그대로 올린다 (EXIF 회전은 모델이 처리).
  // 형식 표시는 실제 내용에 맞춰 다시 붙인다.
  const realType = await sniffType(file)

  if (realType && file.size <= SERVER_LIMIT_BYTES) {
    const same = realType === file.type
    return {
      file: same ? file : new File([file], file.name || 'photo', { type: realType }),
      originalBytes: file.size,
      resized: false
    }
  }

  const source = await decode(file)
  const width = source.width
  const height = source.height

  try {
    for (const maxSide of SIZES) {
      const scale = Math.min(1, maxSide / Math.max(width, height))
      const canvas = document.createElement('canvas')
      canvas.width = Math.max(1, Math.round(width * scale))
      canvas.height = Math.max(1, Math.round(height * scale))

      const ctx = canvas.getContext('2d')
      // PNG 투명 부분이 JPEG에서 검게 나오지 않도록 흰 배경
      ctx.fillStyle = '#ffffff'
      ctx.fillRect(0, 0, canvas.width, canvas.height)
      ctx.drawImage(source, 0, 0, canvas.width, canvas.height)

      for (const quality of QUALITIES) {
        const blob = await toJpeg(canvas, quality)

        if (blob && blob.size <= TARGET_BYTES) {
          const name = (file.name || 'photo').replace(/\.[^.]+$/, '') + '.jpg'

          return {
            file: new File([blob], name, { type: 'image/jpeg' }),
            originalBytes: file.size,
            resized: true
          }
        }
      }
    }
  } finally {
    if (typeof source.close === 'function') source.close()
  }

  throw new ImagePrepError('사진을 2MB 이하로 줄이지 못했습니다. 다른 사진을 선택해 주세요.')
}
